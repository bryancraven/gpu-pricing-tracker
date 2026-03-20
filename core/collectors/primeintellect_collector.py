#!/usr/bin/env python3
"""
Prime Intellect GPU pricing collector
Uses Prime Intellect CLI (prime) for marketplace pricing data

Prime Intellect is a GPU marketplace that aggregates inventory from datacenter partners.
Instance types are prefixed with the underlying datacenter: 'dc_roan:h100-sxm5-80gb_eth'

Updated: 2026-01-09
- Complete rewrite using CLI-based collection (prime package)
- Enterprise GPUs only (H100, H200, B200, A100, MI300X, MI325X)
- Instance format: {datacenter}:{cloud_id}
"""

import sys
import logging
import subprocess
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)


class PrimeIntellectCollector:
    """Prime Intellect marketplace pricing collector using CLI"""

    # Enterprise GPUs we track
    TRACKED_GPUS = [
        # NVIDIA HBM
        'H100', 'H200', 'B200', 'B300',
        # NVIDIA Enterprise
        'A100', 'L40S', 'A6000', 'V100',
        # AMD (track for future availability)
        'MI300X', 'MI325X', 'MI355X'
    ]

    # All regions supported by Prime Intellect API
    # Must query each region separately to get full inventory
    REGIONS = [
        'united_states',
        'canada',
        'eu_north',
        'eu_west',
        'eu_east',
        'asia_northeast',
        'asia_south',
        'australia',
        'south_america',
        'middle_east',
        'africa'
    ]

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "primeintellect"

    def _is_tracked_gpu(self, gpu_type: str) -> bool:
        """Filter to enterprise GPUs we care about"""
        if not gpu_type:
            return False
        gpu_upper = gpu_type.upper()
        return any(tracked in gpu_upper for tracked in self.TRACKED_GPUS)

    def _normalize_gpu_type(self, gpu_type: str, socket: str) -> str:
        """
        Normalize GPU type with socket info for consistency with DB

        Examples:
            "H100 80GB" + "SXM5" -> "H100_SXM"
            "H100 80GB" + "PCIe" -> "H100"
            "B200 180GB" + "SXM6" -> "B200"
        """
        if not gpu_type:
            return "Unknown"

        # Extract base GPU name (e.g., "H100" from "H100 80GB")
        base = gpu_type.split()[0].upper()

        # Add SXM suffix for SXM socket types
        socket_upper = (socket or "").upper()
        if socket_upper.startswith("SXM"):
            return f"{base}_SXM"

        return base

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method using Prime CLI"""
        self.logger.info("Starting Prime Intellect pricing collection (CLI-based)")

        try:
            records = self._collect_via_cli()
            self.logger.info(f"Prime Intellect collection complete: {len(records)} records")
            return records
        except Exception as e:
            self.logger.error(f"Prime Intellect collection failed: {e}")
            return []

    def _collect_via_cli(self) -> List[Dict[str, Any]]:
        """Collect pricing via Prime CLI across all regions"""
        all_records = []
        seen_keys = set()  # Dedup by (datacenter, cloud_id, region)

        for region in self.REGIONS:
            try:
                records = self._collect_region(region)
                # Deduplicate
                for record in records:
                    key = (record['instance_type'], record['region'])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        all_records.append(record)
            except Exception as e:
                self.logger.warning(f"Failed to collect region {region}: {e}")
                continue

        self.logger.info(f"Collected {len(all_records)} unique records across {len(self.REGIONS)} regions")
        return all_records

    def _collect_region(self, region: str) -> List[Dict[str, Any]]:
        """Collect pricing for a specific region"""
        cmd = ['prime', 'availability', 'list', '--regions', region,
               '--no-group-similar', '--output', 'json']

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

        if result.returncode != 0:
            self.logger.debug(f"Region {region} returned error: {result.stderr[:100]}")
            return []

        if not result.stdout.strip():
            return []

        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError:
            self.logger.warning(f"Invalid JSON for region {region}")
            return []

        resources = data.get('gpu_resources', [])
        if resources:
            self.logger.debug(f"Region {region}: {len(resources)} resources")

        records = []
        for resource in resources:
            record = self._create_record(resource, region)
            if record:
                records.append(record)

        return records

    def _create_record(self, resource: Dict, query_region: str = None) -> Optional[Dict[str, Any]]:
        """Convert CLI resource to pricing record"""
        try:
            # Extract GPU info
            gpu_type_raw = resource.get('gpu_type', '')
            if not gpu_type_raw or not self._is_tracked_gpu(gpu_type_raw):
                return None

            # Extract price (numeric value)
            price = resource.get('price_value', 0)
            if not price or price <= 0:
                return None

            # Get other fields
            datacenter = resource.get('provider', 'unknown')
            cloud_id = resource.get('cloud_id', resource.get('id', 'unknown'))
            socket = resource.get('socket', '')
            gpu_count = max(1, int(resource.get('gpu_count', 1)))
            # Use query region if provided, otherwise fall back to resource location
            location = query_region or resource.get('location', 'global')
            # Check if this is spot/interruptible pricing
            is_spot = resource.get('is_spot', False)
            pricing_model = 'spot' if is_spot else 'on_demand'

            # Build instance type with datacenter prefix
            instance_type = f"{datacenter}:{cloud_id}"

            # Normalize GPU type
            gpu_type = self._normalize_gpu_type(gpu_type_raw, socket)

            # Extract specs (handle string values)
            vcpus = resource.get('vcpus', '0')
            memory_gb = resource.get('memory_gb', '0')
            disk_gb = resource.get('disk_gb', '0')

            # Convert to int, handling string values and special cases like "1280+"
            def safe_int(val):
                if isinstance(val, (int, float)):
                    return int(val)
                if isinstance(val, str):
                    # Remove non-numeric suffixes like "+"
                    clean = ''.join(c for c in val if c.isdigit())
                    return int(clean) if clean else 0
                return 0

            record = {
                'provider': 'primeintellect',
                'instance_type': instance_type,
                'alias': f"Prime Intellect {datacenter} {gpu_count}x {gpu_type_raw}",
                'region': location,
                'availability_zone': None,
                'pricing_model': pricing_model,
                'price': float(price),
                'price_type': 'total_instance',
                'unit': '1 Hour',
                'gpu_type': gpu_type,
                'gpu_count': gpu_count,
                'gpu_memory': f"{resource.get('gpu_memory', 0)}GB" if resource.get('gpu_memory') else None,
                'vcpu_count': safe_int(vcpus) or None,
                'ram_gb': safe_int(memory_gb) or None,
                'storage_gb': safe_int(disk_gb) or None,
                'network_performance': 'Variable',
                'effective_date': None,
                'snapshot_date': datetime.now().strftime('%Y-%m-%d')
            }

            return record

        except Exception as e:
            self.logger.warning(f"Error creating record for {resource}: {e}")
            return None

    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "primeintellect",
            "display_name": "Prime Intellect",
            "website": "https://primeintellect.ai",
            "api_available": True,
            "cli_available": True,
            "gpu_types": self.TRACKED_GPUS,
            "pricing_models": ["on_demand", "spot"],
            "specialties": ["GPU Marketplace", "Datacenter Aggregation", "Multi-provider"],
            "collection_method": "CLI (prime package)",
            "instance_format": "{datacenter}:{cloud_id}",
            "last_updated": datetime.now().isoformat()
        }
