#!/usr/bin/env python3
"""
Alert Analysis Script for GPU Pricing Tracker
Can be run standalone or integrated with the main service
"""

import sys
import os
import logging
from datetime import datetime

# Add parent directories to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from core.processors.alert_manager import AlertManager

def setup_logging():
    """Setup logging configuration"""
    log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
    os.makedirs(log_dir, exist_ok=True)
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(f"{log_dir}/alerts.log"),
            logging.StreamHandler()
        ]
    )

def main():
    """Main alert analysis function"""
    setup_logging()
    logger = logging.getLogger(__name__)
    
    logger.info("Starting GPU pricing alert analysis")
    
    try:
        # Initialize alert manager
        alert_manager = AlertManager()
        
        # Process all alerts
        results = alert_manager.process_all_alerts()
        
        # Log results
        logger.info(f"Alert analysis complete:")
        logger.info(f"  Total alerts: {results['total_alerts']}")
        logger.info(f"  Price change alerts: {results['price_change_alerts']} (disabled)")
        logger.info(f"  Arbitrage alerts: {results['arbitrage_alerts']} (disabled)")
        logger.info(f"  New instance alerts: {results['new_instance_alerts']}")
        logger.info(f"  New region alerts: {results.get('new_region_alerts', 0)}")
        logger.info(f"  Saved to database: {results['saved_to_db']}")
        logger.info(f"  Email sent: {results['email_sent']}")
        logger.info(f"  Email-worthy alerts: {results.get('email_worthy_alerts', 0)}")
        
        # Print summary for cron output
        print(f"Alert analysis complete: {results['total_alerts']} total alerts, "
              f"{results.get('email_worthy_alerts', 0)} email-worthy, "
              f"email {'sent' if results['email_sent'] else 'not sent'}")
        
        return 0
        
    except Exception as e:
        logger.error(f"Alert analysis failed: {e}", exc_info=True)
        print(f"ERROR: Alert analysis failed: {e}")
        return 1

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)