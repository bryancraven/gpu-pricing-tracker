#!/usr/bin/env python3
"""
Health check system using headless Claude Code
Analyzes logs after each run and sends health report to configured recipients
Uses claude -p for read-only analysis with extended thinking time
"""

import os
import sys
import json
import subprocess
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

# Load email configuration from environment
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
    EMAIL_CONFIG = {
        'smtp_server': 'smtp.gmail.com',
        'smtp_port': 587,
        'username': '',
        'password': None,
        'from': ''
    }


class ClaudeCodeHealthCheck:
    """Analyzes pricing tracker health using headless Claude Code"""

    def __init__(self):
        self.base_dir = Path(__file__).resolve().parent.parent
        self.log_dir = self.base_dir / 'logs'
        self.data_dir = self.base_dir / 'data'
        self.db_path = self.data_dir / 'pricing.db'
        self.time_window = timedelta(minutes=90)

    def collect_recent_logs(self) -> str:
        """Collect logs from the last run or time window"""
        cutoff_time = datetime.now() - self.time_window
        log_content = []
        important_lines = []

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
                        recent_lines = lines[-200:]

                        for line in recent_lines:
                            # Skip known/expected warnings
                            skip_patterns = [
                                "Record failed validation",
                                "Real-time validation:",
                                "standard deviations from mean",
                                "Using default email configuration",
                                "EMAIL_CONFIG not required",
                                "AMD GPU prices are speculative",
                                "Using direct OpenAI",
                                "bypassing broken Crawl4AI",
                            ]

                            if any(pattern in line for pattern in skip_patterns):
                                continue
                            elif any(pattern in line.upper() for pattern in ['ERROR', 'CRITICAL', 'FAILED', 'EXCEPTION']):
                                important_lines.append(f"[{log_file}] {line}")
                            elif 'WARNING' in line.upper() and 'validation' not in line.lower():
                                important_lines.append(f"[{log_file}] {line}")
                            elif len(line) > 19:
                                try:
                                    timestamp_str = line[:19]
                                    timestamp = datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S')
                                    if timestamp >= cutoff_time and len(log_content) < 100:
                                        log_content.append(line)
                                except:
                                    pass
                except Exception as e:
                    log_content.append(f"Error reading {log_file}: {str(e)}\n")

        final_content = []
        if important_lines:
            final_content.append("=== IMPORTANT ISSUES (Errors/Warnings) ===\n")
            final_content.extend(important_lines[:50])
            final_content.append("\n=== RECENT ACTIVITY ===\n")

        final_content.extend(log_content[:50])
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
            if self.db_path.exists():
                stats['database_size_mb'] = self.db_path.stat().st_size / (1024 * 1024)

            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM pricing_history")
            stats['total_records'] = cursor.fetchone()[0]

            today = datetime.now().date()
            cursor.execute("""
                SELECT COUNT(*) FROM pricing_history
                WHERE snapshot_date = ?
            """, (today.isoformat(),))
            stats['records_today'] = cursor.fetchone()[0]

            cursor.execute("""
                SELECT DISTINCT provider, COUNT(*) as count
                FROM pricing_history
                WHERE snapshot_date = ?
                GROUP BY provider
                ORDER BY count DESC
            """, (today.isoformat(),))
            stats['providers_collected'] = [
                {'provider': row[0], 'count': row[1]}
                for row in cursor.fetchall()
            ]

            cursor.execute("SELECT MAX(created_at) FROM pricing_history")
            last_time = cursor.fetchone()[0]
            if last_time:
                stats['last_collection_time'] = last_time

            # Sanity check: Flag absurdly low prices (< $0.01/GPU) for datacenter GPUs
            # This catches data corruption bugs where per-GPU prices get stored as total-instance
            cursor.execute("""
                SELECT provider, gpu_type, instance_type, price_per_gpu_usd, gpu_count
                FROM normalized_pricing
                WHERE price_per_gpu_usd < 0.01
                AND gpu_type IN ('H100', 'H100_SXM', 'H200', 'H200_SXM', 'A100', 'A100_SXM',
                                 'MI300X', 'MI325X', 'B200', 'B200_SXM', 'B300_SXM', 'L40S', 'GH200', 'GB200')
                AND snapshot_date >= date('now', '-1 day')
                LIMIT 10
            """)
            absurd_prices = cursor.fetchall()
            if absurd_prices:
                stats['absurd_prices'] = [
                    {'provider': row[0], 'gpu_type': row[1], 'instance_type': row[2],
                     'price_per_gpu': row[3], 'gpu_count': row[4]}
                    for row in absurd_prices
                ]

            conn.close()
        except Exception as e:
            stats['error'] = str(e)

        return stats

    def analyze_collector_status(self, logs: str) -> Dict[str, Any]:
        """Analyze individual collector status from logs and database"""
        collector_status = {}

        # Updated Jan 11, 2026: Removed disabled collectors, added missing active ones
        collectors = [
            'aws', 'azure', 'gcp', 'oci', 'vultr', 'lambda_labs', 'runpod',
            'vastai', 'coreweave', 'genesis', 'crusoe',
            'verda', 'nebius', 'fluidstack', 'modal',
            'scaleway', 'cirrascale', 'hyperbolic', 'sfcompute',
            'hotaisle', 'jarvislabs', 'seeweb', 'oblivus', 'voltagepark',
            'digitalocean', 'ionstream', 'ovh', 'primeintellect',
            'cudo', 'hyperstack', 'tensorwave',
            'globalscale', 'sesterce', 'sharonai', 'togetherai'
        ]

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

            if collector in providers_in_db:
                collector_status[collector]['status'] = 'success'
                collector_status[collector]['records'] = providers_in_db[collector]

            collector_patterns = [
                f"{collector}_collector",
                f"Collecting from {collector}",
                f"{collector.upper()} collector",
                f"collector.{collector}",
                f"{collector}: ",
                f"Collected {collector}",
                f"Collection complete for {collector}"
            ]

            collector_found = False
            for pattern in collector_patterns:
                if pattern.lower() in logs.lower():
                    collector_found = True
                    break

            if collector_found:
                if collector_status[collector]['status'] != 'success':
                    collector_status[collector]['status'] = 'active'

                import re
                success_patterns = [
                    f"{collector}: \\d+ records in",
                    f"Successfully collected.*{collector}",
                    f"Collection complete.*{collector}",
                    f"Completed collection for {collector}",
                    f"{collector}.*collected \\d+ records"
                ]

                for pattern in success_patterns:
                    if re.search(pattern, logs, re.IGNORECASE):
                        collector_status[collector]['status'] = 'success'
                        match = re.search(f"{collector}: (\\d+) records", logs, re.IGNORECASE)
                        if match:
                            log_records = int(match.group(1))
                            if collector_status[collector]['records'] == 0 or \
                               collector_status[collector]['records'] == log_records:
                                collector_status[collector]['records'] = log_records
                        break

                for line in logs.split('\n'):
                    if collector in line.lower():
                        if any(err in line for err in ['ERROR', 'CRITICAL', 'Exception', 'Failed']):
                            collector_status[collector]['status'] = 'error'
                            collector_status[collector]['errors'].append(line.strip())
                        elif any(warn in line for warn in ['WARNING', 'WARN', 'Fallback']):
                            if collector_status[collector]['status'] not in ['error', 'success']:
                                collector_status[collector]['status'] = 'warning'
                            collector_status[collector]['warnings'].append(line.strip())

        return collector_status

    def create_analysis_prompt(self, logs: str, db_stats: Dict, collector_status: Dict) -> str:
        """Create prompt for Claude Code to analyze the health data"""

        collector_summary = {
            'total': len(collector_status),
            'success': sum(1 for c in collector_status.values() if c['status'] == 'success'),
            'warning': sum(1 for c in collector_status.values() if c['status'] == 'warning'),
            'error': sum(1 for c in collector_status.values() if c['status'] == 'error'),
            'unknown': sum(1 for c in collector_status.values() if c['status'] == 'unknown'),
            'failed_collectors': [name for name, data in collector_status.items() if data['status'] == 'error'][:10]
        }

        # Format absurd prices details if any
        absurd_prices_detail = ""
        if db_stats.get('absurd_prices'):
            absurd_prices_detail = "\n**⚠️ ABSURD PRICES DETECTED (< $0.01/GPU):**\n"
            for ap in db_stats['absurd_prices'][:5]:
                absurd_prices_detail += f"- {ap['provider']}: {ap['gpu_type']} {ap['instance_type']} = ${ap['price_per_gpu']:.4f}/GPU (gpu_count={ap['gpu_count']})\n"
            absurd_prices_detail += "ACTION REQUIRED: These records likely have price_type/gpu_count mismatch. Delete and investigate collector.\n"

        prompt = f"""Analyze the following pricing tracker system health data and create an HTML health report.

**SYSTEM STATISTICS:**
- Total Database Records: {db_stats.get('total_records', 'Unknown'):,}
- Records Collected Today: {db_stats.get('records_today', 0):,}
- Database Size: {db_stats.get('database_size_mb', 0):.2f} MB
- Last Collection: {db_stats.get('last_collection_time', 'Unknown')}
- Providers Collected Today: {len(db_stats.get('providers_collected', []))}
- Absurd Prices Detected: {len(db_stats.get('absurd_prices', []))} {'⚠️ CRITICAL: Data corruption detected!' if db_stats.get('absurd_prices') else '✅ None'}
{absurd_prices_detail}
**COLLECTOR STATUS SUMMARY:**
- Total Collectors: {collector_summary['total']}
- Successful: {collector_summary['success']}
- Warnings: {collector_summary['warning']}
- Errors: {collector_summary['error']}
- Unknown: {collector_summary['unknown']}
- Failed Collectors: {', '.join(collector_summary['failed_collectors']) or 'None'}

**IMPORTANT ANALYSIS GUIDELINES (MUST FOLLOW):**

1. **VastAI is a peer-to-peer GPU marketplace** - Available instances change constantly as renters join/leave. Record counts of 20-100 are NORMAL, not a failure. Do NOT compare to historical instance types or flag "coverage loss."

2. **Paperspace is DISABLED** - Acquired by DigitalOcean. Skip from failure analysis entirely. Do not report any issues for Paperspace.

3. **SFCompute** - Instance types include cluster size x duration combos (h100_8x_1hr, h100_32x_1w). Availability varies by what's bookable. Only flag if <5 records (complete failure).

4. **PrimeIntellect is excluded from analysis** - It's a marketplace aggregator. Do not report coverage issues.

5. **For static providers (AWS, Lambda Labs, CoreWeave)**: A drop of >50% in record count compared to their typical daily average IS significant and should be flagged.

6. **Tier classification for severity**:
   - Tier 1 CSPs (AWS, Azure, GCP, OCI): Critical only if <50 records or complete failure
   - Tier 2 (Lambda, CoreWeave, RunPod, etc.): Warning only if <10 records
   - Tier 3 volatile (SFCompute, Hotaisle, etc.): Info only if <5 records

7. **DO NOT report "instance type coverage loss"** - This metric creates false positives due to baseline drift. Instead focus on:
   - Complete failures (0 records from a normally-active provider)
   - Record count drops >80% from typical daily average
   - Absurd prices (data corruption)
   - Actual errors/exceptions in logs

**RECENT LOGS (Last 90 minutes):**
{logs[:8000]}

**YOUR TASK:**
Analyze the logs and create a professional HTML health report that includes:

1. **Executive Summary**: Brief overall health status (Healthy/Warning/Critical)
2. **Top Critical Issues**: List up to 5 most important issues requiring attention
   - Errors, exceptions, failed collectors
   - Hard-coded values or fallbacks being used
   - Timeouts, rate limiting, or connection issues
3. **Collector Health Matrix**: Detailed table showing each collector's status
   - Use ✅ Success, ⚠️ Warning, ❌ Error, ❓ Unknown
   - Show record counts where available
4. **System Metrics**: Database stats, collection performance
5. **Recent Activity Highlights**: Key events from last collection
6. **Recommendations**: 3-5 actionable items to improve health

**CRITICAL OUTPUT INSTRUCTIONS:**
1. WRITE a professional HTML health report file (will be specified in system prompt)
2. Use PURE HTML - start with <html>, end with </html>
3. NO markdown wrappers, NO code blocks, just valid HTML
4. MUST BE OUTLOOK-COMPATIBLE (Microsoft Word HTML engine):
   - Use TABLE layouts for all structured content (NO CSS Grid, NO Flexbox)
   - Use INLINE STYLES on every element (Outlook ignores <style> tags inconsistently)
   - Use solid background colors ONLY (NO gradients, NO background images)
   - NO pseudo-elements (::before, ::after), NO transforms, NO transitions
   - Use basic HTML tables with <td bgcolor="#color" style="..."> for layout
   - Keep CSS to simple properties: font-family, font-size, color, background-color, padding, margin, border
5. Color coding: green backgrounds (#d4edda) for good, yellow (#fff3cd) for warning, red (#f8d7da) for error
6. Layout: Use nested tables for metric cards (3 columns of 2 rows = 6 metrics)
7. All text styling via inline style="font-family: Arial, sans-serif; font-size: 14px; color: #333;"

Focus on TECHNICAL HEALTH: what's broken, what needs fixing, what's degraded.
This is an automated monitoring report for a production GPU pricing intelligence system.
EMAIL CLIENT: Microsoft Outlook desktop (Word HTML engine) - MUST render correctly.
"""
        return prompt

    def invoke_claude_code_analysis(self, prompt: str) -> str:
        """Invoke Claude Code in headless mode for analysis"""
        try:
            print("Invoking Claude Code in headless mode...")

            # Create a temporary file for the prompt
            prompt_file = self.log_dir / f"health_prompt_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            with open(prompt_file, 'w') as f:
                f.write(prompt)

            # Find claude binary (may be in NVM path)
            # Try common locations in order of preference
            claude_paths = [
                'claude',  # Specific NVM version
                os.path.expanduser('~/.nvm/versions/node/v22.16.0/bin/claude'),  # User NVM
                '/usr/local/bin/claude',  # Global install
                'claude'  # Fallback to PATH
            ]

            claude_bin = None
            for path in claude_paths:
                if os.path.isfile(path) or path == 'claude':
                    claude_bin = path
                    break

            if not claude_bin:
                print("ERROR: Could not find claude binary in any known location")
                return None

            print(f"Using claude binary at: {claude_bin}")

            # Build Claude Code command with observation-focused permissions
            # Allow Write for HTML file output, bypass permissions for -p mode
            output_file = self.log_dir / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            cmd = [
                claude_bin,  # Use full path to claude
                '-p',  # Print mode (headless)
                prompt,
                '--model', 'haiku',  # Use lower-cost Haiku model
                '--output-format', 'text',  # Get text output directly
                '--disallowedTools', 'Edit,NotebookEdit',  # Block code modification tools
                '--allowedTools', 'Read,Write,Bash(cat:*),Bash(ls:*),Bash(grep:*),Bash(tail:*),Grep,Glob',  # Reading + writing HTML
                '--permission-mode', 'bypassPermissions',  # Auto-approve Write operations in -p mode
                '--max-turns', '100',  # Allow extended thinking time (quasi-indefinite)
                '--verbose',  # Show detailed progress
                '--append-system-prompt', f'You are analyzing system health for monitoring. WRITE the HTML report to {output_file}. Focus on observation and reporting, but do NOT modify existing code or configuration files.'
            ]

            print(f"Running: {' '.join(cmd[:5])}... (with read-only restrictions)")

            # Run Claude Code with extended timeout
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=1800,  # 30 minute timeout (quasi-indefinite for this use case)
                cwd=str(self.base_dir),
                env={**os.environ, 'CLAUDE_CODE_NO_INTERACTIVE': '1'}
            )

            if result.returncode != 0:
                print(f"Claude Code failed with return code {result.returncode}")
                print(f"STDERR: {result.stderr[:500]}")
                return None

            output = result.stdout.strip()

            # Save Claude's stdout for debugging
            debug_path = self.log_dir / f"claude_code_output_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            with open(debug_path, 'w') as f:
                f.write(output)
            print(f"Claude Code output saved to {debug_path}")

            # Read the HTML file that Claude wrote
            if output_file.exists():
                with open(output_file, 'r') as f:
                    html_content = f.read()

                if html_content and len(html_content) > 100 and '<html' in html_content.lower():
                    print(f"Successfully read HTML report from {output_file}")
                    return html_content
                else:
                    print(f"Warning: HTML file exists but appears invalid")
                    return None
            else:
                print(f"Warning: Claude Code did not create expected HTML file at {output_file}")
                # Try extracting from stdout as fallback
                html_content = self.extract_html_content(output)
                if html_content and len(html_content) > 100:
                    return html_content
                return None

        except subprocess.TimeoutExpired:
            print("Claude Code analysis timed out after 30 minutes")
            return None
        except Exception as e:
            print(f"Claude Code invocation error: {str(e)}")
            import traceback
            traceback.print_exc()
            return None

    def extract_html_content(self, text: str) -> str:
        """Extract HTML content from Claude Code's response"""
        lines = text.split('\n')
        cleaned_lines = []
        in_html = False
        html_started = False

        for line in lines:
            if not html_started and any(skip in line.lower() for skip in [
                'here is', 'here\'s', 'i\'ll create', 'i will create',
                'let me', 'this html', 'the html', 'below is'
            ]):
                continue

            if any(marker in line.lower() for marker in ['<html', '<!doctype', '<div', '<table', '<body']):
                in_html = True
                html_started = True
                cleaned_lines.append(line)
            elif in_html:
                cleaned_lines.append(line)
                if '</html>' in line.lower():
                    break

        if cleaned_lines:
            text = '\n'.join(cleaned_lines)

        text_lower = text.lower()
        markers = [
            ('<!doctype html>', '</html>'),
            ('<html>', '</html>'),
            ('<html ', '</html>'),
            ('<body>', '</body>'),
            ('<div>', '</div>')
        ]

        for start_marker, end_marker in markers:
            if start_marker in text_lower:
                start_idx = text_lower.find(start_marker)

                if end_marker and end_marker in text_lower:
                    end_idx = text_lower.rfind(end_marker)
                    if end_idx > start_idx:
                        return text[start_idx:end_idx + len(end_marker)]

                return text[start_idx:]

        if '<' in text and '>' in text:
            first_tag = text.find('<')
            last_close = text.rfind('>')
            if last_close > first_tag:
                potential_html = text[first_tag:last_close + 1]
                if any(tag in potential_html.lower() for tag in ['<div', '<table', '<p>', '<h1', '<h2', '<ul', '<ol']):
                    return potential_html

        return text

    def create_fallback_report(self, error: str = None) -> str:
        """Create a fallback health report if Claude Code analysis fails"""
        logs = self.collect_recent_logs()
        db_stats = self.get_database_stats()
        collector_status = self.analyze_collector_status(logs)

        error_count = sum(1 for c in collector_status.values() if c['status'] == 'error')
        warning_count = sum(1 for c in collector_status.values() if c['status'] == 'warning')
        success_count = sum(1 for c in collector_status.values() if c['status'] == 'success')

        if error_count > 5:
            health_status = "CRITICAL"
            health_color = "#dc3545"
        elif error_count > 0:
            health_status = "WARNING"
            health_color = "#ffc107"
        else:
            health_status = "HEALTHY"
            health_color = "#28a745"

        html = f"""<html>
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
        .error-box {{ background: #f8d7da; border: 1px solid #f5c6cb; color: #721c24; padding: 15px; border-radius: 5px; margin: 20px 0; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Pricing Tracker System Health Report</h1>
        <p><strong>Generated:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        <p><strong>System Status:</strong> <span class="health-badge">{health_status}</span></p>

        {f'<div class="error-box"><strong>Claude Code Analysis Failed:</strong> {error}<br>Showing basic fallback report.</div>' if error else ''}

        <h2>Executive Summary</h2>
        <p>The pricing tracker system is {'operating nominally' if error_count == 0 else f'experiencing issues with {error_count} failed collector(s)'}.
        {success_count} out of {len(collector_status)} collectors are functioning successfully.</p>

        <h2>System Metrics</h2>
        <div class="metrics-grid">
            <div class="metric-card">
                <div class="metric-value">{db_stats.get('total_records', 0):,}</div>
                <div class="metric-label">Total Database Records</div>
            </div>
            <div class="metric-card">
                <div class="metric-value">{db_stats.get('records_today', 0):,}</div>
                <div class="metric-label">Records Collected Today</div>
            </div>
            <div class="metric-card">
                <div class="metric-value">{db_stats.get('database_size_mb', 0):.2f} MB</div>
                <div class="metric-label">Database Size</div>
            </div>
            <div class="metric-card">
                <div class="metric-value">{success_count}/{len(collector_status)}</div>
                <div class="metric-label">Collector Success Rate</div>
            </div>
        </div>

        <h2>Collector Health Matrix</h2>
        <table>
            <tr>
                <th>Status</th>
                <th>Count</th>
                <th>Percentage</th>
                <th>Details</th>
            </tr>
            <tr>
                <td>✅ Successful</td>
                <td class="status-success">{success_count}</td>
                <td>{success_count/len(collector_status)*100:.1f}%</td>
                <td>All major collectors operational</td>
            </tr>
            <tr>
                <td>⚠️ Warnings</td>
                <td class="status-warning">{warning_count}</td>
                <td>{warning_count/len(collector_status)*100:.1f}%</td>
                <td>Collectors with non-critical issues</td>
            </tr>
            <tr>
                <td>❌ Errors</td>
                <td class="status-error">{error_count}</td>
                <td>{error_count/len(collector_status)*100:.1f}%</td>
                <td>Collectors failing completely</td>
            </tr>
        </table>

        <h2>Top Issues</h2>
        <ol>"""

        issue_count = 0
        for collector, status in collector_status.items():
            if status['status'] == 'error' and status['errors'] and issue_count < 5:
                html += f"<li><strong>{collector}:</strong> {status['errors'][0][:200]}</li>"
                issue_count += 1

        if issue_count == 0:
            html += "<li>No critical issues detected</li>"

        html += f"""
        </ol>

        <h2>Recommendations</h2>
        <ul>
            <li>Review logs for failed collectors: {', '.join([c for c, s in collector_status.items() if s['status'] == 'error'][:5]) or 'None'}</li>
            <li>Monitor database growth rate</li>
            <li>Check API rate limits and quotas</li>
        </ul>

        <p style="margin-top: 30px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #666; font-size: 12px;">
            This is an automated fallback health report from the Pricing Tracker system.
            Claude Code analysis was unavailable. For detailed logs, check the logs directory
        </p>
    </div>
</body>
</html>"""

        return html

    def send_health_report(self, html_content: str, recipient: str = None):
        """Send the health report via email"""
        if not recipient:
            recipient = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''

        if not EMAIL_CONFIG.get('password'):
            print("Warning: Email password not configured")
            fallback_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(fallback_path, 'w') as f:
                f.write(html_content)
            print(f"Health report saved to {fallback_path}")
            return False

        try:
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"Pricing Tracker System Health Report - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            msg['From'] = EMAIL_CONFIG['from']
            msg['To'] = recipient

            html_part = MIMEText(html_content, 'html')
            msg.attach(html_part)

            with smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port']) as server:
                server.starttls()
                server.login(EMAIL_CONFIG['username'], EMAIL_CONFIG['password'])
                server.send_message(msg)

            print(f"Health report sent to {recipient}")
            return True

        except Exception as e:
            print(f"Failed to send health report: {str(e)}")
            fallback_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(fallback_path, 'w') as f:
                f.write(html_content)
            print(f"Health report saved to {fallback_path}")
            return False

    def run(self, send_email: bool = True):
        """Main execution function"""
        print("=" * 60)
        print("Starting Claude Code Health Check Analysis")
        print("=" * 60)

        print("\n[1/4] Collecting recent logs...")
        logs = self.collect_recent_logs()

        print("[2/4] Gathering database statistics...")
        db_stats = self.get_database_stats()

        print("[3/4] Analyzing collector status...")
        collector_status = self.analyze_collector_status(logs)

        print("[4/4] Invoking Claude Code for health analysis (read-only mode)...")
        prompt = self.create_analysis_prompt(logs, db_stats, collector_status)
        html_report = self.invoke_claude_code_analysis(prompt)

        if not html_report or len(html_report) < 100:
            print("\n⚠️  Claude Code analysis failed, using fallback report generation...")
            html_report = self.create_fallback_report(error="Claude Code analysis did not produce valid HTML output")
        else:
            print("\n✓ Claude Code analysis completed successfully")

        if send_email:
            print("\nSending health report via email...")
            self.send_health_report(html_report)
        else:
            report_path = self.base_dir / 'logs' / f"health_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            with open(report_path, 'w') as f:
                f.write(html_report)
            print(f"Health report saved to {report_path}")

        print("\n" + "=" * 60)
        print("Health check complete!")
        print("=" * 60)
        return html_report


def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(description='Pricing Tracker Health Check using Claude Code')
    parser.add_argument('--no-email', action='store_true', help='Save report locally instead of emailing')
    parser.add_argument('--recipient', type=str, help='Override email recipient')
    args = parser.parse_args()

    health_check = ClaudeCodeHealthCheck()

    if args.recipient:
        html_report = health_check.run(send_email=False)
        health_check.send_health_report(html_report, recipient=args.recipient)
    else:
        health_check.run(send_email=not args.no_email)


if __name__ == '__main__':
    main()
