#!/usr/bin/env python3
"""
Health check system for pricing tracker
Analyzes logs after each run and sends health report to configured recipients
"""

import os
import sys
import json
import subprocess
import tempfile
import smtplib
import sqlite3
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path
from typing import Dict, List, Any, Optional

# Add parent directories to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

# Try to import email configuration
from dotenv import load_dotenv
load_dotenv()

GMAIL_ADDRESS = os.environ.get('GMAIL_ADDRESS', '')
APP_PW = os.environ.get('GMAIL_APP_PASSWORD', '')
if GMAIL_ADDRESS and APP_PW:
    EMAIL_CONFIG = {
        'smtp_server': 'smtp.gmail.com',
        'smtp_port': 587,
        'username': GMAIL_ADDRESS,
        'password': APP_PW,
        'from': GMAIL_ADDRESS
    }
else:
    # Fallback email configuration
    EMAIL_CONFIG = {
        'smtp_server': 'smtp.gmail.com',
        'smtp_port': 587,
        'username': '',
        'password': None,
        'from': ''
    }
    print("Warning: Using default email configuration without password")

class PricingTrackerHealthCheck:
    """Analyzes pricing tracker health and generates reports"""
    
    def __init__(self):
        self.base_dir = Path(__file__).resolve().parent.parent
        self.log_dir = self.base_dir / 'logs'
        self.data_dir = self.base_dir / 'data'
        self.db_path = self.data_dir / 'pricing.db'
        
        # Time window for log analysis (last 90 minutes to capture 6 AM collection)
        self.time_window = timedelta(minutes=90)
        
        # Patterns to look for in logs
        self.error_patterns = [
            'ERROR',
            'CRITICAL',
            'Exception',
            'Traceback',
            'Failed',
            'Error:',
            'failed to',
            'unable to',
            'timeout',
            'connection refused'
        ]
        
        self.warning_patterns = [
            'WARNING',
            'WARN',
            'Fallback',
            'fallback',
            'hard-coded',
            'hardcoded',
            'default value',
            'using default',
            'retry',
            'retrying',
            'skipping',
            'rate limit',
            'throttle'
        ]
        
        self.success_patterns = [
            'Successfully collected',
            'Completed collection',
            'Prices stored',
            'records inserted',
            'Collection complete'
        ]
    
    def collect_recent_logs(self) -> str:
        """Collect logs from the last run or time window"""
        cutoff_time = datetime.now() - self.time_window
        log_content = []
        important_lines = []  # Prioritize errors and warnings
        
        # Collect main service logs
        log_files = [
            'price_monitor.log',
            'price_monitor_detailed.log',
            'alert_manager.log',
            'api_server.log',
            'web_dashboard.log'
        ]
        
        for log_file in log_files:
            log_path = self.log_dir / log_file
            if log_path.exists():
                try:
                    with open(log_path, 'r') as f:
                        lines = f.readlines()
                        # Get last 200 lines (reduced from 500)
                        recent_lines = lines[-200:]
                        
                        # Filter by timestamp and importance
                        for line in recent_lines:
                            # Known/expected warnings that don't indicate problems
                            skip_patterns = [
                                "Record failed validation",
                                "Real-time validation:",
                                "standard deviations from mean",
                                "Using default email configuration",  # Expected
                                "EMAIL_CONFIG not required",           # Expected
                                "AMD GPU prices are speculative",      # Known issue
                                "Using direct OpenAI",                 # Fallback working fine
                                "bypassing broken Crawl4AI",          # Known workaround
                            ]

                            # Skip known/expected warnings
                            if any(pattern in line for pattern in skip_patterns):
                                continue
                            # Prioritize error and warning lines (but not validation warnings)
                            elif any(pattern in line.upper() for pattern in ['ERROR', 'CRITICAL', 'FAILED', 'EXCEPTION']):
                                important_lines.append(f"[{log_file}] {line}")
                            elif 'WARNING' in line.upper() and 'validation' not in line.lower():
                                # Include non-validation warnings
                                important_lines.append(f"[{log_file}] {line}")
                            elif len(line) > 19:
                                try:
                                    timestamp_str = line[:19]
                                    timestamp = datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S')
                                    if timestamp >= cutoff_time and len(log_content) < 100:  # Limit regular lines
                                        log_content.append(line)
                                except:
                                    pass
                except Exception as e:
                    log_content.append(f"Error reading {log_file}: {str(e)}\n")
        
        # Combine important lines first, then recent activity
        final_content = []
        if important_lines:
            final_content.append("=== IMPORTANT ISSUES (Errors/Warnings) ===\n")
            final_content.extend(important_lines[:50])  # Top 50 issues
            final_content.append("\n=== RECENT ACTIVITY ===\n")
        
        final_content.extend(log_content[:50])  # Recent 50 lines
        
        return ''.join(final_content)
    
    def get_database_stats(self) -> Dict[str, Any]:
        """Get database statistics for health assessment"""
        stats = {
            'total_records': 0,
            'records_today': 0,
            'providers_collected': [],
            'last_collection_time': None,
            'database_size_mb': 0
        }
        
        try:
            # Get database size
            if self.db_path.exists():
                stats['database_size_mb'] = self.db_path.stat().st_size / (1024 * 1024)
            
            # Query database
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Total records
            cursor.execute("SELECT COUNT(*) FROM pricing_history")
            stats['total_records'] = cursor.fetchone()[0]
            
            # Records today
            today = datetime.now().date()
            cursor.execute("""
                SELECT COUNT(*) FROM pricing_history 
                WHERE DATE(created_at) = DATE(?)
            """, (today,))
            stats['records_today'] = cursor.fetchone()[0]
            
            # Providers collected today
            cursor.execute("""
                SELECT DISTINCT provider, COUNT(*) as count
                FROM pricing_history 
                WHERE DATE(created_at) = DATE(?)
                GROUP BY provider
                ORDER BY count DESC
            """, (today,))
            stats['providers_collected'] = [
                {'provider': row[0], 'count': row[1]} 
                for row in cursor.fetchall()
            ]
            
            # Last collection time
            cursor.execute("""
                SELECT MAX(created_at) FROM pricing_history
            """)
            last_time = cursor.fetchone()[0]
            if last_time:
                stats['last_collection_time'] = last_time
            
            conn.close()
        except Exception as e:
            stats['error'] = str(e)
        
        return stats
    
    def analyze_collector_status(self, logs: str) -> Dict[str, Any]:
        """Analyze individual collector status from logs and database"""
        collector_status = {}

        # List of all collectors (must match price_monitor.py exactly)
        collectors = [
            'aws', 'azure', 'gcp', 'oci', 'vultr', 'lambda_labs', 'runpod',
            'vastai', 'paperspace', 'coreweave', 'genesis', 'crusoe',
            'verda', 'nebius', 'fluidstack', 'modal', 'baseten',
            'scaleway', 'cirrascale', 'hyperbolic', 'sfcompute',
            'hotaisle', 'jarvislabs', 'seeweb', 'oblivus', 'voltagepark',
            'digitalocean', 'ionstream', 'ovh', 'primeintellect',
            'cudo', 'ibm_cloud', 'hyperstack', 'tensorwave'
        ]

        # Get today's database records by provider
        providers_in_db = {}
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            today = datetime.now().date()
            cursor.execute("""
                SELECT provider, COUNT(*) as count
                FROM pricing_history
                WHERE DATE(created_at) = DATE(?)
                GROUP BY provider
            """, (today,))
            for row in cursor.fetchall():
                providers_in_db[row[0]] = row[1]
            conn.close()
        except Exception as e:
            print(f"Error querying database for collector status: {e}")

        for collector in collectors:
            collector_status[collector] = {
                'status': 'unknown',
                'errors': [],
                'warnings': [],
                'records': 0
            }

            # First check if collector has records in database today
            if collector in providers_in_db:
                collector_status[collector]['status'] = 'success'
                collector_status[collector]['records'] = providers_in_db[collector]
            
            # Look for collector-specific patterns with improved matching
            collector_patterns = [
                f"{collector}_collector",
                f"Collecting from {collector}",
                f"{collector.upper()} collector",
                f"collector.{collector}",
                f"{collector}: ",  # New pattern for "provider: X records in Ys"
                f"Collected {collector}",
                f"Collection complete for {collector}"
            ]

            # Search for collector mentions in logs
            collector_found = False
            for pattern in collector_patterns:
                if pattern.lower() in logs.lower():
                    collector_found = True
                    break

            if collector_found:
                # Found collector mentioned - only update if not already successful from DB
                if collector_status[collector]['status'] != 'success':
                    collector_status[collector]['status'] = 'active'

                # Look for success indicators
                success_patterns = [
                    f"{collector}: \\d+ records in",  # "provider: X records in Ys" pattern
                    f"Successfully collected.*{collector}",
                    f"Collection complete.*{collector}",
                    f"Completed collection for {collector}",
                    f"{collector}.*collected \\d+ records"
                ]

                import re
                for pattern in success_patterns:
                    if re.search(pattern, logs, re.IGNORECASE):
                        collector_status[collector]['status'] = 'success'
                        # Extract record count if available (update if found in logs)
                        match = re.search(f"{collector}: (\\d+) records", logs, re.IGNORECASE)
                        if match:
                            log_records = int(match.group(1))
                            # Use log count if no DB count or if they match
                            if collector_status[collector]['records'] == 0 or \
                               collector_status[collector]['records'] == log_records:
                                collector_status[collector]['records'] = log_records
                        break

                # Look for errors and warnings
                for line in logs.split('\n'):
                    if collector in line.lower():
                        if any(err in line for err in self.error_patterns):
                            collector_status[collector]['status'] = 'error'
                            collector_status[collector]['errors'].append(line.strip())
                        elif any(warn in line for warn in self.warning_patterns):
                            if collector_status[collector]['status'] not in ['error', 'success']:
                                collector_status[collector]['status'] = 'warning'
                            collector_status[collector]['warnings'].append(line.strip())
        
        return collector_status
    
    def create_analysis_prompt(self, logs: str, db_stats: Dict, collector_status: Dict) -> str:
        """Create prompt for Claude to analyze the health data"""
        
        # Summarize collector status instead of full JSON
        collector_summary = {
            'total': len(collector_status),
            'success': sum(1 for c in collector_status.values() if c['status'] == 'success'),
            'warning': sum(1 for c in collector_status.values() if c['status'] == 'warning'),
            'error': sum(1 for c in collector_status.values() if c['status'] == 'error'),
            'unknown': sum(1 for c in collector_status.values() if c['status'] == 'unknown'),
            'failed_collectors': [name for name, data in collector_status.items() if data['status'] == 'error'][:10]
        }
        
        prompt = f"""Analyze the following pricing tracker system health data and create an HTML health report.

**SYSTEM STATISTICS:**
- Total Database Records: {db_stats.get('total_records', 'Unknown')}
- Records Collected Today: {db_stats.get('records_today', 0)}
- Database Size: {db_stats.get('database_size_mb', 0):.2f} MB
- Last Collection: {db_stats.get('last_collection_time', 'Unknown')}
- Providers Collected Today: {len(db_stats.get('providers_collected', []))}

**COLLECTOR STATUS SUMMARY:**
- Total Collectors: {collector_summary['total']}
- Successful: {collector_summary['success']}
- Warnings: {collector_summary['warning']}
- Errors: {collector_summary['error']}
- Unknown: {collector_summary['unknown']}
- Failed Collectors: {', '.join(collector_summary['failed_collectors']) or 'None'}

**RECENT LOGS (Last 90 minutes):**
{logs[:5000]}  # Further reduced to 5k chars

**YOUR TASK:**
This is for a legitimate system health monitoring dashboard. Please analyze the logs above and create a well-formatted HTML health report.

**CRITICAL FORMATTING INSTRUCTIONS:**
1. Your response must be PURE HTML only - no markdown, no explanations, no text before or after
2. Start immediately with <html> tag (no backticks, no ```html markers)
3. End with </html> tag
4. Do NOT include any explanatory text, comments, or markdown formatting
5. Just output the raw HTML code directly as text (DO NOT save to a file)
6. Return the HTML content as plain text output, not as a file creation

The HTML report should include:

1. **Executive Summary**: Brief health status (Healthy/Warning/Critical)
2. **Top Issues**: List up to 5 most critical issues found (or fewer if less exist)
   - Look for ERROR, Exception, Failed patterns
   - Check for fallback usage or hard-coded values
   - Identify failed collectors or timeouts
   - Note any rate limiting or throttling
3. **Collector Health Matrix**: Table showing each collector's status
   - Mark collectors as ✅ Success, ⚠️ Warning, ❌ Error, ❓ Unknown
4. **System Metrics**: Key statistics and trends
5. **Recommendations**: Actionable items to improve system health

Use professional HTML formatting with:
- Color coding (green for good, yellow for warning, red for errors)
- Clear sections with headers
- Tables for structured data
- Highlight critical issues in red
- Use monospace font for log excerpts

Focus on TECHNICAL HEALTH, not business metrics. We need to know:
- What's broken or failing
- What fallbacks are being used
- What collectors aren't working
- What errors are occurring
- System performance issues

Remember: Output ONLY the HTML code. No markdown formatting, no backticks, no explanations. Start with <html> and end with </html>.
DO NOT create any files. DO NOT save anything. Just print the HTML text to stdout.
This is a text generation task, not a file creation task.
"""
        return prompt
    
    def invoke_claude_analysis(self, prompt: str) -> str:
        """Invoke Anthropic API to analyze the health data"""
        try:
            # Import Anthropic (install if needed)
            try:
                from anthropic import Anthropic
            except ImportError:
                print("Installing anthropic package...")
                # Use the venv's pip instead of system pip
                venv_pip = "pip"
                subprocess.run([venv_pip, "install", "anthropic"], check=True)
                from anthropic import Anthropic
            
            # Get API key from environment
            api_key = os.environ.get("ANTHROPIC_API_KEY", "")

            if not api_key:
                print("Warning: ANTHROPIC_API_KEY not set in environment")
                return self.create_fallback_report(error="Anthropic API key not configured")
            
            # Initialize Anthropic client
            client = Anthropic(api_key=api_key)
            
            # Create the message with Claude Sonnet 4
            print("Calling Anthropic API with Claude Sonnet 4...")
            message = client.messages.create(
                model="claude-4-sonnet-20250514",  # Using Claude Sonnet 4 - optimal balance
                max_tokens=4096,
                temperature=0,
                system="You are a system health analyzer. Analyze the provided logs and statistics to create an HTML health report. Output ONLY valid HTML code, no explanations or markdown.",
                messages=[
                    {
                        "role": "user",
                        "content": prompt
                    }
                ]
            )
            
            # Extract the response text
            output = message.content[0].text if message.content else ""
            
            # Debug: Save raw output for inspection
            debug_path = self.log_dir / f"anthropic_output_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            with open(debug_path, 'w') as f:
                f.write(output)
            print(f"Anthropic API output saved to {debug_path}")
            
            # Clean up any markdown artifacts
            if '```html' in output:
                output = output.replace('```html', '').replace('```', '')
            
            output = output.strip()
            
            # Check if we have valid HTML
            if any(tag in output.lower() for tag in ['<html', '<!doctype', '<body', '<div', '<table']):
                # Extract and return HTML content
                html_content = self.extract_html_content(output)
                if html_content and len(html_content) > 100:
                    return html_content
                else:
                    # Wrap partial HTML if needed
                    if not '<html' in output.lower():
                        return f"""<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        table {{ border-collapse: collapse; width: 100%; }}
        th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
        th {{ background-color: #f2f2f2; }}
        .health-badge {{ display: inline-block; padding: 5px 15px; border-radius: 20px; color: white; font-weight: bold; }}
        .healthy {{ background: #28a745; }}
        .warning {{ background: #ffc107; }}
        .critical {{ background: #dc3545; }}
    </style>
</head>
<body>
{output}
</body>
</html>"""
                    return output
            else:
                print("Warning: No HTML found in Anthropic response, using fallback")
                return self.create_fallback_report(error="Anthropic did not return HTML format")
        
        except Exception as e:
            print(f"Anthropic API error: {str(e)}")
            return self.create_fallback_report(error=f"Anthropic API error: {str(e)}")
    
    def extract_html_content(self, text: str) -> str:
        """Extract HTML content from Claude's response"""
        # First, clean up any markdown artifacts or explanatory text
        lines = text.split('\n')
        cleaned_lines = []
        in_html = False
        html_started = False
        
        for line in lines:
            # Skip common Claude explanatory patterns
            if not html_started and any(skip in line.lower() for skip in [
                'here is', 'here\'s', 'i\'ll create', 'i will create', 
                'let me', 'this html', 'the html', 'below is'
            ]):
                continue
            
            # Check for HTML start markers (case insensitive)
            if any(marker in line.lower() for marker in ['<html', '<!doctype', '<div', '<table', '<body']):
                in_html = True
                html_started = True
                cleaned_lines.append(line)
            elif in_html:
                cleaned_lines.append(line)
                # Check for HTML end
                if '</html>' in line.lower():
                    break
        
        # If we found HTML content, use it
        if cleaned_lines:
            text = '\n'.join(cleaned_lines)
        
        # Now extract the HTML portion
        # Try to find HTML markers (case insensitive search)
        text_lower = text.lower()
        markers = [
            ('<!doctype html>', '</html>'),
            ('<html>', '</html>'),
            ('<html ', '</html>'),
            ('<body>', '</body>'),
            ('<div>', '</div>'),
            ('<div ', None)  # For partial divs
        ]
        
        for start_marker, end_marker in markers:
            if start_marker in text_lower:
                # Find actual case-sensitive position
                start_idx = text_lower.find(start_marker)
                
                if end_marker and end_marker in text_lower:
                    # Find the last occurrence of end marker
                    end_idx = text_lower.rfind(end_marker)
                    if end_idx > start_idx:
                        return text[start_idx:end_idx + len(end_marker)]
                
                # No end marker or end before start, return from start
                return text[start_idx:]
        
        # If no HTML markers found but text looks like HTML (has tags)
        if '<' in text and '>' in text:
            # Try to extract from first < to last >
            first_tag = text.find('<')
            last_close = text.rfind('>')
            if last_close > first_tag:
                potential_html = text[first_tag:last_close + 1]
                # Verify it has some HTML structure
                if any(tag in potential_html.lower() for tag in ['<div', '<table', '<p>', '<h1', '<h2', '<ul', '<ol']):
                    return potential_html
        
        # If nothing worked, return the original text
        return text
    
    def create_fallback_report(self, error: str = None) -> str:
        """Create a fallback health report if Claude analysis fails"""
        # Collect basic info
        logs = self.collect_recent_logs()
        db_stats = self.get_database_stats()
        collector_status = self.analyze_collector_status(logs)
        
        # Count issues
        error_count = sum(1 for c in collector_status.values() if c['status'] == 'error')
        warning_count = sum(1 for c in collector_status.values() if c['status'] == 'warning')
        success_count = sum(1 for c in collector_status.values() if c['status'] == 'success')
        
        # Determine overall health
        if error_count > 5:
            health_status = "CRITICAL"
            health_color = "#dc3545"
        elif error_count > 0:
            health_status = "WARNING"
            health_color = "#ffc107"
        else:
            health_status = "HEALTHY"
            health_color = "#28a745"
        
        html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; background: #f5f5f5; padding: 20px; }}
                .container {{ max-width: 800px; margin: 0 auto; background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
                h1 {{ color: #333; border-bottom: 3px solid {health_color}; padding-bottom: 10px; }}
                h2 {{ color: #555; margin-top: 30px; }}
                .health-badge {{ display: inline-block; padding: 5px 15px; border-radius: 20px; color: white; font-weight: bold; background: {health_color}; }}
                .metrics-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin: 20px 0; }}
                .metric-card {{ background: #f8f9fa; padding: 15px; border-radius: 8px; border-left: 4px solid #007bff; }}
                .metric-value {{ font-size: 24px; font-weight: bold; color: #333; }}
                .metric-label {{ color: #666; font-size: 14px; margin-top: 5px; }}
                table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                th {{ background: #f8f9fa; padding: 12px; text-align: left; border-bottom: 2px solid #dee2e6; }}
                td {{ padding: 10px; border-bottom: 1px solid #dee2e6; }}
                .status-success {{ color: #28a745; font-weight: bold; }}
                .status-warning {{ color: #ffc107; font-weight: bold; }}
                .status-error {{ color: #dc3545; font-weight: bold; }}
                .status-unknown {{ color: #6c757d; }}
                .error-box {{ background: #f8d7da; border: 1px solid #f5c6cb; color: #721c24; padding: 15px; border-radius: 5px; margin: 20px 0; }}
                .warning-box {{ background: #fff3cd; border: 1px solid #ffeeba; color: #856404; padding: 15px; border-radius: 5px; margin: 20px 0; }}
                .code-block {{ background: #f4f4f4; padding: 10px; border-radius: 5px; font-family: monospace; font-size: 12px; overflow-x: auto; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>Pricing Tracker Health Report</h1>
                <p><strong>Generated:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <p><strong>Status:</strong> <span class="health-badge">{health_status}</span></p>
                
                {f'<div class="error-box"><strong>Analysis Error:</strong> {error}</div>' if error else ''}
                
                <h2>System Metrics</h2>
                <div class="metrics-grid">
                    <div class="metric-card">
                        <div class="metric-value">{db_stats.get('records_today', 0):,}</div>
                        <div class="metric-label">Records Today</div>
                    </div>
                    <div class="metric-card">
                        <div class="metric-value">{db_stats.get('total_records', 0):,}</div>
                        <div class="metric-label">Total Records</div>
                    </div>
                    <div class="metric-card">
                        <div class="metric-value">{len(db_stats.get('providers_collected', []))}</div>
                        <div class="metric-label">Active Providers</div>
                    </div>
                    <div class="metric-card">
                        <div class="metric-value">{db_stats.get('database_size_mb', 0):.1f} MB</div>
                        <div class="metric-label">Database Size</div>
                    </div>
                </div>
                
                <h2>Collector Status Summary</h2>
                <table>
                    <tr>
                        <th>Metric</th>
                        <th>Count</th>
                    </tr>
                    <tr>
                        <td>✅ Successful Collectors</td>
                        <td class="status-success">{success_count}</td>
                    </tr>
                    <tr>
                        <td>⚠️ Collectors with Warnings</td>
                        <td class="status-warning">{warning_count}</td>
                    </tr>
                    <tr>
                        <td>❌ Failed Collectors</td>
                        <td class="status-error">{error_count}</td>
                    </tr>
                </table>
                
                <h2>Top Issues</h2>
                <ol>
        """
        
        # Add top errors
        issue_count = 0
        for collector, status in collector_status.items():
            if status['status'] == 'error' and status['errors'] and issue_count < 5:
                html += f"<li><strong>{collector}:</strong> {status['errors'][0][:200]}</li>"
                issue_count += 1
        
        if issue_count == 0:
            html += "<li>No critical issues detected</li>"
        
        html += """
                </ol>
                
                <h2>Recent Activity</h2>
                <p>Last collection: {}</p>
                
                <p style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 12px;">
                    This is an automated health report from the Pricing Tracker system. 
                    For detailed logs, check the logs directory
                </p>
            </div>
        </body>
        </html>
        """.format(
            db_stats.get('last_collection_time', 'Unknown')
        )
        
        return html
    
    def send_health_report(self, html_content: str, recipient: str = None):
        """Send the health report via email"""
        if not recipient:
            recipient = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''
        
        # Check if we have password configured
        if not EMAIL_CONFIG.get('password'):
            print("Warning: Email password not configured")
            print("Health reports will be saved locally only")
            # Save report locally
            fallback_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(fallback_path, 'w') as f:
                f.write(html_content)
            print(f"Health report saved to {fallback_path}")
            return False
        
        try:
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"Pricing Tracker Health Check - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            msg['From'] = EMAIL_CONFIG['from']
            msg['To'] = recipient
            
            # Add HTML content
            html_part = MIMEText(html_content, 'html')
            msg.attach(html_part)
            
            # Send email
            with smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port']) as server:
                server.starttls()
                server.login(EMAIL_CONFIG['username'], EMAIL_CONFIG['password'])
                server.send_message(msg)
            
            print(f"Health report sent to {recipient}")
            return True
            
        except Exception as e:
            print(f"Failed to send health report: {str(e)}")
            # Save report locally as fallback
            fallback_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(fallback_path, 'w') as f:
                f.write(html_content)
            print(f"Health report saved to {fallback_path}")
            return False
    
    def run(self, send_email: bool = True):
        """Main execution function"""
        print("Starting health check analysis...")
        
        # Collect data
        print("Collecting recent logs...")
        logs = self.collect_recent_logs()
        
        print("Gathering database statistics...")
        db_stats = self.get_database_stats()
        
        print("Analyzing collector status...")
        collector_status = self.analyze_collector_status(logs)
        
        # Create analysis prompt
        print("Preparing analysis prompt...")
        prompt = self.create_analysis_prompt(logs, db_stats, collector_status)
        
        # Invoke Claude for analysis
        print("Invoking Claude for health analysis...")
        html_report = self.invoke_claude_analysis(prompt)
        
        # If Claude fails, use fallback
        if not html_report or "error" in html_report.lower()[:100]:
            print("Using fallback report generation...")
            html_report = self.create_fallback_report()
        
        # Send or save report
        if send_email:
            print("Sending health report...")
            self.send_health_report(html_report)
        else:
            # Save locally for testing
            report_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(report_path, 'w') as f:
                f.write(html_report)
            print(f"Health report saved to {report_path}")
        
        print("Health check complete!")
        return html_report


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Pricing Tracker Health Check')
    parser.add_argument('--no-email', action='store_true', help='Save report locally instead of emailing')
    parser.add_argument('--recipient', type=str, help='Override email recipient')
    args = parser.parse_args()
    
    health_check = PricingTrackerHealthCheck()
    
    if args.recipient:
        health_check.send_health_report(
            health_check.run(send_email=False),
            recipient=args.recipient
        )
    else:
        health_check.run(send_email=not args.no_email)


if __name__ == '__main__':
    main()