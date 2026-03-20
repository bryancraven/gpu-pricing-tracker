#!/usr/bin/env python3
"""
Enverge.ai GPU Pricing Collector
Cloud GPU provider offering B300, H200, H100, and A100 instances
Uses direct HTTP + BeautifulSoup for reliable extraction
"""

import logging
import re
import requests
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class EnvergeCollector:
    """
    Enverge.ai pricing collector for GPU instances.

    Website structure: Card-based pricing page at https://enverge.ai/gpu-pricing
    Shows per-GPU hourly rates for B300, H200, H100, A100.

    Pricing model: $X.XX/hr per GPU - we generate records for common configurations.
    """

    def __init__(self):
        self.provider = "enverge"
        self.base_url = "https://enverge.ai"
        self.pricing_url = f"{self.base_url}/gpu-pricing"

        # Request headers to avoid bot detection
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        }

        # GPU specifications from Enverge website
        self.gpu_specs = {
            'B300': {'gpu_memory': '288GB', 'architecture': 'Blackwell'},
            'H200': {'gpu_memory': '141GB', 'architecture': 'Hopper'},
            'H100': {'gpu_memory': '80GB', 'architecture': 'Hopper'},
            'A100': {'gpu_memory': '80GB', 'architecture': 'Ampere'},
        }

        # Common GPU count configurations to generate
        self.gpu_counts = [1, 2, 4, 8]

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Enverge.ai GPU pricing data.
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
                logger.error("Failed to extract any GPU prices from Enverge page")
                return []

            logger.info(f"Extracted {len(gpu_prices)} GPU types from Enverge")
            for gpu_type, price in gpu_prices.items():
                logger.info(f"  {gpu_type}: ${price}/GPU/hr")

            # Generate records for each GPU type and count configuration
            records = []
            snapshot_date = datetime.now().strftime('%Y-%m-%d')

            for gpu_type, per_gpu_price in gpu_prices.items():
                specs = self.gpu_specs.get(gpu_type, {'gpu_memory': None, 'architecture': None})

                for gpu_count in self.gpu_counts:
                    instance_type = f"{gpu_type.lower()}-{gpu_count}x"
                    total_price = round(per_gpu_price * gpu_count, 2)

                    record = {
                        'provider': self.provider,
                        'instance_type': instance_type,
                        'alias': f"Enverge {gpu_type} x{gpu_count}",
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
                        'vcpu_count': None,
                        'ram_gb': None,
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
        Extract GPU prices from the Enverge pricing page.

        The page uses card-based layout with GPU name and price per hour.
        Page text pattern: "B300288GB HBM3e$5.00/hour" (concatenated without spaces)

        Returns dict mapping GPU type to per-GPU hourly price.
        """
        gpu_prices = {}
        page_text = soup.get_text()

        # GPU types to look for
        gpu_types = ['B300', 'H200', 'H100', 'A100']

        # Strategy 1: Look for pattern "GPU_TYPE...followed by $X.XX/hour"
        # The Enverge page concatenates GPU name, memory spec, and price
        # Example: "B300288GB HBM3e$5.00/hour"
        for gpu_type in gpu_types:
            # Pattern: GPU_TYPE followed by some text (memory specs) then $X.XX
            # Limit the distance to avoid matching the wrong GPU's price
            pattern = re.compile(
                rf'{gpu_type}[^\$]{{0,50}}\$\s*(\d+\.?\d*)\s*/\s*h(?:ou)?r',
                re.IGNORECASE | re.DOTALL
            )
            match = pattern.search(page_text)
            if match:
                try:
                    price = float(match.group(1))
                    if self._validate_price(gpu_type, price):
                        gpu_prices[gpu_type] = price
                        logger.debug(f"Strategy 1: Found {gpu_type} at ${price}/hr")
                except ValueError:
                    pass

        # Strategy 2: Simpler pattern without /hour suffix
        for gpu_type in gpu_types:
            if gpu_type in gpu_prices:
                continue

            # Pattern: GPU_TYPE followed by price within short distance
            # Use shorter distance to avoid cross-matching
            pattern = re.compile(
                rf'{gpu_type}[^\$]{{0,40}}\$\s*(\d+\.?\d*)',
                re.IGNORECASE | re.DOTALL
            )
            match = pattern.search(page_text)
            if match:
                try:
                    price = float(match.group(1))
                    if self._validate_price(gpu_type, price):
                        gpu_prices[gpu_type] = price
                        logger.debug(f"Strategy 2: Found {gpu_type} at ${price}/hr")
                except ValueError:
                    pass

        return gpu_prices

    def _extract_price_from_text(self, text: str) -> Optional[float]:
        """Extract a price value from text containing $ symbol."""
        # Pattern: $X.XX followed by optional /hr, /hour, per hour
        patterns = [
            r'\$\s*(\d+\.?\d*)\s*/\s*h(?:ou)?r',
            r'\$\s*(\d+\.?\d*)\s*per\s*h(?:ou)?r',
            r'\$\s*(\d+\.?\d*)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                try:
                    price = float(match.group(1))
                    # Return if it's a reasonable GPU hourly price
                    if 0.50 <= price <= 20.0:
                        return price
                except ValueError:
                    continue

        return None

    def _validate_price(self, gpu_type: str, price: float) -> bool:
        """Validate that a price is reasonable for a GPU type."""
        # Price ranges per GPU per hour (reasonable bounds)
        price_ranges = {
            'B300': (3.00, 15.00),
            'H200': (1.50, 8.00),
            'H100': (1.00, 6.00),
            'A100': (0.50, 4.00),
        }

        min_price, max_price = price_ranges.get(gpu_type, (0.50, 20.00))
        return min_price <= price <= max_price

    def get_provider_info(self) -> Dict[str, Any]:
        """Return provider metadata"""
        return {
            'name': self.provider,
            'display_name': 'Enverge.ai',
            'website': self.base_url,
            'pricing_url': self.pricing_url,
            'gpu_types': ['B300', 'H200', 'H100', 'A100'],
            'regions': ['us-central'],
            'pricing_model': 'on_demand',
            'price_type': 'total_instance',
            'notes': 'Cloud GPU provider with B300, H200, H100, A100 instances'
        }


def collect_enverge_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Enverge.ai pricing collection"""
    collector = EnvergeCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    pricing_data = collect_enverge_pricing()
    print(f"\nCollected {len(pricing_data)} Enverge.ai pricing records:")
    for record in pricing_data:
        gpu_count = record.get('gpu_count', 1)
        price = record.get('price', 0)
        per_gpu = price / gpu_count if gpu_count > 0 else price
        print(f"  {record['instance_type']}: {gpu_count}x {record['gpu_type']} @ ${price:.2f}/hr total (${per_gpu:.2f}/GPU)")
