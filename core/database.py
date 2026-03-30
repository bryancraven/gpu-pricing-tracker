#!/usr/bin/env python3
"""
Database management for GPU pricing tracker
Handles SQLite database operations with optimization for Raspberry Pi
"""

import sqlite3
import os
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Optional
import threading
import sys

# Import centralized configuration
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'config'))
try:
    from pricing_config import get_database_path, get_path_str, ensure_path_exists, get_path
except ImportError:
    # Fallback if config not available
    def get_database_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")
    def get_path_str(key):
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "database_schema.sql") if key == 'database_schema' else None

class PricingDatabase:
    def __init__(self, db_path: str = None):
        if db_path is None:
            # Use centralized configuration for database path
            try:
                db_path = get_database_path()
            except:
                # Fallback for local development
                if os.path.exists('data/pricing.db'):
                    db_path = 'data/pricing.db'
                else:
                    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")
        
        self.db_path = db_path
        
        # Schema path from centralized configuration
        try:
            self.schema_path = get_path_str('database_schema')
        except:
            # Fallback
            if os.path.exists('config/database_schema.sql'):
                self.schema_path = 'config/database_schema.sql'
            else:
                self.schema_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "database_schema.sql")
        self._local = threading.local()
        
        # Ensure data directory exists
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        
        # Initialize database if it doesn't exist
        if not os.path.exists(db_path):
            self._initialize_database()

        self._ensure_schema_compatibility()
        self._ensure_normalized_view()
    
    @property
    def connection(self):
        """Thread-safe database connection"""
        if not hasattr(self._local, 'connection'):
            self._local.connection = sqlite3.connect(
                self.db_path,
                timeout=30.0,
                check_same_thread=False
            )
            self._local.connection.row_factory = sqlite3.Row
            # Optimize for Raspberry Pi
            self._local.connection.execute("PRAGMA journal_mode=WAL")
            self._local.connection.execute("PRAGMA synchronous=NORMAL")
            self._local.connection.execute("PRAGMA cache_size=2000")
            self._local.connection.execute("PRAGMA temp_store=memory")
        return self._local.connection
    
    def _initialize_database(self):
        """Initialize database with schema"""
        logging.info(f"Initializing database at {self.db_path}")
        
        with open(self.schema_path, 'r') as f:
            schema_sql = f.read()
        
        conn = sqlite3.connect(self.db_path)
        conn.executescript(schema_sql)
        conn.commit()
        conn.close()
        
        logging.info("Database initialized successfully")

    def _column_exists(self, cursor, table_name: str, column_name: str) -> bool:
        """Check if a column exists in a table."""
        cursor.execute(f"PRAGMA table_info({table_name})")
        columns = [row[1] for row in cursor.fetchall()]
        return column_name in columns

    def _index_exists(self, cursor, index_name: str) -> bool:
        """Check if an index exists."""
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?",
            (index_name,),
        )
        return cursor.fetchone() is not None

    def _ensure_schema_compatibility(self):
        """Backfill columns and indexes required by current queries."""
        conn = self.connection
        cursor = conn.cursor()
        schema_changed = False

        if not self._column_exists(cursor, 'pricing_history', 'price_type'):
            logging.info("Adding missing price_type column to pricing_history")
            cursor.execute(
                "ALTER TABLE pricing_history ADD COLUMN price_type TEXT NOT NULL DEFAULT 'total_instance'"
            )
            schema_changed = True

        if not self._column_exists(cursor, 'pricing_history', 'collected_at'):
            logging.info("Adding missing collected_at column to pricing_history")
            cursor.execute(
                "ALTER TABLE pricing_history ADD COLUMN collected_at TIMESTAMP"
            )
            schema_changed = True

        if not self._index_exists(cursor, 'idx_pricing_collected_at'):
            logging.info("Creating missing idx_pricing_collected_at index")
            cursor.execute(
                "CREATE INDEX idx_pricing_collected_at ON pricing_history(collected_at)"
            )
            schema_changed = True

        if schema_changed:
            conn.commit()
    
    def _ensure_normalized_view(self):
        """Ensure the normalized_pricing view exists"""
        conn = self.connection
        cursor = conn.cursor()
        
        # Check if view exists
        cursor.execute("""
            SELECT name FROM sqlite_master 
            WHERE type='view' AND name='normalized_pricing'
        """)
        
        if not cursor.fetchone():
            logging.info("Creating normalized_pricing view...")
            
            # Read the view definition from schema file
            with open(self.schema_path, 'r') as f:
                schema_content = f.read()
                
            # Extract the view creation SQL
            if 'CREATE VIEW normalized_pricing' in schema_content:
                view_start = schema_content.find('DROP VIEW IF EXISTS normalized_pricing')
                if view_start == -1:
                    view_start = schema_content.find('CREATE VIEW normalized_pricing')
                view_sql = schema_content[view_start:]
                
                try:
                    conn.executescript(view_sql)
                    conn.commit()
                    logging.info("Normalized pricing view created successfully")
                except Exception as e:
                    logging.warning(f"Could not create normalized view from schema: {e}")
                    # Fall back to minimal view creation
                    self._create_minimal_normalized_view()
            else:
                # Schema doesn't have view, create minimal version
                self._create_minimal_normalized_view()
    
    def _create_minimal_normalized_view(self):
        """Create a minimal normalized_pricing view as fallback"""
        conn = self.connection
        try:
            conn.execute("DROP VIEW IF EXISTS normalized_pricing")
            conn.execute("""
                CREATE VIEW normalized_pricing AS
                SELECT 
                    *,
                    CASE
                        WHEN price_usd IS NOT NULL THEN price_usd
                        WHEN currency = 'USD' OR currency IS NULL THEN price
                        ELSE NULL
                    END as effective_price_usd,
                    CASE 
                        WHEN price_type = 'per_gpu' THEN price
                        WHEN gpu_count > 0 THEN price / gpu_count
                        ELSE price
                    END as price_per_gpu_usd,
                    CASE
                        WHEN price_type = 'per_gpu' THEN price * COALESCE(gpu_count, 1)
                        ELSE price
                    END as price_total_usd
                FROM pricing_history
            """)
            conn.commit()
            logging.info("Minimal normalized pricing view created")
        except Exception as e:
            logging.error(f"Failed to create normalized view: {e}")
    
    def _should_skip_validation(self, record: Dict[str, Any]) -> bool:
        """
        Determine if a record should skip validation.

        Note: SF Compute bypass removed Jan 2026 - prices ($1.20-1.70/GPU/hr) are within
        valid H100 range ($0.50-8.00). AWS now uses log-only mode instead of bypass.

        Args:
            record: Pricing record to check

        Returns:
            True if validation should be skipped, False otherwise
        """
        provider = record.get('provider', '').lower()
        pricing_model = record.get('pricing_model', '') or ''

        # Azure: Skip validation for reserved pricing (baseline building Sept 2025)
        # Azure reserved pricing needs baseline data collection
        if provider == 'azure' and 'reserved' in pricing_model:
            return True

        return False

    def _is_log_only_validation(self, record: Dict[str, Any]) -> bool:
        """
        Determine if a record should use log-only validation mode.
        In log-only mode, validation runs but failures are logged without rejection.

        Used for AWS to analyze false positive rates before re-enabling full validation.
        Added Jan 2026 - run for 1 week then analyze rejection data.

        Args:
            record: Pricing record to check

        Returns:
            True if validation should log-only (not reject), False for normal validation
        """
        provider = record.get('provider', '').lower()

        # AWS: Log-only mode (Jan 2026)
        # AWS records are validated but not rejected - logging helps analyze false positives
        if provider == 'aws':
            return True

        return False
    
    def insert_pricing_data(self, pricing_records: List[Dict[str, Any]], validate: bool = True, 
                          realtime_validate: bool = True) -> int:
        """Insert pricing records with optional validation and conflict resolution"""
        if not pricing_records:
            return 0
        
        # Apply validation and standardization if requested
        if validate:
            try:
                from .pricing_model_validator import validate_pricing_data
                pricing_records = validate_pricing_data(pricing_records)
                logging.info(f"Validated and standardized {len(pricing_records)} pricing records")
            except ImportError:
                logging.warning("Pricing model validator not available, proceeding without validation")
        
        # Apply real-time validation if requested
        if realtime_validate:
            try:
                from .realtime_validator import validator
                valid_records = []
                validation_stats = {'passed': 0, 'failed': 0, 'warnings': 0}
                
                for record in pricing_records:
                    # Check if this record should skip validation entirely
                    if self._should_skip_validation(record):
                        valid_records.append(record)
                        validation_stats['passed'] += 1
                        validation_stats['warnings'] += 1
                        continue

                    result = validator.validate_record(record)

                    # Check if this provider uses log-only mode (validate but don't reject)
                    if self._is_log_only_validation(record):
                        valid_records.append(record)
                        validation_stats['passed'] += 1
                        if not result.is_valid:
                            # Log what would be rejected for analysis
                            provider = record.get('provider', 'unknown')
                            instance = record.get('instance_type', 'unknown')
                            price = record.get('price', 0)
                            gpu_type = record.get('gpu_type', 'unknown')
                            logging.info(f"LOG-ONLY validation ({provider}): Would reject {instance} "
                                       f"({gpu_type} @ ${price:.2f}): {'; '.join(result.issues)}")
                            validation_stats['warnings'] += 1
                        elif result.warnings:
                            validation_stats['warnings'] += 1
                        continue

                    if result.is_valid:
                        valid_records.append(record)
                        validation_stats['passed'] += 1
                        if result.warnings:
                            validation_stats['warnings'] += 1
                    else:
                        validation_stats['failed'] += 1
                        logging.warning(f"Record failed validation: {'; '.join(result.issues)}")

                        # Store validation failure for monitoring
                        self.log_validation_failure(record, result)
                
                pricing_records = valid_records
                logging.info(f"Real-time validation: {validation_stats['passed']} passed, "
                           f"{validation_stats['failed']} failed, {validation_stats['warnings']} warnings")
                
            except ImportError:
                logging.warning("Real-time validator not available, proceeding without real-time validation")
            except Exception as e:
                logging.error(f"Real-time validation error: {e}, proceeding without validation")
        
        insert_sql = """
        INSERT OR REPLACE INTO pricing_history (
            provider, instance_type, alias, region, availability_zone,
            pricing_model, price, price_type, unit, gpu_type, gpu_count, gpu_memory,
            vcpu_count, ram_gb, storage_gb, network_performance,
            effective_date, snapshot_date, currency, price_usd, contract_length, collected_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        conn = self.connection
        cursor = conn.cursor()
        
        try:
            records = []
            # Import exchange rates from config
            try:
                from config.pricing_config import EXCHANGE_RATES
            except ImportError:
                # Fallback if config not available (synced with pricing_config.py)
                EXCHANGE_RATES = {
                    'USD': 1.0,
                    'EUR': 1.08,
                    'GBP': 1.27,
                    'JPY': 0.0068,
                    'CAD': 0.74
                }
            
            for record in pricing_records:
                # Use price_usd if available (should be set by validator)
                price_usd = record.get('price_usd')
                if price_usd is None:
                    # Fallback calculation for unvalidated records
                    currency = record.get('currency', 'USD').upper()
                    exchange_rate = EXCHANGE_RATES.get(currency, 1.0)
                    price_usd = record.get('price', 0) * exchange_rate
                
                records.append((
                    record.get('provider'),
                    record.get('instance_type'),
                    record.get('alias'),
                    record.get('region'),
                    record.get('availability_zone'),
                    record.get('pricing_model'),
                    record.get('price'),
                    record.get('price_type', 'total_instance'),  # Default to total_instance if not specified
                    record.get('unit', '1 Hour'),
                    record.get('gpu_type'),
                    record.get('gpu_count'),
                    record.get('gpu_memory'),
                    record.get('vcpu_count'),
                    record.get('ram_gb'),
                    record.get('storage_gb'),
                    record.get('network_performance'),
                    record.get('effective_date'),
                    record.get('snapshot_date'),
                    record.get('currency', 'USD'),
                    price_usd,
                    record.get('contract_length'),
                    record.get('collected_at', datetime.now().isoformat())  # Use current timestamp if not provided
                ))
            
            cursor.executemany(insert_sql, records)
            conn.commit()
            
            inserted_count = cursor.rowcount
            logging.info(f"Inserted {inserted_count} pricing records")
            return inserted_count
            
        except Exception as e:
            conn.rollback()
            logging.error(f"Error inserting pricing data: {e}")
            raise
    
    def get_latest_prices(self, provider: str = None, instance_type: str = None) -> List[Dict]:
        """Get latest prices with optional filtering"""
        # Build filter clause to apply in both subquery and outer query
        filter_clause = ""
        params = []

        if provider:
            filter_clause += " AND provider = ?"
            params.append(provider)

        if instance_type:
            filter_clause += " AND instance_type = ?"
            params.append(instance_type)

        sql = f"""
        SELECT * FROM normalized_pricing
        WHERE snapshot_date = (
            SELECT MAX(snapshot_date) FROM normalized_pricing
            WHERE 1=1 {filter_clause}
        ) {filter_clause}
        ORDER BY provider, instance_type, region
        """

        cursor = self.connection.cursor()
        # Params appear twice (once in subquery, once in outer query)
        cursor.execute(sql, params + params)

        return [dict(row) for row in cursor.fetchall()]
    
    def get_price_history(self, instance_type: str, provider: str = None, 
                         days: int = 30) -> List[Dict]:
        """Get price history for specific instance"""
        sql = """
        SELECT * FROM normalized_pricing 
        WHERE instance_type = ? 
        AND snapshot_date >= date('now', '-{} days')
        """.format(days)
        
        params = [instance_type]
        
        if provider:
            sql += " AND provider = ?"
            params.append(provider)
        
        sql += " ORDER BY snapshot_date DESC, region"
        
        cursor = self.connection.cursor()
        cursor.execute(sql, params)
        
        return [dict(row) for row in cursor.fetchall()]
    
    def insert_alert(self, alert_data: Dict[str, Any]) -> int:
        """Insert price alert"""
        insert_sql = """
        INSERT INTO price_alerts (
            instance_type, region, provider, alert_type, threshold_value,
            current_value, previous_value, change_percentage, alert_message
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        conn = self.connection
        cursor = conn.cursor()
        
        try:
            cursor.execute(insert_sql, (
                alert_data.get('instance_type'),
                alert_data.get('region'),
                alert_data.get('provider'),
                alert_data.get('alert_type'),
                alert_data.get('threshold_value'),
                alert_data.get('current_value'),
                alert_data.get('previous_value'),
                alert_data.get('change_percentage'),
                alert_data.get('alert_message')
            ))
            conn.commit()
            
            alert_id = cursor.lastrowid
            logging.info(f"Created alert {alert_id}: {alert_data.get('alert_message')}")
            return alert_id
            
        except Exception as e:
            conn.rollback()
            logging.error(f"Error inserting alert: {e}")
            raise
    
    def get_active_alerts(self) -> List[Dict]:
        """Get active price alerts"""
        sql = """
        SELECT * FROM price_alerts 
        WHERE status = 'active' 
        ORDER BY triggered_at DESC
        """
        
        cursor = self.connection.cursor()
        cursor.execute(sql)
        
        return [dict(row) for row in cursor.fetchall()]
    
    def mark_alert_emailed(self, alert_id: int):
        """Mark alert as emailed"""
        sql = "UPDATE price_alerts SET email_sent = TRUE WHERE id = ?"
        
        conn = self.connection
        cursor = conn.cursor()
        cursor.execute(sql, (alert_id,))
        conn.commit()
    
    def update_provider_status(self, provider: str, status: str, error: str = None):
        """Update provider collection status"""
        if status == 'success':
            sql = """
            UPDATE providers SET 
                last_successful_collection = CURRENT_TIMESTAMP,
                consecutive_failures = 0,
                status = 'active'
            WHERE name = ?
            """
            params = (provider,)
        else:
            sql = """
            UPDATE providers SET 
                last_failed_collection = CURRENT_TIMESTAMP,
                consecutive_failures = consecutive_failures + 1,
                status = CASE 
                    WHEN consecutive_failures >= 5 THEN 'error'
                    ELSE status 
                END
            WHERE name = ?
            """
            params = (provider,)
        
        conn = self.connection
        cursor = conn.cursor()
        cursor.execute(sql, params)
        conn.commit()
    
    def get_provider_status(self) -> List[Dict]:
        """Get status of all providers"""
        sql = """
        SELECT name, display_name, api_type, last_successful_collection,
               last_failed_collection, consecutive_failures, status
        FROM providers 
        ORDER BY name
        """
        
        cursor = self.connection.cursor()
        cursor.execute(sql)
        
        return [dict(row) for row in cursor.fetchall()]
    
    def cleanup_old_data(self, retention_days: int = 90):
        """Clean up old pricing data"""
        cutoff_date = (datetime.now() - timedelta(days=retention_days)).strftime('%Y-%m-%d')
        
        conn = self.connection
        cursor = conn.cursor()
        
        # Delete old pricing data
        cursor.execute(
            "DELETE FROM pricing_history WHERE snapshot_date < ?", 
            (cutoff_date,)
        )
        
        # Delete resolved alerts older than 30 days
        alert_cutoff = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute(
            "DELETE FROM price_alerts WHERE status = 'resolved' AND resolved_at < ?",
            (alert_cutoff,)
        )
        
        # Delete old opportunities
        cursor.execute(
            "DELETE FROM market_opportunities WHERE created_at < ?",
            (alert_cutoff,)
        )
        
        conn.commit()
        
        # Vacuum database to reclaim space
        cursor.execute("VACUUM")
        
        logging.info(f"Cleaned up data older than {retention_days} days")
    
    def backup_to_json(self, backup_path: str = None):
        """Backup current data to JSON"""
        if backup_path is None:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            try:
                backup_dir = get_path_str('backups')
            except:
                backup_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "backups")
            backup_path = f"{backup_dir}/pricing_backup_{timestamp}.json"
        
        os.makedirs(os.path.dirname(backup_path), exist_ok=True)
        
        backup_data = {
            'timestamp': datetime.now().isoformat(),
            'latest_prices': self.get_latest_prices(),
            'active_alerts': self.get_active_alerts(),
            'provider_status': self.get_provider_status()
        }
        
        with open(backup_path, 'w') as f:
            json.dump(backup_data, f, indent=2, default=str)
        
        logging.info(f"Backup created: {backup_path}")
        return backup_path
    
    def get_metadata(self, key: str) -> Optional[str]:
        """Get system metadata value"""
        cursor = self.connection.cursor()
        cursor.execute("SELECT value FROM system_metadata WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row[0] if row else None
    
    def set_metadata(self, key: str, value: str):
        """Set system metadata value"""
        sql = """
        INSERT OR REPLACE INTO system_metadata (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        """
        
        conn = self.connection
        cursor = conn.cursor()
        cursor.execute(sql, (key, value))
        conn.commit()
    
    def has_collected_today(self, provider: str) -> bool:
        """Check if provider has already collected data today"""
        today = datetime.now().strftime('%Y-%m-%d')
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM pricing_history 
            WHERE provider = ? AND date(snapshot_date) = ?
        """, (provider, today))
        count = cursor.fetchone()[0]
        return count > 0
    
    def get_last_collection_date(self, provider: str) -> Optional[str]:
        """Get the last collection date for a specific provider"""
        cursor = self.connection.cursor()
        cursor.execute("""
            SELECT MAX(date(snapshot_date)) FROM pricing_history 
            WHERE provider = ?
        """, (provider,))
        row = cursor.fetchone()
        return row[0] if row and row[0] else None
    
    def set_provider_collection_status(self, provider: str, status: str, details: str = None):
        """Set collection status for a provider with standardized tracking"""
        today = datetime.now().strftime('%Y-%m-%d')
        timestamp = datetime.now().isoformat()
        
        # Update provider-specific metadata
        self.set_metadata(f'collection_status_{provider}', status)
        self.set_metadata(f'collection_date_{provider}', today)
        self.set_metadata(f'collection_timestamp_{provider}', timestamp)
        
        if details:
            self.set_metadata(f'collection_details_{provider}', details)
        
        # Also update the providers table status
        self.update_provider_status(provider, 'success' if status == 'completed' else 'error', details)
    
    def get_collection_summary_today(self) -> Dict[str, Any]:
        """Get summary of today's collections across all providers"""
        today = datetime.now().strftime('%Y-%m-%d')
        cursor = self.connection.cursor()
        
        # Get per-provider collection counts for today
        cursor.execute("""
            SELECT provider, COUNT(*) as records_today
            FROM pricing_history 
            WHERE date(snapshot_date) = ?
            GROUP BY provider
            ORDER BY provider
        """, (today,))
        
        provider_counts = dict(cursor.fetchall())
        
        # Get total counts
        cursor.execute("""
            SELECT COUNT(*) as total_records, COUNT(DISTINCT provider) as providers_collected
            FROM pricing_history 
            WHERE date(snapshot_date) = ?
        """, (today,))
        
        totals = cursor.fetchone()
        
        return {
            'date': today,
            'total_records': totals[0],
            'providers_collected': totals[1],
            'provider_counts': provider_counts,
            'expected_providers': len(self.get_all_provider_names())
        }
    
    def get_all_provider_names(self) -> List[str]:
        """Get list of all configured provider names"""
        cursor = self.connection.cursor()
        cursor.execute("SELECT name FROM providers WHERE status != 'disabled' ORDER BY name")
        return [row[0] for row in cursor.fetchall()]
    
    def standardize_snapshot_dates(self):
        """One-time function to standardize all snapshot_date formats to YYYY-MM-DD"""
        cursor = self.connection.cursor()

        try:
            # Find records with timestamp-format snapshot_dates and convert to date-only
            cursor.execute("""
                UPDATE pricing_history
                SET snapshot_date = date(snapshot_date)
                WHERE snapshot_date LIKE '%T%' OR snapshot_date LIKE '% %'
            """)

            self.connection.commit()
            affected_rows = cursor.rowcount
            logging.info(f"Standardized {affected_rows} snapshot_date records to YYYY-MM-DD format")
            return affected_rows
        except Exception:
            self.connection.rollback()
            raise
    
    def log_validation_failure(self, record: Dict[str, Any], validation_result):
        """Log validation failure for monitoring and analysis"""
        try:
            # Only create alerts for critical validation failures (confidence < 0.3)
            # This reduces alert spam for minor price variations
            if validation_result.confidence < 0.3:
                # Insert validation failure into alerts table with special alert_type
                alert_data = {
                    'instance_type': record.get('instance_type', 'unknown'),
                    'region': record.get('region', 'unknown'),
                    'provider': record.get('provider', 'unknown'),
                    'alert_type': 'validation_failure',
                    'threshold_value': validation_result.confidence,
                    'current_value': record.get('price', 0),
                    'previous_value': None,
                    'change_percentage': None,
                    'alert_message': f"Validation failed: {'; '.join(validation_result.issues[:3])}"  # Limit message length
                }

                self.insert_alert(alert_data)
                logging.info(f"Created alert for critical validation failure (confidence={validation_result.confidence:.2f})")
            else:
                # Just log as debug for non-critical failures
                logging.debug(f"Validation warning (confidence={validation_result.confidence:.2f}): {'; '.join(validation_result.issues[:3])}")

        except Exception as e:
            logging.error(f"Failed to log validation failure: {e}")

    def start_collection_run(self, run_id: str, expected_providers: int) -> bool:
        """Start a new collection run with standardized tracking"""
        today = datetime.now().strftime('%Y-%m-%d')
        
        # Check if we already have a completed collection for today
        if self.is_collection_completed_today():
            logging.info(f"Collection already completed today ({today}), skipping")
            return False
        
        cursor = self.connection.cursor()
        
        try:
            # Insert new collection run
            cursor.execute("""
                INSERT INTO collection_runs (
                    run_id, run_date, start_time, total_providers, status
                ) VALUES (?, ?, ?, ?, 'running')
            """, (run_id, today, datetime.now().isoformat(), expected_providers))
            
            # Update metadata
            self.set_metadata('last_collection_run_id', run_id)
            self.set_metadata('last_collection_start', datetime.now().isoformat())
            
            self.connection.commit()
            logging.info(f"Started collection run {run_id} for {expected_providers} providers")
            return True
            
        except Exception as e:
            self.connection.rollback()
            logging.error(f"Failed to start collection run: {e}")
            return False
    
    def is_collection_completed_today(self) -> bool:
        """Check if we have a completed collection run for today"""
        today = datetime.now().strftime('%Y-%m-%d')
        cursor = self.connection.cursor()
        
        cursor.execute("""
            SELECT COUNT(*) FROM collection_runs 
            WHERE run_date = ? AND status = 'completed'
        """, (today,))
        
        count = cursor.fetchone()[0]
        return count > 0
    
    def set_provider_collection_status_v2(self, run_id: str, provider: str, status: str, 
                                         records_collected: int = 0, error_message: str = None):
        """Enhanced provider collection status tracking"""
        cursor = self.connection.cursor()
        
        try:
            # Check if record exists
            cursor.execute("""
                SELECT id FROM provider_collection_status 
                WHERE run_id = ? AND provider_name = ?
            """, (run_id, provider))
            
            existing = cursor.fetchone()
            
            if existing:
                # Update existing record
                if status in ('completed', 'failed', 'skipped'):
                    cursor.execute("""
                        UPDATE provider_collection_status 
                        SET status = ?, end_time = ?, records_collected = ?, error_message = ?
                        WHERE run_id = ? AND provider_name = ?
                    """, (status, datetime.now().isoformat(), records_collected, error_message, run_id, provider))
                else:
                    cursor.execute("""
                        UPDATE provider_collection_status 
                        SET status = ?, error_message = ?
                        WHERE run_id = ? AND provider_name = ?
                    """, (status, error_message, run_id, provider))
            else:
                # Insert new record
                cursor.execute("""
                    INSERT INTO provider_collection_status (
                        run_id, provider_name, status, start_time, end_time, 
                        records_collected, error_message
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (run_id, provider, status, 
                     datetime.now().isoformat() if status == 'running' else None,
                     datetime.now().isoformat() if status in ('completed', 'failed', 'skipped') else None,
                     records_collected, error_message))
            
            self.connection.commit()
            
        except Exception as e:
            self.connection.rollback()
            logging.error(f"Failed to update provider status: {e}")
    
    def complete_collection_run(self, run_id: str) -> Dict[str, Any]:
        """Complete a collection run and return summary statistics"""
        cursor = self.connection.cursor()
        
        try:
            # Get provider statistics for this run
            cursor.execute("""
                SELECT 
                    COUNT(*) as total_providers,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as successful,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed,
                    SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) as skipped,
                    SUM(records_collected) as total_records
                FROM provider_collection_status 
                WHERE run_id = ?
            """, (run_id,))
            
            stats = cursor.fetchone()
            if not stats:
                logging.error(f"No provider status found for run {run_id}")
                return {}
            
            # Update collection run with final statistics
            cursor.execute("""
                UPDATE collection_runs 
                SET end_time = ?, status = 'completed', 
                    successful_providers = ?, failed_providers = ?, 
                    skipped_providers = ?, total_records = ?
                WHERE run_id = ?
            """, (datetime.now().isoformat(), stats[1], stats[2], stats[3], stats[4], run_id))
            
            # Update metadata
            self.set_metadata('last_collection_end', datetime.now().isoformat())
            self.set_metadata('last_collection_records', str(stats[4]))
            self.set_metadata('last_collection_providers', str(stats[1]))
            
            self.connection.commit()
            
            summary = {
                'run_id': run_id,
                'total_providers': stats[0],
                'successful_providers': stats[1],
                'failed_providers': stats[2],
                'skipped_providers': stats[3],
                'total_records': stats[4]
            }
            
            logging.info(f"Collection run {run_id} completed: {summary}")
            return summary
            
        except Exception as e:
            self.connection.rollback()
            logging.error(f"Failed to complete collection run: {e}")
            return {}
    
    def get_collection_status_today(self) -> Dict[str, Any]:
        """Get detailed collection status for today with accurate status analysis"""
        today = datetime.now().strftime('%Y-%m-%d')
        cursor = self.connection.cursor()

        # Get collection run info
        cursor.execute("""
            SELECT run_id, start_time, end_time, status, total_providers,
                   successful_providers, failed_providers, skipped_providers, total_records
            FROM collection_runs
            WHERE run_date = ?
            ORDER BY start_time DESC LIMIT 1
        """, (today,))

        run_info = cursor.fetchone()
        if not run_info:
            return {'status': 'not_started', 'date': today}

        # Get provider details
        cursor.execute("""
            SELECT provider_name, status, start_time, end_time, records_collected, error_message
            FROM provider_collection_status
            WHERE run_id = ?
            ORDER BY provider_name
        """, (run_info[0],))

        provider_details = [dict(row) for row in cursor.fetchall()]

        # Analyze provider details to determine actual status
        db_status = run_info[3]  # Original status from collection_runs table
        is_still_running = run_info[2] is None  # end_time is NULL

        # Analyze provider-level statuses
        provider_statuses = [p.get('status', '') for p in provider_details]
        has_failures = any(s in ('failed', 'error') for s in provider_statuses)
        has_pending = any(s in ('pending', 'running', 'started') for s in provider_statuses)

        # Determine actual status based on analysis
        if is_still_running or has_pending:
            actual_status = 'running'
        elif has_failures:
            actual_status = 'completed_with_failures'
        elif db_status == 'completed':
            actual_status = 'completed_successfully'
        else:
            actual_status = db_status  # Fallback to DB status

        return {
            'status': actual_status,  # Analyzed status (accurate)
            'db_status': db_status,   # Original DB status (for reference)
            'date': today,
            'run_id': run_info[0] if run_info else None,
            'start_time': run_info[1] if run_info else None,
            'end_time': run_info[2] if run_info else None,
            'run_status': run_info[3] if run_info else None,
            'total_providers': run_info[4] if run_info else 0,
            'successful_providers': run_info[5] if run_info else 0,
            'failed_providers': run_info[6] if run_info else 0,
            'skipped_providers': run_info[7] if run_info else 0,
            'total_records': run_info[8] if run_info else 0,
            'provider_details': provider_details,
            'has_failures': has_failures,
            'has_pending': has_pending
        }

    def close(self):
        """Close database connections"""
        if hasattr(self._local, 'connection'):
            self._local.connection.close()

    def get_database_stats(self) -> Dict[str, Any]:
        """Get database statistics including file sizes and WAL status"""
        import os

        stats = {
            'db_size_mb': 0,
            'wal_size_mb': 0,
            'shm_size_mb': 0,
            'wal_percentage': 0,
            'total_records': 0,
            'providers': 0
        }

        try:
            # File sizes
            if os.path.exists(self.db_path):
                stats['db_size_mb'] = os.path.getsize(self.db_path) / (1024 * 1024)

            wal_path = f"{self.db_path}-wal"
            if os.path.exists(wal_path):
                stats['wal_size_mb'] = os.path.getsize(wal_path) / (1024 * 1024)

            shm_path = f"{self.db_path}-shm"
            if os.path.exists(shm_path):
                stats['shm_size_mb'] = os.path.getsize(shm_path) / (1024 * 1024)

            # Calculate WAL percentage
            if stats['db_size_mb'] > 0:
                stats['wal_percentage'] = (stats['wal_size_mb'] / stats['db_size_mb']) * 100

            # Record counts
            cursor = self.connection.cursor()
            cursor.execute("SELECT COUNT(*) FROM pricing_history")
            stats['total_records'] = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(DISTINCT provider) FROM pricing_history")
            stats['providers'] = cursor.fetchone()[0]

        except Exception as e:
            logging.error(f"Error getting database stats: {e}")

        return stats

    def checkpoint_wal(self, mode: str = 'PASSIVE') -> bool:
        """
        Perform WAL checkpoint to consolidate WAL file into main database.

        Args:
            mode: PASSIVE (default), FULL, RESTART, or TRUNCATE
                - PASSIVE: Checkpoints as many frames as possible without waiting
                - FULL: Waits for writers to finish, checkpoints all frames
                - RESTART: Like FULL but also restarts WAL file
                - TRUNCATE: Like RESTART but also truncates WAL file to zero bytes

        Returns:
            True if successful, False otherwise
        """
        valid_modes = ['PASSIVE', 'FULL', 'RESTART', 'TRUNCATE']
        if mode.upper() not in valid_modes:
            logging.error(f"Invalid checkpoint mode: {mode}. Must be one of {valid_modes}")
            return False

        try:
            cursor = self.connection.cursor()
            cursor.execute(f"PRAGMA wal_checkpoint({mode.upper()});")
            result = cursor.fetchone()

            # Result: (blocked, log_pages, checkpointed_pages)
            blocked, log_pages, checkpointed = result

            if blocked == 0:
                logging.info(f"WAL checkpoint ({mode}): {checkpointed}/{log_pages} pages checkpointed")
                return True
            else:
                logging.warning(f"WAL checkpoint ({mode}) was blocked, {checkpointed}/{log_pages} pages checkpointed")
                return True  # Still partially successful

        except Exception as e:
            logging.error(f"WAL checkpoint failed: {e}")
            return False


# Database instance for import
db = PricingDatabase()
