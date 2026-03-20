#!/usr/bin/env python3
"""
Simple daily GPU pricing report - lightweight version that sends successfully
Sends key metrics without attachments to avoid size limits
"""

import os
import sys
import smtplib
import logging
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import sqlite3

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def get_email_config():
    """Get email configuration"""
    from dotenv import load_dotenv
    load_dotenv()
    _gmail = os.environ.get("GMAIL_ADDRESS", "")
    _pw = os.environ.get("GMAIL_APP_PASSWORD", "")
    _recipients = os.environ.get("EMAIL_RECIPIENTS", "")
    if _gmail and _pw and _recipients:
        return {
            'sender': _gmail,
            'password': _pw,
            'recipient': _recipients.split(",")[0].strip()
        }
    else:
        logger.error("Email configuration not found in environment")
        return None

def get_database_stats():
    """Get key database statistics"""
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    stats = {}
    
    # Total records
    cursor.execute("SELECT COUNT(*) FROM pricing_history")
    stats['total_records'] = cursor.fetchone()[0]
    
    # Today's records
    cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE DATE(created_at) = DATE('now')")
    stats['today_records'] = cursor.fetchone()[0]
    
    # Provider summary
    cursor.execute("""
        SELECT provider, COUNT(*) as cnt 
        FROM pricing_history 
        WHERE DATE(created_at) = DATE('now')
        GROUP BY provider 
        ORDER BY cnt DESC 
        LIMIT 10
    """)
    stats['providers'] = cursor.fetchall()
    
    # Best prices for key GPUs
    cursor.execute("""
        SELECT gpu_type, MIN(price_per_gpu_usd) as best_price, provider
        FROM normalized_pricing
        WHERE gpu_type IN ('H100_SXM', 'H200', 'B200', 'MI300X', 'A100_SXM')
          AND pricing_model = 'on_demand'
          AND DATE(snapshot_date) = DATE('now')
        GROUP BY gpu_type
        ORDER BY gpu_type
    """)
    stats['best_prices'] = cursor.fetchall()
    
    # Price changes - count alerts
    cursor.execute("""
        SELECT COUNT(*)
        FROM price_alerts
        WHERE DATE(triggered_at) >= DATE('now', '-7 days')
          AND alert_type = 'price_change'
          AND change_percentage > 0
    """)
    stats['price_increases'] = cursor.fetchone()[0]
    
    cursor.execute("""
        SELECT COUNT(*)
        FROM price_alerts
        WHERE DATE(triggered_at) >= DATE('now', '-7 days')
          AND alert_type = 'price_change'
          AND change_percentage < 0
    """)
    stats['price_decreases'] = cursor.fetchone()[0]
    
    conn.close()
    return stats

def create_email_body(stats):
    """Create simple HTML email body"""
    html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333;">
        <h2>🚀 GPU Pricing Daily Report - {datetime.now().strftime('%B %d, %Y')}</h2>
        
        <h3>📊 Collection Summary</h3>
        <ul>
            <li>Total Records in Database: <strong>{stats['total_records']:,}</strong></li>
            <li>Records Collected Today: <strong>{stats['today_records']:,}</strong></li>
            <li>Price Increases (7 days): <strong>{stats['price_increases']:,}</strong></li>
            <li>Price Decreases (7 days): <strong>{stats['price_decreases']:,}</strong></li>
        </ul>
        
        <h3>🏆 Best Prices Today (On-Demand)</h3>
        <table border="1" cellpadding="5" cellspacing="0" style="border-collapse: collapse;">
            <tr style="background-color: #f0f0f0;">
                <th>GPU Type</th>
                <th>Best Price/Hour</th>
                <th>Provider</th>
            </tr>
    """
    
    for gpu, price, provider in stats['best_prices']:
        if price:
            html += f"""
            <tr>
                <td>{gpu}</td>
                <td>${price:.2f}</td>
                <td>{provider}</td>
            </tr>
            """
    
    html += """
        </table>
        
        <h3>📈 Today's Collection by Provider</h3>
        <table border="1" cellpadding="5" cellspacing="0" style="border-collapse: collapse;">
            <tr style="background-color: #f0f0f0;">
                <th>Provider</th>
                <th>Records</th>
            </tr>
    """
    
    for provider, count in stats['providers'][:10]:
        html += f"""
            <tr>
                <td>{provider}</td>
                <td>{count:,}</td>
            </tr>
        """
    
    html += f"""
        </table>
        
        <h3>🔧 System Status</h3>
        <ul>
            <li>Collection Time: 6:00 AM MDT</li>
            <li>Next Collection: Tomorrow 6:00 AM MDT</li>
            <li>Service Status: ✅ Active</li>
            <li>Recent Fix: AWS collection optimized (Sept 4)</li>
        </ul>
        
        <hr>
        <p style="font-size: 12px; color: #666;">
            This is a simplified daily report. Full reports with attachments available on request.<br>
            Dashboard: http://raspberrypi.local:8080<br>
            API: http://raspberrypi.local:8081/api/v1/health
        </p>
    </body>
    </html>
    """
    
    return html

def send_email(html_content, config):
    """Send the email"""
    msg = MIMEMultipart('alternative')
    msg['From'] = config['sender']
    msg['To'] = config['recipient']
    msg['Subject'] = f"GPU Pricing Daily Report - {datetime.now().strftime('%B %d, %Y')}"
    
    # Attach HTML
    html_part = MIMEText(html_content, 'html')
    msg.attach(html_part)
    
    # Send email
    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(config['sender'], config['password'])
        server.send_message(msg)
        server.quit()
        logger.info(f"Email sent successfully to {config['recipient']}")
        return True
    except Exception as e:
        logger.error(f"Failed to send email: {e}")
        return False

def main():
    """Main function"""
    logger.info("Starting simple daily report generation...")
    
    # Get email config
    config = get_email_config()
    if not config:
        logger.error("Could not load email configuration")
        return
    
    # Get database stats
    logger.info("Gathering database statistics...")
    stats = get_database_stats()
    
    # Create email
    logger.info("Creating email content...")
    html_content = create_email_body(stats)
    
    # Send email
    logger.info("Sending email...")
    if send_email(html_content, config):
        print("✅ Daily report sent successfully!")
    else:
        print("❌ Failed to send daily report")

if __name__ == "__main__":
    main()