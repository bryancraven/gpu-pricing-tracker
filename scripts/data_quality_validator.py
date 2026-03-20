#!/usr/bin/env python3
"""
Comprehensive Data Quality Validator and Cleaner for GPU Pricing Database

This script performs:
1. Data quality analysis and validation
2. Historical data cleaning 
3. Standardization of inconsistent formats
4. Duplicate detection and removal
5. Price range validation by GPU type
6. Data integrity checks
"""

import sqlite3
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import re
import statistics

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class DataQualityValidator:
    def __init__(self, db_path: str = 'data/pricing.db'):
        self.db_path = db_path
        self.validation_rules = self._load_validation_rules()
        self.cleaning_stats = {
            'total_records': 0,
            'deleted_records': 0,
            'updated_records': 0,
            'duplicate_records': 0,
            'invalid_prices': 0,
            'standardized_dates': 0,
            'standardized_regions': 0
        }
        
    def _load_validation_rules(self) -> Dict:
        """Load validation rules for different GPU types and providers"""
        return {
            'price_ranges': {
                # GPU Type: (min_price, max_price) per hour in USD
                'H100_SXM': (2.0, 50.0),
                'H100_PCIe': (1.5, 40.0),
                'H100': (1.5, 40.0),
                'H200_SXM': (3.0, 60.0),
                'A100_SXM': (1.0, 30.0),
                'A100': (0.8, 25.0),
                'V100': (0.3, 8.0),
                'V100_SXM': (0.4, 10.0),
                'T4': (0.1, 2.0),
                'MI300X': (1.5, 35.0),
                'B200_SXM': (4.0, 80.0),
                'Inferentia2': (0.05, 2.0),
                'Trainium_v1': (0.1, 3.0),
                'Trillium': (0.5, 10.0),
                'Unknown': (0.01, 100.0)  # Lenient range for unknown GPUs
            },
            'required_fields': ['provider', 'instance_type', 'gpu_type', 'price_usd', 'snapshot_date'],
            'valid_currencies': ['USD', 'EUR', 'GBP'],
            'provider_aliases': {
                # Standardize provider names
                'amazon': 'aws',
                'microsoft': 'azure',
                'google': 'gcp',
                'lambda labs': 'lambda_labs',
                'ovh cloud': 'ovh'
            },
            'region_patterns': {
                # Standardize region naming
                r'us-east-\d+': 'us-east',
                r'us-west-\d+': 'us-west',
                r'eu-west-\d+': 'eu-west',
                r'eu-central-\d+': 'eu-central',
                r'ap-northeast-\d+': 'ap-northeast',
                r'ap-southeast-\d+': 'ap-southeast'
            }
        }
    
    def connect_db(self) -> sqlite3.Connection:
        """Create database connection with optimizations"""
        conn = sqlite3.connect(self.db_path)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL') 
        conn.execute('PRAGMA cache_size=10000')
        return conn
    
    def analyze_data_quality(self) -> Dict:
        """Comprehensive data quality analysis"""
        logger.info("Starting comprehensive data quality analysis...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        analysis = {}
        
        # Basic statistics
        cursor.execute('SELECT COUNT(*) FROM pricing_history')
        analysis['total_records'] = cursor.fetchone()[0]
        self.cleaning_stats['total_records'] = analysis['total_records']
        
        # Missing data analysis
        analysis['missing_data'] = {}
        for field in self.validation_rules['required_fields']:
            cursor.execute(f'SELECT COUNT(*) FROM pricing_history WHERE {field} IS NULL OR {field} = ""')
            analysis['missing_data'][field] = cursor.fetchone()[0]
        
        # Price validation
        analysis['price_issues'] = {}
        
        # Zero/negative prices
        cursor.execute('SELECT COUNT(*) FROM pricing_history WHERE price_usd <= 0')
        analysis['price_issues']['zero_negative'] = cursor.fetchone()[0]
        
        # Ultra-low prices (< $0.01)
        cursor.execute('SELECT COUNT(*) FROM pricing_history WHERE price_usd > 0 AND price_usd < 0.01')
        analysis['price_issues']['ultra_low'] = cursor.fetchone()[0]
        
        # Ultra-high prices (> $1000)
        cursor.execute('SELECT COUNT(*) FROM pricing_history WHERE price_usd > 1000')
        analysis['price_issues']['ultra_high'] = cursor.fetchone()[0]
        
        # Out-of-range prices by GPU type
        analysis['price_issues']['out_of_range'] = {}
        for gpu_type, (min_price, max_price) in self.validation_rules['price_ranges'].items():
            cursor.execute('''
                SELECT COUNT(*) FROM pricing_history 
                WHERE gpu_type = ? AND (price_usd < ? OR price_usd > ?)
            ''', (gpu_type, min_price, max_price))
            count = cursor.fetchone()[0]
            if count > 0:
                analysis['price_issues']['out_of_range'][gpu_type] = count
        
        # Duplicate analysis
        cursor.execute('''
            SELECT COUNT(*) FROM (
                SELECT provider, instance_type, region, snapshot_date, COUNT(*) as cnt
                FROM pricing_history 
                GROUP BY provider, instance_type, region, snapshot_date
                HAVING cnt > 1
            )
        ''')
        analysis['duplicates'] = cursor.fetchone()[0]
        
        # Currency analysis
        analysis['currencies'] = {}
        cursor.execute('SELECT currency, COUNT(*) FROM pricing_history GROUP BY currency')
        for row in cursor.fetchall():
            analysis['currencies'][row[0]] = row[1]
        
        # Date format analysis
        analysis['date_formats'] = {}
        cursor.execute('SELECT LENGTH(snapshot_date) as len, COUNT(*) FROM pricing_history GROUP BY LENGTH(snapshot_date)')
        for row in cursor.fetchall():
            analysis['date_formats'][f'length_{row[0]}'] = row[1]
        
        # Provider analysis
        analysis['providers'] = {}
        cursor.execute('SELECT provider, COUNT(*), MIN(price_usd), AVG(price_usd), MAX(price_usd) FROM pricing_history WHERE price_usd > 0 GROUP BY provider ORDER BY COUNT(*) DESC')
        for row in cursor.fetchall():
            analysis['providers'][row[0]] = {
                'count': row[1],
                'min_price': row[2],
                'avg_price': row[3],
                'max_price': row[4]
            }
        
        conn.close()
        
        logger.info(f"Data quality analysis complete. Found {analysis['total_records']:,} total records")
        return analysis
    
    def clean_ultra_low_prices(self) -> int:
        """Remove or fix ultra-low price records that are clearly errors"""
        logger.info("Cleaning ultra-low price records...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        # Find ultra-low prices that are likely errors (< $0.001)
        cursor.execute('''
            SELECT id, provider, instance_type, gpu_type, price_usd 
            FROM pricing_history 
            WHERE price_usd > 0 AND price_usd < 0.001
        ''')
        ultra_low_records = cursor.fetchall()
        
        deleted_count = 0
        
        for record in ultra_low_records:
            record_id, provider, instance_type, gpu_type, price_usd = record
            
            # Check if this is a known problematic pattern (OVH H100 pricing errors)
            if provider == 'ovh' and gpu_type == 'H100_PCIe' and price_usd < 0.0001:
                cursor.execute('DELETE FROM pricing_history WHERE id = ?', (record_id,))
                deleted_count += 1
                logger.debug(f"Deleted OVH H100 pricing error: ${price_usd:.8f}")
        
        conn.commit()
        conn.close()
        
        self.cleaning_stats['invalid_prices'] += deleted_count
        logger.info(f"Deleted {deleted_count} ultra-low price records")
        return deleted_count
    
    def validate_price_ranges(self) -> int:
        """Validate prices against realistic ranges for each GPU type"""
        logger.info("Validating price ranges by GPU type...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        deleted_count = 0
        
        for gpu_type, (min_price, max_price) in self.validation_rules['price_ranges'].items():
            # Find records outside valid range
            cursor.execute('''
                SELECT id, provider, instance_type, price_usd 
                FROM pricing_history 
                WHERE gpu_type = ? AND (price_usd < ? OR price_usd > ?)
            ''', (gpu_type, min_price, max_price))
            
            invalid_records = cursor.fetchall()
            
            for record in invalid_records:
                record_id, provider, instance_type, price_usd = record
                
                # Delete clearly invalid records
                if price_usd < min_price * 0.01 or price_usd > max_price * 10:
                    cursor.execute('DELETE FROM pricing_history WHERE id = ?', (record_id,))
                    deleted_count += 1
                    logger.debug(f"Deleted invalid {gpu_type} price: {provider} ${price_usd:.4f}")
        
        conn.commit()
        conn.close()
        
        self.cleaning_stats['invalid_prices'] += deleted_count
        logger.info(f"Deleted {deleted_count} records with invalid price ranges")
        return deleted_count
    
    def remove_duplicates(self) -> int:
        """Remove duplicate records while keeping the most recent"""
        logger.info("Removing duplicate records...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        # Find and remove duplicates, keeping the one with latest created_at
        cursor.execute('''
            DELETE FROM pricing_history 
            WHERE id NOT IN (
                SELECT MAX(id)
                FROM pricing_history
                GROUP BY provider, instance_type, region, snapshot_date
            )
        ''')
        
        deleted_count = cursor.rowcount
        conn.commit()
        conn.close()
        
        self.cleaning_stats['duplicate_records'] = deleted_count
        logger.info(f"Removed {deleted_count} duplicate records")
        return deleted_count
    
    def standardize_date_formats(self) -> int:
        """Standardize snapshot_date formats to consistent ISO format"""
        logger.info("Standardizing date formats...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        updated_count = 0
        
        # Get records with non-standard date formats
        cursor.execute('SELECT id, snapshot_date FROM pricing_history WHERE LENGTH(snapshot_date) != 10 OR snapshot_date NOT LIKE "____-__-__"')
        non_standard_dates = cursor.fetchall()
        
        for record_id, snapshot_date in non_standard_dates:
            standardized_date = self._standardize_date(snapshot_date)
            if standardized_date and standardized_date != snapshot_date:
                try:
                    cursor.execute('UPDATE pricing_history SET snapshot_date = ? WHERE id = ?', (standardized_date, record_id))
                    updated_count += 1
                except sqlite3.IntegrityError:
                    # If standardizing the date would create a duplicate, delete this record instead
                    cursor.execute('DELETE FROM pricing_history WHERE id = ?', (record_id,))
                    logger.debug(f"Deleted record {record_id} due to date standardization conflict")
        
        conn.commit()
        conn.close()
        
        self.cleaning_stats['standardized_dates'] = updated_count
        logger.info(f"Standardized {updated_count} date formats")
        return updated_count
    
    def _standardize_date(self, date_str: str) -> Optional[str]:
        """Convert various date formats to YYYY-MM-DD"""
        if not date_str:
            return None
            
        # Try to parse different date formats
        date_formats = [
            '%Y-%m-%d',
            '%Y-%m-%d %H:%M:%S',
            '%Y-%m-%dT%H:%M:%S',
            '%Y-%m-%dT%H:%M:%S.%f',
            '%Y/%m/%d',
            '%m/%d/%Y',
            '%d/%m/%Y'
        ]
        
        for fmt in date_formats:
            try:
                if '%f' in fmt:
                    # Handle microseconds - try different lengths
                    for i in range(6, 0, -1):
                        try:
                            test_str = date_str[:date_str.rfind('.') + i + 1] if '.' in date_str else date_str
                            parsed_date = datetime.strptime(test_str, fmt)
                            return parsed_date.strftime('%Y-%m-%d')
                        except ValueError:
                            continue
                else:
                    parsed_date = datetime.strptime(date_str, fmt)
                    return parsed_date.strftime('%Y-%m-%d')
            except ValueError:
                continue
        
        # Try to extract date from ISO timestamp
        if 'T' in date_str:
            try:
                return date_str.split('T')[0]
            except:
                pass
        
        # Try to extract date from space-separated datetime
        if ' ' in date_str:
            try:
                return date_str.split(' ')[0]
            except:
                pass
        
        logger.warning(f"Could not standardize date format: {date_str}")
        return None
    
    def standardize_regions(self) -> int:
        """Standardize region naming conventions"""
        logger.info("Standardizing region names...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        updated_count = 0
        
        # Get all regions first
        cursor.execute('SELECT DISTINCT region FROM pricing_history WHERE region IS NOT NULL')
        regions = [row[0] for row in cursor.fetchall()]
        
        for pattern, replacement in self.validation_rules['region_patterns'].items():
            for region in regions:
                if re.search(pattern, region):
                    standardized_region = re.sub(pattern, replacement, region)
                    if standardized_region != region:
                        cursor.execute('UPDATE pricing_history SET region = ? WHERE region = ?', (standardized_region, region))
                        updated_count += cursor.rowcount
        
        conn.commit()
        conn.close()
        
        self.cleaning_stats['standardized_regions'] = updated_count
        logger.info(f"Standardized {updated_count} region names")
        return updated_count
    
    def create_data_validation_constraints(self):
        """Add database constraints to prevent future invalid data"""
        logger.info("Creating data validation constraints...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        # Create a new table with constraints
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pricing_history_validated (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL CHECK(provider != ''),
                instance_type TEXT NOT NULL CHECK(instance_type != ''),
                alias TEXT,
                region TEXT,
                availability_zone TEXT,
                pricing_model TEXT,
                price REAL CHECK(price > 0),
                unit TEXT,
                gpu_type TEXT NOT NULL CHECK(gpu_type != ''),
                gpu_count INTEGER CHECK(gpu_count > 0),
                gpu_memory TEXT,
                vcpu_count INTEGER CHECK(vcpu_count >= 0),
                ram_gb INTEGER CHECK(ram_gb >= 0),
                storage_gb INTEGER CHECK(storage_gb >= 0),
                network_performance TEXT,
                effective_date TEXT,
                snapshot_date TEXT NOT NULL CHECK(snapshot_date LIKE '____-__-__'),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                currency TEXT CHECK(currency IN ('USD', 'EUR', 'GBP')),
                price_usd REAL NOT NULL CHECK(price_usd > 0.001 AND price_usd < 1000),
                contract_length TEXT,
                UNIQUE(provider, instance_type, region, snapshot_date)
            )
        ''')
        
        conn.commit()
        conn.close()
        
        logger.info("Created validated pricing table with constraints")
    
    def run_comprehensive_cleaning(self) -> Dict:
        """Run all cleaning operations in sequence"""
        logger.info("Starting comprehensive data cleaning...")
        
        start_time = datetime.now()
        
        # Run analysis first
        analysis = self.analyze_data_quality()
        
        # Perform cleaning operations
        self.clean_ultra_low_prices()
        self.validate_price_ranges()
        self.remove_duplicates()
        self.standardize_date_formats()
        self.standardize_regions()
        
        # Update total deleted records
        conn = self.connect_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) FROM pricing_history')
        final_count = cursor.fetchone()[0]
        conn.close()
        
        self.cleaning_stats['deleted_records'] = self.cleaning_stats['total_records'] - final_count
        
        # Create constraints for future data
        self.create_data_validation_constraints()
        
        end_time = datetime.now()
        
        # Generate final report
        report = {
            'analysis': analysis,
            'cleaning_stats': self.cleaning_stats,
            'duration': str(end_time - start_time),
            'timestamp': datetime.now().isoformat()
        }
        
        logger.info(f"Data cleaning completed in {end_time - start_time}")
        logger.info(f"Records processed: {self.cleaning_stats['total_records']:,}")
        logger.info(f"Records deleted: {self.cleaning_stats['deleted_records']:,}")
        logger.info(f"Records updated: {self.cleaning_stats['updated_records']:,}")
        
        return report
    
    def save_report(self, report: Dict, filename: str = None):
        """Save data quality report to file"""
        if not filename:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f'data/data_quality_report_{timestamp}.json'
        
        with open(filename, 'w') as f:
            json.dump(report, f, indent=2, default=str)
        
        logger.info(f"Data quality report saved to {filename}")
        return filename

def main():
    """Main execution function"""
    validator = DataQualityValidator()
    
    # Run comprehensive cleaning
    report = validator.run_comprehensive_cleaning()
    
    # Save report
    report_file = validator.save_report(report)
    
    print("\n" + "="*60)
    print("DATA QUALITY CLEANING COMPLETE")
    print("="*60)
    print(f"Total records processed: {report['cleaning_stats']['total_records']:,}")
    print(f"Records deleted: {report['cleaning_stats']['deleted_records']:,}")
    print(f"Duplicate records removed: {report['cleaning_stats']['duplicate_records']:,}")
    print(f"Invalid prices removed: {report['cleaning_stats']['invalid_prices']:,}")
    print(f"Date formats standardized: {report['cleaning_stats']['standardized_dates']:,}")
    print(f"Region names standardized: {report['cleaning_stats']['standardized_regions']:,}")
    print(f"Final record count: {report['cleaning_stats']['total_records'] - report['cleaning_stats']['deleted_records']:,}")
    print(f"\nDetailed report saved to: {report_file}")
    print("="*60)

if __name__ == '__main__':
    main()