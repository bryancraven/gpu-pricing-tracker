#!/usr/bin/env python3
"""
[Provider Name] GPU Pricing Collector - Template
[Brief description of provider]

USAGE: Copy this template and fill in the provider-specific sections
"""

import logging
from typing import List, Dict, Any
from core.collectors.base_collector import WebScraperCollector

logger = logging.getLogger(__name__)

class TemplateCollector(WebScraperCollector):
    """
    [Provider Name] pricing collector for GPU instances
    [More detailed description]

    **Refactored**: Uses BaseCollector framework for common functionality
    """

    def __init__(self):
        # Inherit session, retry logic, validation from parent
        super().__init__("provider_name", "https://www.provider.com")
        self.pricing_url = f"{self.base_url}/pricing"

        # STEP 1: Define provider-specific GPU configurations
        # (Optional - only if you need hardcoded fallback data)
        self.gpu_configs = {
            'H100': {
                'variants': [
                    {'name': 'h100-8x', 'price': 10.00, 'gpu_count': 8, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '80GB',
                'regions': ['us-east', 'us-west']
            },
            # Add more GPU types...
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect [Provider Name] GPU pricing data
        Returns list of pricing records
        """
        self.logger.info(f"Starting {self.provider} pricing collection")

        try:
            # STEP 2: Use parent's fetch_page() - includes retry logic automatically
            soup = self.fetch_page(self.pricing_url, timeout=30)

            if not soup:
                self.logger.warning("Failed to fetch pricing page")
                return []  # Or return self._generate_fallback_pricing() if you have it

            # STEP 3: Extract GPU pricing (provider-specific logic)
            pricing_data = self._extract_gpu_pricing(soup)

            if not pricing_data:
                self.logger.info("No pricing data found via scraping")
                # Optional fallback: return self._generate_fallback_pricing()

            self.logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            # Use parent's error handler
            return self.handle_collection_error(e)

    def _extract_gpu_pricing(self, soup) -> List[Dict[str, Any]]:
        """
        Extract GPU pricing from [Provider Name] pricing page
        Provider-specific parsing logic
        """
        pricing_records = []

        try:
            # STEP 4: Find pricing elements (customize for your provider)
            # Example: Look for pricing cards/sections
            pricing_items = soup.find_all('div', class_='pricing-card')

            for item in pricing_items:
                # STEP 5: Extract data from HTML
                title_elem = item.find('h3', class_='gpu-name')
                price_elem = item.find('span', class_='price')

                if not title_elem or not price_elem:
                    continue

                title = title_elem.get_text().strip()
                price_text = price_elem.get_text().strip()

                # STEP 6: Parse GPU info and price
                gpu_type = self._parse_gpu_type(title)  # Implement this
                price = self.extract_number_from_text(price_text)  # Parent method

                if not gpu_type or not price:
                    continue

                # STEP 7: Determine other attributes
                gpu_count = self._parse_gpu_count(title)  # Implement this
                region = self._extract_region(item)  # Implement this
                pricing_model = self._detect_pricing_model(item)  # Implement this

                # STEP 8: Create record using parent's method - handles validation
                try:
                    record = self.create_pricing_record(
                        instance_type=f"{gpu_type.lower()}-{region}",
                        region=region,
                        pricing_model=pricing_model,
                        price=price,
                        gpu_type=gpu_type,  # Keep original GPU type for compatibility
                        gpu_count=gpu_count,
                        price_type='total_instance'  # or 'per_gpu' depending on provider
                    )
                    pricing_records.append(record)
                    self.logger.debug(f"Found {gpu_type}: ${price}/hr in {region}")
                except ValueError as e:
                    self.logger.warning(f"Failed to create record for {gpu_type}: {e}")
                    continue

        except Exception as e:
            self.logger.error(f"Error extracting GPU pricing: {str(e)}")

        return pricing_records

    # STEP 9: Implement provider-specific helper methods

    def _parse_gpu_type(self, text: str) -> str:
        """Parse GPU type from text"""
        text_upper = text.upper()

        # Customize for your provider's naming
        if 'H100' in text_upper:
            return 'H100'
        elif 'A100' in text_upper:
            return 'A100'
        # Add more GPU types...

        return None

    def _parse_gpu_count(self, text: str) -> int:
        """Parse GPU count from text"""
        # Use parent's method if it works, or implement custom logic
        return self.parse_gpu_count_from_name(text)

    def _extract_region(self, item) -> str:
        """Extract region from pricing item"""
        # Customize for your provider
        # Default approach:
        region_elem = item.find('span', class_='region')
        if region_elem:
            return region_elem.get_text().strip()
        return 'us-east'  # Default region

    def _detect_pricing_model(self, item) -> str:
        """Detect pricing model from context"""
        text = item.get_text().lower()

        if 'spot' in text or 'preemptible' in text:
            return 'spot'
        elif 'reserved' in text:
            return 'reserved_1yr'
        else:
            return 'on_demand'

def collect_provider_pricing() -> List[Dict[str, Any]]:
    """Main entry point for [Provider Name] pricing collection"""
    collector = TemplateCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_provider_pricing()
    print(f"Collected {len(pricing_data)} pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['gpu_count']}x {record['gpu_type']})")
