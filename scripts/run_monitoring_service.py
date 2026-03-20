#!/usr/bin/env python3
"""
Monitoring Service for GPU Pricing Tracker
Runs continuous monitoring, health checks, and alerting
"""

import os
import sys
import logging
import time
import signal
from datetime import datetime, timedelta

# Add path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.monitoring_alerts import monitoring_system
from core.data_quality_monitor import quality_monitor

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'monitoring_service.log')),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

class MonitoringService:
    """Main monitoring service orchestrator"""
    
    def __init__(self):
        self.running = False
        self.monitoring_thread = None
        self.last_daily_summary = None
        self.last_weekly_report = None
        
    def start(self):
        """Start the monitoring service"""
        logger.info("Starting GPU Pricing Tracker Monitoring Service")
        
        # Set up signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        self.running = True
        
        try:
            # Initialize monitoring
            logger.info("Initializing monitoring systems...")
            
            # Run initial health check
            initial_health = monitoring_system.run_all_health_checks()
            logger.info(f"Initial system health: {initial_health['overall_status']}")
            
            # Start continuous monitoring (every 15 minutes)
            self.monitoring_thread = monitoring_system.run_continuous_monitoring(check_interval_minutes=15)
            
            # Main service loop
            self._run_service_loop()
            
        except KeyboardInterrupt:
            logger.info("Received keyboard interrupt")
        except Exception as e:
            logger.error(f"Error in monitoring service: {e}")
        finally:
            self._shutdown()
    
    def _run_service_loop(self):
        """Main service loop for scheduled tasks"""
        logger.info("Starting service loop...")
        
        while self.running:
            try:
                current_time = datetime.now()
                
                # Check if we need to send daily summary (at 8:00 AM)
                if (current_time.hour == 8 and current_time.minute < 15 and 
                    (self.last_daily_summary is None or 
                     self.last_daily_summary.date() < current_time.date())):
                    
                    logger.info("Sending daily health summary")
                    monitoring_system.send_daily_health_summary()
                    self.last_daily_summary = current_time
                
                # Check if we need to send weekly report (Mondays at 9:00 AM)
                if (current_time.weekday() == 0 and current_time.hour == 9 and current_time.minute < 15 and
                    (self.last_weekly_report is None or 
                     (current_time - self.last_weekly_report).days >= 7)):
                    
                    logger.info("Sending weekly health report")
                    monitoring_system.send_weekly_health_report()
                    self.last_weekly_report = current_time
                
                # Run quality threshold checks every hour
                if current_time.minute < 5:  # First 5 minutes of each hour
                    logger.info("Running hourly quality threshold checks")
                    quality_monitor.check_quality_thresholds()
                
                # Sleep for 5 minutes before next check
                if self.running:
                    time.sleep(300)  # 5 minutes
                
            except Exception as e:
                logger.error(f"Error in service loop: {e}")
                time.sleep(60)  # Wait 1 minute before retrying
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals"""
        logger.info(f"Received signal {signum}, initiating shutdown...")
        self.running = False
    
    def _shutdown(self):
        """Shutdown the monitoring service"""
        logger.info("Shutting down monitoring service...")
        self.running = False
        
        # The monitoring thread is daemon, so it will stop automatically
        logger.info("Monitoring service stopped")

def main():
    """Main entry point"""
    logger.info("GPU Pricing Tracker Monitoring Service")
    logger.info("=" * 50)
    
    service = MonitoringService()
    
    try:
        service.start()
    except Exception as e:
        logger.error(f"Failed to start monitoring service: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()