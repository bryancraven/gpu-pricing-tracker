#!/usr/bin/env python3
"""
Email processor for GPU pricing alerts
Sends alerts to configured EMAIL_RECIPIENTS
"""

import sys
import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
from typing import List, Dict, Any

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from core.database import PricingDatabase
from config.pricing_config import get_config, get_email_template, validate_email_config

class EmailProcessor:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.db = PricingDatabase()
        self.config = get_config()
        
        # Validate email configuration
        is_valid, message = validate_email_config()
        if not is_valid:
            self.logger.error(f"Email configuration invalid: {message}")
            self.email_enabled = False
        else:
            self.email_enabled = True
            self.logger.info("Email processor initialized - alerts will be sent to configured recipients ONLY")
    
    def process_pending_alerts(self):
        """Process and send pending alert emails"""
        if not self.email_enabled:
            self.logger.warning("Email not enabled - skipping alert processing")
            return
        
        try:
            # Get active alerts that haven't been emailed
            active_alerts = self.db.get_active_alerts()
            pending_alerts = [alert for alert in active_alerts if not alert['email_sent']]
            
            if not pending_alerts:
                self.logger.info("No pending alerts to process")
                return
            
            self.logger.info(f"Processing {len(pending_alerts)} pending alerts")
            
            # Group alerts by type for better email organization
            alert_groups = self._group_alerts(pending_alerts)
            
            # Send alert email
            if self._send_alert_email(alert_groups):
                # Mark alerts as emailed
                for alert in pending_alerts:
                    self.db.mark_alert_emailed(alert['id'])
                
                self.logger.info(f"Successfully sent alerts to configured recipients")
                
                # Clear pending alert counter
                self.db.set_metadata('pending_alert_emails', '0')
            else:
                self.logger.error("Failed to send alert email")
                
        except Exception as e:
            self.logger.error(f"Error processing alerts: {e}")
    
    def send_daily_summary(self):
        """Send daily pricing summary email"""
        if not self.email_enabled:
            self.logger.warning("Email not enabled - skipping daily summary")
            return
        
        try:
            self.logger.info("Generating daily pricing summary")
            
            # Get summary data
            summary_data = self._generate_summary_data()
            
            if summary_data['total_records'] == 0:
                self.logger.info("No pricing data available for summary")
                return
            
            # Send summary email
            if self._send_summary_email(summary_data):
                self.logger.info("Daily summary sent to configured recipients")
                self.db.set_metadata('last_summary_sent', datetime.now().isoformat())
            else:
                self.logger.error("Failed to send daily summary")
                
        except Exception as e:
            self.logger.error(f"Error sending daily summary: {e}")
    
    def _group_alerts(self, alerts: List[Dict]) -> Dict[str, List[Dict]]:
        """Group alerts by type for organized presentation"""
        groups = {
            'price_drop': [],
            'price_increase': [],
            'new_instance': [],
            'arbitrage': [],
            'other': []
        }
        
        for alert in alerts:
            alert_type = alert.get('alert_type', 'other')
            if alert_type in groups:
                groups[alert_type].append(alert)
            else:
                groups['other'].append(alert)
        
        return groups
    
    def _send_alert_email(self, alert_groups: Dict[str, List[Dict]]) -> bool:
        """Send alert email to configured recipients"""
        try:
            # Generate alert HTML
            alerts_html = self._generate_alerts_html(alert_groups)
            
            # Get email template
            template = get_email_template('price_alert')
            if not template:
                self.logger.error("Alert email template not found")
                return False
            
            # Format email content
            subject = template['subject'].format(
                prefix=self.config['email_subject_prefix']
            )
            
            body = template['body'].format(
                alerts_html=alerts_html,
                collection_time=datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC'),
                total_providers=len(self.config['enabled_providers'])
            )
            
            # Send email
            return self._send_email(subject, body)
            
        except Exception as e:
            self.logger.error(f"Error sending alert email: {e}")
            return False
    
    def _send_summary_email(self, summary_data: Dict) -> bool:
        """Send daily summary email"""
        try:
            # Get email template
            template = get_email_template('daily_summary')
            if not template:
                self.logger.error("Summary email template not found")
                return False
            
            # Generate provider summaries
            provider_summaries = self._generate_provider_summaries(summary_data)
            
            # Format email content
            subject = template['subject'].format(
                prefix=self.config['email_subject_prefix']
            )
            
            body = template['body'].format(
                collection_date=summary_data['collection_date'],
                total_instances=summary_data['total_instances'],
                total_records=summary_data['total_records'],
                active_providers=summary_data['active_providers'],
                new_alerts=summary_data['new_alerts'],
                provider_summaries=provider_summaries,
                next_collection=(datetime.now() + timedelta(hours=self.config['collection_interval_hours'])).strftime('%Y-%m-%d %H:%M:%S UTC')
            )
            
            # Send email
            return self._send_email(subject, body)
            
        except Exception as e:
            self.logger.error(f"Error sending summary email: {e}")
            return False
    
    def _send_email(self, subject: str, body: str) -> bool:
        """Send email using existing email configuration"""
        try:
            # Create message
            msg = MIMEMultipart('alternative')
            msg['Subject'] = subject
            msg['From'] = self.config['email_sender']
            _recipients = os.environ.get('EMAIL_RECIPIENTS', '')
            recipient = _recipients.split(',')[0].strip() if _recipients else ''
            msg['To'] = recipient

            # Add HTML body
            html_part = MIMEText(body, 'html')
            msg.attach(html_part)

            # Send email
            with smtplib.SMTP('smtp.gmail.com', 587) as server:
                server.starttls()
                server.login(self.config['email_sender'], self.config['email_password'])
                text = msg.as_string()
                server.sendmail(self.config['email_sender'], [recipient], text)
            
            return True
            
        except Exception as e:
            self.logger.error(f"Error sending email: {e}")
            return False
    
    def _generate_alerts_html(self, alert_groups: Dict[str, List[Dict]]) -> str:
        """Generate HTML for alerts"""
        html_parts = []
        
        for alert_type, alerts in alert_groups.items():
            if not alerts:
                continue
            
            # Determine CSS class and title
            if alert_type == 'price_drop':
                css_class = 'price-drop'
                title = 'Price Drops (Good for Purchasing)'
            elif alert_type == 'price_increase':
                css_class = 'price-increase'
                title = 'Price Increases'
            elif alert_type == 'arbitrage':
                css_class = 'alert'
                title = 'Arbitrage Opportunities'
            else:
                css_class = 'alert'
                title = alert_type.replace('_', ' ').title()
            
            html_parts.append(f'<h3>{title}</h3>')
            
            for alert in alerts:
                html_parts.append(f'''
                <div class="{css_class}">
                    <strong>{alert["instance_type"]}</strong> - {alert["provider"]} ({alert["region"]})<br>
                    {alert["alert_message"]}<br>
                    <small>Triggered: {alert["triggered_at"]}</small>
                </div>
                ''')
        
        return '\n'.join(html_parts)
    
    def _generate_summary_data(self) -> Dict[str, Any]:
        """Generate data for daily summary"""
        # Get latest pricing data
        latest_prices = self.db.get_latest_prices()
        
        # Get provider status
        provider_status = self.db.get_provider_status()
        active_providers = [p for p in provider_status if p['status'] == 'active']
        
        # Get recent alerts (last 24 hours)
        recent_alerts = self.db.get_active_alerts()
        today_alerts = [
            a for a in recent_alerts 
            if datetime.fromisoformat(a['triggered_at']).date() == datetime.now().date()
        ]
        
        # Count unique instances
        unique_instances = set()
        for price in latest_prices:
            unique_instances.add(f"{price['provider']}:{price['instance_type']}")
        
        return {
            'collection_date': datetime.now().strftime('%Y-%m-%d'),
            'total_instances': len(unique_instances),
            'total_records': len(latest_prices),
            'active_providers': len(active_providers),
            'new_alerts': len(today_alerts),
            'provider_data': {p['name']: p for p in provider_status},
            'latest_prices': latest_prices
        }
    
    def _generate_provider_summaries(self, summary_data: Dict) -> str:
        """Generate provider-specific summaries"""
        html_parts = []
        
        for provider_name in self.config['enabled_providers']:
            provider_data = summary_data['provider_data'].get(provider_name, {})
            
            # Count records for this provider
            provider_records = [
                p for p in summary_data['latest_prices'] 
                if p['provider'] == provider_name
            ]
            
            status = provider_data.get('status', 'unknown')
            last_success = provider_data.get('last_successful_collection', 'Never')
            
            html_parts.append(f'''
            <div class="provider-section">
                <h4>{provider_data.get('display_name', provider_name.upper())}</h4>
                <ul>
                    <li>Status: {status}</li>
                    <li>Records Collected: {len(provider_records)}</li>
                    <li>Last Successful Collection: {last_success}</li>
                </ul>
            </div>
            ''')
        
        return '\n'.join(html_parts)


def main():
    """Main entry point for email processor"""
    from logging_config import setup_logging
    setup_logging()
    
    # Add file handler
    logger = logging.getLogger()
    file_handler = logging.FileHandler(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'email_processor.log'))
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    logger.addHandler(file_handler)
    
    processor = EmailProcessor()
    
    if len(sys.argv) > 1:
        command = sys.argv[1]
        
        if command == 'alerts':
            processor.process_pending_alerts()
        elif command == 'summary':
            processor.send_daily_summary()
        else:
            print("Usage: email_processor.py [alerts|summary]")
            sys.exit(1)
    else:
        # Process both alerts and summary
        processor.process_pending_alerts()
        processor.send_daily_summary()


if __name__ == '__main__':
    main()