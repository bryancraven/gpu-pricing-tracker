#!/usr/bin/env python3
"""
Send weekly health report email
Intended to be run once per week via cron
"""

import sys
import os
import logging
from datetime import datetime

# Add paths
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from core.monitoring_alerts import monitoring_system

def setup_logging():
    """Setup logging for weekly report"""
    log_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'weekly_report.log')
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_path),
            logging.StreamHandler()
        ]
    )

def main():
    """Main weekly report function"""
    setup_logging()
    logger = logging.getLogger(__name__)
    
    logger.info("Sending weekly health report")
    
    try:
        monitoring_system.send_weekly_health_report()
        logger.info("Weekly health report sent successfully")
        print("✅ Weekly health report sent successfully")
        return 0
        
    except Exception as e:
        logger.error(f"Failed to send weekly report: {e}")
        print(f"❌ Failed to send weekly report: {e}")
        return 1

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)