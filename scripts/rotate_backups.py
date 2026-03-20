#!/usr/bin/env python3
"""
Database backup creation and rotation script.
Creates daily/weekly/monthly backups and manages retention policy.

Called by: scripts/daily_wal_checkpoint.sh at 3:00 AM daily

Retention policy:
  - 7 daily backups
  - 4 weekly backups (Sundays, beyond daily retention)
  - 3 monthly backups (1st of month, beyond weekly retention)
  - Compress backups older than 7 days
  - Delete backups older than 90 days
"""

import os
import sys
import gzip
import shutil
import sqlite3
import logging
from datetime import datetime, timedelta
from pathlib import Path

# Add parent directories to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Paths
PRICE_TRACKER_HOME = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATABASE_PATH = PRICE_TRACKER_HOME / 'data' / 'pricing.db'


class BackupRotationManager:
    """Manages backup file creation, rotation, and cleanup"""

    def __init__(self, data_dir=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')):
        self.data_dir = Path(data_dir)
        self.backups_dir = PRICE_TRACKER_HOME / 'backups' / 'auto'

        # Retention policies
        self.daily_retention_days = 7      # Keep 7 daily backups
        self.weekly_retention_weeks = 4    # Keep 4 weekly backups (beyond daily)
        self.monthly_retention_months = 3  # Keep 3 monthly backups (beyond weekly)
        self.compress_after_days = 7       # Compress backups older than 7 days
        self.delete_after_days = 90        # Delete backups older than 90 days

    def create_backup(self):
        """Create a timestamped backup of the database using SQLite backup API."""
        # Ensure backup directory exists
        self.backups_dir.mkdir(parents=True, exist_ok=True)

        now = datetime.now()
        timestamp = now.strftime('%Y%m%d_%H%M%S')

        # Determine backup type based on day
        if now.day == 1:
            backup_type = 'monthly'
        elif now.weekday() == 6:  # Sunday
            backup_type = 'weekly'
        else:
            backup_type = 'daily'

        backup_name = f"pricing_{backup_type}_{timestamp}.db"
        backup_path = self.backups_dir / backup_name

        logger.info(f"Creating {backup_type} backup: {backup_name}")

        try:
            # Use SQLite backup API for consistent backup
            source = sqlite3.connect(str(DATABASE_PATH))
            dest = sqlite3.connect(str(backup_path))
            source.backup(dest)
            source.close()
            dest.close()

            size_mb = backup_path.stat().st_size / (1024 * 1024)
            logger.info(f"Backup created: {backup_name} ({size_mb:.1f} MB)")
            return backup_path

        except Exception as e:
            logger.error(f"Backup creation failed: {e}")
            return None

    def compress_old_backups(self):
        """Compress backups older than compress_after_days."""
        cutoff = datetime.now() - timedelta(days=self.compress_after_days)
        compressed_count = 0

        for backup_file in self.backups_dir.glob('pricing_*.db'):
            if backup_file.stat().st_mtime < cutoff.timestamp():
                gz_path = backup_file.with_suffix('.db.gz')

                # Skip if already compressed
                if gz_path.exists():
                    backup_file.unlink()
                    logger.info(f"Removed duplicate (gz exists): {backup_file.name}")
                    continue

                logger.info(f"Compressing: {backup_file.name}")
                try:
                    orig_size = backup_file.stat().st_size
                    with open(backup_file, 'rb') as f_in:
                        with gzip.open(gz_path, 'wb') as f_out:
                            shutil.copyfileobj(f_in, f_out)

                    # Verify compression worked before deleting original
                    if gz_path.exists() and gz_path.stat().st_size > 0:
                        backup_file.unlink()
                        compressed_count += 1
                        new_size = gz_path.stat().st_size
                        ratio = (1 - new_size / orig_size) * 100 if orig_size > 0 else 0
                        logger.info(f"Compressed: {gz_path.name} (saved {ratio:.1f}%)")
                except Exception as e:
                    logger.error(f"Compression failed for {backup_file.name}: {e}")

        if compressed_count > 0:
            logger.info(f"Compressed {compressed_count} old backups")

    def get_backup_files(self):
        """Get all backup files sorted by modification time"""
        backup_files = []

        # Search in both data dir and backups subdir
        for search_dir in [self.data_dir, self.backups_dir]:
            if search_dir.exists():
                # Look for .db backup files (not the main pricing.db)
                for file_path in search_dir.glob('*.db'):
                    # Skip main database and WAL files
                    if file_path.name == 'pricing.db':
                        continue
                    if file_path.suffix in ['-wal', '-shm']:
                        continue

                    # Get file info
                    stat = file_path.stat()
                    backup_files.append({
                        'path': file_path,
                        'size': stat.st_size,
                        'size_mb': round(stat.st_size / (1024 * 1024), 2),
                        'modified': datetime.fromtimestamp(stat.st_mtime),
                        'age_days': (datetime.now() - datetime.fromtimestamp(stat.st_mtime)).days
                    })

        # Sort by modification time (newest first)
        backup_files.sort(key=lambda x: x['modified'], reverse=True)
        return backup_files

    def categorize_backups(self, backups):
        """Categorize backups into daily, weekly, monthly buckets"""
        now = datetime.now()

        daily = []    # Last 7 days
        weekly = []   # Last 4 weeks (beyond daily)
        monthly = []  # Last 3 months (beyond weekly)
        expired = []  # Older than retention policies

        for backup in backups:
            age_days = backup['age_days']

            if age_days <= self.daily_retention_days:
                daily.append(backup)
            elif age_days <= (self.daily_retention_days + (self.weekly_retention_weeks * 7)):
                weekly.append(backup)
            elif age_days <= (self.daily_retention_days + (self.weekly_retention_weeks * 7) + (self.monthly_retention_months * 30)):
                monthly.append(backup)
            else:
                expired.append(backup)

        return {
            'daily': daily,
            'weekly': weekly,
            'monthly': monthly,
            'expired': expired
        }

    def rotate_backups(self, dry_run=False):
        """Rotate backups according to retention policy"""
        logger.info("Starting backup rotation...")

        # Get all backup files
        backups = self.get_backup_files()
        logger.info(f"Found {len(backups)} backup files")

        if not backups:
            logger.info("No backup files found")
            return

        # Calculate total size
        total_size_mb = sum(b['size_mb'] for b in backups)
        logger.info(f"Total backup size: {total_size_mb:.2f} MB")

        # Categorize backups
        categorized = self.categorize_backups(backups)

        logger.info(f"Backup breakdown:")
        logger.info(f"  - Daily (last {self.daily_retention_days} days): {len(categorized['daily'])} backups")
        logger.info(f"  - Weekly (last {self.weekly_retention_weeks} weeks): {len(categorized['weekly'])} backups")
        logger.info(f"  - Monthly (last {self.monthly_retention_months} months): {len(categorized['monthly'])} backups")
        logger.info(f"  - Expired (to be deleted): {len(categorized['expired'])} backups")

        # Delete expired backups
        deleted_count = 0
        freed_space_mb = 0

        for backup in categorized['expired']:
            logger.info(f"{'[DRY RUN] Would delete' if dry_run else 'Deleting'}: {backup['path'].name} "
                       f"({backup['size_mb']:.2f} MB, {backup['age_days']} days old)")

            if not dry_run:
                try:
                    backup['path'].unlink()
                    deleted_count += 1
                    freed_space_mb += backup['size_mb']
                except Exception as e:
                    logger.error(f"Failed to delete {backup['path']}: {e}")

        if deleted_count > 0:
            logger.info(f"Deleted {deleted_count} expired backups, freed {freed_space_mb:.2f} MB")
        elif len(categorized['expired']) > 0:
            logger.info(f"[DRY RUN] Would delete {len(categorized['expired'])} backups, freeing {sum(b['size_mb'] for b in categorized['expired']):.2f} MB")
        else:
            logger.info("No expired backups to delete")

        # Show retention status
        remaining_backups = len(backups) - deleted_count
        remaining_size_mb = total_size_mb - freed_space_mb
        logger.info(f"Retention complete: {remaining_backups} backups kept ({remaining_size_mb:.2f} MB)")

    def get_disk_usage(self):
        """Get disk usage statistics for the data directory"""
        import shutil

        try:
            stats = shutil.disk_usage(self.data_dir)

            return {
                'total_gb': round(stats.total / (1024**3), 2),
                'used_gb': round(stats.used / (1024**3), 2),
                'free_gb': round(stats.free / (1024**3), 2),
                'percent_used': round((stats.used / stats.total) * 100, 1)
            }
        except Exception as e:
            logger.error(f"Failed to get disk usage: {e}")
            return None


def main():
    import argparse

    parser = argparse.ArgumentParser(description='Create and rotate database backups')
    parser.add_argument('--dry-run', action='store_true', help='Show what would be done without actually doing it')
    parser.add_argument('--rotate-only', action='store_true', help='Skip backup creation, only rotate/cleanup')
    parser.add_argument('--data-dir', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data'), help='Data directory path')
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info("Starting backup workflow")
    logger.info("=" * 60)

    # Initialize rotation manager
    manager = BackupRotationManager(args.data_dir)

    # Show disk usage
    disk_usage = manager.get_disk_usage()
    if disk_usage:
        logger.info(f"Disk usage: {disk_usage['used_gb']:.2f} GB / {disk_usage['total_gb']:.2f} GB "
                   f"({disk_usage['percent_used']:.1f}% used, {disk_usage['free_gb']:.2f} GB free)")

        # Warn if disk is getting full
        if disk_usage['percent_used'] > 85:
            logger.warning(f"Disk usage is high ({disk_usage['percent_used']:.1f}%)!")

    # Step 1: Create backup (unless --rotate-only)
    if not args.rotate_only:
        if args.dry_run:
            logger.info("[DRY RUN] Would create backup")
        else:
            backup_path = manager.create_backup()
            if not backup_path:
                logger.error("Backup creation failed!")
                sys.exit(1)

    # Step 2: Compress old backups
    if not args.dry_run:
        manager.compress_old_backups()
    else:
        logger.info("[DRY RUN] Would compress old backups")

    # Step 3: Rotate/cleanup old backups
    manager.rotate_backups(dry_run=args.dry_run)

    logger.info("=" * 60)
    logger.info("Backup workflow complete")
    logger.info("=" * 60)


if __name__ == '__main__':
    main()
