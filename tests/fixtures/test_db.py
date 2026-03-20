#!/usr/bin/env python3
"""
Database fixtures for testing
Provides test databases with proper schema and sample data
"""

import sqlite3
import tempfile
import os
from pathlib import Path
from datetime import datetime, timedelta
from contextlib import contextmanager

def create_test_database():
    """
    Create a temporary test database with the production schema

    Returns:
        str: Path to the test database
    """
    # Create temporary database file
    fd, db_path = tempfile.mkstemp(suffix='.db')
    os.close(fd)  # Close the file descriptor

    # Look for schema file
    schema_locations = [
        Path(__file__).parent.parent.parent / 'config' / 'database_schema.sql',
        Path(__file__).parent.parent.parent / 'sql' / 'schema.sql',
        Path(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config', 'database_schema.sql')),
    ]

    schema_sql = None
    for schema_path in schema_locations:
        if schema_path.exists():
            schema_sql = schema_path.read_text()
            break

    # Fallback schema if file not found
    if not schema_sql:
        schema_sql = """
        CREATE TABLE IF NOT EXISTS pricing_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            instance_type TEXT,
            alias TEXT,
            region TEXT,
            availability_zone TEXT,
            pricing_model TEXT DEFAULT 'on_demand',
            price REAL NOT NULL,
            price_type TEXT DEFAULT 'total_instance',
            unit TEXT DEFAULT '1 Hour',
            gpu_type TEXT,
            gpu_count INTEGER,
            gpu_memory TEXT,
            vcpu_count INTEGER,
            ram_gb REAL,
            storage_gb REAL,
            network_performance TEXT,
            effective_date TEXT,
            snapshot_date TEXT,
            currency TEXT DEFAULT 'USD',
            price_usd REAL,
            contract_length TEXT,
            collected_at TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_provider_date ON pricing_history(provider, snapshot_date);
        CREATE INDEX IF NOT EXISTS idx_gpu_type ON pricing_history(gpu_type);
        CREATE INDEX IF NOT EXISTS idx_pricing_model ON pricing_history(pricing_model);
        CREATE INDEX IF NOT EXISTS idx_snapshot_date ON pricing_history(snapshot_date);

        CREATE VIEW IF NOT EXISTS normalized_pricing AS
        SELECT *,
            CASE
                WHEN price_type = 'per_gpu' THEN price
                WHEN gpu_count > 0 THEN price / gpu_count
                ELSE price
            END as price_per_gpu_usd,
            CASE
                WHEN price_type = 'per_gpu' AND gpu_count > 0 THEN price * gpu_count
                ELSE price
            END as price_total_usd
        FROM pricing_history;
        """

    # Create database with schema
    conn = sqlite3.connect(db_path)
    conn.executescript(schema_sql)
    conn.commit()
    conn.close()

    return db_path

def create_populated_test_database():
    """
    Create a test database populated with sample data including edge cases

    Returns:
        str: Path to the populated test database
    """
    db_path = create_test_database()

    # Sample data including critical edge cases
    sample_data = [
        # Genesis B200 edge case - $0.35/GPU
        {
            'provider': 'genesis',
            'instance_type': 'b200-cluster',
            'region': 'us-central',
            'pricing_model': 'on_demand',
            'price': 2.80,
            'price_type': 'total_instance',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 2.80
        },
        # Vultr per-GPU pricing
        {
            'provider': 'vultr',
            'instance_type': 'vc-gpu-h100',
            'region': 'ewr',
            'pricing_model': 'on_demand',
            'price': 2.30,
            'price_type': 'per_gpu',
            'gpu_type': 'H100_SXM',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 2.30
        },
        # AWS standard pricing
        {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'price': 32.77,
            'price_type': 'total_instance',
            'gpu_type': 'A100',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 32.77
        },
        # AWS spot pricing
        {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'region': 'us-east-1',
            'pricing_model': 'spot',
            'price': 16.00,
            'price_type': 'total_instance',
            'gpu_type': 'A100',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 16.00
        },
        # Crusoe MI300X spot pricing
        {
            'provider': 'crusoe',
            'instance_type': 'mi300x-8x',
            'region': 'us-east',
            'pricing_model': 'spot',
            'price': 0.95,
            'price_type': 'per_gpu',
            'gpu_type': 'MI300X',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 0.95
        },
        # Grace superchip (expensive)
        {
            'provider': 'aws',
            'instance_type': 'gh200-mega',
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'price': 15.00,
            'price_type': 'per_gpu',
            'gpu_type': 'GH200',
            'gpu_count': 1,
            'snapshot_date': datetime.now().isoformat(),
            'price_usd': 15.00
        }
    ]

    # Add historical data for time series testing
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Insert current data
    for record in sample_data:
        columns = list(record.keys())
        values = list(record.values())
        placeholders = ','.join(['?' for _ in values])

        sql = f"INSERT INTO pricing_history ({','.join(columns)}) VALUES ({placeholders})"
        cursor.execute(sql, values)

    # Add historical data for anomaly detection testing
    base_date = datetime.now()
    for days_ago in range(1, 8):
        date = (base_date - timedelta(days=days_ago)).isoformat()

        # Add AWS historical prices with slight variation
        historical_price = 32.77 + (days_ago % 3 - 1) * 0.50  # Varies ±0.50
        cursor.execute("""
            INSERT INTO pricing_history
            (provider, instance_type, region, pricing_model, price, price_type,
             gpu_type, gpu_count, snapshot_date, price_usd)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('aws', 'p4d.24xlarge', 'us-east-1', 'on_demand',
              historical_price, 'total_instance', 'A100', 8, date, historical_price))

    conn.commit()
    conn.close()

    return db_path

@contextmanager
def test_database_context():
    """
    Context manager for test database that auto-cleans up

    Usage:
        with test_database_context() as db_path:
            # Use db_path for testing
            pass
        # Database is automatically deleted
    """
    db_path = create_populated_test_database()
    try:
        yield db_path
    finally:
        # Clean up
        if os.path.exists(db_path):
            os.unlink(db_path)

def get_test_connection(db_path):
    """
    Get a connection to the test database

    Args:
        db_path: Path to the test database

    Returns:
        sqlite3.Connection: Database connection with row factory
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def insert_test_record(db_path, record):
    """
    Insert a single test record into the database

    Args:
        db_path: Path to the test database
        record: Dictionary with record data

    Returns:
        int: ID of inserted record
    """
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Set defaults
    record.setdefault('snapshot_date', datetime.now().isoformat())
    record.setdefault('price_type', 'total_instance')
    record.setdefault('pricing_model', 'on_demand')
    record.setdefault('currency', 'USD')

    # Calculate price_usd if not provided
    if 'price_usd' not in record:
        record['price_usd'] = record.get('price', 0)

    columns = list(record.keys())
    values = list(record.values())
    placeholders = ','.join(['?' for _ in values])

    sql = f"INSERT INTO pricing_history ({','.join(columns)}) VALUES ({placeholders})"
    cursor.execute(sql, values)
    conn.commit()

    record_id = cursor.lastrowid
    conn.close()

    return record_id

def verify_database_schema(db_path):
    """
    Verify that the test database has the expected schema

    Args:
        db_path: Path to the test database

    Returns:
        dict: Schema information
    """
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Get table info
    cursor.execute("PRAGMA table_info(pricing_history)")
    columns = {row[1]: row[2] for row in cursor.fetchall()}

    # Get indexes
    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = [row[0] for row in cursor.fetchall()]

    # Get views
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views = [row[0] for row in cursor.fetchall()]

    conn.close()

    return {
        'columns': columns,
        'indexes': indexes,
        'views': views
    }

# For backwards compatibility
create_test_db = create_test_database

if __name__ == '__main__':
    # Test the fixtures
    print("Testing database fixtures...")

    # Test empty database
    db_path = create_test_database()
    print(f"Created empty test database: {db_path}")
    schema = verify_database_schema(db_path)
    print(f"  Columns: {len(schema['columns'])}")
    print(f"  Indexes: {len(schema['indexes'])}")
    print(f"  Views: {len(schema['views'])}")
    os.unlink(db_path)

    # Test populated database
    with test_database_context() as db_path:
        print(f"\nCreated populated test database: {db_path}")

        conn = get_test_connection(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM pricing_history")
        count = cursor.fetchone()[0]
        print(f"  Records: {count}")

        # Test normalized view
        cursor.execute("""
            SELECT provider, gpu_type, price, price_type, price_per_gpu_usd
            FROM normalized_pricing
            WHERE provider = 'genesis'
        """)
        genesis = cursor.fetchone()
        if genesis:
            print(f"  Genesis B200: ${genesis['price']:.2f} total = ${genesis['price_per_gpu_usd']:.2f}/GPU")

        conn.close()

    print("\n✓ Database fixtures working correctly")