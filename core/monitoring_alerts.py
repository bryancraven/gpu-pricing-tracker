#!/usr/bin/env python3
"""
Monitoring Alert System
Sends notifications for collection failures, data quality issues, and anomalies
"""

import logging
import smtplib
import json
from datetime import datetime, timedelta
try:
    from email.mime.text import MimeText
    from email.mime.multipart import MimeMultipart
except ImportError:
    # Fallback for environments with import issues
    MimeText = None
    MimeMultipart = None
from typing import Dict, List, Any, Optional
import sys
import os

# Add path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.data_quality_monitor import quality_monitor, DataQualityMetrics

class AlertNotifier:
    """Handles sending alert notifications via email"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        
        # Email configuration - use same as main system
        try:
            # (removed: parent repo path no longer needed)
            from email_config import EMAIL_CONFIG
            self.email_config = EMAIL_CONFIG
        except ImportError:
            self.logger.warning("Email configuration not available, notifications disabled")
            self.email_config = None
    
    def send_alert_email(self, subject: str, body: str, severity: str = 'warning'):
        """Send alert email notification"""
        if not self.email_config:
            self.logger.warning("Email not configured, cannot send alert")
            return False
        
        if MimeText is None or MimeMultipart is None:
            self.logger.warning("Email MIME modules not available, cannot send alert")
            return False
        
        try:
            # Create message
            msg = MimeMultipart()
            msg['From'] = self.email_config['smtp_user']
            msg['To'] = self.email_config['alert_recipient']  # Should be configured recipients
            msg['Subject'] = f"[GPU Tracker {severity.upper()}] {subject}"
            
            # Add body
            html_body = f"""
            <html>
            <body>
                <h2>GPU Pricing Tracker Alert</h2>
                <p><strong>Severity:</strong> {severity.upper()}</p>
                <p><strong>Time:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <hr>
                <div>{body}</div>
                <hr>
                <p><em>This alert was generated automatically by the GPU Pricing Tracker monitoring system.</em></p>
            </body>
            </html>
            """
            
            msg.attach(MimeText(html_body, 'html'))
            
            # Send email
            with smtplib.SMTP(self.email_config['smtp_server'], self.email_config['smtp_port']) as server:
                server.starttls()
                server.login(self.email_config['smtp_user'], self.email_config['smtp_password'])
                server.send_message(msg)
            
            self.logger.info(f"Alert email sent: {subject}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to send alert email: {e}")
            return False

class MonitoringAlertsSystem:
    """Main monitoring and alerting system"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.notifier = AlertNotifier()
        
        # Alert thresholds
        self.thresholds = {
            'validation_pass_rate_critical': 0.6,  # 60%
            'validation_pass_rate_warning': 0.8,   # 80%
            'quality_score_critical': 60,          # 60/100
            'quality_score_warning': 80,           # 80/100
            'consecutive_failures_critical': 5,     # 5 failures
            'consecutive_failures_warning': 3,      # 3 failures
            'min_daily_records': 100,              # Minimum records per day
            'max_alert_frequency': 3600,           # 1 hour between same alerts
        }
        
        # Track last alert times to prevent spam
        self.last_alerts = {}
    
    def check_system_health(self) -> Dict[str, Any]:
        """Comprehensive system health check"""
        health_report = {
            'timestamp': datetime.now().isoformat(),
            'overall_status': 'healthy',
            'checks': {},
            'alerts_sent': [],
            'recommendations': []
        }
        
        try:
            # Get quality metrics
            metrics = quality_monitor.get_overall_quality_metrics(days=1)
            
            # Check validation pass rate
            validation_check = self._check_validation_pass_rate(metrics)
            health_report['checks']['validation'] = validation_check
            
            # Check provider health
            provider_check = self._check_provider_health(metrics)
            health_report['checks']['providers'] = provider_check
            
            # Check data volume
            volume_check = self._check_data_volume(metrics)
            health_report['checks']['data_volume'] = volume_check
            
            # Check critical issues
            critical_check = self._check_critical_issues(metrics)
            health_report['checks']['critical_issues'] = critical_check
            
            # Determine overall status
            all_checks = [validation_check, provider_check, volume_check, critical_check]
            if any(check['status'] == 'critical' for check in all_checks):
                health_report['overall_status'] = 'critical'
            elif any(check['status'] == 'warning' for check in all_checks):
                health_report['overall_status'] = 'warning'
            
            # Send alerts if needed
            for check in all_checks:
                if check.get('alert_needed') and check.get('alert_message'):
                    alert_sent = self._send_alert_if_needed(
                        check['alert_type'],
                        check['alert_message'],
                        check['status']
                    )
                    if alert_sent:
                        health_report['alerts_sent'].append({
                            'type': check['alert_type'],
                            'severity': check['status'],
                            'message': check['alert_message']
                        })
            
            # Generate recommendations
            health_report['recommendations'] = self._generate_health_recommendations(metrics)
            
        except Exception as e:
            self.logger.error(f"Error during health check: {e}")
            health_report['overall_status'] = 'error'
            health_report['checks']['system_error'] = {
                'status': 'critical',
                'message': f"Health check failed: {str(e)}"
            }
        
        return health_report
    
    def _check_validation_pass_rate(self, metrics: DataQualityMetrics) -> Dict[str, Any]:
        """Check validation pass rate against thresholds"""
        pass_rate = metrics.validation_pass_rate
        
        if pass_rate < self.thresholds['validation_pass_rate_critical']:
            return {
                'status': 'critical',
                'value': pass_rate,
                'threshold': self.thresholds['validation_pass_rate_critical'],
                'message': f"Critical: Validation pass rate {pass_rate:.1%} below {self.thresholds['validation_pass_rate_critical']:.1%}",
                'alert_needed': True,
                'alert_type': 'validation_critical',
                'alert_message': f"CRITICAL: Data validation pass rate has dropped to {pass_rate:.1%}. Immediate attention required."
            }
        elif pass_rate < self.thresholds['validation_pass_rate_warning']:
            return {
                'status': 'warning',
                'value': pass_rate,
                'threshold': self.thresholds['validation_pass_rate_warning'],
                'message': f"Warning: Validation pass rate {pass_rate:.1%} below {self.thresholds['validation_pass_rate_warning']:.1%}",
                'alert_needed': True,
                'alert_type': 'validation_warning',
                'alert_message': f"WARNING: Data validation pass rate has dropped to {pass_rate:.1%}. Please investigate data quality issues."
            }
        else:
            return {
                'status': 'healthy',
                'value': pass_rate,
                'message': f"Validation pass rate {pass_rate:.1%} is healthy"
            }
    
    def _check_provider_health(self, metrics: DataQualityMetrics) -> Dict[str, Any]:
        """Check provider health status"""
        critical_providers = [p for p in metrics.provider_health if p.status == 'critical']
        warning_providers = [p for p in metrics.provider_health if p.status == 'warning']
        failing_providers = [p for p in metrics.provider_health if p.consecutive_failures >= self.thresholds['consecutive_failures_critical']]
        
        if critical_providers:
            provider_names = [p.provider_name for p in critical_providers]
            return {
                'status': 'critical',
                'critical_providers': provider_names,
                'message': f"Critical: {len(critical_providers)} providers in critical state: {', '.join(provider_names)}",
                'alert_needed': True,
                'alert_type': 'provider_critical',
                'alert_message': f"CRITICAL: Providers in critical state: {', '.join(provider_names)}. Data collection severely impacted."
            }
        elif failing_providers:
            provider_names = [p.provider_name for p in failing_providers]
            return {
                'status': 'warning',
                'failing_providers': provider_names,
                'message': f"Warning: {len(failing_providers)} providers with excessive failures: {', '.join(provider_names)}",
                'alert_needed': True,
                'alert_type': 'provider_failures',
                'alert_message': f"WARNING: Providers experiencing consecutive failures: {', '.join(provider_names)}. Collection reliability affected."
            }
        elif warning_providers:
            return {
                'status': 'warning',
                'warning_providers': [p.provider_name for p in warning_providers],
                'message': f"Warning: {len(warning_providers)} providers in warning state"
            }
        else:
            return {
                'status': 'healthy',
                'message': f"All {len(metrics.provider_health)} providers are healthy"
            }
    
    def _check_data_volume(self, metrics: DataQualityMetrics) -> Dict[str, Any]:
        """Check daily data collection volume"""
        daily_records = metrics.total_records
        
        if daily_records < self.thresholds['min_daily_records']:
            return {
                'status': 'warning',
                'value': daily_records,
                'threshold': self.thresholds['min_daily_records'],
                'message': f"Warning: Low data volume - {daily_records} records today (expected: {self.thresholds['min_daily_records']}+)",
                'alert_needed': True,
                'alert_type': 'low_volume',
                'alert_message': f"WARNING: Low data collection volume detected. Only {daily_records} records collected today (expected: {self.thresholds['min_daily_records']}+)."
            }
        else:
            return {
                'status': 'healthy',
                'value': daily_records,
                'message': f"Data volume healthy: {daily_records} records today"
            }
    
    def _check_critical_issues(self, metrics: DataQualityMetrics) -> Dict[str, Any]:
        """Check for critical issues in the system"""
        critical_issues = metrics.critical_issues
        
        if critical_issues:
            return {
                'status': 'critical',
                'issues': critical_issues,
                'message': f"Critical: {len(critical_issues)} critical issues detected",
                'alert_needed': True,
                'alert_type': 'critical_issues',
                'alert_message': f"CRITICAL: {len(critical_issues)} critical issues detected:\n" + "\n".join(f"• {issue}" for issue in critical_issues[:5])
            }
        else:
            return {
                'status': 'healthy',
                'message': "No critical issues detected"
            }
    
    def _send_alert_if_needed(self, alert_type: str, message: str, severity: str) -> bool:
        """Send alert if enough time has passed since last alert of this type"""
        now = datetime.now()
        last_alert_time = self.last_alerts.get(alert_type)
        
        if last_alert_time:
            time_since_last = (now - last_alert_time).total_seconds()
            if time_since_last < self.thresholds['max_alert_frequency']:
                self.logger.info(f"Skipping {alert_type} alert - sent {time_since_last:.0f}s ago")
                return False
        
        # Send the alert
        success = self.notifier.send_alert_email(
            subject=f"System Health Alert - {alert_type.replace('_', ' ').title()}",
            body=message,
            severity=severity
        )
        
        if success:
            self.last_alerts[alert_type] = now
        
        return success
    
    def _generate_health_recommendations(self, metrics: DataQualityMetrics) -> List[str]:
        """Generate actionable recommendations based on metrics"""
        recommendations = []
        
        # Validation issues
        if metrics.validation_pass_rate < 0.8:
            recommendations.append("Review and fix data validation failures - check logs for common error patterns")
        
        # Provider issues
        critical_providers = [p for p in metrics.provider_health if p.status == 'critical']
        if critical_providers:
            recommendations.append(f"Investigate critical provider issues: {', '.join(p.provider_name for p in critical_providers)}")
        
        # Low volume
        if metrics.total_records < 100:
            recommendations.append("Increase data collection frequency or add additional data sources")
        
        # High alert count
        if metrics.alerts_count > 10:
            recommendations.append("Review and resolve active quality alerts to improve system stability")
        
        # Low confidence
        if metrics.average_confidence < 0.7:
            recommendations.append("Improve data validation rules and quality checks to increase confidence scores")
        
        if not recommendations:
            recommendations.append("System operating within normal parameters - continue monitoring")
        
        return recommendations
    
    def run_scheduled_health_check(self):
        """Run a scheduled health check and log results"""
        self.logger.info("Starting scheduled system health check")
        
        health_report = self.check_system_health()
        
        # Log results
        self.logger.info(f"Health check completed - Status: {health_report['overall_status']}")
        
        for check_name, check_result in health_report['checks'].items():
            self.logger.info(f"{check_name}: {check_result['status']} - {check_result['message']}")
        
        if health_report['alerts_sent']:
            self.logger.warning(f"Sent {len(health_report['alerts_sent'])} alerts during health check")
        
        # Store health check results
        self._store_health_check_results(health_report)
        
        return health_report
    
    def _store_health_check_results(self, health_report: Dict[str, Any]):
        """Store health check results for historical tracking"""
        try:
            # Store in quality alerts table for tracking
            quality_monitor.create_quality_alert(
                alert_type='health_check',
                severity=health_report['overall_status'],
                message=f"Scheduled health check: {health_report['overall_status']}",
                details={
                    'checks': health_report['checks'],
                    'recommendations': health_report['recommendations'],
                    'alerts_sent_count': len(health_report['alerts_sent'])
                }
            )
        except Exception as e:
            self.logger.error(f"Failed to store health check results: {e}")
    
    def send_daily_health_summary(self):
        """Send a daily health summary email"""
        try:
            # Get comprehensive metrics for the last 24 hours
            metrics = quality_monitor.get_overall_quality_metrics(days=1)
            report = quality_monitor.generate_quality_report(days=1)
            
            # Create summary email
            subject = f"Daily GPU Tracker Health Summary - {datetime.now().strftime('%Y-%m-%d')}"
            
            body = f"""
            <h2>Daily System Health Summary</h2>
            <p><strong>Date:</strong> {datetime.now().strftime('%Y-%m-%d')}</p>
            
            <h3>Key Metrics</h3>
            <ul>
                <li><strong>Overall Health:</strong> {report['executive_summary']['overall_health']}</li>
                <li><strong>Total Records:</strong> {metrics.total_records}</li>
                <li><strong>Validation Pass Rate:</strong> {metrics.validation_pass_rate:.1%}</li>
                <li><strong>Average Confidence:</strong> {metrics.average_confidence:.1%}</li>
                <li><strong>Active Alerts:</strong> {metrics.alerts_count}</li>
            </ul>
            
            <h3>Provider Status</h3>
            <ul>
            """
            
            for provider in metrics.provider_health:
                status_emoji = "✅" if provider.status == "healthy" else "⚠️" if provider.status == "warning" else "❌"
                body += f"<li>{status_emoji} <strong>{provider.provider_name}:</strong> {provider.status} (Quality: {provider.data_quality_score:.1f}/100)</li>"
            
            body += "</ul>"
            
            if report['recommendations']:
                body += "<h3>Recommendations</h3><ul>"
                for rec in report['recommendations']:
                    body += f"<li>{rec}</li>"
                body += "</ul>"
            
            if metrics.critical_issues:
                body += "<h3>Critical Issues</h3><ul>"
                for issue in metrics.critical_issues:
                    body += f"<li>❌ {issue}</li>"
                body += "</ul>"
            
            body += """
            <hr>
            <p><em>This is an automated daily summary from the GPU Pricing Tracker system.</em></p>
            <p>Dashboard: <a href="http://localhost:8080/quality">Quality Dashboard</a></p>
            """
            
            # Send summary (use info severity for daily summaries)
            self.notifier.send_alert_email(subject, body, severity='info')
            
        except Exception as e:
            self.logger.error(f"Failed to send daily health summary: {e}")
    
    def send_weekly_health_report(self):
        """Send a comprehensive weekly health report"""
        try:
            # Get comprehensive metrics for the last 7 days
            report = quality_monitor.generate_quality_report(days=7)
            
            subject = f"Weekly GPU Tracker Health Report - Week of {datetime.now().strftime('%Y-%m-%d')}"
            
            body = f"""
            <h2>Weekly System Health Report</h2>
            <p><strong>Report Period:</strong> {(datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')} to {datetime.now().strftime('%Y-%m-%d')}</p>
            
            <h3>Executive Summary</h3>
            <ul>
                <li><strong>Overall Health:</strong> {report['executive_summary']['overall_health']}</li>
                <li><strong>Total Records (7 days):</strong> {report['executive_summary']['total_records']}</li>
                <li><strong>Validation Pass Rate:</strong> {report['executive_summary']['validation_pass_rate']}</li>
                <li><strong>Active Alerts:</strong> {report['executive_summary']['active_alerts']}</li>
                <li><strong>Critical Issues:</strong> {report['executive_summary']['critical_issues_count']}</li>
            </ul>
            
            <h3>Provider Performance</h3>
            <table border="1" style="border-collapse: collapse; width: 100%;">
                <tr>
                    <th>Provider</th>
                    <th>Status</th>
                    <th>Quality Score</th>
                    <th>Success Rate</th>
                    <th>Records</th>
                </tr>
            """
            
            for provider in report['provider_health']:
                body += f"""
                <tr>
                    <td>{provider['provider_name']}</td>
                    <td>{provider['status']}</td>
                    <td>{provider['data_quality_score']:.1f}/100</td>
                    <td>{provider['collection_success_rate']*100:.1f}%</td>
                    <td>{provider['total_records_today']}</td>
                </tr>
                """
            
            body += "</table>"
            
            if report['recommendations']:
                body += "<h3>Action Items</h3><ol>"
                for rec in report['recommendations']:
                    body += f"<li>{rec}</li>"
                body += "</ol>"
            
            body += """
            <hr>
            <p><em>This is an automated weekly report from the GPU Pricing Tracker system.</em></p>
            <p>Dashboard: <a href="http://localhost:8080/quality">Quality Dashboard</a></p>
            """
            
            self.notifier.send_alert_email(subject, body, severity='info')
            
        except Exception as e:
            self.logger.error(f"Failed to send weekly health report: {e}")
    
    def run_continuous_monitoring(self, check_interval_minutes: int = 15):
        """Run continuous monitoring with regular health checks"""
        import time
        import threading
        
        def monitoring_loop():
            while True:
                try:
                    self.logger.info("Running scheduled health check")
                    health_report = self.run_scheduled_health_check()
                    
                    # Check if we need to send any immediate alerts
                    if health_report['overall_status'] == 'critical':
                        self.logger.critical("System in critical state - sending immediate alert")
                        critical_issues = [check['message'] for check in health_report['checks'].values() 
                                         if check.get('status') == 'critical']
                        
                        if critical_issues:
                            self._send_alert_if_needed(
                                'system_critical',
                                f"CRITICAL SYSTEM ALERT: {'; '.join(critical_issues[:3])}",
                                'critical'
                            )
                    
                    # Wait for next check
                    time.sleep(check_interval_minutes * 60)
                    
                except Exception as e:
                    self.logger.error(f"Error in monitoring loop: {e}")
                    time.sleep(60)  # Wait 1 minute before retrying
        
        # Start monitoring in background thread
        monitoring_thread = threading.Thread(target=monitoring_loop, daemon=True)
        monitoring_thread.start()
        self.logger.info(f"Started continuous monitoring with {check_interval_minutes}-minute intervals")
        
        return monitoring_thread
    
    def check_extreme_price_anomalies(self):
        """Check for extreme price anomalies and send alerts"""
        try:
            from .realtime_validator import validator
            extreme_alerts = validator.get_extreme_price_alerts(hours=1)
            
            if len(extreme_alerts) >= 3:  # 3 or more extreme alerts in 1 hour
                alert_message = f"Multiple extreme price changes detected: {len(extreme_alerts)} alerts in the last hour"
                for alert in extreme_alerts[:3]:  # Include details for first 3
                    alert_message += f"\n• {alert['provider']}:{alert['instance_type']} - {alert['percent_change']:.1f}%"
                
                if len(extreme_alerts) > 3:
                    alert_message += f"\n...and {len(extreme_alerts) - 3} more"
                
                self._send_alert_if_needed(
                    'extreme_price_anomalies',
                    alert_message,
                    'warning'
                )
                
        except Exception as e:
            self.logger.error(f"Error checking extreme price anomalies: {e}")
    
    def check_provider_collection_health(self):
        """Check provider collection health and send alerts for failures"""
        try:
            # Get provider health metrics
            from .data_quality_monitor import quality_monitor
            metrics = quality_monitor.get_overall_quality_metrics(days=1)
            
            # Check for providers with consecutive failures
            failing_providers = []
            critical_providers = []
            
            for provider in metrics.provider_health:
                if provider.consecutive_failures >= 5:
                    critical_providers.append(provider)
                elif provider.consecutive_failures >= 3:
                    failing_providers.append(provider)
            
            # Send alerts for critical providers
            if critical_providers:
                provider_names = [p.provider_name for p in critical_providers]
                self._send_alert_if_needed(
                    'provider_collection_critical',
                    f"CRITICAL: Providers with 5+ consecutive failures: {', '.join(provider_names)}",
                    'critical'
                )
            
            # Send alerts for failing providers
            if failing_providers:
                provider_names = [p.provider_name for p in failing_providers]
                self._send_alert_if_needed(
                    'provider_collection_warning',
                    f"WARNING: Providers with 3+ consecutive failures: {', '.join(provider_names)}",
                    'warning'
                )
                
        except Exception as e:
            self.logger.error(f"Error checking provider collection health: {e}")
    
    def check_data_quality_degradation(self):
        """Check for data quality degradation and send alerts"""
        try:
            from .data_quality_monitor import quality_monitor
            metrics = quality_monitor.get_overall_quality_metrics(days=1)
            
            # Check validation pass rate
            if metrics.validation_pass_rate < 0.6:  # Below 60%
                self._send_alert_if_needed(
                    'validation_critical',
                    f"CRITICAL: Validation pass rate dropped to {metrics.validation_pass_rate:.1%}",
                    'critical'
                )
            elif metrics.validation_pass_rate < 0.8:  # Below 80%
                self._send_alert_if_needed(
                    'validation_warning',
                    f"WARNING: Validation pass rate at {metrics.validation_pass_rate:.1%}",
                    'warning'
                )
            
            # Check average confidence
            if metrics.average_confidence < 0.5:  # Below 50%
                self._send_alert_if_needed(
                    'confidence_critical',
                    f"CRITICAL: Average validation confidence dropped to {metrics.average_confidence:.1%}",
                    'critical'
                )
            elif metrics.average_confidence < 0.7:  # Below 70%
                self._send_alert_if_needed(
                    'confidence_warning',
                    f"WARNING: Average validation confidence at {metrics.average_confidence:.1%}",
                    'warning'
                )
            
            # Check total records
            if metrics.total_records < 50:  # Very low
                self._send_alert_if_needed(
                    'volume_critical',
                    f"CRITICAL: Very low data volume - only {metrics.total_records} records today",
                    'critical'
                )
            elif metrics.total_records < 100:  # Low
                self._send_alert_if_needed(
                    'volume_warning',
                    f"WARNING: Low data volume - {metrics.total_records} records today",
                    'warning'
                )
                
        except Exception as e:
            self.logger.error(f"Error checking data quality degradation: {e}")
    
    def run_all_health_checks(self):
        """Run all health checks and return comprehensive status"""
        self.logger.info("Running comprehensive health checks")
        
        try:
            # Run main health check
            health_report = self.check_system_health()
            
            # Run additional specific checks
            self.check_extreme_price_anomalies()
            self.check_provider_collection_health()
            self.check_data_quality_degradation()
            
            # Update alert counts
            from .data_quality_monitor import quality_monitor
            quality_monitor.check_quality_thresholds()
            
            self.logger.info(f"Health checks completed - System status: {health_report['overall_status']}")
            return health_report
            
        except Exception as e:
            self.logger.error(f"Error running comprehensive health checks: {e}")
            return {
                'overall_status': 'error',
                'timestamp': datetime.now().isoformat(),
                'error': str(e)
            }

# Global monitoring system instance
monitoring_system = MonitoringAlertsSystem()