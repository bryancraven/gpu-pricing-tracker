#!/usr/bin/env python3
"""
Arkane Cloud GPU Pricing Collector
Cloud GPU provider offering B300, B200, H200, H100, A100, L40S instances
Uses direct HTTP + BeautifulSoup for reliable extraction
"""

import logging
import re
import requests
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class ArkaneCollector:
    """
    Arkane Cloud pricing collector for GPU instances.

    Website structure: Pricing page at https://arkanecloud.com/pricing/
    Shows per-GPU hourly rates for B300, B200, H200, H100, A100, L40S.

    Pricing model: $X.XX/hr per GPU - prices scale linearly with GPU count.
    price_type: total_instance (we multiply per-GPU price by count)
    """

    def __init__(self):
        self.provider = "arkane"
        self.base_url = "https://arkanecloud.com"
        self.pricing_url = f"{self.base_url}/pricing/"

        # Request headers to avoid bot detection
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        }

        # GPU specifications with memory info
        self.gpu_specs = {
            'B300': {'gpu_memory': '288GB', 'vcpu_per_gpu': 30, 'ram_per_gpu': 275},
            'B200': {'gpu_memory': '180GB', 'vcpu_per_gpu': 30, 'ram_per_gpu': 184},
            'H200': {'gpu_memory': '141GB', 'vcpu_per_gpu': 44, 'ram_per_gpu': 182},
            'H100': {'gpu_memory': '80GB', 'vcpu_per_gpu': 32, 'ram_per_gpu': 185},
            'A100': {'gpu_memory': '80GB', 'vcpu_per_gpu': 22, 'ram_per_gpu': 120},
            'L40S': {'gpu_memory': '48GB', 'vcpu_per_gpu': 20, 'ram_per_gpu': 60},
        }

        # GPU count configurations to generate
        self.gpu_counts = [1, 2, 4, 8]

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Arkane Cloud GPU pricing data.
        Returns list of pricing records in database format.
        """
        logger.info(f"Starting {self.provider} pricing collection from {self.pricing_url}")

        try:
            # Fetch the pricing page
            response = requests.get(
                self.pricing_url,
                headers=self.headers,
                timeout=30,
                allow_redirects=True
            )
            response.raise_for_status()

            html_content = response.text
            soup = BeautifulSoup(html_content, 'html.parser')

            # Extract GPU pricing from page
            gpu_prices = self._extract_gpu_prices(soup, html_content)

            if not gpu_prices:
                logger.error("Failed to extract any GPU prices from Arkane pricing page")
                return []

            logger.info(f"Extracted {len(gpu_prices)} GPU types from Arkane")
            for gpu_type, price in gpu_prices.items():
                logger.info(f"  {gpu_type}: ${price}/GPU/hr")

            # Generate records for each GPU type and count configuration
            records = []
            snapshot_date = datetime.now().strftime('%Y-%m-%d')

            for gpu_type, per_gpu_price in gpu_prices.items():
                specs = self.gpu_specs.get(gpu_type, {})

                for gpu_count in self.gpu_counts:
                    instance_type = f"{gpu_type.lower()}-{gpu_count}x"
                    total_price = round(per_gpu_price * gpu_count, 2)

                    # Calculate total vCPU and RAM based on GPU count
                    vcpu_count = specs.get('vcpu_per_gpu', 0) * gpu_count if specs.get('vcpu_per_gpu') else None
                    ram_gb = specs.get('ram_per_gpu', 0) * gpu_count if specs.get('ram_per_gpu') else None

                    record = {
                        'provider': self.provider,
                        'instance_type': instance_type,
                        'alias': f"Arkane {gpu_type} x{gpu_count}",
                        'region': 'us-central',
                        'availability_zone': None,
                        'pricing_model': 'on_demand',
                        'price': total_price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': '1 Hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': specs.get('gpu_memory'),
                        'vcpu_count': vcpu_count,
                        'ram_gb': ram_gb,
                        'storage_gb': None,
                        'network_performance': None,
                        'effective_date': None,
                        'snapshot_date': snapshot_date,
                    }

                    records.append(record)
                    logger.debug(f"  {instance_type}: {gpu_count}x {gpu_type} @ ${total_price}/hr")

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

    def _extract_gpu_prices(self, soup: BeautifulSoup, html_content: str) -> Dict[str, float]:
        """
        Extract GPU prices from the Arkane pricing page.

        The page has a pricing table with columns: GPU Type, Price/Hour, vCPU, RAM, VRAM
        Example rows:
          NVIDIA B300 | $9.99 | 30 | 275 GB | 288 GB
          NVIDIA H100 | $3.99 | 32 | 185 GB | 80 GB

        Returns dict mapping GPU type to per-GPU hourly price.
        """
        gpu_prices = {}
        page_text = soup.get_text()

        # GPU types to look for (in order of search preference)
        gpu_types = ['B300', 'B200', 'H200', 'H100', 'A100', 'L40S']

        # Strategy 1: Parse HTML tables for structured data
        tables = soup.find_all('table')
        for table in tables:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) >= 2:
                    row_text = row.get_text()
                    for gpu_type in gpu_types:
                        if gpu_type in row_text and gpu_type not in gpu_prices:
                            # Extract price from cells
                            price = self._extract_price_from_cells(cells)
                            if price and self._validate_price(gpu_type, price):
                                gpu_prices[gpu_type] = price
                                logger.debug(f"Strategy 1 (table): Found {gpu_type} at ${price}/hr")

        # Strategy 2: Regex pattern matching on page text
        # Pattern: "NVIDIA GPU_TYPE" or "GPU_TYPE" followed by $X.XX
        for gpu_type in gpu_types:
            if gpu_type in gpu_prices:
                continue

            # Pattern: GPU type followed by price
            patterns = [
                rf'(?:NVIDIA\s+)?{gpu_type}\s*\$\s*(\d+\.?\d*)',
                rf'{gpu_type}[^\$]{{0,30}}\$\s*(\d+\.?\d*)',
            ]

            for pattern in patterns:
                match = re.search(pattern, page_text, re.IGNORECASE)
                if match:
                    try:
                        price = float(match.group(1))
                        if self._validate_price(gpu_type, price):
                            gpu_prices[gpu_type] = price
                            logger.debug(f"Strategy 2 (regex): Found {gpu_type} at ${price}/hr")
                            break
                    except ValueError:
                        pass

        # Strategy 3: Look in individual GPU pages as fallback
        if len(gpu_prices) < len(gpu_types):
            missing_gpus = [g for g in gpu_types if g not in gpu_prices]
            logger.debug(f"Trying individual GPU pages for: {missing_gpus}")
            for gpu_type in missing_gpus:
                price = self._fetch_individual_gpu_price(gpu_type)
                if price:
                    gpu_prices[gpu_type] = price
                    logger.debug(f"Strategy 3 (individual page): Found {gpu_type} at ${price}/hr")

        return gpu_prices

    def _extract_price_from_cells(self, cells: list) -> Optional[float]:
        """Extract price from table cells."""
        for cell in cells:
            cell_text = cell.get_text().strip()
            # Look for $X.XX pattern
            match = re.search(r'\$\s*(\d+\.?\d*)', cell_text)
            if match:
                try:
                    price = float(match.group(1))
                    # Reasonable single-GPU hourly price range
                    if 0.50 <= price <= 20.0:
                        return price
                except ValueError:
                    pass
        return None

    def _fetch_individual_gpu_price(self, gpu_type: str) -> Optional[float]:
        """Fetch price from individual GPU page as fallback."""
        try:
            gpu_url = f"{self.base_url}/{gpu_type.lower()}/"
            response = requests.get(gpu_url, headers=self.headers, timeout=15)
            if response.status_code != 200:
                return None

            soup = BeautifulSoup(response.text, 'html.parser')
            page_text = soup.get_text()

            # Look for first price in table (1 GPU configuration)
            pattern = r'\$\s*(\d+\.?\d*)\s*/\s*h(?:ou)?r'
            match = re.search(pattern, page_text, re.IGNORECASE)
            if match:
                price = float(match.group(1))
                if self._validate_price(gpu_type, price):
                    return price

            # Simpler pattern
            pattern = r'1\s*\|\s*[^|]+\|\s*\$\s*(\d+\.?\d*)'
            match = re.search(pattern, page_text)
            if match:
                price = float(match.group(1))
                if self._validate_price(gpu_type, price):
                    return price

        except Exception as e:
            logger.debug(f"Failed to fetch individual GPU page for {gpu_type}: {e}")

        return None

    def _validate_price(self, gpu_type: str, price: float) -> bool:
        """Validate that a price is reasonable for a GPU type."""
        # Price ranges per GPU per hour (reasonable bounds)
        price_ranges = {
            'B300': (6.00, 20.00),
            'B200': (5.00, 15.00),
            'H200': (3.00, 12.00),
            'H100': (2.00, 8.00),
            'A100': (1.00, 5.00),
            'L40S': (0.80, 4.00),
        }

        min_price, max_price = price_ranges.get(gpu_type, (0.50, 20.00))
        return min_price <= price <= max_price

    def get_provider_info(self) -> Dict[str, Any]:
        """Return provider metadata"""
        return {
            'name': self.provider,
            'display_name': 'Arkane Cloud',
            'website': self.base_url,
            'pricing_url': self.pricing_url,
            'gpu_types': ['B300', 'B200', 'H200', 'H100', 'A100', 'L40S'],
            'regions': ['us-central'],
            'pricing_model': 'on_demand',
            'price_type': 'total_instance',
            'notes': 'Cloud GPU provider with B300, B200, H200, H100, A100, L40S instances'
        }


def collect_arkane_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Arkane Cloud pricing collection"""
    collector = ArkaneCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    pricing_data = collect_arkane_pricing()
    print(f"\nCollected {len(pricing_data)} Arkane Cloud pricing records:")
    for record in pricing_data:
        gpu_count = record.get('gpu_count', 1)
        price = record.get('price', 0)
        per_gpu = price / gpu_count if gpu_count > 0 else price
        print(f"  {record['instance_type']}: {gpu_count}x {record['gpu_type']} @ ${price:.2f}/hr total (${per_gpu:.2f}/GPU)")
