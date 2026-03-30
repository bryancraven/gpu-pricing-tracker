#!/usr/bin/env python3
"""
Legacy Raspberry Pi ASCII system monitor.

This is not the production web dashboard for GPU Pricing Tracker.
Use services/web_dashboard.py for the HTTP dashboard service.
"""

import os
import sys
import json
import subprocess
import datetime
import time
import shutil
from pathlib import Path
from collections import defaultdict, Counter
import re

# Colors and formatting
class Colors:
    RED = '\033[0;31m'
    GREEN = '\033[0;32m'
    YELLOW = '\033[1;33m'
    BLUE = '\033[0;34m'
    CYAN = '\033[0;36m'
    MAGENTA = '\033[0;35m'
    WHITE = '\033[1;37m'
    GRAY = '\033[0;37m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'

class Dashboard:
    def __init__(self):
        self.width = min(shutil.get_terminal_size().columns, 120)
        self.base_path = Path(os.path.dirname(os.path.abspath(__file__)))
        self.logs_path = self.base_path / 'logs'
        
    def clear_screen(self):
        os.system('clear')
        
    def get_banner(self):
        """Generate ASCII banner"""
        banner = f"""{Colors.CYAN}{Colors.BOLD}
    ╔══════════════════════════════════════════════════════════════════╗
    ║              RPi DEPLOY SYSTEM MONITOR v1.0                      ║
    ║              {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - Status Dashboard                    ║
    ╚══════════════════════════════════════════════════════════════════╝{Colors.RESET}
        """
        return banner

    def create_section_header(self, title, icon="▶"):
        """Create a section header with box drawing"""
        line = "─" * (self.width - 6)
        return f"\n{Colors.YELLOW}{Colors.BOLD}┌─ {icon} {title} {line[:self.width-len(title)-8]}\n└{Colors.RESET}"
        
    def get_service_status(self):
        """Get status of all monitored services"""
        services = [
            'rss_monitor.service',
            'gmail_monitor.service', 
            'alert_monitor.service'
        ]
        
        statuses = {}
        for service in services:
            try:
                result = subprocess.run(['systemctl', 'is-active', service], 
                                      capture_output=True, text=True)
                status = result.stdout.strip()
                
                # Get more detailed info
                info_result = subprocess.run(['systemctl', 'status', service], 
                                           capture_output=True, text=True)
                
                statuses[service] = {
                    'status': status,
                    'active': status == 'active',
                    'info': info_result.stdout
                }
            except Exception as e:
                statuses[service] = {
                    'status': 'error',
                    'active': False,
                    'info': str(e)
                }
                
        return statuses
        
    def parse_logs_24h(self):
        """Parse logs for last 24 hours statistics"""
        stats = {
            'rss_entries': 0,
            'gmail_alerts': 0,
            'errors': 0,
            'warnings': 0,
            'total_log_lines': 0
        }
        
        cutoff_time = datetime.datetime.now() - datetime.timedelta(hours=24)
        
        # Parse RSS monitor logs
        rss_log = self.logs_path / 'rss_monitor.log'
        if rss_log.exists():
            try:
                with open(rss_log, 'r', encoding='utf-8', errors='ignore') as f:
                    for line in f:
                        stats['total_log_lines'] += 1
                        if 'processed entry' in line.lower():
                            stats['rss_entries'] += 1
                        if 'error' in line.lower():
                            stats['errors'] += 1
                        if 'warning' in line.lower():
                            stats['warnings'] += 1
            except Exception:
                pass
                
        # Parse Gmail monitor logs  
        gmail_log = self.logs_path / 'gmail_monitor.log'
        if gmail_log.exists():
            try:
                with open(gmail_log, 'r', encoding='utf-8', errors='ignore') as f:
                    for line in f:
                        if 'alert' in line.lower() or 'notification' in line.lower():
                            stats['gmail_alerts'] += 1
            except Exception:
                pass
                
        return stats
        
    def get_json_stats(self):
        """Get statistics from JSON data files"""
        stats = {
            'total_entries': 0,
            'ai_related': 0,
            'sources': Counter(),
            'recent_entries': 0
        }
        
        # Parse processed entries
        entries_file = self.base_path / 'processed_entries.json'
        if entries_file.exists():
            try:
                with open(entries_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    stats['total_entries'] = len(data)
                    
                    # Count by source and AI-related
                    cutoff = datetime.datetime.now() - datetime.timedelta(hours=24)
                    
                    for entry in data:
                        if entry.get('source'):
                            stats['sources'][entry['source']] += 1
                            
                        if entry.get('is_semiconductor_ai_related'):
                            stats['ai_related'] += 1
                            
                        # Check if entry is from last 24h
                        if 'stored_at' in entry:
                            try:
                                stored_time = datetime.datetime.fromisoformat(
                                    entry['stored_at'].replace('Z', '+00:00').replace('+00:00', '')
                                )
                                if stored_time > cutoff:
                                    stats['recent_entries'] += 1
                            except:
                                pass
                                
            except Exception:
                pass
                
        return stats
        
    def get_system_metrics(self):
        """Get system resource metrics"""
        metrics = {}
        
        # CPU usage
        try:
            result = subprocess.run(['top', '-bn1'], capture_output=True, text=True)
            for line in result.stdout.split('\n'):
                if 'Cpu(s):' in line:
                    # Extract CPU usage percentage
                    cpu_match = re.search(r'(\d+\.\d+)%\s*us', line)
                    if cpu_match:
                        metrics['cpu_usage'] = float(cpu_match.group(1))
                    break
        except:
            metrics['cpu_usage'] = 0
            
        # Memory usage
        try:
            result = subprocess.run(['free', '-m'], capture_output=True, text=True)
            lines = result.stdout.split('\n')
            mem_line = lines[1]  # Second line contains memory info
            parts = mem_line.split()
            total_mem = int(parts[1])
            used_mem = int(parts[2])
            metrics['memory_usage'] = (used_mem / total_mem) * 100
            metrics['memory_total'] = total_mem
            metrics['memory_used'] = used_mem
        except:
            metrics['memory_usage'] = 0
            metrics['memory_total'] = 0
            metrics['memory_used'] = 0
            
        # Disk usage
        try:
            result = subprocess.run(['df', '-h', os.path.dirname(os.path.abspath(__file__))], capture_output=True, text=True)
            lines = result.stdout.split('\n')
            if len(lines) > 1:
                parts = lines[1].split()
                metrics['disk_usage'] = int(parts[4].replace('%', ''))
                metrics['disk_total'] = parts[1]
                metrics['disk_used'] = parts[2]
                metrics['disk_available'] = parts[3]
        except:
            metrics['disk_usage'] = 0
            
        # Load average
        try:
            with open('/proc/loadavg', 'r') as f:
                load_data = f.read().split()
                metrics['load_1m'] = float(load_data[0])
                metrics['load_5m'] = float(load_data[1])
                metrics['load_15m'] = float(load_data[2])
        except:
            metrics['load_1m'] = 0
            metrics['load_5m'] = 0
            metrics['load_15m'] = 0
            
        return metrics
        
    def create_progress_bar(self, percentage, width=30, label="", color=Colors.GREEN):
        """Create ASCII progress bar"""
        if percentage > 80:
            color = Colors.RED
        elif percentage > 60:
            color = Colors.YELLOW
            
        filled = int(width * percentage / 100)
        bar = "█" * filled + "░" * (width - filled)
        return f"{label:<15} [{color}{bar}{Colors.RESET}] {percentage:5.1f}%"
        
    def create_mini_chart(self, data, width=40, height=6, title=""):
        """Create simple ASCII bar chart"""
        if not data:
            return f"{title}\n" + "No data available"
            
        chart_lines = [f"{Colors.CYAN}{title}{Colors.RESET}"]
        max_val = max(data.values()) if data.values() else 1
        
        for name, value in list(data.items())[:5]:  # Top 5 items
            bar_width = int((value / max_val) * width) if max_val > 0 else 0
            bar = "▓" * bar_width + "░" * (width - bar_width)
            chart_lines.append(f"{name[:12]:<12} │{Colors.BLUE}{bar}{Colors.RESET}│ {value}")
            
        return "\n".join(chart_lines)
        
    def display_services_status(self, services):
        """Display service status section"""
        print(self.create_section_header("SYSTEM SERVICES", "⚙"))
        
        active_count = sum(1 for s in services.values() if s['active'])
        total_count = len(services)
        
        print(f"{Colors.WHITE}Services Overview: {Colors.GREEN if active_count == total_count else Colors.YELLOW}{active_count}/{total_count} Active{Colors.RESET}\n")
        
        for service_name, service_info in services.items():
            name = service_name.replace('.service', '')
            status = service_info['status']
            
            if service_info['active']:
                status_icon = f"{Colors.GREEN}●{Colors.RESET}"
                status_text = f"{Colors.GREEN}ACTIVE{Colors.RESET}"
            else:
                status_icon = f"{Colors.RED}●{Colors.RESET}"
                status_text = f"{Colors.RED}INACTIVE{Colors.RESET}"
                
            print(f"  {status_icon} {name:<20} {status_text}")
            
            # Try to extract uptime from systemctl status
            try:
                if 'Active:' in service_info['info']:
                    active_line = [line for line in service_info['info'].split('\n') if 'Active:' in line][0]
                    print(f"    {Colors.DIM}└─ {active_line.strip()}{Colors.RESET}")
            except:
                pass
                
    def display_statistics(self, log_stats, json_stats):
        """Display 24-hour statistics"""
        print(self.create_section_header("24-HOUR ACTIVITY", "📊"))
        
        # Activity summary
        print(f"{Colors.WHITE}Activity Summary:{Colors.RESET}")
        print(f"  RSS Entries Processed: {Colors.CYAN}{json_stats['recent_entries']:,}{Colors.RESET}")
        print(f"  Gmail Alerts:         {Colors.CYAN}{log_stats['gmail_alerts']:,}{Colors.RESET}")
        print(f"  Total Log Lines:      {Colors.CYAN}{log_stats['total_log_lines']:,}{Colors.RESET}")
        print(f"  Errors Detected:      {Colors.RED if log_stats['errors'] > 0 else Colors.GREEN}{log_stats['errors']:,}{Colors.RESET}")
        print(f"  Warnings Detected:    {Colors.YELLOW if log_stats['warnings'] > 0 else Colors.GREEN}{log_stats['warnings']:,}{Colors.RESET}")
        
        # RSS Sources chart
        if json_stats['sources']:
            print(f"\n{self.create_mini_chart(json_stats['sources'], title='RSS Sources Distribution')}")
            
        # AI-related content
        ai_percentage = (json_stats['ai_related'] / json_stats['total_entries'] * 100) if json_stats['total_entries'] > 0 else 0
        print(f"\n{Colors.WHITE}Content Analysis:{Colors.RESET}")
        print(f"  Total Entries:        {Colors.CYAN}{json_stats['total_entries']:,}{Colors.RESET}")
        print(f"  AI/Semiconductor:     {Colors.MAGENTA}{json_stats['ai_related']:,} ({ai_percentage:.1f}%){Colors.RESET}")
        
    def display_system_metrics(self, metrics):
        """Display system resource metrics"""
        print(self.create_section_header("SYSTEM RESOURCES", "🖥"))
        
        # Resource usage bars
        print(f"{Colors.WHITE}Resource Usage:{Colors.RESET}")
        print(f"  {self.create_progress_bar(metrics.get('cpu_usage', 0), label='CPU')}")
        print(f"  {self.create_progress_bar(metrics.get('memory_usage', 0), label='Memory')}")
        print(f"  {self.create_progress_bar(metrics.get('disk_usage', 0), label='Disk')}")
        
        # Detailed metrics
        print(f"\n{Colors.WHITE}System Details:{Colors.RESET}")
        print(f"  Memory:     {metrics.get('memory_used', 0)}MB / {metrics.get('memory_total', 0)}MB")
        print(f"  Disk:       {metrics.get('disk_used', 'N/A')} / {metrics.get('disk_total', 'N/A')} ({metrics.get('disk_available', 'N/A')} free)")
        print(f"  Load Avg:   {metrics.get('load_1m', 0):.2f}, {metrics.get('load_5m', 0):.2f}, {metrics.get('load_15m', 0):.2f}")
        
    def display_quick_status(self, services, log_stats):
        """Display quick status summary"""
        print(self.create_section_header("QUICK STATUS", "⚡"))
        
        # Overall health
        active_services = sum(1 for s in services.values() if s['active'])
        total_services = len(services)
        errors = log_stats['errors']
        
        if active_services == total_services and errors == 0:
            health = f"{Colors.GREEN}HEALTHY{Colors.RESET}"
            health_icon = "✓"
        elif active_services == total_services:
            health = f"{Colors.YELLOW}WARNING{Colors.RESET}"
            health_icon = "⚠"
        else:
            health = f"{Colors.RED}CRITICAL{Colors.RESET}"
            health_icon = "✗"
            
        print(f"  System Health:  {health_icon} {health}")
        print(f"  Uptime:         {Colors.CYAN}{self.get_uptime()}{Colors.RESET}")
        print(f"  Last Updated:   {Colors.GRAY}{datetime.datetime.now().strftime('%H:%M:%S')}{Colors.RESET}")
        
    def get_uptime(self):
        """Get system uptime"""
        try:
            with open('/proc/uptime', 'r') as f:
                uptime_seconds = float(f.readline().split()[0])
                uptime_days = int(uptime_seconds // 86400)
                uptime_hours = int((uptime_seconds % 86400) // 3600)
                uptime_minutes = int((uptime_seconds % 3600) // 60)
                return f"{uptime_days}d {uptime_hours}h {uptime_minutes}m"
        except:
            return "Unknown"
            
    def run(self):
        """Main dashboard loop"""
        try:
            self.clear_screen()
            print(self.get_banner())
            
            # Gather all data
            print(f"{Colors.DIM}Gathering system data...{Colors.RESET}")
            services = self.get_service_status()
            log_stats = self.parse_logs_24h()
            json_stats = self.get_json_stats()
            system_metrics = self.get_system_metrics()
            
            self.clear_screen()
            print(self.get_banner())
            
            # Display sections
            self.display_quick_status(services, log_stats)
            self.display_services_status(services)
            self.display_statistics(log_stats, json_stats)
            self.display_system_metrics(system_metrics)
            
            # Footer
            print(f"\n{Colors.DIM}{'─' * self.width}{Colors.RESET}")
            print(f"{Colors.DIM}Dashboard refreshed at {datetime.datetime.now().strftime('%H:%M:%S')} | Press Ctrl+C to exit{Colors.RESET}")
            
        except KeyboardInterrupt:
            print(f"\n{Colors.YELLOW}Dashboard stopped by user{Colors.RESET}")
        except Exception as e:
            print(f"\n{Colors.RED}Error: {str(e)}{Colors.RESET}")
            
if __name__ == "__main__":
    dashboard = Dashboard()
    dashboard.run() 
