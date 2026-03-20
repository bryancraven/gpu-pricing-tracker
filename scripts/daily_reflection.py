#!/usr/bin/env python3
"""
Daily Reflection System - Uses Claude Code to analyze its own outputs
Analyzes:
1. System health and performance
2. Scrape process effectiveness
3. Data quality and anomalies
"""
import os
import sys
import subprocess
import sqlite3
import json
import tempfile
import time
import logging
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'daily_reflection.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Add parent directories to path
# (removed: parent repo path no longer needed)
from dotenv import load_dotenv
load_dotenv()
EMAIL_USER = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

class DailyReflection:
    def __init__(self):
        self.db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
        self.log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs')
        self.recipient = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''  # Testing email
        
    def send_error_notification(self, error_msg):
        """Send error notification email"""
        try:
            msg = MIMEMultipart()
            msg['Subject'] = f"Daily Reflection ERROR - {datetime.now().strftime('%Y-%m-%d')}"
            msg['From'] = EMAIL_USER
            msg['To'] = self.recipient
            
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; font-size: 11pt;">
                <h2 style="color: #dc3545;">Daily Reflection Failed</h2>
                <p>The daily reflection analysis failed with the following error:</p>
                <pre style="background-color: #f8f9fa; padding: 10px; border-radius: 5px;">{error_msg}</pre>
                <p>Please check the logs at: the logs directory</p>
            </body>
            </html>
            """
            
            msg.attach(MIMEText(body, 'html'))
            
            with smtplib.SMTP('smtp.gmail.com', 587) as server:
                server.starttls()
                server.login(EMAIL_USER, EMAIL_PASSWORD)
                server.send_message(msg)
                
            logger.info("Error notification sent")
        except Exception as e:
            logger.error(f"Failed to send error notification: {e}")
        
    def gather_system_data(self):
        """Gather system performance data"""
        system_data = {
            'timestamp': datetime.now().isoformat(),
            'system_health': {}
        }
        
        # Check disk space
        df_output = subprocess.run(['df', '-h', '/'], capture_output=True, text=True)
        system_data['system_health']['disk_usage'] = df_output.stdout
        
        # Check memory
        free_output = subprocess.run(['free', '-h'], capture_output=True, text=True)
        system_data['system_health']['memory_usage'] = free_output.stdout
        
        # Check service status
        service_status = subprocess.run(
            ['systemctl', 'status', 'price_monitor.service'], 
            capture_output=True, text=True
        )
        system_data['system_health']['service_status'] = service_status.stdout
        
        # Recent errors from logs
        try:
            error_grep = subprocess.run(
                ['grep', '-i', 'error', f'{self.log_dir}/collection.log'],
                capture_output=True, text=True
            )
            system_data['system_health']['recent_errors'] = error_grep.stdout[-2000:]  # Last 2000 chars
        except:
            system_data['system_health']['recent_errors'] = "No errors found"
        
        # Get recent log entries from all key logs
        recent_logs = {}
        log_files = ['collection.log', 'daily_reflection.log', 'cron_daily_workflow.log']
        for log_file in log_files:
            try:
                log_path = f'{self.log_dir}/{log_file}'
                if os.path.exists(log_path):
                    result = subprocess.run(['tail', '-n', '50', log_path], 
                                          capture_output=True, text=True)
                    recent_logs[log_file] = result.stdout[-3000:]  # Last 3000 chars of last 50 lines
            except:
                pass
        system_data['system_health']['recent_logs'] = recent_logs
            
        return system_data
    
    def gather_scrape_data(self):
        """Gather data about the most recent scrape"""
        conn = sqlite3.connect(self.db_path)
        
        scrape_data = {
            'collection_stats': {},
            'provider_performance': {}
        }
        
        # Get today's collection stats
        today = datetime.now().date()
        
        # Records collected today by provider
        query = """
        SELECT provider, COUNT(*) as record_count,
               COUNT(DISTINCT instance_type) as unique_instances,
               COUNT(DISTINCT gpu_type) as gpu_types
        FROM pricing_history
        WHERE DATE(created_at) = DATE('now')
        GROUP BY provider
        ORDER BY record_count DESC
        """
        cursor = conn.cursor()
        cursor.execute(query)
        
        scrape_data['collection_stats']['by_provider'] = []
        for row in cursor.fetchall():
            scrape_data['collection_stats']['by_provider'].append({
                'provider': row[0],
                'records': row[1],
                'unique_instances': row[2],
                'gpu_types': row[3]
            })
        
        # Check for providers with no data today
        all_providers_query = """
        SELECT DISTINCT provider 
        FROM pricing_history 
        WHERE created_at > datetime('now', '-7 days')
        """
        cursor.execute(all_providers_query)
        all_providers = [row[0] for row in cursor.fetchall()]
        
        today_providers_query = """
        SELECT DISTINCT provider 
        FROM pricing_history 
        WHERE DATE(created_at) = DATE('now')
        """
        cursor.execute(today_providers_query)
        today_providers = [row[0] for row in cursor.fetchall()]
        
        scrape_data['collection_stats']['missing_providers'] = [
            p for p in all_providers if p not in today_providers
        ]
        
        # Collection timing
        timing_query = """
        SELECT provider, 
               MIN(created_at) as first_record,
               MAX(created_at) as last_record,
               COUNT(*) as records
        FROM pricing_history
        WHERE DATE(created_at) = DATE('now')
        GROUP BY provider
        """
        cursor.execute(timing_query)
        
        scrape_data['collection_stats']['timing'] = []
        for row in cursor.fetchall():
            scrape_data['collection_stats']['timing'].append({
                'provider': row[0],
                'start': row[1],
                'end': row[2],
                'records': row[3]
            })
        
        conn.close()
        return scrape_data
    
    def gather_data_quality(self):
        """Analyze data quality and anomalies"""
        conn = sqlite3.connect(self.db_path)
        
        quality_data = {
            'anomalies': [],
            'price_extremes': {},
            'new_discoveries': []
        }
        
        # Check for extreme price changes (>50% in one day)
        # Include ALL pricing models but categorize them appropriately
        # AWS reserved pricing fix was applied on 2025-08-07, so we'll flag that date
        extreme_query = """
        WITH price_changes AS (
            SELECT 
                provider,
                instance_type,
                gpu_type,
                pricing_model,
                price,
                LAG(price) OVER (PARTITION BY provider, instance_type, region, pricing_model ORDER BY created_at) as prev_price,
                created_at,
                CASE 
                    WHEN pricing_model LIKE '%reserved%' OR pricing_model LIKE '%cud%' OR pricing_model LIKE '%savings%' 
                    THEN 'contract'
                    WHEN pricing_model = 'spot' THEN 'spot'
                    ELSE 'on_demand'
                END as pricing_category,
                region,
                gpu_count
            FROM pricing_history
            WHERE created_at > datetime('now', '-2 days')
        )
        SELECT * FROM price_changes
        WHERE prev_price IS NOT NULL 
        AND ABS((price - prev_price) / prev_price) > 0.5
        """
        
        cursor = conn.cursor()
        cursor.execute(extreme_query)
        
        for row in cursor.fetchall():
            # Extract all fields from the query result
            provider, instance_type, gpu_type, pricing_model = row[0], row[1], row[2], row[3]
            new_price, old_price, created_at = row[4], row[5], row[6]
            pricing_category = row[7] if len(row) > 7 else 'unknown'
            region = row[8] if len(row) > 8 else 'unknown'
            gpu_count = row[9] if len(row) > 9 else 0
            
            # Calculate change percentage
            change_pct = ((new_price - old_price) / old_price) * 100 if old_price else 0
            
            # Add context for known issues
            context = ''
            # Only excuse variations if they're from known data collection issues
            if provider == 'aws' and pricing_category == 'contract' and '2025-08-07' in str(created_at):
                context = 'AWS data collection fix on 2025-08-07 - may show artificial change due to payment option correction'
            elif pricing_category == 'contract' and abs(change_pct) > 100:
                context = 'ALERT: Large contract price change within same pricing model - investigate if this is same term/payment option'
            elif pricing_category == 'spot' and abs(change_pct) > 80:
                context = 'Large spot price swing - verify if market-driven or data issue'
            elif pricing_category == 'on_demand' and abs(change_pct) > 30:
                context = 'WARNING: Significant on-demand price change - unusual and should be investigated'
                
            quality_data['anomalies'].append({
                'type': 'extreme_price_change',
                'provider': provider,
                'instance': instance_type,
                'region': region,
                'gpu_type': gpu_type,
                'gpu_count': gpu_count,
                'pricing_model': pricing_model,
                'old_price': old_price,
                'new_price': new_price,
                'change_pct': change_pct,
                'pricing_category': pricing_category,
                'context': context,
                'timestamp': str(created_at)
            })
        
        # Check for suspiciously low prices (<$0.01 per GPU)
        low_price_query = """
        SELECT provider, instance_type, gpu_type, gpu_count, price,
               CASE WHEN gpu_count > 0 THEN price / gpu_count ELSE price END as price_per_gpu
        FROM pricing_history
        WHERE DATE(created_at) = DATE('now')
        AND CASE WHEN gpu_count > 0 THEN price / gpu_count ELSE price END < 0.01
        AND pricing_model = 'on_demand'
        """
        
        cursor.execute(low_price_query)
        for row in cursor.fetchall():
            quality_data['anomalies'].append({
                'type': 'suspiciously_low_price',
                'provider': row[0],
                'instance': row[1],
                'gpu_type': row[2],
                'gpu_count': row[3],
                'total_price': row[4],
                'price_per_gpu': row[5]
            })
        
        # New GPU types discovered today
        new_gpu_query = """
        WITH first_seen AS (
            SELECT gpu_type, MIN(DATE(created_at)) as first_date
            FROM pricing_history
            WHERE gpu_type IS NOT NULL
            GROUP BY gpu_type
        )
        SELECT DISTINCT ph.provider, ph.gpu_type, ph.instance_type, ph.region
        FROM pricing_history ph
        JOIN first_seen fs ON ph.gpu_type = fs.gpu_type
        WHERE fs.first_date = DATE('now')
        """
        
        cursor.execute(new_gpu_query)
        for row in cursor.fetchall():
            quality_data['new_discoveries'].append({
                'provider': row[0],
                'gpu_type': row[1],
                'instance': row[2],
                'region': row[3]
            })
        
        conn.close()
        return quality_data
    
    def get_recent_email_content(self):
        """Get the most recent comprehensive report email content"""
        # For now, return a summary - in production, you might save the HTML to a file
        return {
            'email_sent': True,
            'timestamp': datetime.now().isoformat(),
            'recipient': self.recipient
        }
    
    def create_reflection_prompt(self, system_data, scrape_data, quality_data, email_data):
        """Create the prompt for Claude to analyze"""
        # Read CLAUDE.md for context
        claude_context = ""
        try:
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'CLAUDE.md'), 'r') as f:
                claude_context = f.read()[:15000]  # First 15000 chars for more complete context
        except:
            claude_context = "Unable to read CLAUDE.md context"
        
        prompt = f"""You are Claude Code, performing a daily self-reflection on the GPU pricing tracker system.

# System Context (from CLAUDE.md)
{claude_context}

# Current Analysis Context
You are analyzing the outputs from your own GPU pricing tracking system. This is a daily reflection where you examine:
1. System health and performance metrics
2. Data collection (scraping) effectiveness  
3. Data quality and anomalies

# System Data
{json.dumps(system_data, indent=2)}

# Scrape Collection Data
{json.dumps(scrape_data, indent=2)}

# Data Quality Analysis
{json.dumps(quality_data, indent=2)}

# Email Report Status
{json.dumps(email_data, indent=2)}

# Known Context for Anomaly Analysis
When analyzing anomalies, be aware of these important distinctions:
- AWS reserved pricing collection was fixed on 2025-08-07 (added payment_option field) - anomalies on this date are from data collection improvements
- Price changes WITHIN the same contract type (same term, same payment option) are REAL and should be flagged
- Price differences BETWEEN contract types (No Upfront vs All Upfront) are expected (50-300% variation is normal)
- On-demand prices rarely change >10% - any larger change is suspicious
- Spot prices can fluctuate 20-80% normally, but >80% swings should be verified
- Always report the specific region, instance type, and pricing model when flagging issues

# Your Task
As Claude Code performing self-analysis, please provide a reflection report addressing:

1. **System Health**: Are there any concerning patterns in system resources, errors, or service status?
2. **Scrape Process**: Did all providers collect data successfully? Any timing issues or missing providers?
3. **Data Quality**: Intelligently assess anomalies - distinguish between expected variations (contract payment options, spot fluctuations) and true issues
4. **Recommendations**: What actions should be taken to improve the system?

Format your response as a professional email content (no headers needed) with:
- Clear executive summary
- Detailed findings in each area
- Specific recommendations
- Priority items that need immediate attention

Use markdown formatting:
- **Bold** for emphasis
- Bullet points with - for lists
- ## for section headers
- ### for subsection headers

Be concise but thorough. Focus on actionable insights. Remember you are Claude Code analyzing your own system."""
        
        return prompt
    
    def call_claude_for_analysis(self, prompt):
        """Call Claude Code to analyze the data"""
        try:
            # Use full path to claude command for cron compatibility
            claude_path = 'claude'
            
            # Use echo to pipe the prompt to claude with timeout
            # This avoids needing a file and uses stdin directly
            process = subprocess.Popen(
                [claude_path, '--dangerously-skip-permissions'],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            
            # Send prompt to stdin and get response with 5 minute timeout
            try:
                stdout, stderr = process.communicate(input=prompt, timeout=300)
            except subprocess.TimeoutExpired:
                process.kill()
                logger.error("Claude process timed out after 5 minutes")
                return "Error: Claude analysis timed out after 5 minutes"
            
            if process.returncode == 0:
                return stdout
            else:
                # Fallback: try with a file if stdin doesn't work
                with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
                    f.write(prompt)
                    prompt_file = f.name
                
                try:
                    result = subprocess.run([
                        claude_path,
                        '--dangerously-skip-permissions',
                        prompt_file
                    ], capture_output=True, text=True)
                    
                    if result.returncode == 0:
                        return result.stdout
                    else:
                        return f"Error calling Claude: {result.stderr}"
                finally:
                    os.unlink(prompt_file)
        except Exception as e:
            logger.error(f"Error calling Claude Code: {str(e)}")
            return f"Error calling Claude Code: {str(e)}"
    
    def send_reflection_email(self, analysis):
        """Send the reflection analysis via email"""
        msg = MIMEMultipart()
        msg['Subject'] = f"Daily System Reflection - {datetime.now().strftime('%Y-%m-%d')}"
        msg['From'] = EMAIL_USER
        msg['To'] = self.recipient
        
        # Convert markdown-style analysis to HTML
        # Basic conversion for better formatting
        html_analysis = analysis.replace('\n', '<br>\n')
        html_analysis = html_analysis.replace('**', '<strong>').replace('**', '</strong>')
        html_analysis = html_analysis.replace('# ', '<h2>').replace('\n', '</h2>\n', 1)
        html_analysis = html_analysis.replace('## ', '<h3>').replace('\n', '</h3>\n', 1)
        html_analysis = html_analysis.replace('- ', '• ')
        
        # Create email body
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ 
                    font-family: Arial, sans-serif; 
                    margin: 20px; 
                    line-height: 1.6; 
                    font-size: 11pt;
                }}
                h1 {{ 
                    color: #333; 
                    border-bottom: 2px solid #007bff; 
                    padding-bottom: 10px;
                    font-size: 16pt;
                }}
                h2 {{ 
                    color: #555; 
                    margin-top: 25px;
                    font-size: 14pt;
                }}
                h3 {{ 
                    color: #666; 
                    margin-top: 20px;
                    font-size: 12pt;
                }}
                p, li, span {{ 
                    font-size: 11pt;
                }}
                .section {{ 
                    margin-bottom: 20px;
                    font-size: 11pt;
                }}
                .meta {{ 
                    color: #888; 
                    font-size: 10pt; 
                    margin-bottom: 20px; 
                }}
                .claude-analysis {{ 
                    background-color: #f8f9fa; 
                    padding: 20px; 
                    border-radius: 8px;
                    border-left: 4px solid #007bff;
                    font-size: 11pt;
                }}
                strong {{ 
                    color: #333;
                    font-size: inherit;
                }}
                ul, ol {{
                    font-size: 11pt;
                }}
                table {{
                    font-size: 11pt;
                }}
                td, th {{
                    font-size: 11pt;
                }}
            </style>
        </head>
        <body>
            <h1>Daily System Reflection Report</h1>
            <div class="meta">
                <p>Generated by Claude Code self-analysis at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <p>Analysis performed on GPU Pricing Tracker system data</p>
            </div>
            
            <div class="claude-analysis">
                {html_analysis}
            </div>
            
            <hr style="margin-top: 40px;">
            <p style="color: #666; font-size: 12px;">
                This reflection was generated by Claude Code analyzing its own system outputs.
                The analysis includes system health, scrape effectiveness, and data quality assessments.
            </p>
        </body>
        </html>
        """
        
        msg.attach(MIMEText(html_body, 'html'))
        
        # Send email
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(EMAIL_USER, EMAIL_PASSWORD)
            server.send_message(msg)
        
        logger.info(f"Reflection email sent to {self.recipient}")
    
    def run_reflection(self):
        """Main reflection process with verification"""
        start_time = time.time()
        logger.info("Starting daily reflection analysis...")
        
        try:
            # Gather all data
            logger.info("Gathering system data...")
            system_data = self.gather_system_data()
            logger.info(f"System data gathered: {len(str(system_data))} chars")
            
            logger.info("Gathering scrape data...")
            scrape_data = self.gather_scrape_data()
            logger.info(f"Scrape data gathered: {len(scrape_data['collection_stats']['by_provider'])} providers")
            
            logger.info("Gathering data quality metrics...")
            quality_data = self.gather_data_quality()
            logger.info(f"Quality data gathered: {len(quality_data['anomalies'])} anomalies found")
            
            email_data = self.get_recent_email_content()
            
            # Create prompt
            prompt = self.create_reflection_prompt(system_data, scrape_data, quality_data, email_data)
            logger.info(f"Created prompt: {len(prompt)} characters")
            
            # Call Claude for analysis
            logger.info("Calling Claude Code for self-analysis...")
            analysis_start = time.time()
            analysis = self.call_claude_for_analysis(prompt)
            analysis_time = time.time() - analysis_start
            
            # Verify we got a meaningful response
            if not analysis or len(analysis) < 100:
                logger.error(f"Claude returned insufficient analysis: {len(analysis)} chars")
                raise ValueError("Claude analysis too short or empty")
            
            logger.info(f"Claude analysis completed in {analysis_time:.2f}s, response: {len(analysis)} chars")
            
            # Check for error messages in response
            if "error" in analysis.lower() and len(analysis) < 500:
                logger.warning(f"Possible error in Claude response: {analysis[:200]}")
            
            # Send reflection email
            logger.info("Sending reflection email...")
            self.send_reflection_email(analysis)
            
            total_time = time.time() - start_time
            logger.info(f"Daily reflection completed successfully in {total_time:.2f}s")
            
            # Log success metrics
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'reflection_success.log'), 'a') as f:
                f.write(f"{datetime.now().isoformat()},{total_time:.2f},{len(analysis)},success\n")
                
        except Exception as e:
            logger.error(f"Reflection failed: {str(e)}")
            logger.exception("Full traceback:")
            
            # Log failure
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'reflection_success.log'), 'a') as f:
                f.write(f"{datetime.now().isoformat()},0,0,failure:{str(e)}\n")
            
            # Send error notification
            self.send_error_notification(str(e))
            raise

def main():
    reflection = DailyReflection()
    reflection.run_reflection()

if __name__ == "__main__":
    main()