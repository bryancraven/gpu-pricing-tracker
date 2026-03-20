#!/usr/bin/env python3
"""
HotAisle GPU Pricing Collector
Specialized provider for AMD MI300X datacenter GPUs
Uses direct HTTP + BeautifulSoup for reliable extraction
"""

import logging
import re
import requests
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class HotAisleCollector:
    """
    HotAisle pricing collector for GPU instances.
    Specialized provider focusing on AMD MI300X datacenter configurations.

    Uses BeautifulSoup for reliable extraction (no LLM dependency).
    Website structure: Simple pricing page with per-GPU price and tier descriptions.

    Pricing model: $X.XX/GPU/hr - we multiply by gpu_count and store as total_instance.

    Note: MI355X removed Feb 2026 - site only lists "accepting reservations" for MI355X
    with no actual price. The single $1.99/GPU/hr price applies only to MI300X.
    """

    def __init__(self):
        self.provider = "hotaisle"
        self.base_url = "https://hotaisle.xyz"
        self.pricing_url = f"{self.base_url}/pricing/"

        # Request headers to avoid bot detection
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        }

        # Known HotAisle GPU configurations based on website:
        # Small: 1x MI300X, Medium: 2x/4x MI300X, Large: 8x MI300X
        self.known_instances = {
            'mi300x-1x': {'gpu_type': 'MI300X', 'gpu_count': 1, 'gpu_memory': '192GB', 'tier': 'Small'},
            'mi300x-2x': {'gpu_type': 'MI300X', 'gpu_count': 2, 'gpu_memory': '192GB', 'tier': 'Medium'},
            'mi300x-4x': {'gpu_type': 'MI300X', 'gpu_count': 4, 'gpu_memory': '192GB', 'tier': 'Medium'},
            'mi300x-8x': {'gpu_type': 'MI300X', 'gpu_count': 8, 'gpu_memory': '192GB', 'tier': 'Large'},
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect HotAisle GPU pricing data.
        Returns list of pricing records in database format.
        """
        logger.info(f"Starting {self.provider} pricing collection")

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

            # Extract per-GPU price from page
            per_gpu_price = self._extract_per_gpu_price(html_content)

            if per_gpu_price is None:
                logger.error("Failed to extract per-GPU price from Hotaisle page")
                return []

            logger.info(f"Extracted Hotaisle per-GPU price: ${per_gpu_price}/GPU/hr")

            # Detect which GPU counts are mentioned on the page
            available_counts = self._detect_available_counts(html_content)
            logger.info(f"Detected GPU counts on page: {available_counts}")

            # Generate records for each known configuration
            records = []
            snapshot_date = datetime.now().strftime('%Y-%m-%d')

            for instance_key, specs in self.known_instances.items():
                gpu_type = specs['gpu_type']
                gpu_count = specs['gpu_count']
                gpu_memory = specs['gpu_memory']

                # Skip configurations not mentioned on page (if we have detection data)
                if available_counts and gpu_count not in available_counts:
                    logger.debug(f"Skipping {instance_key} - gpu_count {gpu_count} not on page")
                    continue

                # Calculate total instance price = per_gpu_price × gpu_count
                total_price = round(per_gpu_price * gpu_count, 2)

                record = {
                    'provider': self.provider,
                    'instance_type': instance_key,
                    'alias': f"Hotaisle {gpu_type} x{gpu_count}",
                    'region': 'us-central',
                    'availability_zone': None,
                    'pricing_model': 'on_demand',
                    'price': total_price,  # Total instance price
                    'price_type': 'total_instance',  # Explicitly total_instance
                    'unit': '1 Hour',
                    'gpu_type': gpu_type,
                    'gpu_count': gpu_count,
                    'gpu_memory': gpu_memory,
                    'vcpu_count': None,
                    'ram_gb': None,
                    'storage_gb': None,
                    'network_performance': None,
                    'effective_date': None,
                    'snapshot_date': snapshot_date,
                }

                records.append(record)
                logger.info(f"  {instance_key}: {gpu_count}x {gpu_type} @ ${per_gpu_price}/GPU = ${total_price}/hr total")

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

    def _extract_per_gpu_price(self, html_content: str) -> Optional[float]:
        """
        Extract the per-GPU hourly price from the Hotaisle pricing page.

        Website format: "$1.99/GPU/hr" prominently displayed at top of pricing section.

        Returns the per-GPU price as a float, or None if not found.
        """
        # Try BeautifulSoup parsing first
        soup = BeautifulSoup(html_content, 'html.parser')

        # Look for price pattern in text
        page_text = soup.get_text()

        # Pattern 1: "$X.XX/GPU/hr" or "$X.XX/GPU/hour"
        pattern1 = re.compile(r'\$\s*(\d+\.?\d*)\s*/\s*GPU\s*/\s*h(?:ou)?r', re.IGNORECASE)
        match = pattern1.search(page_text)
        if match:
            try:
                price = float(match.group(1))
                logger.debug(f"Found per-GPU price via pattern 1: ${price}")
                return price
            except ValueError:
                pass

        # Pattern 2: "$X.XX per GPU per hour"
        pattern2 = re.compile(r'\$\s*(\d+\.?\d*)\s*per\s*GPU\s*per\s*h(?:ou)?r', re.IGNORECASE)
        match = pattern2.search(page_text)
        if match:
            try:
                price = float(match.group(1))
                logger.debug(f"Found per-GPU price via pattern 2: ${price}")
                return price
            except ValueError:
                pass

        # Pattern 3: Look for standalone price near "GPU" mentions
        # More lenient - "$X.XX" followed by "GPU" within 50 chars
        pattern3 = re.compile(r'\$\s*(\d+\.?\d*)[^$]{0,50}GPU', re.IGNORECASE)
        matches = pattern3.findall(page_text)
        if matches:
            # Take the first reasonable price (between $0.50 and $10)
            for price_str in matches:
                try:
                    price = float(price_str)
                    if 0.50 <= price <= 10.0:
                        logger.debug(f"Found per-GPU price via pattern 3: ${price}")
                        return price
                except ValueError:
                    continue

        # Pattern 4: Search in raw HTML for structured data
        pattern4 = re.compile(r'(\d+\.?\d*)\s*/\s*GPU', re.IGNORECASE)
        match = pattern4.search(html_content)
        if match:
            try:
                price = float(match.group(1))
                if 0.50 <= price <= 10.0:
                    logger.debug(f"Found per-GPU price via pattern 4: ${price}")
                    return price
            except ValueError:
                pass

        logger.warning("Could not extract per-GPU price from Hotaisle page")
        return None

    def _detect_available_counts(self, html_content: str) -> set:
        """
        Detect which GPU counts are mentioned on the pricing page.

        Looks for patterns like "1x", "2x", "4x", "8x" near MI300X mentions.

        Returns set of integers representing available GPU counts.
        """
        counts = set()

        # Pattern: "Nx" where N is a digit (e.g., "1x", "2x", "4x", "8x")
        pattern = re.compile(r'(\d+)\s*[xX]', re.IGNORECASE)

        for match in pattern.finditer(html_content):
            try:
                count = int(match.group(1))
                if count in [1, 2, 4, 8]:  # Valid GPU counts
                    counts.add(count)
            except ValueError:
                continue

        return counts

    def get_provider_info(self) -> Dict[str, Any]:
        """Return provider metadata"""
        return {
            'name': self.provider,
            'display_name': 'HotAisle',
            'website': self.base_url,
            'pricing_url': self.pricing_url,
            'gpu_types': ['MI300X'],
            'regions': ['us-central'],
            'pricing_model': 'on_demand',
            'price_type': 'total_instance',
            'notes': 'AMD MI300X specialist, per-GPU pricing converted to total_instance'
        }


def collect_hotaisle_pricing() -> List[Dict[str, Any]]:
    """Main entry point for HotAisle pricing collection"""
    collector = HotAisleCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    pricing_data = collect_hotaisle_pricing()
    print(f"\nCollected {len(pricing_data)} HotAisle pricing records:")
    for record in pricing_data:
        gpu_count = record.get('gpu_count', 1)
        price = record.get('price', 0)
        per_gpu = price / gpu_count if gpu_count > 0 else price
        print(f"  {record['instance_type']}: {gpu_count}x {record['gpu_type']} @ ${price:.2f}/hr total (${per_gpu:.2f}/GPU)")
