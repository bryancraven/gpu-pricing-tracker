#!/usr/bin/env python3
"""
Alert Management System for GPU Pricing Tracker
Handles price change alerts, new instance notifications, and market opportunities
"""

import logging
import os
import sqlite3
import smtplib
import json
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from pathlib import Path

@dataclass
class PriceAlert:
    """Price alert data structure"""
    instance_type: str
    region: str
    provider: str
    alert_type: str
    current_value: float
    previous_value: Optional[float] = None
    change_percentage: Optional[float] = None
    threshold_value: Optional[float] = None
    message: str = ""
    confidence_score: float = 1.0

class AlertManager:
    """Manages pricing alerts and notifications"""
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")
        self.logger = logging.getLogger(__name__)
        
        # Alert thresholds
        self.price_change_threshold = 15.0  # 15% price change
        self.arbitrage_threshold = 20.0     # 20% price difference between providers
        self.new_instance_confidence = 0.8  # 80% confidence for new instances
        
        # Email configuration from environment
        from dotenv import load_dotenv
        load_dotenv()
        _recipients = os.environ.get("EMAIL_RECIPIENTS", "")
        self.email_recipient = _recipients.split(",")[0].strip() if _recipients else ""
        _gmail = os.environ.get("GMAIL_ADDRESS", "")
        _pw = os.environ.get("GMAIL_APP_PASSWORD", "")
        if _gmail and _pw and self.email_recipient:
            self.email_enabled = True
            self.email_config = {
                'smtp_server': 'smtp.gmail.com',
                'smtp_port': 587,
                'username': _gmail,
                'password': _pw,
                'from': _gmail
            }
        else:
            self.email_enabled = False
            self.email_config = None
    
    def get_db_connection(self):
        """Get database connection"""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    
    def analyze_price_changes(self) -> List[PriceAlert]:
        """Price change alerts disabled per user request"""
        self.logger.info("Price change alerts disabled - skipping analysis")
        return []
    
    def detect_arbitrage_opportunities(self) -> List[PriceAlert]:
        """Arbitrage alerts disabled per user request"""
        self.logger.info("Arbitrage alerts disabled - skipping analysis")
        return []
    
    def detect_new_instances(self) -> List[PriceAlert]:
        """Detect newly available instance types"""
        alerts = []
        
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            
            # Find instances that appeared in the last 24 hours
            query = """
            WITH new_instances AS (
                SELECT provider, instance_type, region, gpu_type, gpu_count,
                       MIN(snapshot_date) as first_seen,
                       AVG(price_total_usd) as avg_price,
                       COUNT(*) as sighting_count
                FROM normalized_pricing 
                WHERE snapshot_date > datetime('now', '-24 hours')
                GROUP BY provider, instance_type, region
            ),
            historical_check AS (
                SELECT ni.*, 
                       CASE WHEN h.instance_type IS NULL THEN 1 ELSE 0 END as is_new
                FROM new_instances ni
                LEFT JOIN normalized_pricing h ON ni.provider = h.provider 
                                               AND ni.instance_type = h.instance_type
                                               AND ni.region = h.region
                                               AND h.snapshot_date < datetime('now', '-24 hours')
            )
            SELECT * FROM historical_check 
            WHERE is_new = 1 AND sighting_count >= 2
            ORDER BY first_seen DESC
            """
            
            cursor.execute(query)
            new_instances = cursor.fetchall()
            
            for row in new_instances:
                confidence = min(row['sighting_count'] / 5.0, 1.0)  # Max confidence at 5+ sightings
                
                if confidence >= self.new_instance_confidence:
                    alert = PriceAlert(
                        instance_type=row['instance_type'],
                        region=row['region'],
                        provider=row['provider'],
                        alert_type='new_instance',
                        current_value=row['avg_price'],
                        confidence_score=confidence,
                        message=f"New instance detected: {row['provider']} {row['instance_type']} "
                               f"in {row['region']} - ${row['avg_price']:.3f}/hr "
                               f"({row['gpu_type'] or 'Unknown GPU'}) "
                               f"[Confidence: {confidence:.1%}]"
                    )
                    alerts.append(alert)
        
        self.logger.info(f"Found {len(alerts)} new instances")
        return alerts
    
    def detect_new_regions(self) -> List[PriceAlert]:
        """Detect when existing instance types become available in new regions"""
        alerts = []
        
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            
            # Find instance-region combinations that appeared in the last 24 hours
            query = """
            WITH new_regions AS (
                SELECT provider, instance_type, region,
                       MIN(snapshot_date) as first_seen,
                       COUNT(*) as sighting_count
                FROM normalized_pricing 
                WHERE snapshot_date > datetime('now', '-24 hours')
                GROUP BY provider, instance_type, region
            ),
            historical_check AS (
                SELECT nr.provider, nr.instance_type, nr.region,
                       nr.first_seen, nr.sighting_count,
                       CASE WHEN h.region IS NULL THEN 1 ELSE 0 END as is_new_region
                FROM new_regions nr
                LEFT JOIN normalized_pricing h ON nr.provider = h.provider 
                                               AND nr.instance_type = h.instance_type
                                               AND nr.region = h.region
                                               AND h.snapshot_date < datetime('now', '-24 hours')
            )
            SELECT * FROM historical_check 
            WHERE is_new_region = 1 AND sighting_count >= 2
            ORDER BY first_seen DESC
            """
            
            cursor.execute(query)
            new_regions = cursor.fetchall()
            
            for row in new_regions:
                confidence = min(row['sighting_count'] / 3.0, 1.0)  # Max confidence at 3+ sightings
                
                if confidence >= 0.7:  # 70% confidence threshold for new regions
                    alert = PriceAlert(
                        instance_type=row['instance_type'],
                        region=row['region'],
                        provider=row['provider'],
                        alert_type='new_region',
                        current_value=0.0,  # No price associated
                        confidence_score=confidence,
                        message=f"New region detected: {row['provider']} {row['instance_type']} "
                               f"now available in {row['region']} "
                               f"[Confidence: {confidence:.1%}]"
                    )
                    alerts.append(alert)
        
        self.logger.info(f"Found {len(alerts)} new regions")
        return alerts
    
    def save_alerts(self, alerts: List[PriceAlert]) -> int:
        """Save alerts to database"""
        if not alerts:
            return 0
        
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            
            insert_sql = """
            INSERT INTO price_alerts (
                instance_type, region, provider, alert_type,
                threshold_value, current_value, previous_value, change_percentage,
                alert_message, triggered_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
            """
            
            records = []
            for alert in alerts:
                records.append((
                    alert.instance_type,
                    alert.region, 
                    alert.provider,
                    alert.alert_type,
                    alert.threshold_value,
                    alert.current_value,
                    alert.previous_value,
                    alert.change_percentage,
                    alert.message,
                    datetime.now().isoformat()
                ))
            
            cursor.executemany(insert_sql, records)
            conn.commit()
            
            saved_count = cursor.rowcount
            self.logger.info(f"Saved {saved_count} alerts to database")
            return saved_count
    
    def generate_alert_email(self, alerts: List[PriceAlert]) -> str:
        """Generate HTML email content for alerts"""
        if not alerts:
            return ""
        
        # Group alerts by type
        alert_groups = {}
        for alert in alerts:
            if alert.alert_type not in alert_groups:
                alert_groups[alert.alert_type] = []
            alert_groups[alert.alert_type].append(alert)
        
        html_content = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; }}
                .header {{ background: #2c5282; color: white; padding: 15px; border-radius: 5px; }}
                .section {{ margin: 20px 0; }}
                .alert-item {{ margin: 10px 0; padding: 10px; border-left: 4px solid #3182ce; background: #f7fafc; }}
                .price-change {{ border-left-color: #e53e3e; }}
                .arbitrage {{ border-left-color: #38a169; }}
                .new-instance {{ border-left-color: #d69e2e; }}
                .summary {{ background: #edf2f7; padding: 15px; border-radius: 5px; margin-bottom: 20px; }}
            </style>
        </head>
        <body>
            <div class="header">
                <h2>GPU Pricing Alert Report</h2>
                <p>Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
            </div>
            
            <div class="summary">
                <h3>Alert Summary</h3>
                <ul>
        """
        
        for alert_type, group_alerts in alert_groups.items():
            type_name = alert_type.replace('_', ' ').title()
            html_content += f"<li>{type_name}: {len(group_alerts)} alerts</li>\n"
        
        html_content += f"""
                </ul>
                <p><strong>Total Alerts:</strong> {len(alerts)}</p>
            </div>
        """
        
        # Add detailed sections for each alert type
        for alert_type, group_alerts in alert_groups.items():
            type_name = alert_type.replace('_', ' ').title()
            css_class = alert_type.replace('_', '-')
            
            html_content += f"""
            <div class="section">
                <h3>{type_name} Alerts ({len(group_alerts)})</h3>
            """
            
            for alert in group_alerts[:10]:  # Limit to top 10 per category
                html_content += f"""
                <div class="alert-item {css_class}">
                    <strong>{alert.message}</strong><br>
                    <small>Provider: {alert.provider} | Region: {alert.region}</small>
                </div>
                """
            
            if len(group_alerts) > 10:
                html_content += f"<p><em>... and {len(group_alerts) - 10} more {type_name.lower()} alerts</em></p>"
            
            html_content += "</div>"
        
        html_content += """
            <div class="summary">
                <p><small>This is an automated report from the GPU Pricing Tracker service running on Raspberry Pi.</small></p>
            </div>
        </body>
        </html>
        """
        
        return html_content
    
    def send_alert_email(self, alerts: List[PriceAlert]) -> bool:
        """Send alert email notification"""
        if not self.email_enabled or not alerts:
            return False
        
        try:
            # Create message
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"GPU Pricing Alert: {len(alerts)} alerts detected"
            msg['From'] = self.email_config['smtp_username']
            msg['To'] = self.email_recipient
            
            # Generate HTML content
            html_content = self.generate_alert_email(alerts)
            html_part = MIMEText(html_content, 'html')
            msg.attach(html_part)
            
            # Send email
            with smtplib.SMTP_SSL(self.email_config['smtp_server'], self.email_config['smtp_port']) as server:
                server.login(self.email_config['smtp_username'], self.email_config['smtp_password'])
                server.send_message(msg)
            
            self.logger.info(f"Alert email sent to {self.email_recipient}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to send alert email: {e}")
            return False
    
    def process_all_alerts(self) -> Dict[str, Any]:
        """Process alerts for new instances and new regions only"""
        self.logger.info("Starting alert processing (new instances and regions only)")
        
        # Collect only relevant alert types
        all_alerts = []
        
        # Price change alerts - DISABLED
        price_alerts = self.analyze_price_changes()
        all_alerts.extend(price_alerts)
        
        # Arbitrage opportunities - DISABLED
        arbitrage_alerts = self.detect_arbitrage_opportunities()
        all_alerts.extend(arbitrage_alerts)
        
        # New instance alerts - ENABLED
        new_instance_alerts = self.detect_new_instances()
        all_alerts.extend(new_instance_alerts)
        
        # New region alerts - ENABLED
        new_region_alerts = self.detect_new_regions()
        all_alerts.extend(new_region_alerts)
        
        # Save to database
        saved_count = self.save_alerts(all_alerts)
        
        # Send email ONLY for new instance types (not regions)
        email_sent = False
        email_worthy_alerts = [a for a in all_alerts if a.alert_type == 'new_instance']
        
        if email_worthy_alerts:
            email_sent = self.send_alert_email(email_worthy_alerts)
            self.logger.info(f"Email sent for {len(email_worthy_alerts)} new instance alerts")
        
        # Update alert status in database
        if email_sent and email_worthy_alerts:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    UPDATE price_alerts 
                    SET email_sent = TRUE 
                    WHERE triggered_at > datetime('now', '-1 hour')
                      AND alert_type = 'new_instance'
                """)
                conn.commit()
        
        result = {
            'total_alerts': len(all_alerts),
            'price_change_alerts': len(price_alerts),
            'arbitrage_alerts': len(arbitrage_alerts),
            'new_instance_alerts': len(new_instance_alerts),
            'new_region_alerts': len(new_region_alerts),
            'saved_to_db': saved_count,
            'email_sent': email_sent,
            'email_worthy_alerts': len(email_worthy_alerts)
        }
        
        self.logger.info(f"Alert processing complete: {result}")
        return result

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    alert_manager = AlertManager()
    results = alert_manager.process_all_alerts()
    
    print("Alert Processing Results:")
    print(json.dumps(results, indent=2))
