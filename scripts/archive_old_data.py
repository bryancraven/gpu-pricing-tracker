#!/usr/bin/env python3
"""
Database archival strategy for GPU pricing data
Archives data older than 450 days to compressed CSV files
Maintains recent data for quick access while preserving historical data
"""

import sqlite3
import csv
import gzip
import os
from datetime import datetime, timedelta
import logging
import json

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class DatabaseArchiver:
    """Handles archival of old pricing data"""
    
    def __init__(self, db_path: str, archive_dir: str, retention_days: int = 90):
        """
        Initialize archiver
        
        Args:
            db_path: Path to SQLite database
            archive_dir: Directory for archive files
            retention_days: Days of data to keep in main database
        """
        self.db_path = db_path
        self.archive_dir = archive_dir
        self.retention_days = retention_days
        
        # Create archive directory if it doesn't exist
        os.makedirs(self.archive_dir, exist_ok=True)
        
    def get_database_stats(self) -> dict:
        """Get current database statistics"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        stats = {}
        
        # Total records
        cursor.execute("SELECT COUNT(*) FROM pricing_history")
        stats['total_records'] = cursor.fetchone()[0]
        
        # Database size
        cursor.execute("SELECT page_count * page_size / 1024.0 / 1024.0 FROM pragma_page_count(), pragma_page_size()")
        stats['size_mb'] = cursor.fetchone()[0]
        
        # Oldest record
        cursor.execute("SELECT MIN(created_at) FROM pricing_history")
        stats['oldest_record'] = cursor.fetchone()[0]
        
        # Records to archive
        cutoff_date = (datetime.now() - timedelta(days=self.retention_days)).strftime('%Y-%m-%d')
        cursor.execute(f"SELECT COUNT(*) FROM pricing_history WHERE snapshot_date < '{cutoff_date}'")
        stats['records_to_archive'] = cursor.fetchone()[0]
        
        conn.close()
        return stats
    
    def archive_old_data(self) -> dict:
        """Archive data older than retention period"""
        
        cutoff_date = (datetime.now() - timedelta(days=self.retention_days)).strftime('%Y-%m-%d')
        archive_date = datetime.now().strftime('%Y%m%d')
        
        logger.info(f"Starting archival for data before {cutoff_date}")
        
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get data to archive
        cursor.execute("""
            SELECT * FROM pricing_history
            WHERE snapshot_date < ?
            ORDER BY snapshot_date, provider, instance_type
        """, (cutoff_date,))
        
        rows_to_archive = cursor.fetchall()
        
        if not rows_to_archive:
            logger.info("No data to archive")
            return {'archived': 0, 'deleted': 0}
        
        logger.info(f"Found {len(rows_to_archive)} records to archive")
        
        # Create archive file
        archive_file = os.path.join(
            self.archive_dir, 
            f"pricing_archive_{archive_date}_before_{cutoff_date.replace('-', '')}.csv.gz"
        )
        
        # Write to compressed CSV
        with gzip.open(archive_file, 'wt', encoding='utf-8') as f:
            if rows_to_archive:
                # Get column names from first row
                fieldnames = rows_to_archive[0].keys()
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                
                writer.writeheader()
                for row in rows_to_archive:
                    writer.writerow(dict(row))
        
        logger.info(f"Archived {len(rows_to_archive)} records to {archive_file}")
        
        # Delete archived records from database
        cursor.execute("""
            DELETE FROM pricing_history
            WHERE snapshot_date < ?
        """, (cutoff_date,))
        
        deleted_count = cursor.rowcount
        conn.commit()
        
        # VACUUM to reclaim space
        logger.info("Vacuuming database to reclaim space...")
        cursor.execute("VACUUM")
        
        conn.close()
        
        # Get new size
        new_stats = self.get_database_stats()
        
        return {
            'archived': len(rows_to_archive),
            'deleted': deleted_count,
            'archive_file': archive_file,
            'new_db_size_mb': new_stats['size_mb'],
            'remaining_records': new_stats['total_records']
        }
    
    def restore_from_archive(self, archive_file: str) -> int:
        """
        Restore data from an archive file
        
        Args:
            archive_file: Path to archive CSV.gz file
            
        Returns:
            Number of records restored
        """
        logger.info(f"Restoring from {archive_file}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        restored_count = 0
        
        with gzip.open(archive_file, 'rt', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            for row in reader:
                # Insert back into database
                columns = ', '.join(row.keys())
                placeholders = ', '.join(['?' for _ in row])
                sql = f"INSERT OR IGNORE INTO pricing_history ({columns}) VALUES ({placeholders})"
                
                cursor.execute(sql, list(row.values()))
                restored_count += 1
        
        conn.commit()
        conn.close()
        
        logger.info(f"Restored {restored_count} records")
        return restored_count
    
    def list_archives(self) -> list:
        """List all archive files"""
        archives = []
        
        for filename in os.listdir(self.archive_dir):
            if filename.endswith('.csv.gz'):
                filepath = os.path.join(self.archive_dir, filename)
                stat = os.stat(filepath)
                
                archives.append({
                    'filename': filename,
                    'size_mb': stat.st_size / 1024 / 1024,
                    'created': datetime.fromtimestamp(stat.st_ctime).isoformat()
                })
        
        return sorted(archives, key=lambda x: x['created'], reverse=True)
    
    def create_summary_report(self) -> str:
        """Create a summary report of the archival status"""
        stats = self.get_database_stats()
        archives = self.list_archives()
        
        report = []
        report.append("=" * 60)
        report.append("DATABASE ARCHIVAL STATUS REPORT")
        report.append("=" * 60)
        report.append(f"\nCurrent Database:")
        report.append(f"  • Size: {stats['size_mb']:.1f} MB")
        report.append(f"  • Records: {stats['total_records']:,}")
        report.append(f"  • Oldest: {stats['oldest_record']}")
        report.append(f"  • To Archive: {stats['records_to_archive']:,} records")
        
        report.append(f"\nArchive Settings:")
        report.append(f"  • Retention: {self.retention_days} days")
        report.append(f"  • Archive Dir: {self.archive_dir}")
        
        report.append(f"\nExisting Archives:")
        if archives:
            for archive in archives[:5]:  # Show last 5
                report.append(f"  • {archive['filename']} ({archive['size_mb']:.1f} MB)")
        else:
            report.append("  • No archives found")
        
        # Estimate space savings
        if stats['records_to_archive'] > 0:
            est_reduction = (stats['records_to_archive'] / stats['total_records']) * stats['size_mb']
            report.append(f"\nEstimated Space Savings:")
            report.append(f"  • Will archive: {stats['records_to_archive']:,} records")
            report.append(f"  • Est. reduction: {est_reduction:.1f} MB")
            report.append(f"  • New size: {stats['size_mb'] - est_reduction:.1f} MB")
        
        return '\n'.join(report)

def main():
    """Main archival process"""
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
    archive_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'archives')
    
    archiver = DatabaseArchiver(db_path, archive_dir, retention_days=450)
    
    # Show current status
    print(archiver.create_summary_report())
    
    # Get user confirmation
    stats = archiver.get_database_stats()
    if stats['records_to_archive'] > 0:
        print(f"\n⚠️  This will archive {stats['records_to_archive']:,} records")
        response = input("Proceed with archival? (yes/no): ")
        
        if response.lower() == 'yes':
            print("\nStarting archival process...")
            result = archiver.archive_old_data()
            
            print("\n✅ Archival Complete!")
            print(f"  • Archived: {result['archived']:,} records")
            print(f"  • Deleted: {result['deleted']:,} records")
            print(f"  • Archive: {result['archive_file']}")
            print(f"  • New DB size: {result['new_db_size_mb']:.1f} MB")
            print(f"  • Remaining: {result['remaining_records']:,} records")
        else:
            print("Archival cancelled")
    else:
        print("\n✅ No data needs archiving")

if __name__ == "__main__":
    main()