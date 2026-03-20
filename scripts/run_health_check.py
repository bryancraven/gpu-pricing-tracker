#!/usr/bin/env python3
"""
Run system health check and send alerts if needed
Can be run manually or scheduled via cron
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
    """Setup logging for health check"""
    log_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'health_check.log')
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
    """Main health check function"""
    setup_logging()
    logger = logging.getLogger(__name__)
    
    logger.info("Starting system health check")
    
    try:
        # Run comprehensive health check
        health_report = monitoring_system.run_scheduled_health_check()
        
        # Print summary
        print(f"\n=== System Health Check Summary ===")
        print(f"Timestamp: {health_report['timestamp']}")
        print(f"Overall Status: {health_report['overall_status'].upper()}")
        
        print("\nCheck Results:")
        for check_name, result in health_report['checks'].items():
            status_icon = "✅" if result['status'] == 'healthy' else "⚠️" if result['status'] == 'warning' else "❌"
            print(f"  {status_icon} {check_name}: {result['message']}")
        
        if health_report['alerts_sent']:
            print(f"\nAlerts Sent: {len(health_report['alerts_sent'])}")
            for alert in health_report['alerts_sent']:
                print(f"  - {alert['severity'].upper()}: {alert['type']}")
        else:
            print("\nNo alerts sent")
        
        if health_report['recommendations']:
            print("\nRecommendations:")
            for i, rec in enumerate(health_report['recommendations'], 1):
                print(f"  {i}. {rec}")
        
        print("\n" + "="*50)
        
        # Return appropriate exit code
        if health_report['overall_status'] == 'critical':
            logger.error("System health check completed with CRITICAL status")
            return 2
        elif health_report['overall_status'] == 'warning':
            logger.warning("System health check completed with WARNING status")
            return 1
        else:
            logger.info("System health check completed successfully")
            return 0
            
    except Exception as e:
        logger.error(f"Health check failed with error: {e}")
        print(f"❌ Health check failed: {e}")
        return 3

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)