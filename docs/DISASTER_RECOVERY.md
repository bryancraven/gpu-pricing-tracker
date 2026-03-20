# Disaster Recovery Procedures

**Last Updated**: September 30, 2025
**System**: GPU Pricing Tracker on Raspberry Pi

This document provides step-by-step procedures for recovering from common system failures.

---

## Table of Contents

1. [Database Corruption](#database-corruption)
2. [Disk Full](#disk-full)
3. [Service Won't Start](#service-wont-start)
4. [Massive Collector Failures](#massive-collector-failures)
5. [Complete System Rebuild](#complete-system-rebuild)
6. [Network Connectivity Issues](#network-connectivity-issues)
7. [WAL File Growth Emergency](#wal-file-growth-emergency)

---

## Database Corruption

### Symptoms
- Service crashes on startup
- SQLite error messages in logs
- "database disk image is malformed" errors

### Recovery Steps

```bash
# 1. Stop the service
sudo systemctl stop price_monitor.service

# 2. Check database integrity
python3 -c "import sqlite3; conn = sqlite3.connect('data/pricing.db'); cursor = conn.cursor(); cursor.execute('PRAGMA integrity_check'); print(cursor.fetchall())"

# 3. If corruption detected, restore from backup
# List available backups
ls -lh data/backups/

# Backup current corrupted database (for forensics)
mv data/pricing.db data/pricing.db.corrupted.$(date +%Y%m%d)

# Restore from most recent backup
cp data/backups/pricing_backup_$(date +%Y%m%d -d "yesterday").db data/pricing.db

# 4. Restart service
sudo systemctl start price_monitor.service

# 5. Verify service is running
sudo systemctl status price_monitor.service
tail -f logs/price_monitor.log
```

### Prevention
- Automated backups run daily at 3 AM
- WAL checkpointing prevents partial writes
- Keep 7 days of daily backups

---

## Disk Full

### Symptoms
- Disk usage >85%
- Service logs show "disk full" or "no space left"
- Collection failures

### Recovery Steps

```bash
# 1. Check disk usage
df -h /
du -sh /opt/gpu-pricing-tracker/*

# 2. Quick cleanup: Run backup rotation
python3 scripts/rotate_backups.py
# This should free 60-500MB depending on old backups

# 3. Clean old logs (>7 days)
find logs/ -name "*.log.*" -mtime +7 -delete
find logs/ -name "manual_collection_*.log*" -mtime +30 -delete

# 4. Force WAL checkpoint to shrink WAL file
python3 -c "from core.database import PricingDatabase; db = PricingDatabase(); db.checkpoint_wal(); print('WAL checkpointed')"

# 5. Check if resolved
df -h /

# 6. If still critical (>90%), consider archiving old data
# Backup and archive records older than 90 days
python3 scripts/archive_old_data.py --days 90 --backup
```

### Emergency Actions (>95% Full)
```bash
# Delete HTML coverage reports (if they exist)
rm -rf htmlcov/

# Delete old manual collection logs
rm -f logs/manual_collection_*.log*

# Clean Python cache
find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
find . -name "*.pyc" -delete
```

### Prevention
- Backup rotation runs daily at 3 AM
- Monitor disk space in health checks (alerts at 85%)
- WAL checkpointing keeps WAL <1% of DB size

---

## Service Won't Start

### Symptoms
- `systemctl status price_monitor.service` shows "failed" or "inactive"
- Service restarts immediately after start

### Recovery Steps

```bash
# 1. Check service logs
sudo journalctl -u price_monitor.service -n 50

# 2. Check application logs
tail -100 logs/price_monitor.log

# 3. Test manual collection (most common issue)
source /opt/gpu-pricing-tracker/venv/bin/activate
cd /opt/gpu-pricing-tracker
python3 services/price_monitor.py collect

# 4. Common issues and fixes:

# Issue: Import errors
# Fix: Reinstall dependencies
pip install -r requirements.txt

# Issue: Permission denied on database
# Fix: Check ownership
ls -la data/pricing.db
sudo chown ig88:ig88 data/pricing.db*

# Issue: Port already in use (if using API/dashboard)
# Fix: Find and kill process
netstat -tulpn | grep 8080
kill -9 <PID>

# 5. Restart service after fix
sudo systemctl restart price_monitor.service
```

### If Still Failing
```bash
# Check Python environment
which python3
python3 --version  # Should be 3.9+

# Verify virtual environment
source /opt/gpu-pricing-tracker/venv/bin/activate
pip list | grep -E "(requests|beautifulsoup4|playwright)"

# Check system resources
free -h  # RAM available?
top -b -n 1 | head -20  # CPU usage?
```

---

## Massive Collector Failures

### Symptoms
- >5 collectors failing simultaneously
- Health check reports many red ❌ statuses
- No new records being collected

### Recovery Steps

```bash
# 1. Check network connectivity
ping -c 5 google.com
ping -c 5 aws.amazon.com

# 2. If network is up, test specific collectors
source /opt/gpu-pricing-tracker/venv/bin/activate

# Test AWS (T1 CSP - should always work)
python3 -c "from core.collectors.aws_collector import AWSPricingCollector; c = AWSPricingCollector(); print(f'AWS: {len(c.collect_pricing_data())} records')"

# Test Genesis (web scraper)
python3 -c "from core.collectors.genesis_collector import GenesisCollector; c = GenesisCollector(); print(f'Genesis: {len(c.collect_pricing_data())} records')"

# 3. Review health check for specific errors
python3 scripts/health_check.py --no-email

# 4. Common issues:

# Issue: Rate limiting (429 errors)
# Fix: Wait 1 hour, service will retry with delays

# Issue: Website structure changed
# Fix: Check collector code against live site
# Update selectors/parsing logic as needed

# Issue: API key expired
# Fix: Update auth.md with new API key

# 5. If isolated to specific providers, disable temporarily
# Edit services/price_monitor.py, comment out failing collectors
# Restart: sudo systemctl restart price_monitor.service
```

---

## Complete System Rebuild

### When to Use
- RPi SD card corrupted
- Moving to new hardware
- Complete system failure

### Recovery Steps

```bash
# 1. On old system (if accessible), backup critical data
cd /opt/gpu-pricing-tracker
tar -czf ~/backup_$(date +%Y%m%d_%H%M%S).tar.gz \
    data/pricing.db \
    data/backups/ \
    logs/ \
    config/ \
    auth.md \
    .env

# 2. Transfer backup to new system
# Copy backup_*.tar.gz to new Raspberry Pi

# 3. On new system, set up environment
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-pip python3-venv git sqlite3

# 4. Clone repository
cd /opt/gpu-pricing-tracker
git clone <repository-url> price_tracker
cd price_tracker

# 5. Restore data
tar -xzf ~/backup_*.tar.gz

# 6. Set up Python environment
python3 -m venv /opt/gpu-pricing-tracker/venv
source /opt/gpu-pricing-tracker/venv/bin/activate
pip install -r requirements.txt

# 7. Install system dependencies
playwright install --with-deps chromium  # For OCI collector

# 8. Restore cron jobs
crontab -e
# Add:
# 0 8 * * * /opt/gpu-pricing-tracker/scripts/daily_workflow.sh >> /opt/gpu-pricing-tracker/logs/cron_daily_workflow.log 2>&1
# 0 2 * * 0 /opt/gpu-pricing-tracker/scripts/weekly_validation.sh >> /opt/gpu-pricing-tracker/logs/cron_weekly_validation.log 2>&1
# 0 3 * * * /opt/gpu-pricing-tracker/scripts/daily_wal_checkpoint.sh >> /opt/gpu-pricing-tracker/logs/cron_daily_wal_checkpoint.log 2>&1
# 59 5 * * * sudo systemctl restart price_monitor.service >> /opt/gpu-pricing-tracker/logs/cron_restart.log 2>&1

# 9. Set up systemd service
sudo cp price_monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable price_monitor.service
sudo systemctl start price_monitor.service

# 10. Verify
sudo systemctl status price_monitor.service
tail -f logs/price_monitor.log
```

---

## Network Connectivity Issues

### Symptoms
- All collectors failing
- "Connection refused" or "Timeout" errors
- Ping fails to external hosts

### Recovery Steps

```bash
# 1. Check network interface
ip addr show
ping -c 5 8.8.8.8  # Google DNS

# 2. Restart networking
sudo systemctl restart networking

# 3. Check DNS resolution
nslookup google.com
nslookup aws.amazon.com

# 4. If DNS failing, update /etc/resolv.conf
echo "nameserver 8.8.8.8" | sudo tee /etc/resolv.conf
echo "nameserver 1.1.1.1" | sudo tee -a /etc/resolv.conf

# 5. Restart service after network restored
sudo systemctl restart price_monitor.service
```

---

## WAL File Growth Emergency

### Symptoms
- WAL file >500MB (normally <1MB)
- Disk space rapidly decreasing
- Slow database performance

### Recovery Steps

```bash
# 1. Check current WAL size
ls -lh data/pricing.db*

# 2. Emergency checkpoint (aggressive)
python3 -c "
from core.database import PricingDatabase
db = PricingDatabase()
print('Before:', db.get_database_stats()['wal_size_mb'], 'MB')
db.checkpoint_wal()  # TRUNCATE mode
print('After:', db.get_database_stats()['wal_size_mb'], 'MB')
"

# 3. If still large, force RESTART checkpoint
python3 -c "
import sqlite3
conn = sqlite3.connect('data/pricing.db')
cursor = conn.cursor()
cursor.execute('PRAGMA wal_checkpoint(RESTART)')
print('Checkpoint complete:', cursor.fetchall())
conn.close()
"

# 4. Verify WAL reduced
ls -lh data/pricing.db*

# 5. If WAL still large, rebuild database
# Backup first!
cp data/pricing.db data/pricing.db.backup

# Vacuum to rebuild
python3 -c "
import sqlite3
conn = sqlite3.connect('data/pricing.db')
conn.execute('VACUUM')
conn.close()
print('Database rebuilt')
"
```

### Prevention
- WAL checkpoint runs after each collection
- Daily RESTART checkpoint at 3 AM
- `wal_autocheckpoint=1000` keeps WAL small

---

## Emergency Contacts

**System Owner**: Bryan Craven (admin@example.com)
**Alert Email**: admin@example.com
**Health Check Email**: admin@example.com

## Monitoring

- **Health Checks**: Run automatically after each collection
- **Disk Space**: Monitored in health checks (alert at 85%)
- **Service Status**: Monitored by systemd (auto-restart on failure)
- **Collection Success**: Tracked per provider in health reports

---

## Quick Reference Commands

```bash
# Service management
sudo systemctl status price_monitor.service
sudo systemctl restart price_monitor.service
sudo journalctl -u price_monitor.service -f

# Database operations
python3 -c "from core.database import PricingDatabase; db = PricingDatabase(); print(db.get_database_stats())"
python3 -c "from core.database import PricingDatabase; db = PricingDatabase(); db.checkpoint_wal()"

# Health checks
python3 scripts/health_check.py
python3 scripts/health_check.py --no-email

# Manual collection
source /opt/gpu-pricing-tracker/venv/bin/activate && cd /opt/gpu-pricing-tracker
python3 services/price_monitor.py collect

# Disk cleanup
python3 scripts/rotate_backups.py
find logs/ -name "*.log.*" -mtime +7 -delete

# Check logs
tail -f logs/price_monitor.log
grep ERROR logs/price_monitor.log | tail -20
```

---

**Document Version**: 1.0
**Last Reviewed**: September 30, 2025
