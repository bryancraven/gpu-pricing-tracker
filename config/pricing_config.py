#!/usr/bin/env python3
"""
Centralized configuration for GPU pricing tracker service
Includes path management with environment variable support
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

# Determine base directory - project root is parent of config/
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRICE_TRACKER_HOME = os.environ.get('PRICE_TRACKER_HOME', ROOT)

# Ensure paths exist as Path objects for easy manipulation
PRICE_TRACKER_HOME_PATH = Path(PRICE_TRACKER_HOME)

# Email configuration from environment
EMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
HAS_EMAIL_CONFIG = bool(EMAIL_ADDRESS and EMAIL_PASSWORD)

# Path configuration - all paths derived from PRICE_TRACKER_HOME
PATHS = {
    'home': PRICE_TRACKER_HOME_PATH,
    'data': PRICE_TRACKER_HOME_PATH / 'data',
    'logs': PRICE_TRACKER_HOME_PATH / 'logs',
    'config': PRICE_TRACKER_HOME_PATH / 'config', 
    'scripts': PRICE_TRACKER_HOME_PATH / 'scripts',
    'services': PRICE_TRACKER_HOME_PATH / 'services',
    'core': PRICE_TRACKER_HOME_PATH / 'core',
    'templates': PRICE_TRACKER_HOME_PATH / 'templates',
    'auth_file': PRICE_TRACKER_HOME_PATH / 'auth.md',
    
    # Database paths
    'database': PRICE_TRACKER_HOME_PATH / 'data' / 'pricing.db',
    'database_schema': PRICE_TRACKER_HOME_PATH / 'config' / 'database_schema.sql',
    'backups': PRICE_TRACKER_HOME_PATH / 'data' / 'backups',
    
    # Log files
    'price_monitor_log': PRICE_TRACKER_HOME_PATH / 'logs' / 'price_monitor.log',
    'api_server_log': PRICE_TRACKER_HOME_PATH / 'logs' / 'api_server.log',
    'dashboard_log': PRICE_TRACKER_HOME_PATH / 'logs' / 'dashboard.log',
    
    # Data files
    'instance_catalog': PRICE_TRACKER_HOME_PATH / 'data' / 'instance_catalog.json',
    'new_instances': PRICE_TRACKER_HOME_PATH / 'data' / 'new_instances_detected.json',
}

# Pricing service configuration
PRICING_CONFIG = {
    # Database settings - using centralized paths
    'database_path': str(PATHS['database']),
    'database_schema_path': str(PATHS['database_schema']),
    'backup_path': str(PATHS['backups']),
    'retention_days': 90,
    
    # Collection settings
    'collection_interval_hours': 4,
    'rapid_mode_interval_minutes': 30,
    'api_timeout_seconds': 30,
    'max_retries': 3,
    'collection_time': '06:00',  # Daily collection at 6:00 AM
    'max_concurrent_threads': 5,  # For Raspberry Pi resource limits
    
    # Alert thresholds
    'price_change_threshold': 15.0,  # Percentage
    'arbitrage_threshold': 20.0,     # Percentage
    'new_instance_alert': True,
    
    # Email settings
    'email_enabled': HAS_EMAIL_CONFIG,
    'email_sender': EMAIL_ADDRESS,
    'email_password': EMAIL_PASSWORD,
    'email_recipients': {
        'alerts': [r.strip() for r in os.environ.get("EMAIL_RECIPIENTS", "").split(",") if r.strip()],
        'daily_report': os.environ.get("EMAIL_RECIPIENTS", "").split(",")[0].strip() if os.environ.get("EMAIL_RECIPIENTS") else "",
        'test_mode': os.environ.get("TEST_EMAIL", "")
    },
    'email_subject_prefix': '[GPU Pricing Alert]',
    
    # Web dashboard and API settings
    'dashboard_enabled': True,
    'dashboard_port': int(os.environ.get('DASHBOARD_PORT', '8080')),
    'dashboard_host': os.environ.get('DASHBOARD_HOST', '0.0.0.0'),
    'api_enabled': True,
    'api_port': int(os.environ.get('API_PORT', '8081')),
    'api_host': os.environ.get('API_HOST', '0.0.0.0'),
    
    # Logging settings
    'log_level': 'INFO',
    'log_max_size_mb': 10,
    'log_backup_count': 3,
    'log_paths': {
        'price_monitor': str(PATHS['price_monitor_log']),
        'api_server': str(PATHS['api_server_log']),
        'dashboard': str(PATHS['dashboard_log']),
    },
    
    # Provider settings - All providers including new AMD GPU providers
    'enabled_providers': [
        # Phase 1: Major cloud providers (API-based)
        'aws', 'azure', 'gcp', 'oci',
        
        # Phase 2: Tier 2 GPU cloud providers
        'lambda_labs', 'coreweave', 'runpod', 'paperspace', 'vastai',
        'verda', 'sfcompute', 'nebius', 'primeintellect',
        
        # Phase 4: CSV alignment providers
        'vultr', 'digitalocean', 'crusoe', 'scaleway', 'ovh',
        'cirrascale', 'hotaisle', 'baseten', 'seeweb', 'ionstream',
        'fluidstack', 'modal', 'hyperbolic', 'tensorwave',
        
        # New AMD GPU providers
        'cudo', 'ibm_cloud', 'hyperstack'
    ],
    'provider_rate_limits': {
        'aws': 1000,     # requests per hour
        'azure': 1000,
        'gcp': 1000,
        'oci': 1000,
        'lambda_labs': 100,
        'coreweave': 100,
        'runpod': 200,
        'paperspace': 100,
        'vastai': 50,
        'verda': 50,
        'sfcompute': 50,
        'nebius': 100,
        'primeintellect': 50,
        'vultr': 200,
        'digitalocean': 200,
        'crusoe': 50,
        'scaleway': 100,
        'ovh': 100,
        'cirrascale': 30,
        'hotaisle': 30,
        'baseten': 100,
        'seeweb': 50,
        'ionstream': 30,
        'fluidstack': 100,
        'modal': 100,
        'hyperbolic': 100,
        'genesis': 50,
        'voltagepark': 50,
        'jarvislabs': 50,
        'oblivus': 50,
        'tensorwave': 50,
        'cudo': 100,
        'ibm_cloud': 100,
        'hyperstack': 100
    },
    
    # Collection timing groups for optimization
    'collection_delays': {
        # Group 1: API providers (0s - all parallel, no rate limits)
        'aws': 0, 'azure': 0, 'gcp': 0, 'oci': 0, 'runpod': 0, 'paperspace': 0, 'vastai': 0,
        
        # Group 2: Fast web scrapers (60s - can handle parallel)
        'oblivus': 60, 'jarvislabs': 60, 'genesis': 60, 'voltagepark': 60, 'modal': 60,
        'baseten': 60, 'hyperbolic': 60, 'fluidstack': 60, 'tensorwave': 60,
        'cudo': 60, 'ibm_cloud': 60, 'hyperstack': 60,
        
        # Group 3: Medium web scrapers (120s - moderate rate limits)
        'lambda_labs': 120, 'coreweave': 120, 'verda': 120, 'sfcompute': 120,
        'nebius': 120, 'primeintellect': 120, 'seeweb': 120, 'ionstream': 120,
        
        # Group 4: Careful web scrapers (180s - strict rate limits)
        'vultr': 180, 'digitalocean': 180, 'crusoe': 180, 'scaleway': 180,
        'ovh': 180, 'cirrascale': 180, 'hotaisle': 180
    }
}

# Email templates
EMAIL_TEMPLATES = {
    'price_alert': {
        'subject': '{prefix} Significant Price Change Detected',
        'body': '''
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        .alert {{ background: #f8f9fa; border-left: 4px solid #007bff; padding: 15px; margin: 10px 0; }}
        .price-change {{ background: #fff3cd; border-left: 4px solid #ffc107; }}
        .price-drop {{ background: #d4edda; border-left: 4px solid #28a745; }}
        .price-increase {{ background: #f8d7da; border-left: 4px solid #dc3545; }}
        .details {{ margin: 10px 0; }}
        .footer {{ margin-top: 20px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #6c757d; }}
        table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
        th, td {{ border: 1px solid #dee2e6; padding: 8px; text-align: left; }}
        th {{ background-color: #f8f9fa; }}
    </style>
</head>
<body>
    <h2>GPU/Accelerator Pricing Alert</h2>
    <p>Detected significant pricing changes in GPU/accelerator instances:</p>
    
    {alerts_html}
    
    <div class="footer">
        <p>This alert was generated by the GPU Pricing Tracker service running on Raspberry Pi.</p>
        <p>Collection time: {collection_time}</p>
        <p>Total providers monitored: {total_providers}</p>
    </div>
</body>
</html>
        '''
    },
    
    'daily_summary': {
        'subject': '{prefix} Daily GPU Pricing Summary',
        'body': '''
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        .summary {{ background: #f8f9fa; padding: 15px; margin: 10px 0; border-radius: 5px; }}
        .provider-section {{ margin: 20px 0; }}
        .price-table {{ width: 100%; border-collapse: collapse; margin: 10px 0; }}
        .price-table th, .price-table td {{ border: 1px solid #dee2e6; padding: 8px; text-align: left; }}
        .price-table th {{ background-color: #007bff; color: white; }}
        .price-drop {{ color: #28a745; font-weight: bold; }}
        .price-increase {{ color: #dc3545; font-weight: bold; }}
        .footer {{ margin-top: 20px; padding-top: 20px; border-top: 1px solid #dee2e6; color: #6c757d; }}
    </style>
</head>
<body>
    <h2>Daily GPU/Accelerator Pricing Summary</h2>
    <div class="summary">
        <h3>Collection Summary</h3>
        <ul>
            <li>Collection Date: {collection_date}</li>
            <li>Total Instances Monitored: {total_instances}</li>
            <li>Total Pricing Records: {total_records}</li>
            <li>Active Providers: {active_providers}</li>
            <li>New Alerts: {new_alerts}</li>
        </ul>
    </div>
    
    {provider_summaries}
    
    <div class="footer">
        <p>GPU Pricing Tracker Service - Raspberry Pi Deployment</p>
        <p>Next collection scheduled for: {next_collection}</p>
    </div>
</body>
</html>
        '''
    }
}

def get_config(key: str = None):
    """Get configuration value(s)"""
    if key:
        return PRICING_CONFIG.get(key)
    return PRICING_CONFIG

def get_path(key: str) -> Path:
    """Get a path object from the PATHS configuration"""
    path = PATHS.get(key)
    if path is None:
        raise KeyError(f"Path '{key}' not found in configuration")
    return path

def get_path_str(key: str) -> str:
    """Get a path as string from the PATHS configuration"""
    return str(get_path(key))

def ensure_path_exists(key: str, is_file: bool = False) -> Path:
    """Ensure a path exists, creating directories as needed"""
    path = get_path(key)
    if is_file:
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        path.mkdir(parents=True, exist_ok=True)
    return path

def get_email_template(template_name: str):
    """Get email template"""
    return EMAIL_TEMPLATES.get(template_name)

def validate_email_config():
    """Validate email configuration"""
    if not PRICING_CONFIG['email_enabled']:
        return False, "Email configuration not available"

    if not PRICING_CONFIG['email_sender']:
        return False, "Email sender not configured"

    if not PRICING_CONFIG['email_recipients']:
        return False, "No email recipients configured"

    # Validate email recipients structure
    recipients = PRICING_CONFIG['email_recipients']
    if isinstance(recipients, dict):
        alerts_recipients = recipients.get('alerts', [])
        if not alerts_recipients:
            return False, "No alert recipients configured"
    else:
        if not recipients:
            return False, "No email recipients configured"

    return True, "Email configuration valid"

# Authentication helpers
def get_aws_credentials():
    """Get AWS credentials from auth.md using centralized path"""
    auth_file = get_path('auth_file')
    credentials = {}
    
    if auth_file.exists():
        content = auth_file.read_text()
        for line in content.split('\n'):
            if 'AWS_ACCESS_KEY' in line and '=' in line:
                credentials['access_key'] = line.split('=')[1].strip().strip('"')
            elif 'AWS_SECRET_KEY' in line and '=' in line:
                credentials['secret_key'] = line.split('=')[1].strip().strip('"')
    
    return credentials

def get_gcp_credentials():
    """Get GCP credentials from auth.md using centralized path"""
    auth_file = get_path('auth_file')
    
    if auth_file.exists():
        content = auth_file.read_text()
        for line in content.split('\n'):
            if 'GCP_BILLING_API_KEY' in line and '=' in line:
                return line.split('=')[1].strip().strip('"')
    
    return None

def get_database_path() -> str:
    """Get database path, ensuring directory exists"""
    ensure_path_exists('data')
    return get_path_str('database')

def get_log_path(service_name: str) -> str:
    """Get log path for a service, ensuring directory exists"""
    ensure_path_exists('logs')
    log_paths = PRICING_CONFIG.get('log_paths', {})
    return log_paths.get(service_name, str(get_path('logs') / f'{service_name}.log'))

def get_email_recipients(category: str = 'alerts') -> list:
    """Get email recipients for a specific category"""
    recipients = PRICING_CONFIG.get('email_recipients', {})
    if isinstance(recipients, dict):
        result = recipients.get(category, [])
        # Ensure we return a list for consistency
        return result if isinstance(result, list) else [result]
    else:
        # Backward compatibility - if recipients is still a list
        return recipients if isinstance(recipients, list) else [recipients]

def get_dashboard_config() -> dict:
    """Get dashboard configuration"""
    return {
        'enabled': PRICING_CONFIG.get('dashboard_enabled', True),
        'host': PRICING_CONFIG.get('dashboard_host', '0.0.0.0'),
        'port': PRICING_CONFIG.get('dashboard_port', 8080)
    }

def get_api_config() -> dict:
    """Get API server configuration"""
    return {
        'enabled': PRICING_CONFIG.get('api_enabled', True),
        'host': PRICING_CONFIG.get('api_host', '0.0.0.0'),
        'port': PRICING_CONFIG.get('api_port', 8081)
    }

# Exchange rate configuration
# These rates are used for currency conversion when price_usd is not already set
# Update these values periodically to maintain accuracy
EXCHANGE_RATES = {
    'EUR': 1.08,  # EUR to USD conversion rate
    'GBP': 1.27,  # GBP to USD conversion rate
    'JPY': 0.0068,  # JPY to USD conversion rate
    'USD': 1.0,  # USD to USD (no conversion)
}

def get_working_directory() -> str:
    """Get the working directory for the price tracker"""
    return str(PRICE_TRACKER_HOME_PATH)

def get_venv_python() -> str:
    """Get the path to the virtual environment Python executable"""
    venv_path = PRICE_TRACKER_HOME_PATH / 'venv' / 'bin' / 'python3'
    return str(venv_path)