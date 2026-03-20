#!/usr/bin/env python3
"""
Oracle Cloud Infrastructure (OCI) GPU pricing collector
Web scraper implementation using Playwright for JavaScript-rendered pricing data.

NO HARDCODED PRICING - All prices must be scraped from live Oracle pages.
"""

import asyncio
import logging
import sys
import re
import time
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add paths for local imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

# Try to import Playwright for JavaScript rendering
PLAYWRIGHT_AVAILABLE = False
try:
    import sys
    import os
    venv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'venv', 'lib', 'python3.11', 'site-packages')
    if os.path.exists(venv_path) and venv_path not in sys.path:
        sys.path.insert(0, venv_path)

    from playwright.sync_api import sync_playwright, Page
    PLAYWRIGHT_AVAILABLE = True
except ImportError as e:
    PLAYWRIGHT_AVAILABLE = False


class OCIPricingCollector:
    """
    Oracle Cloud Infrastructure GPU pricing collector.

    Scrapes pricing from Oracle's compute pricing page using Playwright.
    NO hardcoded fallback pricing - returns empty list if scraping fails.
    """

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider = "oci"

        # Oracle compute pricing page (has GPU pricing in tables)
        self.pricing_url = "https://www.oracle.com/cloud/compute/pricing/"

        # OCI GPU instance specifications
        self.known_instances = {
            # Latest Blackwell Generation
            "BM.GPU.B300.8": {
                "alias": "BM GPU B300 8x",
                "gpu_type": "B300",
                "gpu_count": 8,
                "gpu_memory": "263GB",
                "vcpu_count": 112,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU.GB300.4": {
                "alias": "BM GPU GB300 4x (NVL72)",
                "gpu_type": "GB300",
                "gpu_count": 4,
                "gpu_memory": "279GB",
                "vcpu_count": 112,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU.GB200.4": {
                "alias": "BM GPU GB200 4x (NVL72)",
                "gpu_type": "GB200",
                "gpu_count": 4,
                "gpu_memory": "189GB",
                "vcpu_count": 112,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU.B200.8": {
                "alias": "BM GPU B200 8x",
                "gpu_type": "B200",
                "gpu_count": 8,
                "gpu_memory": "180GB",
                "vcpu_count": 112,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },

            # Hopper Generation
            "BM.GPU.H200.8": {
                "alias": "BM GPU H200 8x",
                "gpu_type": "H200",
                "gpu_count": 8,
                "gpu_memory": "141GB",
                "vcpu_count": 112,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU.H100.8": {
                "alias": "BM GPU H100 8x",
                "gpu_type": "H100",
                "gpu_count": 8,
                "gpu_memory": "80GB",
                "vcpu_count": 112,
                "ram_gb": 2000,
                "instance_family": "bare_metal"
            },

            # AMD MI Series
            "BM.GPU.MI355X.8": {
                "alias": "BM GPU MI355X 8x",
                "gpu_type": "MI355X",
                "gpu_count": 8,
                "gpu_memory": "288GB",
                "vcpu_count": 128,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU.MI300X.8": {
                "alias": "BM GPU MI300X 8x",
                "gpu_type": "MI300X",
                "gpu_count": 8,
                "gpu_memory": "192GB",
                "vcpu_count": 128,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },

            # Ampere Generation
            "BM.GPU.A100-v2.8": {
                "alias": "BM GPU A100 v2 8x",
                "gpu_type": "A100",
                "gpu_count": 8,
                "gpu_memory": "80GB",
                "vcpu_count": 128,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },
            "BM.GPU4.8": {
                "alias": "BM GPU4 A100 8x",
                "gpu_type": "A100_40GB",
                "gpu_count": 8,
                "gpu_memory": "40GB",
                "vcpu_count": 128,
                "ram_gb": 2048,
                "instance_family": "bare_metal"
            },

            # L40S and A10
            "BM.GPU.L40S.4": {
                "alias": "BM GPU L40S 4x",
                "gpu_type": "L40S",
                "gpu_count": 4,
                "gpu_memory": "48GB",
                "vcpu_count": 112,
                "ram_gb": 1024,
                "instance_family": "bare_metal"
            },
            "BM.GPU.A10.4": {
                "alias": "BM GPU A10 4x",
                "gpu_type": "A10",
                "gpu_count": 4,
                "gpu_memory": "24GB",
                "vcpu_count": 64,
                "ram_gb": 1024,
                "instance_family": "bare_metal"
            },

            # Smaller VM instances
            "VM.GPU.A10.1": {
                "alias": "VM GPU A10 1x",
                "gpu_type": "A10",
                "gpu_count": 1,
                "gpu_memory": "24GB",
                "vcpu_count": 15,
                "ram_gb": 240,
                "instance_family": "virtual_machine"
            },
            "VM.GPU.A10.2": {
                "alias": "VM GPU A10 2x",
                "gpu_type": "A10",
                "gpu_count": 2,
                "gpu_memory": "24GB",
                "vcpu_count": 30,
                "ram_gb": 480,
                "instance_family": "virtual_machine"
            },
            "VM.GPU3.1": {
                "alias": "VM GPU3 V100 1x",
                "gpu_type": "V100",
                "gpu_count": 1,
                "gpu_memory": "16GB",
                "vcpu_count": 6,
                "ram_gb": 90,
                "instance_family": "virtual_machine"
            },
            "VM.GPU3.2": {
                "alias": "VM GPU3 V100 2x",
                "gpu_type": "V100",
                "gpu_count": 2,
                "gpu_memory": "16GB",
                "vcpu_count": 12,
                "ram_gb": 180,
                "instance_family": "virtual_machine"
            },
            "VM.GPU3.4": {
                "alias": "VM GPU3 V100 4x",
                "gpu_type": "V100",
                "gpu_count": 4,
                "gpu_memory": "16GB",
                "vcpu_count": 24,
                "ram_gb": 360,
                "instance_family": "virtual_machine"
            },
        }

        # Target region
        self.default_region = "us-ashburn-1"

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect OCI GPU pricing data using Playwright web scraping.

        NO HARDCODED FALLBACK - returns empty list if scraping fails.
        """
        self.logger.info("Starting OCI GPU pricing collection (no hardcoded fallback)")

        if not PLAYWRIGHT_AVAILABLE:
            self.logger.error("Playwright not available - cannot scrape OCI pricing")
            return []

        pricing_data = self._scrape_with_playwright()

        if not pricing_data:
            self.logger.warning("OCI web scraping returned no data - NO hardcoded fallback used")
            return []

        self.logger.info(f"OCI collection complete: {len(pricing_data)} records collected via scraping")
        return pricing_data

    def _scrape_with_playwright(self) -> List[Dict[str, Any]]:
        """Use Playwright to scrape Oracle compute pricing page."""
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1920, "height": 1080})

                self.logger.info(f"Loading {self.pricing_url}")
                page.goto(self.pricing_url, wait_until="domcontentloaded", timeout=60000)

                # Wait for pricing tables to render
                try:
                    page.wait_for_selector('table', timeout=15000)
                    self.logger.debug("Found table element on page")
                except Exception:
                    self.logger.warning("No table element found, trying text-based wait")
                    try:
                        page.wait_for_selector('text=BM.GPU', timeout=10000)
                    except Exception:
                        self.logger.warning("No GPU instance text found on page")

                # Additional buffer for JS rendering on RPi
                time.sleep(8)

                # Get page text
                text = page.evaluate("document.body.innerText")
                self.logger.info(f"Extracted {len(text)} chars of page text")

                pricing_data = []
                current_date = datetime.now().isoformat()

                # Extract pricing for each known instance
                # NOTE: Oracle's pricing page shows PER-GPU prices, not total instance prices
                for instance_type, specs in self.known_instances.items():
                    per_gpu_price = self._extract_instance_price(text, instance_type)

                    if per_gpu_price is not None:
                        # Oracle shows per-GPU pricing - calculate total instance price
                        total_price = per_gpu_price * specs["gpu_count"]

                        # Validate the price (validation expects total instance price)
                        if not self._validate_price(specs["gpu_type"], total_price, specs["gpu_count"]):
                            self.logger.warning(f"Invalid price for {instance_type}: ${per_gpu_price}/GPU -> ${total_price}/hr total - skipping")
                            continue

                        record = {
                            "provider": self.provider,
                            "instance_type": instance_type,
                            "alias": specs["alias"],
                            "region": self.default_region,
                            "availability_zone": None,
                            "pricing_model": "on_demand",
                            "contract_length": None,
                            "price": total_price,
                            "price_type": "total_instance",
                            "currency": "USD",
                            "unit": "1 Hour",
                            "gpu_type": specs["gpu_type"],
                            "gpu_count": specs["gpu_count"],
                            "gpu_memory": specs["gpu_memory"],
                            "vcpu_count": specs["vcpu_count"],
                            "ram_gb": specs["ram_gb"],
                            "storage_gb": None,
                            "network_performance": "High Performance" if "BM" in instance_type else "Standard",
                            "effective_date": current_date,
                            "snapshot_date": current_date,
                            "pricing_source": "scraped",
                        }

                        pricing_data.append(record)
                        self.logger.info(f"  {instance_type}: ${per_gpu_price:.2f}/GPU x {specs['gpu_count']} = ${total_price:.2f}/hr total")
                    else:
                        self.logger.debug(f"  {instance_type}: price not found on page")

                browser.close()

                self.logger.info(f"Playwright scraping extracted {len(pricing_data)} GPU instances")
                return pricing_data

        except Exception as e:
            self.logger.error(f"Playwright scraping failed: {e}")
            import traceback
            self.logger.debug(traceback.format_exc())
            return []

    def _extract_instance_price(self, text: str, instance_type: str) -> Optional[float]:
        """
        Extract price for a specific instance from page text.

        Looks for the instance type and finds the price at the end of its row.
        Returns PER-GPU hourly price or None if not found.
        (Oracle's pricing page displays per-GPU prices, not total instance prices)
        """
        # Find the instance in text
        idx = text.find(instance_type)
        if idx < 0:
            return None

        # Get context after the instance name
        # Price is at END of row (after all specs columns), can be 500+ chars away
        # Look up to 800 chars to cover all the columns
        context = text[idx:idx+800]

        # Find the LAST price pattern in the context (price is at end of row)
        # Looking for patterns like $10.00, $3.50, $1.275, $14.00
        price_matches = list(re.finditer(r'\$(\d+\.?\d*)', context))
        if price_matches:
            # Take the FIRST price match - it should be at the end of this instance's row
            # (before the next instance row starts)
            try:
                return float(price_matches[0].group(1))
            except ValueError:
                pass

        return None

    def _validate_price(self, gpu_type: str, total_price: float, gpu_count: int) -> bool:
        """
        Validate that a total instance price is reasonable.

        Uses per-GPU price ranges to validate.
        """
        per_gpu_price = total_price / gpu_count

        # Per-GPU price ranges (USD/hour)
        # OCI is a Tier 1 CSP with premium pricing - ranges reflect actual Oracle prices
        price_ranges = {
            'B300': (1.00, 20.00),     # OCI charges ~$15/GPU
            'GB300': (3.00, 25.00),    # OCI charges ~$18/GPU
            'GB200': (3.00, 20.00),    # OCI charges ~$16/GPU
            'B200': (1.00, 18.00),     # OCI charges ~$14/GPU
            'H200': (0.80, 15.00),     # OCI charges ~$10/GPU
            'H100': (0.80, 15.00),     # OCI charges ~$10/GPU
            'MI355X': (0.80, 12.00),   # OCI charges ~$8.6/GPU
            'MI300X': (0.50, 10.00),   # OCI charges ~$6/GPU
            'A100': (0.30, 6.00),      # OCI charges ~$4/GPU
            'A100_40GB': (0.25, 5.00), # OCI charges ~$3.05/GPU
            'L40S': (0.50, 5.00),      # OCI charges ~$3.5/GPU
            'A10': (0.30, 3.00),
            'V100': (0.50, 4.00),
            'P100': (0.30, 2.00),
        }

        min_price, max_price = price_ranges.get(gpu_type, (0.20, 20.00))
        return min_price <= per_gpu_price <= max_price

    def get_supported_instances(self) -> Dict[str, Dict]:
        """Get known OCI GPU instances and their specifications."""
        return self.known_instances


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    collector = OCIPricingCollector()
    pricing_data = collector.collect_pricing_data()

    if pricing_data:
        print(f"\n✅ Successfully collected {len(pricing_data)} OCI GPU pricing records (via scraping)")
        print("\nPricing summary:")
        for record in pricing_data:
            per_gpu = record['price'] / record['gpu_count']
            print(f"  {record['instance_type']}: {record['gpu_count']}x {record['gpu_type']} @ ${record['price']:.2f}/hr (${per_gpu:.2f}/GPU)")
    else:
        print("\n❌ No OCI pricing data collected - scraping failed")
