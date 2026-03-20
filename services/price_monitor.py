#!/usr/bin/env python3
"""
Main GPU pricing monitor service
Coordinates data collection from all providers and manages the collection process
"""

import sys
import os
import time
import logging
import signal
from datetime import datetime, timedelta
from typing import List, Dict, Any
import threading

# Add the parent directory to path for imports
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
if os.path.exists(os.path.join(parent_dir, 'core')):
    sys.path.insert(0, parent_dir)
else:
    # Use environment variable or fallback
    price_tracker_home = os.environ.get('PRICE_TRACKER_HOME', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    price_tracker_root = os.environ.get('PRICE_TRACKER_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, price_tracker_home)
    sys.path.insert(0, price_tracker_root)

# Import centralized configuration
try:
    from config.pricing_config import get_config, get_log_path, ensure_path_exists
    CONFIG = get_config()
except ImportError:
    # Fallback if config not available
    CONFIG = {
        'collection_time': '06:00',
        'max_concurrent_threads': 5,
        'collection_delays': {}
    }
    def get_log_path(service_name):
        logs_dir = os.environ.get('PRICE_TRACKER_HOME', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return f'{logs_dir}/logs/{service_name}.log'

from core.database import PricingDatabase

# Import Phase 1 collectors directly  
from core.collectors.aws_collector import AWSPricingCollector
from core.collectors.azure_collector import AzurePricingCollector
from core.collectors.gcp_collector import GCPPricingCollector
from core.collectors.oci_collector import OCIPricingCollector

# Import Tier 2 GPU cloud provider collectors
from core.collectors.lambda_collector import LambdaLabsCollector
from core.collectors.coreweave_collector import CoreWeaveCollector
from core.collectors.runpod_collector import RunPodCollector
from core.collectors.paperspace_collector import PaperspaceCollector
from core.collectors.vastai_collector import VastAICollector
from core.collectors.verda_collector import VerdaCollector
from core.collectors.sfcompute_collector import SFComputeCollector
from core.collectors.nebius_collector import NebiusCollector
from core.collectors.primeintellect_collector import PrimeIntellectCollector

# Import new CSV alignment providers (Phase 4: Complete set of 12 missing providers)
from core.collectors.vultr_collector import VultrCollector
from core.collectors.digitalocean_collector import DigitalOceanCollector  
from core.collectors.crusoe_collector import CrusoeCollector
from core.collectors.scaleway_collector import ScalewayCollector
from core.collectors.ovh_collector import OVHCollector
from core.collectors.cirrascale_collector import CirrascaleCollector
from core.collectors.hotaisle_collector import HotAisleCollector
from core.collectors.baseten_collector import BasetenCollector
from core.collectors.seeweb_collector import SeewebCollector
from core.collectors.ionstream_collector import IonstreamCollector
from core.collectors.fluidstack_collector import FluidstackCollector
from core.collectors.modal_collector import ModalCollector
from core.collectors.hyperbolic_collector import HyperbolicCollector
from core.collectors.genesis_collector import GenesisCollector
from core.collectors.voltagepark_collector import VoltageParkCollector
from core.collectors.jarvislabs_collector import JarvislabsCollector
from core.collectors.oblivus_collector import OblivusCollector

# Import unused collectors (integrated Sept 21, 2025)
from core.collectors.cudo_collector import CUDOCollector
from core.collectors.ibm_cloud_collector import IBMCloudCollector
from core.collectors.hyperstack_collector import HyperstackCollector
from core.collectors.tensorwave_collector import TensorWaveCollector

# Import Global Scale collector (integrated Oct 22, 2025)
from core.collectors.globalscale_collector import GlobalScaleCollector

# Import SharonAI collector (integrated Oct 24, 2025)
from core.collectors.sharonai_collector import SharonAICollector

# Import Sesterce collector (integrated Oct 24, 2025)
from core.collectors.sesterce_collector import SesterceCollector

# Import Together.ai collector (integrated Nov 24, 2025)
from core.collectors.togetherai_collector import TogetherAICollector

# Import B300 collectors (integrated Jan 28, 2026)
from core.collectors.enverge_collector import EnvergeCollector
from core.collectors.arkane_collector import ArkaneCollector

# Import existing logging configuration
try:
    from logging_config import setup_logging
except ImportError:
    # Fallback logging setup
    def setup_logging():
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

# Import Phase 2 processors
from core.processors.alert_manager import AlertManager
from core.processors.failure_detector import FailureDetector

# Import health check system (simple deterministic check)
try:
    sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
    from health_check_simple import run_simple_health_check
    HEALTH_CHECK_AVAILABLE = True
except ImportError:
    HEALTH_CHECK_AVAILABLE = False
    print("Warning: Simple health check module not available")

class PriceMonitorService:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.db = PricingDatabase()
        self.alert_manager = AlertManager()
        self.failure_detector = FailureDetector(self.db)
        self.running = False
        self.collection_interval = 24 * 3600  # 24 hours (daily) in seconds
        self.collection_time = CONFIG.get('collection_time', '06:00')  # From centralized config
        
        # Initialize collectors - Phase 1 (API-based) + Phase 2 (Tier 2 GPU providers) + Phase 4 (CSV alignment)
        # NOTE: For authoritative collector status (enabled/disabled, analysis exclusion, last modified),
        # see config/collector_status.py which is the single source of truth.
        # Disabled collectors are commented out below with DISABLED comments indicating the date and reason.
        self.collectors = {
            # Phase 1: Major cloud providers (API-based)
            'aws': AWSPricingCollector(),
            'azure': AzurePricingCollector(),
            'gcp': GCPPricingCollector(),
            'oci': OCIPricingCollector(),
            
            # Phase 2: Tier 2 GPU cloud providers (web scraping + API)
            'lambda_labs': LambdaLabsCollector(),
            'coreweave': CoreWeaveCollector(),
            'runpod': RunPodCollector(),
            'paperspace': PaperspaceCollector(),
            'vastai': VastAICollector(),
            'verda': VerdaCollector(),
            'sfcompute': SFComputeCollector(),
            'nebius': NebiusCollector(),
            'primeintellect': PrimeIntellectCollector(),
            
            # Phase 4: CSV alignment providers (complete set of 12 missing providers)
            'vultr': VultrCollector(),                    # Critical for MI325X latest AMD GPUs
            'digitalocean': DigitalOceanCollector(),      # Major cloud provider with H100
            'crusoe': CrusoeCollector(),                  # Clean energy GPU with spot pricing (parser fixed Dec 4, 2025)
            'scaleway': ScalewayCollector(),              # European Tier 1 with H100 PCIe in EUR
            'ovh': OVHCollector(),                        # Major European provider with h100-380
            'cirrascale': CirrascaleCollector(),          # Enterprise 8xGPU configs, 4 contract terms (live scraping re-enabled Dec 15, 2025)
            'hotaisle': HotAisleCollector(),              # Specialized AMD MI300X provider
            # RE-ENABLED 2026-01-10: Complete rewrite for HTML table parsing
            'baseten': BasetenCollector(),                # ML platform with H100 MIG and B200 support
            'seeweb': SeewebCollector(),                  # European provider with EUR pricing
            'ionstream': IonstreamCollector(),            # Emerging provider with "starting at" pricing
            'fluidstack': FluidstackCollector(),          # Distributed computing with global regions
            'modal': ModalCollector(),                    # Serverless GPU platform with per-second billing
            'hyperbolic': HyperbolicCollector(),          # Open-access AI cloud with competitive H100/A100 pricing
            # RE-ENABLED 2026-01-09: CSS selector parser fixed for pricing-two-price-item
            'genesis': GenesisCollector(),                # H200, B200, H100 provider with competitive pricing
            'voltagepark': VoltageParkCollector(),        # European GPU cloud provider
            # RE-ENABLED 2026-01-09: Table parser rewritten for clean HTML tables
            'jarvislabs': JarvislabsCollector(),          # Affordable GPU cloud for AI/ML workloads
            'oblivus': OblivusCollector(),                # High-end GPU cloud with H200, H100, A100

            # AMD GPU and additional providers (integrated Sept 21, 2025)
            # RE-ENABLED 2026-01-09: Complete rewrite with BeautifulSoup scraping
            'cudo': CUDOCollector(),                      # CUDO Compute - H100, A100, L40S, A800, RTX series
            # DISABLED 2025-12-01: 100% hardcoded fallback data, no web scraping
            # 'ibm_cloud': IBMCloudCollector(),             # IBM Cloud - MI300X + enterprise NVIDIA
            'hyperstack': HyperstackCollector(),          # Hyperstack - NVIDIA GPUs only (MI300X removed)
            'tensorwave': TensorWaveCollector(),          # TensorWave - AMD MI300X specialist

            # French GPU cloud provider (integrated Oct 22, 2025)
            'globalscale': GlobalScaleCollector(),        # Global Scale - French cloud with B200/H200/H100 + RTX support

            # SharonAI GPU cloud provider (integrated Oct 24, 2025)
            'sharonai': SharonAICollector(),              # SharonAI - H100 NVL, H200, MI300X, A40, L40s

            # Sesterce GPU cloud provider (integrated Oct 24, 2025)
            'sesterce': SesterceCollector(),              # Sesterce - B200/H200/H100, RTX series, Intel GAUDI2

            # Together.ai GPU cluster provider (integrated Nov 24, 2025)
            'togetherai': TogetherAICollector(),          # Together AI - GPU clusters with instant/reserved pricing

            # B300 collectors (integrated Jan 28, 2026)
            'enverge': EnvergeCollector(),                 # Enverge.ai - B300, H200, H100, A100
            'arkane': ArkaneCollector(),                   # Arkane Cloud - B300, B200, H200, H100, A100, L40S
        }
        
        # Collection delays from centralized configuration
        self.collection_delays = CONFIG.get('collection_delays', {
            # Fallback delays if config not available
            'aws': 0, 'azure': 0, 'gcp': 0, 'oci': 0, 'runpod': 0, 'paperspace': 0, 'vastai': 0,
            'oblivus': 60, 'jarvislabs': 60, 'genesis': 60, 'voltagepark': 60, 'modal': 60,
            'baseten': 60, 'hyperbolic': 60, 'fluidstack': 60, 'globalscale': 60, 'sharonai': 60,
            'togetherai': 60, 'enverge': 60, 'arkane': 60,
            'lambda_labs': 120, 'coreweave': 120, 'verda': 120, 'sfcompute': 120,
            'nebius': 120, 'primeintellect': 120, 'seeweb': 120, 'ionstream': 120,
            'vultr': 180, 'digitalocean': 180, 'crusoe': 180, 'scaleway': 180,
            'ovh': 180, 'cirrascale': 180, 'hotaisle': 180, 'sesterce': 180
        })
        
        # Provider groups for optimized parallel execution
        self.provider_groups = {
            'true_api': ['aws', 'azure', 'gcp', 'oci'],  # Real APIs with no rate limits
            'fast_web': ['oblivus', 'jarvislabs', 'genesis', 'voltagepark', 'modal', 'baseten',
                        'hyperbolic', 'fluidstack', 'runpod', 'paperspace', 'vastai', 'globalscale', 'sharonai',
                        'togetherai', 'enverge', 'arkane'],  # Fast scrapers
            'medium_web': ['lambda_labs', 'coreweave', 'verda', 'sfcompute', 'nebius',
                          'primeintellect', 'seeweb', 'ionstream', 'tensorwave'],  # Moderate rate limits
            'careful_web': ['vultr', 'digitalocean', 'crusoe', 'scaleway', 'ovh', 'cirrascale',
                           'hotaisle', 'cudo', 'ibm_cloud', 'hyperstack', 'sesterce']  # Strict rate limits
        }
        
        # For backward compatibility
        self.api_providers = self.provider_groups['true_api']
        self.web_providers = [p for p in self.collectors.keys() if p not in self.api_providers]
        
        # Maximum concurrent threads for RPi from configuration
        self.max_concurrent_threads = CONFIG.get('max_concurrent_threads', 5)
        
        # Setup signal handlers for graceful shutdown
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals"""
        self.logger.info(f"Received signal {signum}, shutting down gracefully...")
        self.running = False
    
    def start(self):
        """Start the price monitoring service"""
        self.logger.info("Starting GPU pricing monitor service")
        self.running = True
        
        # Update service status in database
        self.db.set_metadata('service_status', 'running')
        self.db.set_metadata('last_startup', datetime.now().isoformat())
        
        try:
            # Check if we should run initial collection
            last_collection_date = self._get_last_collection_date()
            today = datetime.now().date()
            now = datetime.now()

            # Calculate time until scheduled collection
            scheduled_time = datetime.strptime(f"{now.date()} {self.collection_time}", "%Y-%m-%d %H:%M")
            if now >= scheduled_time:
                scheduled_time += timedelta(days=1)
            minutes_until_scheduled = (scheduled_time - now).total_seconds() / 60

            # Only run initial collection if:
            # 1. No collection done today yet AND
            # 2. We're not within 5 minutes of the scheduled collection time
            if last_collection_date != today:
                if minutes_until_scheduled > 5:
                    self.logger.info("Running initial collection - no collection today yet")
                    self._collect_all_pricing_data_optimized()
                    # Run health check after initial collection
                    self.run_health_check()
                else:
                    self.logger.info(f"Skipping initial collection - scheduled collection in {minutes_until_scheduled:.1f} minutes")
            else:
                self.logger.info("Collection already completed today, waiting for tomorrow")
            
            # Daily scheduling loop
            while self.running:
                now = datetime.now()
                target_time = datetime.strptime(f"{now.date()} {self.collection_time}", "%Y-%m-%d %H:%M")
                
                # If target time has passed today, schedule for tomorrow
                if now >= target_time:
                    target_time += timedelta(days=1)
                
                # Calculate seconds until next collection
                seconds_until_collection = (target_time - now).total_seconds()
                
                self.logger.info(f"Next collection scheduled for {target_time.strftime('%Y-%m-%d %H:%M')} ({seconds_until_collection/3600:.1f} hours)")
                
                # Sleep in 60-second intervals, checking for shutdown signal
                while self.running and seconds_until_collection > 0:
                    sleep_time = min(60, seconds_until_collection)
                    time.sleep(sleep_time)
                    seconds_until_collection -= sleep_time
                
                # Run collection if we're still running
                if self.running:
                    self._collect_all_pricing_data_optimized()
                    # Run health check after scheduled collection
                    self.run_health_check()
                
        except Exception as e:
            self.logger.error(f"Service error: {e}")
            self.db.set_metadata('service_status', 'error')
            raise
        
        finally:
            self.logger.info("Price monitoring service stopped")
            self.db.set_metadata('service_status', 'stopped')
    
    # _check_duplicates_before_insert method removed - was unused and had undefined duplicate_thresholds
    
    def _get_last_collection_date(self):
        """Get the date of the last successful collection"""
        try:
            last_collection_str = self.db.get_metadata('last_collection_end')
            if last_collection_str:
                last_collection = datetime.fromisoformat(last_collection_str)
                return last_collection.date()
        except:
            pass
        return None
    
    def collect_now(self, fast_mode=True):
        """Manual collection trigger - can be called externally"""
        self.logger.info("Manual collection triggered")
        if fast_mode:
            self._collect_all_pricing_data_optimized()
        else:
            self._collect_all_pricing_data()

        # Run health check after collection completes (only once here!)
        self.run_health_check()

    def _collect_with_retry(self, collector, provider_name: str, max_retries: int = 2) -> List[Dict[str, Any]]:
        """
        Collect pricing data with automatic retry on failure

        Args:
            collector: The collector instance to use
            provider_name: Name of the provider for logging
            max_retries: Maximum number of retry attempts (default: 2)

        Returns:
            List of pricing records, or empty list if all attempts fail
        """
        for attempt in range(max_retries + 1):
            try:
                if attempt > 0:
                    # Exponential backoff: 5s, 10s, 20s...
                    wait_time = 5 * (2 ** (attempt - 1))
                    self.logger.info(f"{provider_name}: Retry attempt {attempt}/{max_retries} after {wait_time}s delay")
                    time.sleep(wait_time)

                pricing_data = collector.collect_pricing_data()

                # Success if we got data
                if pricing_data:
                    if attempt > 0:
                        self.logger.info(f"{provider_name}: Succeeded on retry attempt {attempt}")
                    return pricing_data

                # Empty data is not necessarily an error, could be legitimate
                if attempt == max_retries:
                    self.logger.warning(f"{provider_name}: No data collected after {max_retries + 1} attempts")
                    return []

            except Exception as e:
                if attempt == max_retries:
                    self.logger.error(f"{provider_name}: Failed after {max_retries + 1} attempts: {e}")
                    return []
                else:
                    self.logger.warning(f"{provider_name}: Attempt {attempt + 1} failed: {e}")

        return []
    
    def _collect_all_pricing_data(self):
        """Collect pricing data from all providers with frequency standardization"""
        self.logger.info("Starting comprehensive pricing data collection")
        collection_start = datetime.now()
        
        # Update collection timestamp
        self.db.set_metadata('last_collection_start', collection_start.isoformat())
        
        total_records = 0
        successful_providers = 0
        skipped_providers = 0
        collection_results = {}  # Track results for failure detection
        
        # Initialize failure detector if needed
        if not self.failure_detector._initialized:
            self.failure_detector.initialize()
        
        # One-time standardization of snapshot dates (only on first run)
        try:
            standardized_count = self.db.standardize_snapshot_dates()
            if standardized_count > 0:
                self.logger.info(f"Standardized {standardized_count} snapshot_date records to YYYY-MM-DD format")
        except Exception as e:
            self.logger.warning(f"Failed to standardize snapshot dates: {e}")
        
        # Collect from each provider with staggered timing and deduplication
        for provider_name, collector in self.collectors.items():
            try:
                # Check if provider has already collected today (deduplication)
                if self.db.has_collected_today(provider_name):
                    self.logger.info(f"Skipping {provider_name} - already collected today")
                    self.db.set_provider_collection_status(provider_name, 'skipped', 'Already collected today')
                    skipped_providers += 1
                    continue
                
                # Apply collection delay for rate limiting
                delay = self.collection_delays.get(provider_name, 0)
                if delay > 0:
                    self.logger.info(f"Waiting {delay} seconds before collecting {provider_name} data")
                    time.sleep(delay)
                
                self.logger.info(f"Collecting pricing data from {provider_name}")
                provider_start = time.time()
                
                # Mark collection as started
                self.db.set_provider_collection_status(provider_name, 'started')

                # Collect pricing data with retry logic
                pricing_data = self._collect_with_retry(collector, provider_name, max_retries=2)

                if pricing_data:
                    # Ensure consistent snapshot_date format (YYYY-MM-DD only)
                    today = datetime.now().strftime('%Y-%m-%d')
                    for record in pricing_data:
                        record['snapshot_date'] = today  # Force standardized date format
                    
                    # Store in database
                    records_inserted = self.db.insert_pricing_data(pricing_data)
                    total_records += records_inserted
                    successful_providers += 1
                    
                    # Update provider status
                    self.db.set_provider_collection_status(provider_name, 'completed', f'{records_inserted} records')
                    
                    collection_time = time.time() - provider_start
                    self.logger.info(f"{provider_name} collection complete: {records_inserted} records in {collection_time:.1f}s")
                    
                    # Track successful collection for failure detector
                    collection_results[provider_name] = {
                        'data': pricing_data,
                        'status': 'success',
                        'records': records_inserted
                    }
                    
                else:
                    # Check if this is a significant failure
                    is_failure, reason = self.failure_detector.is_significant_failure(provider_name, [])
                    
                    if is_failure:
                        self.logger.error(f"Significant failure for {provider_name}: {reason}")
                        self.db.set_provider_collection_status(provider_name, 'failed', reason)
                    else:
                        self.logger.warning(f"No data collected from {provider_name}: {reason}")
                        self.db.set_provider_collection_status(provider_name, 'no_data', reason)
                    
                    # Track for failure detector
                    collection_results[provider_name] = {
                        'data': [],
                        'status': 'no_data' if not is_failure else 'failed',
                        'records': 0,
                        'reason': reason
                    }
                
            except Exception as e:
                self.logger.error(f"Failed to collect from {provider_name}: {e}")
                self.db.set_provider_collection_status(provider_name, 'error', str(e))
                
                # Track error for failure detector
                collection_results[provider_name] = {
                    'data': [],
                    'status': 'error',
                    'records': 0,
                    'error': str(e)
                }
        
        # Update collection completion
        collection_end = datetime.now()
        collection_duration = (collection_end - collection_start).total_seconds()
        
        self.db.set_metadata('last_collection_end', collection_end.isoformat())
        self.db.set_metadata('last_collection_records', str(total_records))
        self.db.set_metadata('last_collection_providers', str(successful_providers))
        self.db.set_metadata('last_collection_skipped', str(skipped_providers))
        
        self.logger.info(f"Collection complete: {total_records} total records from {successful_providers}/{len(self.collectors)} providers in {collection_duration:.1f}s ({skipped_providers} skipped)")
        
        # Log today's collection summary
        summary = self.db.get_collection_summary_today()
        self.logger.info(f"Today's summary: {summary['total_records']} records from {summary['providers_collected']}/{summary['expected_providers']} providers")
        
        # Check collection results for significant failures
        failure_analysis = self.failure_detector.check_collection_results(collection_results)
        
        if failure_analysis['significant_failures']:
            self.logger.error(f"Detected {len(failure_analysis['significant_failures'])} significant failures:")
            for failure in failure_analysis['significant_failures']:
                self.logger.error(f"  - {failure['provider']}: {failure['reason']}")
        
        # Update known instances for successful collections
        for provider_name, result in collection_results.items():
            if result['status'] == 'success' and result['data']:
                instance_types = [record.get('instance_type') for record in result['data'] if record.get('instance_type')]
                self.failure_detector.update_known_instances(provider_name, instance_types)
        
        # Trigger analysis and alerts if we have new data
        if total_records > 0:
            self._analyze_pricing_data()
            
            # Duplicate analysis removed - was unused and had undefined duplicate_monitor
    
    def _collect_all_pricing_data_optimized(self):
        """Optimized parallel collection with group-based timing"""
        self.logger.info("Starting optimized parallel pricing data collection")
        collection_start = datetime.now()

        # Initialize failure detector if needed
        if not self.failure_detector._initialized:
            self.failure_detector.initialize()

        # Update collection timestamp
        self.db.set_metadata('last_collection_start', collection_start.isoformat())

        # One-time standardization of snapshot dates (like normal path)
        try:
            standardized_count = self.db.standardize_snapshot_dates()
            if standardized_count > 0:
                self.logger.info(f"Standardized {standardized_count} snapshot_date records to YYYY-MM-DD format")
        except Exception as e:
            self.logger.warning(f"Failed to standardize snapshot dates: {e}")

        total_records = 0
        successful_providers = 0
        skipped_providers = 0
        failed_providers = []
        collection_results = {}  # Track results for failure detection
        results_lock = threading.Lock()
        today = datetime.now().strftime('%Y-%m-%d')  # Standardized date format

        def collect_provider(provider_name, collector):
            nonlocal total_records, successful_providers, skipped_providers, failed_providers, collection_results
            try:
                # Check if provider has already collected today (deduplication)
                if self.db.has_collected_today(provider_name):
                    self.logger.info(f"Skipping {provider_name} - already collected today")
                    self.db.set_provider_collection_status(provider_name, 'skipped', 'Already collected today')
                    with results_lock:
                        skipped_providers += 1
                    return

                self.logger.info(f"Collecting from {provider_name}...")
                start = time.time()

                # Mark collection as started
                self.db.set_provider_collection_status(provider_name, 'started')

                # Use retry logic for all collectors
                pricing_data = self._collect_with_retry(collector, provider_name, max_retries=2)
                elapsed = time.time() - start

                if pricing_data:
                    # Ensure consistent snapshot_date format (YYYY-MM-DD only)
                    for record in pricing_data:
                        record['snapshot_date'] = today  # Force standardized date format

                    records = self.db.insert_pricing_data(pricing_data)
                    with results_lock:
                        total_records += records
                        successful_providers += 1
                        # Track successful collection for failure detector
                        collection_results[provider_name] = {
                            'data': pricing_data,
                            'status': 'success',
                            'records': records
                        }
                    self.logger.info(f"{provider_name}: {records} records in {elapsed:.1f}s")
                    self.db.set_provider_collection_status(provider_name, 'completed', f'{records} records')
                else:
                    # Check if this is a significant failure
                    is_failure, reason = self.failure_detector.is_significant_failure(provider_name, [])

                    if is_failure:
                        self.logger.error(f"Significant failure for {provider_name}: {reason}")
                        self.db.set_provider_collection_status(provider_name, 'failed', reason)
                    else:
                        self.logger.warning(f"{provider_name}: No data collected - {reason}")
                        self.db.set_provider_collection_status(provider_name, 'no_data', reason)

                    with results_lock:
                        collection_results[provider_name] = {
                            'data': [],
                            'status': 'no_data' if not is_failure else 'failed',
                            'records': 0,
                            'reason': reason
                        }

            except Exception as e:
                self.logger.error(f"{provider_name}: Failed - {e}")
                with results_lock:
                    failed_providers.append(provider_name)
                    collection_results[provider_name] = {
                        'data': [],
                        'status': 'error',
                        'records': 0,
                        'error': str(e)
                    }
                self.db.set_provider_collection_status(provider_name, 'error', str(e)[:200])
        
        # Group timing configuration (reduced for faster collection)
        group_delays = {
            'true_api': 0,      # Start immediately
            'fast_web': 30,     # Start after 30s
            'medium_web': 90,   # Start after 90s
            'careful_web': 150  # Start after 150s
        }
        
        # Process groups in parallel with staggered starts
        start_time = time.time()
        from concurrent.futures import ThreadPoolExecutor
        
        # Special handling for AWS - run it completely independently
        all_futures = []
        aws_future = None
        
        for group_name, providers in self.provider_groups.items():
            # Wait for group start time
            group_start_delay = group_delays.get(group_name, 0)
            elapsed = time.time() - start_time
            if group_start_delay > elapsed:
                wait_time = group_start_delay - elapsed
                self.logger.info(f"Waiting {wait_time:.1f}s before starting {group_name} group...")
                time.sleep(wait_time)
            
            self.logger.info(f"Starting {group_name} group ({len(providers)} providers)...")
            
            # Determine max workers based on group
            max_workers = {
                'true_api': 4,
                'fast_web': 6,
                'medium_web': 4,
                'careful_web': 3
            }.get(group_name, 3)
            
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                group_futures = []
                for provider_name in providers:
                    if provider_name in self.collectors:
                        future = executor.submit(collect_provider, provider_name, self.collectors[provider_name])
                        
                        # Track AWS separately so it doesn't block others
                        if provider_name == 'aws':
                            aws_future = future
                            self.logger.info("AWS collection started independently - will not block other providers")
                        else:
                            group_futures.append(future)
                        
                        all_futures.append(future)
                        # Small stagger to avoid thundering herd
                        time.sleep(0.2)
                
                # Wait for non-AWS providers in this group
                for future in group_futures:
                    future.result()
            
            self.logger.info(f"{group_name} group complete (excluding AWS if present)")
        
        # Wait for AWS if it's still running
        if aws_future and not aws_future.done():
            self.logger.info("Waiting for AWS collection to complete...")
            aws_future.result()
            self.logger.info("AWS collection complete")
        
        # Calculate collection duration and update metadata (matching normal path)
        collection_end = datetime.now()
        collection_duration = (collection_end - collection_start).total_seconds()

        self.db.set_metadata('last_collection_end', collection_end.isoformat())
        self.db.set_metadata('last_collection_duration', str(collection_duration))
        self.db.set_metadata('last_collection_records', str(total_records))
        self.db.set_metadata('last_collection_providers', str(successful_providers))
        self.db.set_metadata('last_collection_skipped', str(skipped_providers))

        self.logger.info(f"\nOptimized collection complete!")
        self.logger.info(f"Total time: {collection_duration:.1f} seconds ({collection_duration/60:.1f} minutes)")
        self.logger.info(f"Records collected: {total_records}")
        self.logger.info(f"Successful providers: {successful_providers}/{len(self.collectors)} ({skipped_providers} skipped)")
        if failed_providers:
            self.logger.warning(f"Failed providers: {', '.join(failed_providers)}")

        # Log today's collection summary (like normal path)
        try:
            summary = self.db.get_collection_summary_today()
            self.logger.info(f"Today's summary: {summary['total_records']} records from {summary['providers_collected']}/{summary['expected_providers']} providers")
        except Exception as e:
            self.logger.warning(f"Could not get collection summary: {e}")

        # Check collection results for significant failures (like normal path)
        if collection_results:
            failure_analysis = self.failure_detector.check_collection_results(collection_results)

            if failure_analysis.get('significant_failures'):
                self.logger.error(f"Detected {len(failure_analysis['significant_failures'])} significant failures:")
                for failure in failure_analysis['significant_failures']:
                    self.logger.error(f"  - {failure['provider']}: {failure['reason']}")

            # Update known instances for successful collections
            for provider_name, result in collection_results.items():
                if result['status'] == 'success' and result.get('data'):
                    instance_types = [record.get('instance_type') for record in result['data'] if record.get('instance_type')]
                    self.failure_detector.update_known_instances(provider_name, instance_types)

        # Trigger analysis and alerts if we have new data
        if total_records > 0:
            self._analyze_pricing_data()
    
    def _collect_all_pricing_data_fast(self):
        """Fast collection mode with threading for manual runs"""
        self.logger.info("Starting fast pricing data collection (12 minutes total)")
        collection_start = datetime.now()
        
        # Initialize failure detector if needed
        if not self.failure_detector._initialized:
            self.failure_detector.initialize()
        
        # Update collection timestamp
        self.db.set_metadata('last_collection_start', collection_start.isoformat())
        
        total_records = 0
        successful_providers = 0
        results_lock = threading.Lock()
        
        # Use threading for API providers (can handle concurrent requests)
        def collect_provider_threaded(provider_name, collector):
            nonlocal total_records, successful_providers
            try:
                self.logger.info(f"Collecting pricing data from {provider_name}")
                provider_start = time.time()
                
                pricing_data = collector.collect_pricing_data()
                
                if pricing_data:
                    records_inserted = self.db.insert_pricing_data(pricing_data)
                    
                    with results_lock:
                        total_records += records_inserted
                        successful_providers += 1
                    
                    self.db.update_provider_status(provider_name, 'success')
                    collection_time = time.time() - provider_start
                    self.logger.info(f"{provider_name} collection complete: {records_inserted} records in {collection_time:.1f}s")
                else:
                    # Check if this is a significant failure
                    if self._check_collection_failures(provider_name, None):
                        self.db.update_provider_status(provider_name, 'error', 'Significant failure detected')
                    else:
                        self.db.update_provider_status(provider_name, 'no_data')
                
            except Exception as e:
                self.logger.error(f"Failed to collect from {provider_name}: {e}")
                self.db.update_provider_status(provider_name, 'error', str(e))
        
        # Thread pool for API providers (max 3 concurrent to respect RPi resources)
        api_threads = []
        for provider_name in self.api_providers:
            if provider_name in self.collectors:
                collector = self.collectors[provider_name]
                thread = threading.Thread(target=collect_provider_threaded, args=(provider_name, collector))
                api_threads.append(thread)
                thread.start()
                
                # Stagger thread starts by 15 seconds to avoid overwhelming
                time.sleep(15)
                
                # Limit concurrent threads to 3 for RPi stability
                if len([t for t in api_threads if t.is_alive()]) >= 3:
                    # Wait for one to finish before starting next
                    for t in api_threads:
                        if not t.is_alive():
                            t.join()
                            break
        
        # Wait for all API provider threads to complete
        for thread in api_threads:
            thread.join()
        
        self.logger.info(f"API providers complete: {successful_providers} providers, {total_records} records")
        
        # Now collect web scraping providers sequentially with short delays
        for provider_name in self.web_providers:
            if provider_name in self.collectors:
                collector = self.collectors[provider_name]
                
                try:
                    # Short delay for web scraping providers (10 seconds)
                    time.sleep(10)
                    
                    self.logger.info(f"Collecting pricing data from {provider_name}")
                    provider_start = time.time()
                    
                    pricing_data = collector.collect_pricing_data()
                    
                    if pricing_data:
                        records_inserted = self.db.insert_pricing_data(pricing_data)
                        total_records += records_inserted
                        successful_providers += 1
                        
                        self.db.update_provider_status(provider_name, 'success')
                        collection_time = time.time() - provider_start
                        self.logger.info(f"{provider_name} collection complete: {records_inserted} records in {collection_time:.1f}s")
                    else:
                        # Check if this is a significant failure
                        if self._check_collection_failures(provider_name, None):
                            self.db.update_provider_status(provider_name, 'error', 'Significant failure detected')
                        else:
                            self.db.update_provider_status(provider_name, 'no_data')
                
                except Exception as e:
                    self.logger.error(f"Failed to collect from {provider_name}: {e}")
                    self.db.update_provider_status(provider_name, 'error', str(e))
        
        # Update collection completion
        collection_end = datetime.now()
        collection_duration = (collection_end - collection_start).total_seconds()
        
        self.db.set_metadata('last_collection_end', collection_end.isoformat())
        self.db.set_metadata('last_collection_records', str(total_records))
        self.db.set_metadata('last_collection_providers', str(successful_providers))
        
        self.logger.info(f"Fast collection complete: {total_records} total records from {successful_providers}/{len(self.collectors)} providers in {collection_duration:.1f}s")
        
        # Trigger analysis and alerts if we have new data
        if total_records > 0:
            self._analyze_pricing_data()
    
    def _check_collection_failures(self, provider_name: str, pricing_data: List[Dict] = None) -> bool:
        """Check if collection result is a significant failure and log appropriately"""
        is_failure, reason = self.failure_detector.is_significant_failure(provider_name, pricing_data or [])
        
        if is_failure:
            self.logger.error(f"Significant failure for {provider_name}: {reason}")
            reliability_score = self.failure_detector.get_provider_reliability_score(provider_name)
            self.logger.error(f"  Provider reliability score: {reliability_score}")
            return True
        elif not pricing_data:
            self.logger.info(f"No data from {provider_name} (expected): {reason}")
        
        return False
    
    def _analyze_pricing_data(self):
        """Analyze pricing data for alerts and opportunities using enhanced alert manager"""
        try:
            self.logger.info("Analyzing pricing data for alerts")
            
            # Use the comprehensive alert manager for Phase 2 analysis
            alert_results = self.alert_manager.process_all_alerts()
            
            # Log detailed results
            self.logger.info(f"Alert analysis complete: {alert_results}")
            
            # Update metadata with alert results
            self.db.set_metadata('last_alert_analysis', datetime.now().isoformat())
            self.db.set_metadata('last_alert_total', str(alert_results['total_alerts']))
            self.db.set_metadata('last_alert_new_instances', str(alert_results['new_instance_alerts']))
            self.db.set_metadata('last_alert_email_sent', str(alert_results['email_sent']))
            
        except Exception as e:
            self.logger.error(f"Failed to analyze pricing data: {e}")
    
    def cleanup_old_data(self):
        """Perform database cleanup"""
        try:
            self.logger.info("Performing database cleanup")
            self.db.cleanup_old_data(retention_days=90)
            
            # Create backup
            backup_path = self.db.backup_to_json()
            self.logger.info(f"Database backup created: {backup_path}")
            
        except Exception as e:
            self.logger.error(f"Cleanup failed: {e}")
    
    def run_health_check(self):
        """Run simple deterministic health check (fast, no Claude Code)"""
        if not HEALTH_CHECK_AVAILABLE:
            self.logger.warning("Simple health check module not available, skipping health report")
            return

        try:
            self.logger.info("Running post-collection health check (simple deterministic)...")
            # Run the health check (will send email automatically)
            # Fast deterministic check: <30 seconds vs 30+ minutes for Claude Code
            run_simple_health_check(send_email_flag=True)
            self.logger.info("Simple health check completed and report sent")
        except Exception as e:
            self.logger.error(f"Failed to run simple health check: {e}")
            # Don't let health check failure stop the service
            pass
    
    def get_status(self) -> Dict[str, Any]:
        """Get service status information"""
        try:
            provider_status = self.db.get_provider_status()
            active_alerts = self.db.get_active_alerts()
            
            status = {
                'service_running': self.running,
                'last_collection': self.db.get_metadata('last_collection_end'),
                'total_records': self.db.get_metadata('last_collection_records'),
                'successful_providers': self.db.get_metadata('last_collection_providers'),
                'active_alerts': len(active_alerts),
                'provider_status': provider_status
            }
            
            return status
            
        except Exception as e:
            self.logger.error(f"Failed to get status: {e}")
            return {'error': str(e)}


def main():
    """Main entry point"""
    # Setup logging
    setup_logging()
    
    # Add file handler for this service
    logger = logging.getLogger()
    # Use centralized configuration for log path
    try:
        log_path = get_log_path('price_monitor')
        ensure_path_exists('logs')
    except:
        # Fallback
        log_path = 'logs/price_monitor.log' if os.path.exists('logs') else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs', 'price_monitor.log')
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
    file_handler = logging.FileHandler(log_path)
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    logger.addHandler(file_handler)
    
    service = PriceMonitorService()
    
    # Handle command line arguments
    if len(sys.argv) > 1:
        command = sys.argv[1]
        
        if command == 'collect':
            # Manual collection (fast mode by default)
            service.collect_now(fast_mode=True)
        elif command == 'collect_slow':
            # Manual collection (normal mode with full delays)
            service.collect_now(fast_mode=False)
        elif command == 'cleanup':
            # Manual cleanup
            service.cleanup_old_data()
        elif command == 'status':
            # Show status
            status = service.get_status()
            print(f"Service Status: {status}")
        else:
            print("Usage: price_monitor.py [collect|cleanup|status]")
            sys.exit(1)
    else:
        # Run as service
        service.start()


if __name__ == '__main__':
    main()