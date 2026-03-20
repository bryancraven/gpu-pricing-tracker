#!/usr/bin/env python3
"""
Export wide-format CSVs of pricing_history and upload to Google Drive via rclone.

Windows: 30d, 180d, full (chunked).
Value: price_usd (aggfunc='first' per key/date).
"""

import sqlite3
import pandas as pd
import numpy as np
import subprocess
import sys
import argparse
from pathlib import Path
from datetime import datetime, timedelta
import logging

# Paths
DB_PATH = Path("data/pricing.db")
OUTPUT_DIR = Path("/tmp/pricing_wide")
LONG_OUTPUT_DIR = Path("/tmp/pricing_long")
RCLONE_REMOTE = "gdrive:/rpi_uploads"

# Key columns (row identifiers in the wide output)
KEY_COLUMNS = [
    "provider",
    "instance_type",
    "alias",
    "region",
    "availability_zone",
    "pricing_model",
    "gpu_type",
    "gpu_count",
    "gpu_memory",
    "vcpu_count",
    "ram_gb",
    "storage_gb",
    "network_performance",
    "currency",
    "contract_length",
    "payment_option",
    "price_type",
    "source",
]

# Windows to generate (None = full history)
WINDOWS = {
    "30d": 30,
    "180d": 180,
    "full": None,
}


def optimize_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    """Aggressively reduce memory footprint."""
    for col in df.columns:
        if df[col].dtype == "float64":
            df[col] = df[col].astype("float32")
        elif df[col].dtype == "int64":
            df[col] = pd.to_numeric(df[col], downcast="integer")
        elif df[col].dtype == "object":
            if len(df) > 0 and df[col].nunique() / len(df) < 0.5:
                df[col] = df[col].astype("category")
    return df


def fill_null_keys(df: pd.DataFrame, key_cols) -> pd.DataFrame:
    """Fill nulls in key columns to prevent pivot index explosion."""
    for col in key_cols:
        if col in df.columns:
            if df[col].dtype.name == "category":
                if "_NULL_" not in df[col].cat.categories:
                    df[col] = df[col].cat.add_categories(["_NULL_"])
                df[col] = df[col].fillna("_NULL_")
            elif df[col].dtype == "object":
                df[col] = df[col].fillna("_NULL_")
            else:
                df[col] = df[col].fillna(-1)
    return df


def query_data(conn: sqlite3.Connection, cutoff_date: datetime | None = None) -> pd.DataFrame:
    """
    Query pricing_history, optionally filtered by date.
    Returns DataFrame with key columns + date + price_usd.
    """
    key_cols_sql = ", ".join(KEY_COLUMNS)

    if cutoff_date:
        query = f"""
            SELECT {key_cols_sql},
                   DATE(snapshot_date) as date,
                   price_usd
            FROM pricing_history
            WHERE price_usd IS NOT NULL
              AND snapshot_date >= ?
            ORDER BY snapshot_date
        """
        df = pd.read_sql(query, conn, params=[cutoff_date.strftime("%Y-%m-%d")])
    else:
        query = f"""
            SELECT {key_cols_sql},
                   DATE(snapshot_date) as date,
                   price_usd
            FROM pricing_history
            WHERE price_usd IS NOT NULL
            ORDER BY snapshot_date
        """
        df = pd.read_sql(query, conn)

    return df


def pivot_data(df: pd.DataFrame) -> pd.DataFrame:
    """
    Pivot to wide format: one row per key combination, one column per date.
    Uses 'first' aggregation to pick one value if duplicates exist per day.
    """
    df = fill_null_keys(df, KEY_COLUMNS)
    for col in KEY_COLUMNS:
        if col in df.columns:
            df[col] = df[col].astype(str)
    df = optimize_dtypes(df)

    df_wide = pd.pivot_table(
        df,
        index=KEY_COLUMNS,
        columns="date",
        values="price_usd",
        aggfunc="first",
        observed=True,
    )

    df_wide.columns = [str(col) for col in df_wide.columns]
    df_wide = df_wide.reset_index()

    date_cols = [c for c in df_wide.columns if c not in KEY_COLUMNS]
    for col in date_cols:
        df_wide[col] = df_wide[col].astype("float32")

    return df_wide


def process_full_history_chunked(conn: sqlite3.Connection, chunk_days: int = 90) -> pd.DataFrame | None:
    """
    Process full history in date chunks to avoid OOM.
    Pivots each chunk, then merges on key columns.
    """
    date_range = pd.read_sql(
        """
        SELECT MIN(DATE(snapshot_date)) as min_date,
               MAX(DATE(snapshot_date)) as max_date
        FROM pricing_history
        WHERE price_usd IS NOT NULL
    """,
        conn,
    )

    min_date = datetime.strptime(date_range["min_date"].iloc[0], "%Y-%m-%d")
    max_date = datetime.strptime(date_range["max_date"].iloc[0], "%Y-%m-%d")

    logging.info(f"Full history: {min_date.date()} to {max_date.date()}")

    merged_df = None
    current_start = min_date

    while current_start <= max_date:
        current_end = current_start + timedelta(days=chunk_days)
        logging.info(f"  Processing chunk: {current_start.date()} to {current_end.date()}")

        key_cols_sql = ", ".join(KEY_COLUMNS)
        query = f"""
            SELECT {key_cols_sql},
                   DATE(snapshot_date) as date,
                   price_usd
            FROM pricing_history
            WHERE price_usd IS NOT NULL
              AND snapshot_date >= ?
              AND snapshot_date < ?
        """
        chunk_df = pd.read_sql(
            query,
            conn,
            params=[
                current_start.strftime("%Y-%m-%d"),
                current_end.strftime("%Y-%m-%d"),
            ],
        )

        if len(chunk_df) > 0:
            chunk_pivot = pivot_data(chunk_df)
            del chunk_df

            if merged_df is None:
                merged_df = chunk_pivot
            else:
                merged_df = pd.merge(
                    merged_df,
                    chunk_pivot,
                    on=KEY_COLUMNS,
                    how="outer",
                )
                del chunk_pivot

            logging.info(f"    Merged shape: {merged_df.shape}")

        current_start = current_end

    return merged_df


def process_window(conn: sqlite3.Connection, window_name: str, days: int | None) -> pd.DataFrame | None:
    """Process a single time window."""
    if days is None:
        return process_full_history_chunked(conn)
    else:
        cutoff = datetime.now() - timedelta(days=days)
        logging.info(f"Querying data from {cutoff.date()} onwards...")
        df = query_data(conn, cutoff)
        logging.info(f"Retrieved {len(df):,} rows")
        if df.empty:
            return None
        return pivot_data(df)


def export_csv(df: pd.DataFrame, window_name: str) -> Path:
    """Export DataFrame to gzipped CSV."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"pricing_history_wide_{window_name}.csv.gz"

    logging.info(f"Writing {output_path} ({len(df):,} rows, {len(df.columns)} cols)...")
    df.to_csv(output_path, index=False, compression="gzip")

    file_size_mb = output_path.stat().st_size / (1024 * 1024)
    logging.info(f"Written: {file_size_mb:.1f} MB")

    return output_path


def make_long(df: pd.DataFrame) -> pd.DataFrame:
    """Produce a deduped long dataframe (first per key/date)."""
    df = fill_null_keys(df, KEY_COLUMNS)
    for col in KEY_COLUMNS:
        if col in df.columns:
            df[col] = df[col].astype(str)
    df["price_usd"] = pd.to_numeric(df["price_usd"], errors="coerce")
    df = df.dropna(subset=["price_usd"])
    df = df.drop_duplicates(subset=KEY_COLUMNS + ["date"], keep="first")
    return optimize_dtypes(df)


def export_long_csv(df: pd.DataFrame, window_name: str) -> Path:
    """Export long-format deduped data to gzipped CSV."""
    LONG_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = LONG_OUTPUT_DIR / f"pricing_history_long_{window_name}.csv.gz"
    logging.info(f"Writing {output_path} ({len(df):,} rows, {len(df.columns)} cols)...")
    df.to_csv(output_path, index=False, compression="gzip")
    file_size_mb = output_path.stat().st_size / (1024 * 1024)
    logging.info(f"Written: {file_size_mb:.1f} MB")
    return output_path


def upload_to_drive(filepath: Path) -> None:
    """Upload file to Google Drive via rclone."""
    logging.info(f"Uploading {filepath.name} to {RCLONE_REMOTE}...")
    cmd = ["rclone", "copy", str(filepath), RCLONE_REMOTE, "-v"]
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        logging.error(f"Upload failed: {result.stderr}")
        raise RuntimeError(f"rclone upload failed: {result.stderr}")

    logging.info(f"Upload complete: {filepath.name}")


def preflight_checks() -> None:
    """Verify prerequisites before running."""
    if not DB_PATH.exists():
        logging.error(f"Database not found: {DB_PATH}")
        sys.exit(1)

    try:
        subprocess.run(["rclone", "version"], capture_output=True, check=True)
    except FileNotFoundError:
        logging.error("rclone not found in PATH")
        sys.exit(1)
    except subprocess.CalledProcessError:
        logging.error("rclone version check failed")
        sys.exit(1)

    logging.info("Preflight checks passed")


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    parser = argparse.ArgumentParser(description="Export wide pricing CSVs")
    parser.add_argument(
        "--window",
        choices=["30d", "180d", "full", "all"],
        default="all",
        help="Which window to process (default: all)",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Skip upload to Drive",
    )
    args = parser.parse_args()

    preflight_checks()

    if args.window == "all":
        windows_to_process = WINDOWS
    else:
        windows_to_process = {args.window: WINDOWS[args.window]}

    conn = sqlite3.connect(DB_PATH, timeout=30)

    results = {}
    process_order = ["30d", "180d", "full"]

    for window_name in process_order:
        if window_name not in windows_to_process:
            continue

        days = windows_to_process[window_name]
        logging.info("\n" + "=" * 50)
        logging.info(f"Processing: {window_name}")
        logging.info("=" * 50)

        try:
            # Prepare raw data for long output when feasible
            df_raw = None
            if days is None:
                # Full: query once for long, chunked for wide
                df_raw = query_data(conn, None)
                df_wide = process_full_history_chunked(conn)
            else:
                cutoff = datetime.now() - timedelta(days=days)
                df_raw = query_data(conn, cutoff)
                df_wide = pivot_data(df_raw) if df_raw is not None and not df_raw.empty else None

            if df_wide is None or len(df_wide) == 0:
                logging.warning(f"No data for {window_name} (wide)")
                results[window_name] = {"status": "no_data"}
                continue

            # Wide export
            output_path = export_csv(df_wide, window_name)
            if not args.no_upload:
                upload_to_drive(output_path)

            # Long export (dedup first per key/date)
            long_path = None
            long_rows = 0
            if df_raw is not None and not df_raw.empty:
                df_raw["date"] = pd.to_datetime(df_raw["date"], errors="coerce").dt.date.astype(str)
                df_long = make_long(df_raw)
                long_rows = len(df_long)
                long_path = export_long_csv(df_long, window_name)
                if not args.no_upload:
                    upload_to_drive(long_path)
                del df_long

            results[window_name] = {
                "status": "success",
                "rows": len(df_wide),
                "columns": len(df_wide.columns),
                "file_wide": str(output_path),
                "rows_long": long_rows,
                "file_long": str(long_path) if long_path else None,
            }

            del df_wide, df_raw

        except MemoryError:
            logging.error(f"OUT OF MEMORY on {window_name} - skipping")
            results[window_name] = {"status": "OOM_failure"}
        except Exception as e:
            logging.error(f"Failed {window_name}: {e}", exc_info=True)
            results[window_name] = {"status": "error", "message": str(e)}

    conn.close()

    print("\n" + "=" * 50)
    print("SUMMARY")
    print("=" * 50)
    for window, result in results.items():
        status = result.get("status", "unknown")
        if status == "success":
            print(
                f"{window}: ✓ wide {result['rows']:,} rows × {result['columns']} cols"
                + (f" | long {result.get('rows_long',0):,} rows" if result.get("rows_long") else "")
            )
        else:
            print(f"{window}: ✗ {status}")

    return results


if __name__ == "__main__":
    main()
