#!/usr/bin/env python3
"""
Database Migration Script 001
Adds missing database tables and columns for enhanced collection tracking

Tables to create (if missing):
- collection_runs: Track each collection run (id, start_time, end_time, status, records_collected)
- provider_collection_status: Track per-provider status (provider, last_success, last_failure, failure_count)

Columns to add:
- pricing_history.collected_at: Timestamp field for when data was collected (if missing)

This script is idempotent - it can be run multiple times safely.
"""

import sqlite3
import os
import sys
import logging
from datetime import datetime
from pathlib import Path

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def get_database_path():
    """Get the database path, handling both development and production environments"""
    if os.path.exists('data/pricing.db'):
        return 'data/pricing.db'
    else:
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")

def table_exists(cursor, table_name):
    """Check if a table exists in the database"""
    cursor.execute("""
        SELECT name FROM sqlite_master 
        WHERE type='table' AND name=?
    """, (table_name,))
    return cursor.fetchone() is not None

def column_exists(cursor, table_name, column_name):
    """Check if a column exists in a table"""
    cursor.execute(f"PRAGMA table_info({table_name})")
    columns = cursor.fetchall()
    return any(col[1] == column_name for col in columns)

def create_collection_runs_table(cursor):
    """Create collection_runs table if it doesn't exist"""
    sql = """
    CREATE TABLE collection_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT UNIQUE NOT NULL,              -- unique identifier for this collection run
        run_date TEXT NOT NULL,                   -- date of collection (YYYY-MM-DD format)
        start_time TIMESTAMP,                     -- when collection started
        end_time TIMESTAMP,                       -- when collection completed
        status TEXT NOT NULL DEFAULT 'running',   -- running, completed, failed, partial
        total_providers INTEGER DEFAULT 0,        -- total number of providers to collect from
        successful_providers INTEGER DEFAULT 0,   -- number of providers that completed successfully
        failed_providers INTEGER DEFAULT 0,       -- number of providers that failed
        skipped_providers INTEGER DEFAULT 0,      -- number of providers skipped (already collected today)
        total_records INTEGER DEFAULT 0,          -- total pricing records collected in this run
        error_message TEXT,                       -- error details if run failed
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """
    cursor.execute(sql)
    logger.info("Created collection_runs table")

def create_provider_collection_status_table(cursor):
    """Create provider_collection_status table if it doesn't exist"""
    sql = """
    CREATE TABLE provider_collection_status (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,                     -- reference to collection_runs.run_id
        provider_name TEXT NOT NULL,              -- name of the provider (aws, gcp, etc)
        status TEXT NOT NULL DEFAULT 'pending',   -- pending, running, completed, failed, skipped
        start_time TIMESTAMP,                     -- when provider collection started
        end_time TIMESTAMP,                       -- when provider collection finished
        records_collected INTEGER DEFAULT 0,      -- number of records collected from this provider
        error_message TEXT,                       -- error details if collection failed
        retry_count INTEGER DEFAULT 0,            -- number of retry attempts
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        
        FOREIGN KEY (run_id) REFERENCES collection_runs(run_id),
        UNIQUE(run_id, provider_name)
    )
    """
    cursor.execute(sql)
    logger.info("Created provider_collection_status table")

def add_collected_at_column(cursor):
    """Add collected_at column to pricing_history table if it doesn't exist"""
    # SQLite doesn't support non-constant defaults in ALTER TABLE
    # So we add the column without a default, then update existing records
    sql = """
    ALTER TABLE pricing_history 
    ADD COLUMN collected_at TIMESTAMP
    """
    cursor.execute(sql)
    
    # Update existing records to use their created_at timestamp as collected_at
    update_sql = """
    UPDATE pricing_history 
    SET collected_at = COALESCE(created_at, CURRENT_TIMESTAMP)
    WHERE collected_at IS NULL
    """
    cursor.execute(update_sql)
    
    updated_rows = cursor.rowcount
    logger.info(f"Added collected_at column to pricing_history table and updated {updated_rows} existing records")

def create_indexes(cursor):
    """Create performance indexes for the new tables"""
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_collection_runs_date ON collection_runs(run_date)",
        "CREATE INDEX IF NOT EXISTS idx_collection_runs_status ON collection_runs(status)",
        "CREATE INDEX IF NOT EXISTS idx_provider_status_run_id ON provider_collection_status(run_id)",
        "CREATE INDEX IF NOT EXISTS idx_provider_status_provider ON provider_collection_status(provider_name)",
        "CREATE INDEX IF NOT EXISTS idx_provider_status_status ON provider_collection_status(status)",
        "CREATE INDEX IF NOT EXISTS idx_pricing_collected_at ON pricing_history(collected_at)"
    ]
    
    for index_sql in indexes:
        cursor.execute(index_sql)
    
    logger.info("Created performance indexes")

def run_migration():
    """Execute the database migration"""
    db_path = get_database_path()
    
    if not os.path.exists(db_path):
        logger.error(f"Database file not found: {db_path}")
        return False
    
    logger.info(f"Starting database migration on: {db_path}")
    
    try:
        # Connect to database
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Enable foreign key constraints
        cursor.execute("PRAGMA foreign_keys = ON")
        
        migration_actions = []
        
        # Check and create collection_runs table
        if not table_exists(cursor, 'collection_runs'):
            create_collection_runs_table(cursor)
            migration_actions.append("Created collection_runs table")
        else:
            logger.info("collection_runs table already exists - skipping")
        
        # Check and create provider_collection_status table
        if not table_exists(cursor, 'provider_collection_status'):
            create_provider_collection_status_table(cursor)
            migration_actions.append("Created provider_collection_status table")
        else:
            logger.info("provider_collection_status table already exists - skipping")
        
        # Check and add collected_at column to pricing_history
        if not column_exists(cursor, 'pricing_history', 'collected_at'):
            add_collected_at_column(cursor)
            migration_actions.append("Added collected_at column to pricing_history table")
        else:
            logger.info("collected_at column already exists in pricing_history - skipping")
        
        # Create indexes (uses IF NOT EXISTS, so safe to run multiple times)
        create_indexes(cursor)
        migration_actions.append("Created/verified performance indexes")
        
        # Commit all changes
        conn.commit()
        
        # Log migration summary
        if migration_actions:
            logger.info("Migration completed successfully:")
            for action in migration_actions:
                logger.info(f"  ✓ {action}")
        else:
            logger.info("No migration actions needed - database is up to date")
        
        # Verify the changes
        logger.info("Verifying migration results...")
        
        # Check table counts
        cursor.execute("SELECT COUNT(*) FROM collection_runs")
        collection_runs_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM provider_collection_status") 
        provider_status_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE collected_at IS NOT NULL")
        collected_at_count = cursor.fetchone()[0]
        
        logger.info(f"Verification results:")
        logger.info(f"  - collection_runs table: {collection_runs_count} records")
        logger.info(f"  - provider_collection_status table: {provider_status_count} records")
        logger.info(f"  - pricing_history records with collected_at: {collected_at_count}")
        
        conn.close()
        return True
        
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        if 'conn' in locals():
            conn.rollback()
            conn.close()
        return False

def main():
    """Main entry point"""
    logger.info("Database Migration Script 001")
    logger.info("Adding missing collection tracking tables and columns")
    logger.info("=" * 60)
    
    success = run_migration()
    
    if success:
        logger.info("Migration completed successfully!")
        sys.exit(0)
    else:
        logger.error("Migration failed!")
        sys.exit(1)

if __name__ == "__main__":
    main()