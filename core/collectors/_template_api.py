#!/usr/bin/env python3
"""
[Provider Name] GPU Pricing Collector - API Template
[Brief description of API-based provider]

USAGE: Copy this template and fill in the provider-specific sections
"""

import logging
from typing import List, Dict, Any
from core.collectors.base_collector import APICollector

logger = logging.getLogger(__name__)

class TemplateAPICollector(APICollector):
    """
    [Provider Name] pricing collector using API
    [More detailed description]

    **Refactored**: Uses BaseCollector framework for common functionality
    """

    def __init__(self):
        # Inherit session, retry logic, validation from parent
        super().__init__("provider_name", "https://api.provider.com")

        # STEP 1: Define API endpoints
        self.pricing_endpoint = "/v1/pricing"
        self.instances_endpoint = "/v1/instances"

        # API configuration
        self.api_version = "v1"

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect [Provider Name] GPU pricing data via API
        Returns list of pricing records
        """
        self.logger.info(f"Starting {self.provider} API pricing collection")

        try:
            # STEP 2: Fetch pricing data from API
            # Use parent's make_api_request() - includes retry logic and rate limiting
            pricing_response = self.make_api_request(
                self.pricing_endpoint,
                params={'gpu_only': 'true', 'active': 'true'}
            )

            if not pricing_response:
                self.logger.warning("Failed to fetch pricing data from API")
                return []

            # STEP 3: Parse API response (provider-specific logic)
            pricing_data = self._parse_api_response(pricing_response)

            self.logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            # Use parent's error handler
            return self.handle_collection_error(e)

    def _parse_api_response(self, response: Dict) -> List[Dict[str, Any]]:
        """
        Parse API response to extract pricing records
        Provider-specific parsing logic
        """
        pricing_records = []

        try:
            # STEP 4: Navigate response structure (customize for your API)
            # Example: response might have 'data' or 'items' key
            items = response.get('data', response.get('items', []))

            for item in items:
                # STEP 5: Extract GPU instance data
                instance_type = item.get('instance_type') or item.get('name')
                gpu_type = item.get('gpu_type') or item.get('gpu', {}).get('type')
                gpu_count = item.get('gpu_count') or item.get('gpus')
                region = item.get('region') or item.get('location')
                price = item.get('price_per_hour') or item.get('hourly_price')
                pricing_model = item.get('pricing_model', 'on_demand')

                # STEP 6: Validate and normalize data
                if not all([instance_type, gpu_type, region, price]):
                    self.logger.debug(f"Skipping incomplete item: {item}")
                    continue

                # STEP 7: Create record using parent's method - handles validation
                try:
                    record = self.create_pricing_record(
                        instance_type=instance_type,
                        region=region,
                        pricing_model=self.normalize_pricing_model(pricing_model),  # Parent method
                        price=float(price),
                        gpu_type=gpu_type,  # Keep original GPU type for compatibility
                        gpu_count=int(gpu_count),
                        price_type='total_instance'  # or 'per_gpu' depending on API
                    )
                    pricing_records.append(record)
                    self.logger.debug(f"Added {instance_type}: ${price}/hr")
                except ValueError as e:
                    self.logger.warning(f"Failed to create record for {instance_type}: {e}")
                    continue

        except Exception as e:
            self.logger.error(f"Error parsing API response: {str(e)}")

        return pricing_records

    # STEP 8: Add provider-specific helper methods if needed

    def _fetch_all_instances(self) -> List[Dict]:
        """
        Fetch all instances if API uses pagination
        Use parent's paginate_api_results() method
        """
        return self.paginate_api_results(
            self.instances_endpoint,
            params={'type': 'gpu'},
            page_param='page',
            limit_param='per_page',
            max_pages=10
        )

def collect_provider_pricing() -> List[Dict[str, Any]]:
    """Main entry point for [Provider Name] API pricing collection"""
    collector = TemplateAPICollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_provider_pricing()
    print(f"Collected {len(pricing_data)} pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['gpu_count']}x {record['gpu_type']})")
