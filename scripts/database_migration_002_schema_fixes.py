#!/usr/bin/env python3
"""
Database Migration 002: Schema Fixes
- Populate providers table with all 30 providers currently in use
- Ensure price_type and collected_at columns exist (should already be there)
- Create collected_at index if missing
- Idempotent - can be run multiple times safely
"""

import sys
import os
import sqlite3
import logging
from datetime import datetime

# Add the parent directory to path for imports
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.insert(0, parent_dir)

from core.database import PricingDatabase

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def check_column_exists(cursor, table_name, column_name):
    """Check if a column exists in a table"""
    cursor.execute(f"PRAGMA table_info({table_name})")
    columns = [row[1] for row in cursor.fetchall()]
    return column_name in columns

def check_index_exists(cursor, index_name):
    """Check if an index exists"""
    cursor.execute("SELECT name FROM sqlite_master WHERE type='index' AND name=?", (index_name,))
    return cursor.fetchone() is not None

def run_migration():
    """Run the migration"""
    logger.info("Starting database migration 002: Schema fixes")
    
    # Connect to database
    db_path = os.path.join(parent_dir, 'data', 'pricing.db')
    if not os.path.exists(db_path):
        logger.error(f"Database not found at {db_path}")
        return False
    
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        migration_completed = True
        
        # 1. Check and add price_type column if missing
        if not check_column_exists(cursor, 'pricing_history', 'price_type'):
            logger.info("Adding price_type column to pricing_history table")
            cursor.execute("ALTER TABLE pricing_history ADD COLUMN price_type TEXT NOT NULL DEFAULT 'total_instance'")
            logger.info("Added price_type column")
        else:
            logger.info("price_type column already exists")
        
        # 2. Check and add collected_at column if missing
        if not check_column_exists(cursor, 'pricing_history', 'collected_at'):
            logger.info("Adding collected_at column to pricing_history table")
            cursor.execute("ALTER TABLE pricing_history ADD COLUMN collected_at TIMESTAMP")
            logger.info("Added collected_at column")
        else:
            logger.info("collected_at column already exists")
        
        # 3. Check and create collected_at index if missing
        if not check_index_exists(cursor, 'idx_pricing_collected_at'):
            logger.info("Creating index on collected_at column")
            cursor.execute("CREATE INDEX idx_pricing_collected_at ON pricing_history(collected_at)")
            logger.info("Created idx_pricing_collected_at index")
        else:
            logger.info("idx_pricing_collected_at index already exists")
        
        # 4. Populate providers table with all 30 providers
        # First check how many providers exist
        cursor.execute("SELECT COUNT(*) FROM providers")
        existing_count = cursor.fetchone()[0]
        
        logger.info(f"Found {existing_count} existing providers in database")
        
        # Define all 30 providers currently in use
        providers_data = [
            # Phase 1: Major cloud providers (API-based)
            ('aws', 'Amazon Web Services', 'api', 'https://pricing.us-east-1.amazonaws.com/'),
            ('azure', 'Microsoft Azure', 'api', 'https://prices.azure.com/api/retail/prices'),
            ('gcp', 'Google Cloud Platform', 'api', 'https://cloudbilling.googleapis.com/v1/'),
            ('oci', 'Oracle Cloud Infrastructure', 'api', 'https://www.oracle.com/cloud/price-list/'),
            
            # Phase 2: Tier 2 GPU cloud providers (web scraping + API) 
            ('lambda_labs', 'Lambda Labs', 'hybrid', 'https://cloud.lambdalabs.com/api/v1/'),
            ('coreweave', 'CoreWeave', 'scraping', 'https://www.coreweave.com/pricing'),
            ('runpod', 'RunPod', 'api', 'https://api.runpod.io/'),
            ('paperspace', 'Paperspace', 'api', 'https://api.paperspace.io/'),
            ('vastai', 'Vast.ai', 'api', 'https://console.vast.ai/api/v0/'),
            ('verda', 'DataCrunch', 'scraping', 'https://verda.io/pricing'),
            ('sfcompute', 'SF Compute', 'scraping', 'https://www.sfcompute.com/pricing'),
            ('nebius', 'Nebius', 'scraping', 'https://nebius.ai/pricing'),
            ('primeintellect', 'Prime Intellect', 'scraping', 'https://www.primeintellect.ai/pricing'),
            
            # Phase 4: CSV alignment providers (complete set)
            ('vultr', 'VULTR', 'scraping', 'https://www.vultr.com/pricing/'),
            ('digitalocean', 'Digital Ocean', 'api', 'https://api.digitalocean.com/v2/'),
            ('crusoe', 'Crusoe Cloud', 'scraping', 'https://crusoe.ai/cloud/pricing'),
            ('scaleway', 'Scaleway', 'api', 'https://api.scaleway.com/'),
            ('ovh', 'OVH Cloud', 'scraping', 'https://www.ovhcloud.com/en/public-cloud/prices/'),
            ('cirrascale', 'Cirrascale', 'scraping', 'https://www.cirrascale.com/pricing'),
            ('hotaisle', 'HotAisle', 'scraping', 'https://hotaisle.xyz/pricing/'),
            ('baseten', 'Baseten', 'api', 'https://api.baseten.co/'),
            ('seeweb', 'Seeweb.it', 'scraping', 'https://www.seeweb.it/en/products/cloud-server-gpu'),
            ('ionstream', 'ionstream.ai', 'scraping', 'https://www.ionstream.ai/'),
            ('fluidstack', 'Fluidstack', 'api', 'https://api.fluidstack.io/'),
            ('modal', 'Modal', 'api', 'https://modal.com/pricing'),
            ('hyperbolic', 'Hyperbolic', 'scraping', 'https://app.hyperbolic.xyz/pricing'),
            ('genesis', 'Genesis Cloud', 'scraping', 'https://www.genesiscloud.com/pricing'),
            ('voltagepark', 'VoltagePark', 'scraping', 'https://www.voltagepark.com/pricing'),
            ('jarvislabs', 'JarvisLabs', 'scraping', 'https://jarvislabs.ai/pricing'),
            ('oblivus', 'Oblivus', 'scraping', 'https://oblivus.com/pricing')
        ]
        
        # Use INSERT OR REPLACE to handle both new inserts and updates
        upserted_count = 0
        for name, display_name, api_type, base_url in providers_data:
            # Check if provider exists
            cursor.execute("SELECT id FROM providers WHERE name = ?", (name,))
            existing = cursor.fetchone()
            
            if existing:
                # Update existing provider
                cursor.execute("""
                    UPDATE providers 
                    SET display_name = ?, api_type = ?, base_url = ?
                    WHERE name = ?
                """, (display_name, api_type, base_url, name))
                logger.debug(f"Updated provider: {name}")
            else:
                # Insert new provider
                cursor.execute("""
                    INSERT INTO providers (name, display_name, api_type, base_url, status)
                    VALUES (?, ?, ?, ?, 'active')
                """, (name, display_name, api_type, base_url))
                logger.debug(f"Inserted provider: {name}")
                upserted_count += 1
        
        logger.info(f"Upserted {upserted_count} new providers, updated existing ones")
        
        # Verify final count
        cursor.execute("SELECT COUNT(*) FROM providers")
        final_count = cursor.fetchone()[0]
        logger.info(f"Providers table now contains {final_count} providers")
        
        # 5. Update system metadata to record migration
        cursor.execute("""
            INSERT OR REPLACE INTO system_metadata (key, value, description, updated_at)
            VALUES ('migration_002_completed', ?, 'Migration 002 schema fixes completed', ?)
        """, (datetime.now().isoformat(), datetime.now().isoformat()))
        
        # Commit all changes
        conn.commit()
        logger.info("Migration 002 completed successfully")
        
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        if 'conn' in locals():
            conn.rollback()
        migration_completed = False
        raise
    
    finally:
        if 'conn' in locals():
            conn.close()
    
    return migration_completed

def verify_migration():
    """Verify the migration was successful"""
    logger.info("Verifying migration results")
    
    db_path = os.path.join(parent_dir, 'data', 'pricing.db')
    
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # Check columns exist
        cursor.execute("PRAGMA table_info(pricing_history)")
        columns = [row[1] for row in cursor.fetchall()]
        
        required_columns = ['price_type', 'collected_at']
        missing_columns = [col for col in required_columns if col not in columns]
        
        if missing_columns:
            logger.error(f"Missing columns: {missing_columns}")
            return False
        
        # Check index exists
        if not check_index_exists(cursor, 'idx_pricing_collected_at'):
            logger.error("Missing idx_pricing_collected_at index")
            return False
        
        # Check providers count
        cursor.execute("SELECT COUNT(*) FROM providers")
        provider_count = cursor.fetchone()[0]
        
        if provider_count < 30:
            logger.error(f"Expected at least 30 providers, found {provider_count}")
            return False
        
        # Check specific providers exist
        test_providers = ['lambda_labs', 'aws', 'genesis', 'oblivus']
        for provider in test_providers:
            cursor.execute("SELECT name FROM providers WHERE name = ?", (provider,))
            if not cursor.fetchone():
                logger.error(f"Missing expected provider: {provider}")
                return False
        
        logger.info("Migration verification successful")
        logger.info(f"Found {provider_count} providers in database")
        return True
        
    except Exception as e:
        logger.error(f"Verification failed: {e}")
        return False
    
    finally:
        if 'conn' in locals():
            conn.close()

def main():
    """Main function"""
    try:
        # Run migration
        success = run_migration()
        
        if success:
            # Verify migration
            verification_success = verify_migration()
            
            if verification_success:
                logger.info("Migration 002 completed and verified successfully")
                sys.exit(0)
            else:
                logger.error("Migration verification failed")
                sys.exit(1)
        else:
            logger.error("Migration failed")
            sys.exit(1)
            
    except Exception as e:
        logger.error(f"Migration script failed: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()