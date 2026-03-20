#!/usr/bin/env python3
"""
Data Integrity Monitor for GPU Pricing Database

This script provides ongoing monitoring of data quality and integrity:
1. Real-time validation of new data insertions
2. Daily data quality checks
3. Automated alerts for data quality issues
4. Trend analysis and anomaly detection
5. Data health scoring
"""

import sqlite3
import json
import logging
import smtplib
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import statistics
import sys
import os

# Add the parent directory to sys.path to import configuration
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from config.email_config import EMAIL_CONFIG
except ImportError:
    EMAIL_CONFIG = None
    logging.warning("Email configuration not found - alerts will be logged only")

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class DataIntegrityMonitor:
    def __init__(self, db_path: str = 'data/pricing.db'):
        self.db_path = db_path
        self.validation_rules = self._load_validation_rules()
        self.alert_thresholds = self._load_alert_thresholds()
        
    def _load_validation_rules(self) -> Dict:
        """Load validation rules for data integrity checks"""
        return {
            'price_ranges': {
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
                'Unknown': (0.01, 100.0)
            },
            'required_fields': ['provider', 'instance_type', 'gpu_type', 'price_usd', 'snapshot_date'],
            'valid_currencies': ['USD', 'EUR', 'GBP'],
            'max_price_change_percent': 200,  # Maximum price change percentage between collections
            'min_records_per_provider': 5,    # Minimum records expected per provider per day
            'date_format': r'^\d{4}-\d{2}-\d{2}$'
        }
    
    def _load_alert_thresholds(self) -> Dict:
        """Load thresholds for triggering alerts"""
        return {
            'data_quality_score_min': 85.0,  # Minimum acceptable data quality score
            'missing_data_percent_max': 5.0,  # Maximum percentage of missing required data
            'invalid_prices_percent_max': 2.0,  # Maximum percentage of invalid prices
            'duplicate_records_max': 100,     # Maximum number of duplicate records
            'provider_outage_hours': 24,      # Hours without data before considering provider outage
            'price_anomaly_std_dev': 3.0,     # Standard deviations for price anomaly detection
            'excessive_duplicates_per_instance': 100,  # Max records per unique instance type
            'collection_spike_multiplier': 10.0,  # Max acceptable spike in record count
            'duplicate_rate_max_percent': 20.0  # Maximum acceptable duplicate rate
        }
    
    def connect_db(self) -> sqlite3.Connection:
        """Create database connection"""
        conn = sqlite3.connect(self.db_path)
        conn.execute('PRAGMA journal_mode=WAL')
        return conn
    
    def check_data_quality(self, days_back: int = 1) -> Dict:
        """Perform comprehensive data quality check for recent data"""
        logger.info(f"Checking data quality for last {days_back} days...")
        
        conn = self.connect_db()
        cursor = conn.cursor()
        
        # Date range for analysis
        end_date = datetime.now().strftime('%Y-%m-%d')
        start_date = (datetime.now() - timedelta(days=days_back)).strftime('%Y-%m-%d')
        
        quality_report = {
            'timestamp': datetime.now().isoformat(),
            'period': f"{start_date} to {end_date}",
            'checks': {},
            'alerts': [],
            'score': 100.0
        }
        
        # Get total records for the period
        cursor.execute('''
            SELECT COUNT(*) FROM normalized_pricing 
            WHERE snapshot_date >= ? AND snapshot_date <= ?
        ''', (start_date, end_date))
        total_records = cursor.fetchone()[0]
        quality_report['total_records'] = total_records
        
        if total_records == 0:
            quality_report['alerts'].append({
                'type': 'NO_DATA',
                'severity': 'HIGH',
                'message': f'No data found for period {start_date} to {end_date}'
            })
            quality_report['score'] = 0.0
            conn.close()
            return quality_report
        
        # Check 1: Missing required fields
        missing_data_check = self._check_missing_data(cursor, start_date, end_date, total_records)
        quality_report['checks']['missing_data'] = missing_data_check
        
        # Check 2: Invalid prices
        price_validation_check = self._check_price_validation(cursor, start_date, end_date, total_records)
        quality_report['checks']['price_validation'] = price_validation_check
        
        # Check 3: Duplicate records
        duplicate_check = self._check_duplicates(cursor, start_date, end_date)
        quality_report['checks']['duplicates'] = duplicate_check
        
        # Check 3b: Enhanced duplicate detection
        enhanced_duplicate_check = self._check_enhanced_duplicates(cursor, start_date, end_date, total_records)
        quality_report['checks']['enhanced_duplicates'] = enhanced_duplicate_check
        
        # Check 4: Provider data consistency
        provider_check = self._check_provider_consistency(cursor, start_date, end_date)
        quality_report['checks']['provider_consistency'] = provider_check
        
        # Check 5: Price anomaly detection
        anomaly_check = self._check_price_anomalies(cursor, start_date, end_date)
        quality_report['checks']['price_anomalies'] = anomaly_check
        
        # Check 6: Date format consistency
        date_format_check = self._check_date_formats(cursor, start_date, end_date, total_records)
        quality_report['checks']['date_formats'] = date_format_check
        
        # Aggregate alerts and calculate overall score
        all_checks = [missing_data_check, price_validation_check, duplicate_check, 
                     provider_check, anomaly_check, date_format_check, enhanced_duplicate_check]
        
        for check in all_checks:
            quality_report['alerts'].extend(check.get('alerts', []))
            quality_report['score'] *= check.get('score_multiplier', 1.0)
        
        # Ensure score doesn't go below 0
        quality_report['score'] = max(0.0, quality_report['score'])
        
        conn.close()
        
        logger.info(f"Data quality check complete. Score: {quality_report['score']:.1f}/100")
        return quality_report
    
    def _check_missing_data(self, cursor, start_date: str, end_date: str, total_records: int) -> Dict:
        """Check for missing required data fields"""
        check_result = {'alerts': [], 'score_multiplier': 1.0}
        
        for field in self.validation_rules['required_fields']:
            cursor.execute(f'''
                SELECT COUNT(*) FROM normalized_pricing 
                WHERE snapshot_date >= ? AND snapshot_date <= ? 
                AND ({field} IS NULL OR {field} = "")
            ''', (start_date, end_date))
            
            missing_count = cursor.fetchone()[0]
            missing_percent = (missing_count / total_records) * 100 if total_records > 0 else 0
            
            check_result[f'missing_{field}'] = {
                'count': missing_count,
                'percentage': missing_percent
            }
            
            if missing_percent > self.alert_thresholds['missing_data_percent_max']:
                check_result['alerts'].append({
                    'type': 'MISSING_DATA',
                    'severity': 'MEDIUM',
                    'field': field,
                    'message': f'{missing_percent:.1f}% of records missing {field}'
                })
                check_result['score_multiplier'] *= 0.9
        
        return check_result
    
    def _check_price_validation(self, cursor, start_date: str, end_date: str, total_records: int) -> Dict:
        """Check for invalid price data"""
        check_result = {'alerts': [], 'score_multiplier': 1.0}
        
        # Check for zero/negative prices
        cursor.execute('''
            SELECT COUNT(*) FROM normalized_pricing 
            WHERE snapshot_date >= ? AND snapshot_date <= ? AND price_usd <= 0
        ''', (start_date, end_date))
        invalid_prices = cursor.fetchone()[0]
        
        # Check for out-of-range prices by GPU type
        out_of_range_count = 0
        for gpu_type, (min_price, max_price) in self.validation_rules['price_ranges'].items():
            cursor.execute('''
                SELECT COUNT(*) FROM normalized_pricing 
                WHERE snapshot_date >= ? AND snapshot_date <= ? 
                AND gpu_type = ? AND (price_usd < ? OR price_usd > ?)
            ''', (start_date, end_date, gpu_type, min_price, max_price))
            out_of_range_count += cursor.fetchone()[0]
        
        total_invalid = invalid_prices + out_of_range_count
        invalid_percent = (total_invalid / total_records) * 100 if total_records > 0 else 0
        
        check_result.update({
            'invalid_prices': invalid_prices,
            'out_of_range_prices': out_of_range_count,
            'total_invalid': total_invalid,
            'invalid_percentage': invalid_percent
        })
        
        if invalid_percent > self.alert_thresholds['invalid_prices_percent_max']:
            check_result['alerts'].append({
                'type': 'INVALID_PRICES',
                'severity': 'HIGH',
                'message': f'{invalid_percent:.1f}% of records have invalid prices'
            })
            check_result['score_multiplier'] *= 0.8
        
        return check_result
    
    def _check_duplicates(self, cursor, start_date: str, end_date: str) -> Dict:
        """Check for duplicate records"""
        check_result = {'alerts': [], 'score_multiplier': 1.0}
        
        cursor.execute('''
            SELECT COUNT(*) FROM (
                SELECT provider, instance_type, region, snapshot_date, COUNT(*) as cnt
                FROM normalized_pricing 
                WHERE snapshot_date >= ? AND snapshot_date <= ?
                GROUP BY provider, instance_type, region, snapshot_date
                HAVING cnt > 1
            )
        ''', (start_date, end_date))
        
        duplicate_groups = cursor.fetchone()[0]
        
        check_result['duplicate_groups'] = duplicate_groups
        
        if duplicate_groups > self.alert_thresholds['duplicate_records_max']:
            check_result['alerts'].append({
                'type': 'DUPLICATE_RECORDS',
                'severity': 'MEDIUM',
                'message': f'{duplicate_groups} groups of duplicate records found'
            })
            check_result['score_multiplier'] *= 0.95
        
        return check_result
    
    def _check_enhanced_duplicates(self, cursor, start_date: str, end_date: str, total_records: int) -> Dict:
        """Enhanced duplicate detection including excessive duplicates per instance type"""
        check_result = {'alerts': [], 'score_multiplier': 1.0, 'duplicate_analysis': {}}
        
        # Check 1: Excessive duplicates per unique instance type
        cursor.execute('''
            SELECT provider, instance_type, gpu_type, gpu_count, COUNT(*) as record_count
            FROM normalized_pricing
            WHERE snapshot_date >= ? AND snapshot_date <= ?
            GROUP BY provider, instance_type, gpu_type, gpu_count
            HAVING COUNT(*) > ?
            ORDER BY record_count DESC
        ''', (start_date, end_date, self.alert_thresholds['excessive_duplicates_per_instance']))
        
        excessive_duplicates = cursor.fetchall()
        check_result['duplicate_analysis']['excessive_per_instance'] = []
        
        for row in excessive_duplicates:
            check_result['duplicate_analysis']['excessive_per_instance'].append({
                'provider': row[0],
                'instance_type': row[1],
                'gpu_type': row[2],
                'gpu_count': row[3],
                'record_count': row[4]
            })
            
            if row[4] > self.alert_thresholds['excessive_duplicates_per_instance'] * 2:
                check_result['alerts'].append({
                    'type': 'EXCESSIVE_DUPLICATES',
                    'severity': 'HIGH',
                    'message': f'{row[0]} {row[1]} has {row[4]} records (expected < {self.alert_thresholds["excessive_duplicates_per_instance"]})'
                })
                check_result['score_multiplier'] *= 0.85
        
        # Check 2: Sudden spike in record count by provider
        cursor.execute('''
            WITH provider_counts AS (
                SELECT provider, 
                       snapshot_date,
                       COUNT(*) as daily_count
                FROM normalized_pricing
                WHERE snapshot_date >= date(?, '-7 days')
                GROUP BY provider, snapshot_date
            ),
            provider_averages AS (
                SELECT provider,
                       AVG(daily_count) as avg_count,
                       MAX(daily_count) as max_count
                FROM provider_counts
                WHERE snapshot_date < ?
                GROUP BY provider
            )
            SELECT pc.provider, 
                   pc.daily_count as current_count,
                   pa.avg_count,
                   pa.max_count,
                   pc.daily_count / NULLIF(pa.avg_count, 0) as spike_ratio
            FROM provider_counts pc
            JOIN provider_averages pa ON pc.provider = pa.provider
            WHERE pc.snapshot_date >= ? AND pc.snapshot_date <= ?
                  AND pc.daily_count > pa.avg_count * ?
        ''', (start_date, start_date, start_date, end_date, self.alert_thresholds['collection_spike_multiplier']))
        
        collection_spikes = cursor.fetchall()
        check_result['duplicate_analysis']['collection_spikes'] = []
        
        for row in collection_spikes:
            spike_info = {
                'provider': row[0],
                'current_count': row[1],
                'average_count': row[2],
                'max_count': row[3],
                'spike_ratio': row[4]
            }
            check_result['duplicate_analysis']['collection_spikes'].append(spike_info)
            
            check_result['alerts'].append({
                'type': 'COLLECTION_SPIKE',
                'severity': 'HIGH',
                'message': f'{row[0]} collected {row[1]} records ({row[4]:.1f}x normal, avg: {row[2]:.0f})'
            })
            check_result['score_multiplier'] *= 0.9
        
        # Check 3: Identical records (same instance_type, price, gpu_count within same collection)
        cursor.execute('''
            SELECT provider, instance_type, price_usd, gpu_count, COUNT(*) as duplicate_count
            FROM normalized_pricing
            WHERE snapshot_date >= ? AND snapshot_date <= ?
                  AND price_usd IS NOT NULL
            GROUP BY provider, instance_type, price_usd, gpu_count, snapshot_date
            HAVING COUNT(*) > 5
            ORDER BY duplicate_count DESC
            LIMIT 20
        ''', (start_date, end_date))
        
        identical_records = cursor.fetchall()
        check_result['duplicate_analysis']['identical_records'] = []
        total_identical = 0
        
        for row in identical_records:
            check_result['duplicate_analysis']['identical_records'].append({
                'provider': row[0],
                'instance_type': row[1],
                'price': row[2],
                'gpu_count': row[3],
                'duplicate_count': row[4]
            })
            total_identical += row[4]
        
        # Calculate duplicate rate
        duplicate_rate = (total_identical / total_records * 100) if total_records > 0 else 0
        check_result['duplicate_analysis']['duplicate_rate'] = duplicate_rate
        
        if duplicate_rate > self.alert_thresholds['duplicate_rate_max_percent']:
            check_result['alerts'].append({
                'type': 'HIGH_DUPLICATE_RATE',
                'severity': 'HIGH',
                'message': f'Duplicate rate {duplicate_rate:.1f}% exceeds threshold of {self.alert_thresholds["duplicate_rate_max_percent"]}%'
            })
            check_result['score_multiplier'] *= 0.8
        
        # Check 4: Provider-specific duplicate patterns
        cursor.execute('''
            WITH provider_duplicates AS (
                SELECT provider,
                       COUNT(*) as total_records,
                       COUNT(DISTINCT instance_type || '_' || COALESCE(region, '') || '_' || COALESCE(normalized_pricing_model, '')) as unique_combinations,
                       COUNT(*) - COUNT(DISTINCT instance_type || '_' || COALESCE(region, '') || '_' || COALESCE(normalized_pricing_model, '')) as duplicate_records
                FROM normalized_pricing
                WHERE snapshot_date >= ? AND snapshot_date <= ?
                GROUP BY provider
            )
            SELECT provider, 
                   total_records,
                   unique_combinations,
                   duplicate_records,
                   ROUND(duplicate_records * 100.0 / total_records, 2) as duplicate_percentage
            FROM provider_duplicates
            WHERE duplicate_percentage > 50.0
            ORDER BY duplicate_percentage DESC
        ''', (start_date, end_date))
        
        provider_duplicates = cursor.fetchall()
        check_result['duplicate_analysis']['provider_patterns'] = []
        
        for row in provider_duplicates:
            pattern = {
                'provider': row[0],
                'total_records': row[1],
                'unique_combinations': row[2],
                'duplicate_records': row[3],
                'duplicate_percentage': row[4]
            }
            check_result['duplicate_analysis']['provider_patterns'].append(pattern)
            
            if row[4] > 80.0:  # More than 80% duplicates
                check_result['alerts'].append({
                    'type': 'PROVIDER_DUPLICATE_PATTERN',
                    'severity': 'CRITICAL',
                    'message': f'{row[0]} has {row[4]:.1f}% duplicate rate ({row[3]}/{row[1]} records)'
                })
                check_result['score_multiplier'] *= 0.7
        
        return check_result
    
    def _check_provider_consistency(self, cursor, start_date: str, end_date: str) -> Dict:
        """Check for provider data consistency"""
        check_result = {'alerts': [], 'score_multiplier': 1.0, 'providers': {}}
        
        # Check records per provider
        cursor.execute('''
            SELECT provider, COUNT(*) FROM normalized_pricing 
            WHERE snapshot_date >= ? AND snapshot_date <= ?
            GROUP BY provider
        ''', (start_date, end_date))
        
        provider_counts = cursor.fetchall()
        
        for provider, count in provider_counts:
            check_result['providers'][provider] = count
            
            if count < self.validation_rules['min_records_per_provider']:
                check_result['alerts'].append({
                    'type': 'LOW_PROVIDER_DATA',
                    'severity': 'MEDIUM',
                    'provider': provider,
                    'message': f'Provider {provider} has only {count} records'
                })
                check_result['score_multiplier'] *= 0.98
        
        return check_result
    
    def _check_price_anomalies(self, cursor, start_date: str, end_date: str) -> Dict:
        """Check for price anomalies using statistical analysis"""
        check_result = {'alerts': [], 'score_multiplier': 1.0, 'anomalies': []}
        
        # Get price data for analysis
        cursor.execute('''
            SELECT provider, instance_type, gpu_type, price_usd, snapshot_date
            FROM normalized_pricing 
            WHERE snapshot_date >= ? AND snapshot_date <= ? AND price_usd > 0
            ORDER BY provider, instance_type, gpu_type, snapshot_date
        ''', (start_date, end_date))
        
        price_data = cursor.fetchall()
        
        # Group by provider+instance+gpu for anomaly detection
        price_groups = {}
        for row in price_data:
            key = f"{row[0]}_{row[1]}_{row[2]}"
            if key not in price_groups:
                price_groups[key] = []
            price_groups[key].append(row[3])
        
        anomaly_count = 0
        for key, prices in price_groups.items():
            if len(prices) > 3:  # Need at least 4 data points
                mean_price = statistics.mean(prices)
                std_dev = statistics.stdev(prices) if len(prices) > 1 else 0
                
                if std_dev > 0:
                    for price in prices:
                        z_score = abs(price - mean_price) / std_dev
                        if z_score > self.alert_thresholds['price_anomaly_std_dev']:
                            anomaly_count += 1
                            check_result['anomalies'].append({
                                'key': key,
                                'price': price,
                                'mean_price': mean_price,
                                'z_score': z_score
                            })
        
        check_result['anomaly_count'] = anomaly_count
        
        if anomaly_count > 10:  # Threshold for anomaly alerts
            check_result['alerts'].append({
                'type': 'PRICE_ANOMALIES',
                'severity': 'MEDIUM',
                'message': f'{anomaly_count} price anomalies detected'
            })
            check_result['score_multiplier'] *= 0.95
        
        return check_result
    
    def _check_date_formats(self, cursor, start_date: str, end_date: str, total_records: int) -> Dict:
        """Check for consistent date formatting"""
        check_result = {'alerts': [], 'score_multiplier': 1.0}
        
        # Check for non-standard date formats
        cursor.execute('''
            SELECT COUNT(*) FROM normalized_pricing 
            WHERE snapshot_date >= ? AND snapshot_date <= ? 
            AND (LENGTH(snapshot_date) != 10 OR snapshot_date NOT LIKE "____-__-__")
        ''', (start_date, end_date))
        
        invalid_dates = cursor.fetchone()[0]
        invalid_percent = (invalid_dates / total_records) * 100 if total_records > 0 else 0
        
        check_result.update({
            'invalid_dates': invalid_dates,
            'invalid_percentage': invalid_percent
        })
        
        if invalid_percent > 1.0:  # More than 1% invalid dates
            check_result['alerts'].append({
                'type': 'INVALID_DATE_FORMAT',
                'severity': 'LOW',
                'message': f'{invalid_percent:.1f}% of records have invalid date formats'
            })
            check_result['score_multiplier'] *= 0.99
        
        return check_result
    
    def send_alert_email(self, quality_report: Dict):
        """Send email alert for data quality issues"""
        if not EMAIL_CONFIG:
            logger.warning("Email configuration not available - cannot send alerts")
            return
        
        high_severity_alerts = [alert for alert in quality_report['alerts'] if alert['severity'] == 'HIGH']
        
        if not high_severity_alerts and quality_report['score'] >= self.alert_thresholds['data_quality_score_min']:
            return  # No high severity alerts and score is acceptable
        
        subject = f"GPU Price Tracker - Data Quality Alert (Score: {quality_report['score']:.1f}/100)"
        
        # Create email body
        body = f"""
Data Quality Alert - GPU Price Tracker

Quality Score: {quality_report['score']:.1f}/100
Period: {quality_report['period']}
Total Records: {quality_report['total_records']:,}

HIGH SEVERITY ALERTS:
"""
        
        for alert in high_severity_alerts:
            body += f"- {alert['type']}: {alert['message']}\n"
        
        if quality_report['score'] < self.alert_thresholds['data_quality_score_min']:
            body += f"\nData quality score ({quality_report['score']:.1f}) is below threshold ({self.alert_thresholds['data_quality_score_min']})\n"
        
        body += f"\nAll Alerts ({len(quality_report['alerts'])}):\n"
        for alert in quality_report['alerts']:
            body += f"- [{alert['severity']}] {alert['type']}: {alert['message']}\n"
        
        body += f"\nTimestamp: {quality_report['timestamp']}"
        
        try:
            self._send_email(subject, body)
            logger.info("Data quality alert email sent successfully")
        except Exception as e:
            logger.error(f"Failed to send alert email: {e}")
    
    def _send_email(self, subject: str, body: str):
        """Send email using SMTP"""
        msg = MIMEMultipart()
        msg['From'] = EMAIL_CONFIG['sender_email']
        msg['To'] = EMAIL_CONFIG['alert_recipient']
        msg['Subject'] = subject
        
        msg.attach(MIMEText(body, 'plain'))
        
        server = smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port'])
        server.starttls()
        server.login(EMAIL_CONFIG['sender_email'], EMAIL_CONFIG['sender_password'])
        server.send_message(msg)
        server.quit()
    
    def run_daily_monitoring(self) -> Dict:
        """Run daily data integrity monitoring"""
        logger.info("Starting daily data integrity monitoring...")
        
        # Check last 24 hours of data
        quality_report = self.check_data_quality(days_back=1)
        
        # Save report
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        report_file = f'data/integrity_report_{timestamp}.json'
        
        with open(report_file, 'w') as f:
            json.dump(quality_report, f, indent=2, default=str)
        
        # Send alerts if needed
        self.send_alert_email(quality_report)
        
        # Log summary
        logger.info(f"Daily monitoring complete - Score: {quality_report['score']:.1f}/100")
        logger.info(f"Alerts: {len(quality_report['alerts'])} ({len([a for a in quality_report['alerts'] if a['severity'] == 'HIGH'])} HIGH)")
        logger.info(f"Report saved to: {report_file}")
        
        return quality_report

def main():
    """Main execution function"""
    monitor = DataIntegrityMonitor()
    
    # Run daily monitoring
    report = monitor.run_daily_monitoring()
    
    # Print summary
    print("\n" + "="*50)
    print("DATA INTEGRITY MONITORING COMPLETE")
    print("="*50)
    print(f"Quality Score: {report['score']:.1f}/100")
    print(f"Total Records: {report['total_records']:,}")
    print(f"Total Alerts: {len(report['alerts'])}")
    print(f"High Severity Alerts: {len([a for a in report['alerts'] if a['severity'] == 'HIGH'])}")
    
    if report['alerts']:
        print("\nAlerts:")
        for alert in report['alerts']:
            print(f"  [{alert['severity']}] {alert['type']}: {alert['message']}")
    
    print("="*50)

if __name__ == '__main__':
    main()