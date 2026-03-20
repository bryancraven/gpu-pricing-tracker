#!/usr/bin/env python3
"""
Hyperstack GPU Pricing Collector
Cloud GPU provider offering NVIDIA GPUs including B300, H200, H100, A100, L40, etc.
Uses direct HTTP + BeautifulSoup for reliable extraction - NO hardcoded prices.
"""

import logging
import re
import requests
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class HyperstackCollector:
    """
    Hyperstack pricing collector for GPU instances.

    Website structure:
    - Main pricing page: https://www.hyperstack.cloud/ (pricing grid)
    - B300 reservation page: https://www.hyperstack.cloud/hgx-b300-reservation

    Pricing model: Per-GPU hourly rates with on_demand and reserved options.
    price_type: total_instance (we multiply per-GPU price by count)
    """

    def __init__(self):
        self.provider = "hyperstack"
        self.base_url = "https://www.hyperstack.cloud"
        self.pricing_url = self.base_url
        self.b300_url = f"{self.base_url}/hgx-b300-reservation"

        # Request headers
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        }

        # GPU count configurations to generate
        self.gpu_counts = [1, 2, 4, 8]

        # Hyperstack regions
        self.regions = ['us-west-1', 'eu-central-1']

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Hyperstack GPU pricing data via web scraping.
        Returns list of pricing records in database format.
        """
        logger.info(f"Starting {self.provider} pricing collection from {self.pricing_url}")

        records = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')

        try:
            # Step 1: Fetch and parse main pricing page
            response = requests.get(
                self.pricing_url,
                headers=self.headers,
                timeout=30,
                allow_redirects=True
            )
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # Extract GPU pricing from main page
            gpu_data = self._extract_main_pricing(soup)

            if not gpu_data:
                logger.error("Failed to extract any GPU prices from Hyperstack main page")
                return []

            logger.info(f"Extracted {len(gpu_data)} GPU types from Hyperstack main page")

            # Step 2: Try to get B300 pricing from reservation page
            b300_price = self._extract_b300_pricing()
            if b300_price:
                gpu_data['B300'] = {
                    'gpu_memory': '288GB',
                    'on_demand': b300_price,
                    'reserved': b300_price,  # Same price for reservation
                    'vcpu_per_gpu': 30,
                    'ram_per_gpu': 275
                }
                logger.info(f"  B300: ${b300_price}/GPU/hr (reservation)")

            # Step 3: Generate records for all GPUs, counts, regions, and pricing models
            for gpu_type, specs in gpu_data.items():
                gpu_memory = specs.get('gpu_memory', '80GB')
                on_demand_price = specs.get('on_demand')
                reserved_price = specs.get('reserved')
                vcpu_per_gpu = specs.get('vcpu_per_gpu', 24)
                ram_per_gpu = specs.get('ram_per_gpu', 120)

                for region in self.regions:
                    for gpu_count in self.gpu_counts:
                        # Generate on_demand record
                        if on_demand_price:
                            total_price = round(on_demand_price * gpu_count, 2)
                            record = self._create_record(
                                gpu_type=gpu_type,
                                gpu_count=gpu_count,
                                gpu_memory=gpu_memory,
                                region=region,
                                pricing_model='on_demand',
                                price=total_price,
                                vcpu_count=vcpu_per_gpu * gpu_count,
                                ram_gb=ram_per_gpu * gpu_count,
                                snapshot_date=snapshot_date
                            )
                            records.append(record)

                        # Generate reserved record
                        if reserved_price:
                            total_price = round(reserved_price * gpu_count, 2)
                            record = self._create_record(
                                gpu_type=gpu_type,
                                gpu_count=gpu_count,
                                gpu_memory=gpu_memory,
                                region=region,
                                pricing_model='reserved_1yr',
                                price=total_price,
                                vcpu_count=vcpu_per_gpu * gpu_count,
                                ram_gb=ram_per_gpu * gpu_count,
                                snapshot_date=snapshot_date
                            )
                            records.append(record)

            logger.info(f"Collected {len(records)} pricing records from {self.provider}")
            return records

        except requests.RequestException as e:
            logger.error(f"HTTP error fetching {self.pricing_url}: {e}")
            return []
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return []

    def _extract_main_pricing(self, soup: BeautifulSoup) -> Dict[str, Dict]:
        """
        Extract GPU pricing from Hyperstack main page.

        The page has a pricing grid with structure:
        GPU Model | VRAM | pCPUs | RAM | On-demand Price | Reserved Price

        Returns dict mapping GPU type to specs and prices.
        """
        gpu_data = {}

        # Find the pricing container
        pricing_div = soup.find('div', class_='gpu-grd-pricing_first')
        if not pricing_div:
            # Try alternative approach - search all text
            pricing_div = soup

        text = pricing_div.get_text() if pricing_div else soup.get_text()

        # Parse GPU data using regex
        # Pattern: NVIDIA GPU_NAME VRAM pCPUs RAM $on_demand $reserved
        pattern = r'NVIDIA\s+([\w\s]+?)(\d+)\s+(\d+)\s+(\d+)\s+\$(\d+\.?\d*)\s*(?:per\s*Hour)?\s*(?:Starts\s*from)?\s*\$?\s*(\d+\.?\d*)'
        matches = re.findall(pattern, text, re.IGNORECASE)

        for match in matches:
            gpu_name = match[0].strip()
            vram = int(match[1])
            vcpu = int(match[2])
            ram = int(match[3])
            on_demand = float(match[4])
            reserved = float(match[5])

            # Normalize GPU type name
            gpu_type = self._normalize_gpu_type(gpu_name)
            if not gpu_type:
                continue

            # Validate prices
            if not self._validate_price(gpu_type, on_demand):
                logger.warning(f"Invalid on_demand price for {gpu_type}: ${on_demand}")
                continue

            gpu_data[gpu_type] = {
                'gpu_memory': f'{vram}GB',
                'on_demand': on_demand,
                'reserved': reserved,
                'vcpu_per_gpu': vcpu,
                'ram_per_gpu': ram
            }

            logger.info(f"  {gpu_type}: ${on_demand}/hr (on_demand), ${reserved}/hr (reserved)")

        return gpu_data

    def _extract_b300_pricing(self) -> Optional[float]:
        """
        Extract B300 pricing from reservation page.
        Returns per-GPU hourly price or None if not found.
        """
        try:
            response = requests.get(
                self.b300_url,
                headers=self.headers,
                timeout=15
            )
            if response.status_code != 200:
                return None

            text = response.text

            # Look for price pattern: "$X.XX/hour" or "from $X.XX"
            patterns = [
                r'\$(\d+\.?\d*)\s*/\s*h(?:ou)?r',
                r'(?:from|starting)\s*\$(\d+\.?\d*)',
            ]

            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    price = float(match.group(1))
                    # B300 should be in reasonable range ($2-10/GPU/hr)
                    if 2.0 <= price <= 10.0:
                        return price

        except Exception as e:
            logger.debug(f"Failed to fetch B300 pricing: {e}")

        return None

    def _normalize_gpu_type(self, gpu_name: str) -> Optional[str]:
        """
        Normalize GPU type name to standard format.
        E.g., "H200 SXM" -> "H200_SXM", "RTX 6000 Pro" -> "RTX_6000_Pro"
        """
        gpu_name = gpu_name.strip()

        # Mapping of variants to normalized names
        mappings = {
            'RTX 6000 Pro': 'RTX_6000_Pro',
            'H200 SXM': 'H200_SXM',
            'H100 SXM': 'H100_SXM',
            'H100 NVLink': 'H100_NVLink',
            'H100': 'H100',
            'A100 SXM': 'A100_SXM',
            'A100 NVLink': 'A100_NVLink',
            'A100': 'A100',
            'L40': 'L40',
            'A6000': 'RTX_A6000',
            'A4000': 'RTX_A4000',
        }

        return mappings.get(gpu_name)

    def _validate_price(self, gpu_type: str, price: float) -> bool:
        """Validate that a price is reasonable for a GPU type."""
        # Price ranges per GPU per hour
        price_ranges = {
            'B300': (2.00, 10.00),
            'H200_SXM': (2.00, 8.00),
            'H100_SXM': (1.50, 6.00),
            'H100_NVLink': (1.00, 5.00),
            'H100': (1.00, 5.00),
            'A100_SXM': (1.00, 4.00),
            'A100_NVLink': (0.80, 3.00),
            'A100': (0.80, 3.00),
            'L40': (0.50, 2.50),
            'RTX_A6000': (0.30, 1.50),
            'RTX_A4000': (0.05, 0.50),
            'RTX_6000_Pro': (1.00, 4.00),
        }

        min_price, max_price = price_ranges.get(gpu_type, (0.05, 20.00))
        return min_price <= price <= max_price

    def _create_record(self, gpu_type: str, gpu_count: int, gpu_memory: str,
                       region: str, pricing_model: str, price: float,
                       vcpu_count: int, ram_gb: int, snapshot_date: str) -> Dict[str, Any]:
        """Create a pricing record dictionary."""
        instance_type = f"{gpu_type.lower().replace('_', '-')}-{gpu_count}gpu"

        return {
            'provider': self.provider,
            'instance_type': instance_type,
            'alias': f"Hyperstack {gpu_type.replace('_', ' ')} x{gpu_count}",
            'region': region,
            'availability_zone': None,
            'pricing_model': pricing_model,
            'price': price,
            'price_type': 'total_instance',
            'currency': 'USD',
            'unit': '1 Hour',
            'gpu_type': gpu_type.replace('_', ' '),
            'gpu_count': gpu_count,
            'gpu_memory': gpu_memory,
            'vcpu_count': vcpu_count,
            'ram_gb': ram_gb,
            'storage_gb': None,
            'network_performance': None,
            'effective_date': None,
            'snapshot_date': snapshot_date,
            'source_url': self.pricing_url,
        }

    def get_provider_info(self) -> Dict[str, Any]:
        """Return provider metadata"""
        return {
            'name': self.provider,
            'display_name': 'Hyperstack',
            'website': self.base_url,
            'pricing_url': self.pricing_url,
            'gpu_types': ['B300', 'H200_SXM', 'H100_SXM', 'H100_NVLink', 'H100',
                          'A100_SXM', 'A100_NVLink', 'A100', 'L40', 'RTX_A6000', 'RTX_A4000'],
            'regions': self.regions,
            'pricing_models': ['on_demand', 'reserved_1yr'],
            'price_type': 'total_instance',
            'notes': 'NVIDIA GPU cloud provider with on-demand and reserved pricing'
        }


def collect_hyperstack_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Hyperstack pricing collection"""
    collector = HyperstackCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    pricing_data = collect_hyperstack_pricing()
    print(f"\nCollected {len(pricing_data)} Hyperstack pricing records:")

    # Group by GPU type for cleaner output
    by_gpu = {}
    for record in pricing_data:
        gpu = record['gpu_type']
        if gpu not in by_gpu:
            by_gpu[gpu] = []
        by_gpu[gpu].append(record)

    for gpu_type, records in sorted(by_gpu.items()):
        print(f"\n  {gpu_type}:")
        # Show one example (1 GPU, first region, on_demand)
        example = next((r for r in records if r['gpu_count'] == 1 and r['pricing_model'] == 'on_demand'), None)
        if example:
            print(f"    1 GPU: ${example['price']:.2f}/hr (on_demand)")
        # Show 8 GPU example
        example8 = next((r for r in records if r['gpu_count'] == 8 and r['pricing_model'] == 'on_demand'), None)
        if example8:
            print(f"    8 GPU: ${example8['price']:.2f}/hr (on_demand)")
