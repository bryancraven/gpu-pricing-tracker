#!/usr/bin/env python3
"""
Proactive Alert System (Phase 6.2)
Monitors collector health in real-time and sends alerts for critical issues
"""

import logging
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Any, Optional
import os
import sys

# Add parent directory for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from dotenv import load_dotenv
load_dotenv()

_gmail_address = os.environ.get("GMAIL_ADDRESS", "")
_app_pw = os.environ.get("GMAIL_APP_PASSWORD", "")
if _gmail_address and _app_pw:
    EMAIL_CONFIG = {
        'smtp_server': 'smtp.gmail.com',
        'smtp_port': 587,
        'username': _gmail_address,
        'password': _app_pw,
        'from': _gmail_address
    }
else:
    EMAIL_CONFIG = None

logger = logging.getLogger(__name__)

class ProactiveAlertManager:
    """
    Manages proactive alerts for collector failures and performance degradation
    """

    def __init__(self, db):
        """
        Initialize proactive alert manager

        Args:
            db: PricingDatabase instance
        """
        self.db = db
        _recipients = os.environ.get("EMAIL_RECIPIENTS", "")
        self.recipient = _recipients.split(",")[0].strip() if _recipients else ""
        self.alert_cooldowns = {}  # Track last alert time per type to prevent spam
        self.cooldown_hours = 12  # Minimum hours between same alert type

        # Alert thresholds
        self.consecutive_failure_threshold = 3
        self.response_time_multiplier = 2.0  # Alert if >2x baseline
        self.validation_confidence_threshold = 70.0
        self.disk_space_threshold = 85.0  # Percent

    def check_all_alerts(self) -> List[Dict[str, Any]]:
        """
        Check all proactive alert conditions

        Returns:
            List of triggered alerts
        """
        alerts = []

        # Check for consecutive collector failures
        alerts.extend(self._check_consecutive_failures())

        # Check for performance degradation
        alerts.extend(self._check_performance_degradation())

        # Check for validation issues
        alerts.extend(self._check_validation_degradation())

        # Check disk space
        disk_alert = self._check_disk_space()
        if disk_alert:
            alerts.append(disk_alert)

        return alerts

    def _check_consecutive_failures(self) -> List[Dict[str, Any]]:
        """Check for collectors with consecutive failures"""
        alerts = []

        try:
            # Get all providers
            providers = self.db.get_all_provider_names()

            for provider in providers:
                failures = self.db.get_consecutive_failures(provider, limit=5)

                if failures >= self.consecutive_failure_threshold:
                    # Check cooldown
                    alert_key = f"consecutive_failure_{provider}"
                    if not self._is_in_cooldown(alert_key):
                        alerts.append({
                            'type': 'consecutive_failure',
                            'provider': provider,
                            'severity': 'critical',
                            'message': f"{provider} has failed {failures} consecutive times",
                            'failure_count': failures,
                            'recommendation': f"Check {provider} collector logs for errors"
                        })
                        self._set_cooldown(alert_key)

        except Exception as e:
            logger.error(f"Error checking consecutive failures: {e}")

        return alerts

    def _check_performance_degradation(self) -> List[Dict[str, Any]]:
        """Check for collectors with degraded response times"""
        alerts = []

        try:
            reliability = self.db.get_collector_reliability()

            for collector in reliability:
                provider = collector['provider']
                avg_time = collector.get('avg_response_time_seconds', 0)

                # Get recent response time (last 3 days)
                recent_metrics = self.db.get_collector_metrics(provider, days=3)
                if not recent_metrics:
                    continue

                recent_times = [m['response_time_seconds'] for m in recent_metrics
                               if m['response_time_seconds']]
                if not recent_times:
                    continue

                recent_avg = sum(recent_times) / len(recent_times)

                # Alert if recent performance is >2x baseline
                if avg_time > 0 and recent_avg > (avg_time * self.response_time_multiplier):
                    alert_key = f"performance_degradation_{provider}"
                    if not self._is_in_cooldown(alert_key):
                        alerts.append({
                            'type': 'performance_degradation',
                            'provider': provider,
                            'severity': 'warning',
                            'message': f"{provider} response time degraded: {recent_avg:.1f}s vs baseline {avg_time:.1f}s",
                            'baseline_seconds': avg_time,
                            'current_seconds': recent_avg,
                            'degradation_percent': int((recent_avg / avg_time - 1) * 100),
                            'recommendation': f"Investigate {provider} for rate limiting or network issues"
                        })
                        self._set_cooldown(alert_key)

        except Exception as e:
            logger.error(f"Error checking performance degradation: {e}")

        return alerts

    def _check_validation_degradation(self) -> List[Dict[str, Any]]:
        """Check for collectors with low validation confidence"""
        alerts = []

        try:
            # Get metrics for last 3 days
            recent_metrics = self.db.get_collector_metrics(days=3)

            # Group by provider and check average validation confidence
            provider_confidence = {}
            for metric in recent_metrics:
                provider = metric['provider']
                confidence = metric.get('validation_confidence')

                if confidence is not None:
                    if provider not in provider_confidence:
                        provider_confidence[provider] = []
                    provider_confidence[provider].append(confidence)

            # Check for low confidence
            for provider, confidences in provider_confidence.items():
                if len(confidences) < 3:  # Need at least 3 data points
                    continue

                avg_confidence = sum(confidences) / len(confidences)

                if avg_confidence < self.validation_confidence_threshold:
                    alert_key = f"validation_degradation_{provider}"
                    if not self._is_in_cooldown(alert_key):
                        alerts.append({
                            'type': 'validation_degradation',
                            'provider': provider,
                            'severity': 'warning',
                            'message': f"{provider} validation confidence low: {avg_confidence:.1f}%",
                            'confidence_percent': avg_confidence,
                            'threshold_percent': self.validation_confidence_threshold,
                            'recommendation': f"Review {provider} data quality and validation rules"
                        })
                        self._set_cooldown(alert_key)

        except Exception as e:
            logger.error(f"Error checking validation degradation: {e}")

        return alerts

    def _check_disk_space(self) -> Optional[Dict[str, Any]]:
        """Check disk space usage"""
        try:
            import shutil

            data_path = os.path.join(os.path.dirname(self.db.db_path), '..')
            disk_usage = shutil.disk_usage(data_path)

            percent_used = (disk_usage.used / disk_usage.total) * 100

            if percent_used > self.disk_space_threshold:
                alert_key = "disk_space_critical"
                if not self._is_in_cooldown(alert_key):
                    self._set_cooldown(alert_key)
                    return {
                        'type': 'disk_space',
                        'severity': 'critical',
                        'message': f"Disk space usage critical: {percent_used:.1f}%",
                        'percent_used': percent_used,
                        'free_gb': disk_usage.free / (1024**3),
                        'total_gb': disk_usage.total / (1024**3),
                        'recommendation': "Run cleanup scripts or archive old data"
                    }

        except Exception as e:
            logger.error(f"Error checking disk space: {e}")

        return None

    def _is_in_cooldown(self, alert_key: str) -> bool:
        """Check if alert type is in cooldown period"""
        if alert_key not in self.alert_cooldowns:
            return False

        last_alert_time = self.alert_cooldowns[alert_key]
        cooldown_until = last_alert_time + timedelta(hours=self.cooldown_hours)

        return datetime.now() < cooldown_until

    def _set_cooldown(self, alert_key: str):
        """Set cooldown for alert type"""
        self.alert_cooldowns[alert_key] = datetime.now()

    def send_alert_email(self, alerts: List[Dict[str, Any]]) -> bool:
        """
        Send proactive alert email

        Args:
            alerts: List of alert dictionaries

        Returns:
            True if email sent successfully
        """
        if not alerts:
            return False

        if not EMAIL_CONFIG or not EMAIL_CONFIG.get('password'):
            logger.warning("Email not configured, cannot send proactive alerts")
            return False

        try:
            # Group alerts by severity
            critical_alerts = [a for a in alerts if a['severity'] == 'critical']
            warning_alerts = [a for a in alerts if a['severity'] == 'warning']

            # Build HTML email
            html_content = self._build_alert_email_html(critical_alerts, warning_alerts)

            # Create email
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"🚨 Price Tracker Proactive Alert - {len(critical_alerts)} Critical, {len(warning_alerts)} Warning"
            msg['From'] = EMAIL_CONFIG['from']
            msg['To'] = self.recipient

            html_part = MIMEText(html_content, 'html')
            msg.attach(html_part)

            # Send email
            with smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port']) as server:
                server.starttls()
                server.login(EMAIL_CONFIG['username'], EMAIL_CONFIG['password'])
                server.send_message(msg)

            logger.info(f"Proactive alert email sent to {self.recipient}: {len(alerts)} alerts")
            return True

        except Exception as e:
            logger.error(f"Failed to send proactive alert email: {e}")
            return False

    def _build_alert_email_html(self, critical_alerts: List[Dict], warning_alerts: List[Dict]) -> str:
        """Build HTML content for alert email"""

        html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; background: #f5f5f5; }}
                .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
                h1 {{ color: #333; border-bottom: 3px solid #dc3545; padding-bottom: 10px; }}
                h2 {{ color: #555; margin-top: 30px; }}
                .alert-box {{ margin: 15px 0; padding: 15px; border-radius: 5px; border-left: 4px solid; }}
                .critical {{ background: #f8d7da; border-left-color: #dc3545; }}
                .warning {{ background: #fff3cd; border-left-color: #ffc107; }}
                .alert-title {{ font-weight: bold; font-size: 16px; margin-bottom: 5px; }}
                .alert-message {{ margin: 10px 0; }}
                .alert-recommendation {{ font-style: italic; color: #666; margin-top: 10px; padding: 10px; background: #f8f9fa; border-radius: 3px; }}
                .metrics {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; margin: 20px 0; }}
                .metric-card {{ background: #f8f9fa; padding: 15px; border-radius: 8px; }}
                .metric-value {{ font-size: 24px; font-weight: bold; color: #007bff; }}
                .metric-label {{ color: #666; font-size: 14px; margin-top: 5px; }}
                .footer {{ margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 12px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>🚨 Price Tracker Proactive Alert</h1>
                <p><strong>Generated:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <p>The system has detected issues that require attention:</p>

                <div class="metrics">
                    <div class="metric-card">
                        <div class="metric-value">{len(critical_alerts)}</div>
                        <div class="metric-label">Critical Alerts</div>
                    </div>
                    <div class="metric-card">
                        <div class="metric-value">{len(warning_alerts)}</div>
                        <div class="metric-label">Warning Alerts</div>
                    </div>
                </div>
        """

        # Add critical alerts
        if critical_alerts:
            html += "<h2>🔴 Critical Issues</h2>"
            for alert in critical_alerts:
                html += f"""
                <div class="alert-box critical">
                    <div class="alert-title">{alert.get('provider', 'System')}: {alert['type'].replace('_', ' ').title()}</div>
                    <div class="alert-message">{alert['message']}</div>
                """

                # Add specific details
                if 'failure_count' in alert:
                    html += f"<p><strong>Consecutive failures:</strong> {alert['failure_count']}</p>"
                if 'free_gb' in alert:
                    html += f"<p><strong>Free space:</strong> {alert['free_gb']:.1f} GB</p>"

                if 'recommendation' in alert:
                    html += f'<div class="alert-recommendation">💡 {alert["recommendation"]}</div>'

                html += "</div>"

        # Add warning alerts
        if warning_alerts:
            html += "<h2>⚠️ Performance Warnings</h2>"
            for alert in warning_alerts:
                html += f"""
                <div class="alert-box warning">
                    <div class="alert-title">{alert.get('provider', 'System')}: {alert['type'].replace('_', ' ').title()}</div>
                    <div class="alert-message">{alert['message']}</div>
                """

                # Add specific details
                if 'degradation_percent' in alert:
                    html += f"<p><strong>Performance degradation:</strong> {alert['degradation_percent']}%</p>"
                if 'confidence_percent' in alert:
                    html += f"<p><strong>Validation confidence:</strong> {alert['confidence_percent']:.1f}%</p>"

                if 'recommendation' in alert:
                    html += f'<div class="alert-recommendation">💡 {alert["recommendation"]}</div>'

                html += "</div>"

        html += f"""
                <div class="footer">
                    <p>This is an automated proactive alert from the GPU Pricing Tracker system.</p>
                    <p>Alerts are sent with a {self.cooldown_hours}-hour cooldown to prevent spam.</p>
                    <p>For detailed logs, check the logs/ directory.</p>
                </div>
            </div>
        </body>
        </html>
        """

        return html

    def process_proactive_alerts(self) -> Dict[str, Any]:
        """
        Main method to check all alerts and send notifications

        Returns:
            Summary of alerts processed
        """
        try:
            logger.info("Running proactive alert checks...")

            alerts = self.check_all_alerts()

            if not alerts:
                logger.info("No proactive alerts triggered")
                return {
                    'total_alerts': 0,
                    'critical_alerts': 0,
                    'warning_alerts': 0,
                    'email_sent': False
                }

            # Send email if alerts found
            email_sent = self.send_alert_email(alerts)

            critical_count = len([a for a in alerts if a['severity'] == 'critical'])
            warning_count = len([a for a in alerts if a['severity'] == 'warning'])

            logger.info(f"Proactive alerts: {critical_count} critical, {warning_count} warnings")

            return {
                'total_alerts': len(alerts),
                'critical_alerts': critical_count,
                'warning_alerts': warning_count,
                'email_sent': email_sent,
                'alerts': alerts
            }

        except Exception as e:
            logger.error(f"Error processing proactive alerts: {e}")
            return {
                'total_alerts': 0,
                'critical_alerts': 0,
                'warning_alerts': 0,
                'email_sent': False,
                'error': str(e)
            }
