#!/usr/bin/env python3
"""
Vast.ai GPU pricing collector
Uses vastai CLI for primary collection with HTTP API fallback

Updated: 2026-01-09
- CLI-based collection (vastai package) as primary method
- Enterprise GPUs only (H100, H200, A100, B200, L40S, V100, A6000, A800 + AMD MI300X/MI325X)
- Reliability >0.95 filter for data quality
- HTTP API fallback if CLI fails
"""

import os
import sys
import logging
import subprocess
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from ..utils.robust_collection import RobustHTTPClient, with_retry, safe_extract_number, safe_extract_string, validate_pricing_record


class VastAICollector:
    """Vast.ai pricing collector using CLI with HTTP fallback"""

    # Enterprise GPUs we track (including AMD for future availability)
    TRACKED_GPUS = [
        # NVIDIA HBM
        'H100', 'H200', 'A100', 'B200',
        # NVIDIA Enterprise
        'L40S', 'A6000', 'V100', 'A800',
        # AMD (not currently on Vast.ai, but track for future)
        'MI300X', 'MI325X', 'MI300', 'MI325'
    ]

    # Minimum reliability threshold
    MIN_RELIABILITY = 0.95

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "vastai"
        self.http_client = RobustHTTPClient(timeout=30, max_retries=3)

        # Vast.ai API key (if available)
        self.api_key = self._get_api_key()

    def _get_api_key(self) -> Optional[str]:
        """Get Vast.ai API key from auth.md or environment"""
        # Check environment variable first
        api_key = os.getenv('VAST_AI_API_KEY')
        if api_key:
            return api_key

        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                for line in f:
                    if line.startswith('vast_api'):
                        # Parse: vast_api = "xxx" or vast_api = xxx
                        parts = line.split('=', 1)
                        if len(parts) == 2:
                            return parts[1].strip().strip('"').strip("'")

        return None

    def _ensure_cli_configured(self):
        """Ensure vastai CLI has API key configured"""
        key_file = os.path.expanduser('~/.config/vastai/vast_api_key')
        if not os.path.exists(key_file):
            api_key = self._get_api_key()
            if api_key:
                self.logger.info("Configuring vastai CLI with API key")
                subprocess.run(['vastai', 'set', 'api-key', api_key], check=True, capture_output=True)

    def _is_tracked_gpu(self, gpu_name: str) -> bool:
        """Filter to enterprise GPUs we care about"""
        if not gpu_name:
            return False
        gpu_upper = gpu_name.upper()
        return any(tracked in gpu_upper for tracked in self.TRACKED_GPUS)

    def _normalize_gpu_name(self, gpu_name: str) -> str:
        """Normalize GPU names for consistency with DB (e.g., H100 SXM -> H100_SXM)"""
        return gpu_name.replace(' ', '_')

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method: CLI primary, HTTP fallback"""
        self.logger.info("Starting Vast.ai pricing collection (CLI-based)")

        all_records = []

        try:
            # Primary: CLI-based collection
            self._ensure_cli_configured()

            # Collect on-demand offers
            on_demand = self._collect_via_cli(pricing_type='on_demand')
            all_records.extend(on_demand)
            self.logger.info(f"Collected {len(on_demand)} on-demand records via CLI")

            # Collect spot (interruptible) offers
            spot = self._collect_via_cli(pricing_type='spot')
            all_records.extend(spot)
            self.logger.info(f"Collected {len(spot)} spot records via CLI")

            self.logger.info(f"CLI collection successful: {len(all_records)} total records")

        except Exception as e:
            self.logger.warning(f"CLI collection failed ({e}), falling back to HTTP API")
            # Fallback: existing HTTP/API approach
            try:
                all_records = self._collect_via_public_api()
                self.logger.info(f"HTTP fallback collected {len(all_records)} records")
            except Exception as e2:
                self.logger.error(f"HTTP fallback also failed: {e2}")

        self.logger.info(f"Vast.ai collection complete: {len(all_records)} total records")
        return all_records

    def _collect_via_cli(self, pricing_type: str = 'on_demand') -> List[Dict[str, Any]]:
        """Collect pricing via vastai CLI"""
        # Use high limit to capture all available offers (marketplace has ~1300-1500 total)
        cmd = ['vastai', 'search', 'offers', '--raw', '--limit', '5000']
        if pricing_type == 'spot':
            cmd.append('--interruptible')

        self.logger.debug(f"Running CLI command: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

        if result.returncode != 0:
            raise RuntimeError(f"CLI command failed: {result.stderr}")

        if not result.stdout.strip():
            self.logger.warning("CLI returned empty output")
            return []

        offers = json.loads(result.stdout)
        self.logger.info(f"CLI returned {len(offers)} raw offers for {pricing_type}")

        records = []
        for offer in offers:
            record = self._create_cli_record(offer, pricing_type)
            if record:
                records.append(record)

        return records

    def _create_cli_record(self, offer: Dict, pricing_type: str) -> Optional[Dict[str, Any]]:
        """Convert CLI offer to pricing record with filtering"""
        try:
            # Filter: only enterprise GPUs
            gpu_name = offer.get('gpu_name', '')
            if not gpu_name or not self._is_tracked_gpu(gpu_name):
                return None  # Skip consumer GPUs

            # Filter: reliability > 0.95
            reliability = offer.get('reliability', 0)
            if reliability < self.MIN_RELIABILITY:
                return None  # Skip unreliable hosts

            # Extract and validate price
            dph_total = offer.get('dph_total', 0)
            if not dph_total or dph_total <= 0:
                return None

            num_gpus = max(1, int(offer.get('num_gpus', 1)))
            gpu_ram = offer.get('gpu_ram', 0)

            # Build instance name
            normalized_gpu = self._normalize_gpu_name(gpu_name)
            instance_type = f"{num_gpus}x_{normalized_gpu}"

            # Extract location
            geolocation = offer.get('geolocation', 'global') or 'global'

            record = {
                'provider': 'vastai',
                'instance_type': instance_type,
                'alias': f"Vast.ai {num_gpus}x {gpu_name}",
                'region': geolocation,
                'availability_zone': None,
                'pricing_model': pricing_type,
                'price': dph_total,
                'price_type': 'total_instance',
                'unit': '1 Hour',
                'gpu_type': normalized_gpu,
                'gpu_count': num_gpus,
                'gpu_memory': f"{int(gpu_ram)}MB" if gpu_ram > 0 else None,
                'vcpu_count': int(offer.get('cpu_cores_effective', 0)) or None,
                'ram_gb': int(offer.get('cpu_ram', 0) / 1024) if offer.get('cpu_ram', 0) > 0 else None,
                'storage_gb': int(offer.get('disk_space', 0)) or None,
                'network_performance': 'Variable',
                'effective_date': None,
                'snapshot_date': datetime.now().strftime('%Y-%m-%d')
            }

            return record

        except Exception as e:
            self.logger.warning(f"Error creating CLI record: {e}")
            return None

    @with_retry(max_attempts=3, delay=2.0)
    def _collect_via_public_api(self) -> List[Dict[str, Any]]:
        """Fallback: Collect pricing via Vast.ai public HTTP API"""
        records = []

        # Vast.ai public search endpoints
        search_endpoints = [
            {
                "method": "POST",
                "url": "https://console.vast.ai/api/v0/bundles/",
                "params": {
                    "order": [["dph_total", "asc"]],
                    "limit": 500
                }
            },
            {
                "method": "POST",
                "url": "https://console.vast.ai/api/v0/bundles",
                "params": {
                    "order": [["dph_total", "asc"]],
                    "limit": 500
                }
            },
            {
                "method": "GET",
                "url": "https://console.vast.ai/api/v0/bundles?limit=500",
                "params": {}
            }
        ]

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Referer": "https://vast.ai/"
        }

        for endpoint in search_endpoints:
            try:
                self.logger.info(f"Trying HTTP endpoint: {endpoint['method']} {endpoint['url']}")

                if endpoint["method"] == "POST":
                    response = self.http_client.post(
                        endpoint["url"],
                        headers=headers,
                        json=endpoint["params"]
                    )
                else:
                    response = self.http_client.get(
                        endpoint["url"],
                        headers=headers
                    )

                data = response.json()
                bundles = data.get('offers', data.get('bundles', []))

                if bundles:
                    self.logger.info(f"HTTP API returned {len(bundles)} offers")

                    for bundle in bundles:
                        pricing_record = self._create_http_record(bundle)
                        if pricing_record and validate_pricing_record(pricing_record):
                            records.append(pricing_record)

                    if records:
                        break
                else:
                    self.logger.warning("HTTP API returned empty response")

            except Exception as e:
                self.logger.warning(f"HTTP endpoint {endpoint['url']} failed: {e}")
                continue

        return records

    def _create_http_record(self, bundle: Dict) -> Optional[Dict[str, Any]]:
        """Create pricing record from HTTP API response (fallback)"""
        try:
            gpu_name = safe_extract_string(bundle.get('gpu_name'), '')
            if not gpu_name or not self._is_tracked_gpu(gpu_name):
                return None

            # Check reliability if available
            reliability = bundle.get('reliability', 1.0)
            if reliability < self.MIN_RELIABILITY:
                return None

            gpu_ram = safe_extract_number(bundle.get('gpu_ram'), 0)
            num_gpus = max(1, int(safe_extract_number(bundle.get('num_gpus'), 1)))
            dph_total = safe_extract_number(bundle.get('dph_total'), 0)

            if dph_total <= 0:
                return None

            geolocation = safe_extract_string(bundle.get('geolocation'), 'global')
            is_bid = bundle.get('is_bid', False)
            pricing_model = "spot" if is_bid else "on_demand"

            normalized_gpu = self._normalize_gpu_name(gpu_name)
            instance_name = f"{num_gpus}x_{normalized_gpu}"

            return {
                "provider": "vastai",
                "instance_type": instance_name,
                "alias": f"Vast.ai {num_gpus}x {gpu_name}",
                "region": geolocation if geolocation else "global",
                "availability_zone": None,
                "pricing_model": pricing_model,
                "price": dph_total,
                "price_type": "total_instance",
                "unit": "1 Hour",
                "gpu_type": normalized_gpu,
                "gpu_count": num_gpus,
                "gpu_memory": f"{int(gpu_ram)}MB" if gpu_ram > 0 else None,
                "vcpu_count": int(safe_extract_number(bundle.get('cpu_cores'), 0)) or None,
                "ram_gb": int(safe_extract_number(bundle.get('cpu_ram'), 0) / 1024) if bundle.get('cpu_ram') else None,
                "storage_gb": int(safe_extract_number(bundle.get('disk_space'), 0)) or None,
                "network_performance": "Variable",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }

        except Exception as e:
            self.logger.warning(f"Error creating HTTP record: {e}")
            return None

    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "vastai",
            "display_name": "Vast.ai",
            "website": "https://vast.ai",
            "api_available": True,
            "cli_available": True,
            "gpu_types": self.TRACKED_GPUS,
            "pricing_models": ["on_demand", "spot"],
            "specialties": ["P2P GPU rental", "Community hosting", "Enterprise GPUs"],
            "collection_method": "CLI (vastai package) with HTTP fallback",
            "min_reliability": self.MIN_RELIABILITY,
            "last_updated": datetime.now().isoformat()
        }
