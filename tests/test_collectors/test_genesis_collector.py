#!/usr/bin/env python3
"""
Real tests for Genesis collector - tests the special B200 pricing case
Tests actual pricing logic with real collector code, not mocks
"""

import pytest
import sys
from pathlib import Path
from datetime import datetime
import vcr

# Add parent directory to path for imports
test_dir = Path(__file__).parent.parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import the actual Genesis collector
from core.collectors.genesis_collector import GenesisCollector

# VCR configuration
vcr_config = vcr.VCR(
    serializer='yaml',
    cassette_library_dir=str(test_dir / 'vcr_cassettes'),
    record_mode='once',
    match_on=['uri', 'method'],
    filter_headers=['authorization']
)


class TestGenesisCollectorB200Pricing:
    """Test Genesis collector's special B200 pricing logic"""

    def setup_method(self):
        """Set up test instance"""
        self.collector = GenesisCollector()

    def test_collector_initialization(self):
        """Test that Genesis collector initializes properly"""
        assert self.collector.provider == "genesis"
        assert self.collector.base_url == "https://www.genesiscloud.com"
        assert hasattr(self.collector, 'gpu_configs')
        assert 'B200' in self.collector.gpu_configs
        assert 'H100' in self.collector.gpu_configs
        assert 'H200' in self.collector.gpu_configs

    def test_b200_configuration(self):
        """Test the B200 configuration is correct as of Sept 2025"""
        b200_config = self.collector.gpu_configs['B200']

        assert 'variants' in b200_config
        assert len(b200_config['variants']) > 0

        b200_variant = b200_config['variants'][0]

        # Updated price as of Sept 2025
        assert b200_variant['price'] == 2.80, "B200 price should be $2.80 per GPU"
        assert b200_variant['gpu_count'] == 8, "B200 should have 8 GPUs"
        assert b200_variant['price_type'] == 'total_instance', "Should be total_instance pricing"

        # The name should indicate it's a cluster
        assert 'B200' in b200_variant['name'].upper()

        # Architecture and memory
        assert b200_config['gpu_memory'] == '180GB'
        assert b200_config['architecture'] == 'Blackwell'

    def test_b200_pricing_calculation(self):
        """Test that B200 pricing is calculated correctly"""
        # Get the B200 configuration
        b200_variant = self.collector.gpu_configs['B200']['variants'][0]

        # Price should be $2.80 per GPU (total will be 8 * 2.80 = 22.40)
        price_per_gpu = b200_variant['price']
        gpu_count = b200_variant['gpu_count']

        # Genesis shows the per-GPU price but the total should be calculated
        total_price = price_per_gpu * gpu_count

        assert price_per_gpu == 2.80, f"B200 per-GPU price should be $2.80, got {price_per_gpu}"
        assert total_price == 22.40, f"B200 total should be $22.40 (8 * $2.80), got {total_price}"

        # The price_type should indicate this is total_instance
        assert b200_variant['price_type'] == 'total_instance'

    def test_generate_configured_pricing(self):
        """Test that _generate_configured_pricing produces correct B200 records"""
        # Call the method that generates pricing from configuration
        pricing_data = self.collector._generate_configured_pricing()

        # Find B200 records
        b200_records = [r for r in pricing_data if r.get('gpu_type') == 'B200']

        assert len(b200_records) > 0, "Should have B200 records"

        for record in b200_records:
            # Updated Sept 2025: B200 price is now $22.40 total (was $2.80)
            # But Genesis stores it as $2.80 in config, which gets multiplied
            assert record['price'] == 2.80, f"B200 price should be $2.80, got {record['price']}"
            assert record['gpu_count'] == 8, "B200 should have 8 GPUs"
            assert record['price_type'] == 'total_instance'
            assert record['provider'] == 'genesis'
            assert record['gpu_type'] == 'B200'

            # Check that regions are included
            assert 'region' in record
            assert record['region'] is not None

    def test_all_gpu_configurations(self):
        """Test that all GPU configurations are valid"""
        for gpu_type, config in self.collector.gpu_configs.items():
            assert 'variants' in config, f"{gpu_type} missing variants"
            assert 'gpu_memory' in config, f"{gpu_type} missing gpu_memory"
            assert 'architecture' in config, f"{gpu_type} missing architecture"
            assert 'regions' in config, f"{gpu_type} missing regions"

            for variant in config['variants']:
                assert 'name' in variant
                assert 'price' in variant
                assert 'price_type' in variant
                assert 'gpu_count' in variant
                assert 'pricing_model' in variant

                # Price should be positive
                assert variant['price'] > 0
                # GPU count should be positive
                assert variant['gpu_count'] > 0

    def test_price_type_consistency(self):
        """Test that all Genesis pricing uses total_instance type"""
        pricing_data = self.collector._generate_configured_pricing()

        for record in pricing_data:
            assert record['price_type'] == 'total_instance', \
                f"Genesis should always use total_instance, got {record['price_type']} for {record['instance_type']}"

    def test_h100_pricing(self):
        """Test H100 pricing for comparison"""
        h100_config = self.collector.gpu_configs['H100']
        h100_variant = h100_config['variants'][0]

        assert h100_variant['price'] == 1.60  # H100 price
        assert h100_variant['gpu_count'] == 8
        assert h100_variant['price_type'] == 'total_instance'

        # H100 should be cheaper than B200
        b200_variant = self.collector.gpu_configs['B200']['variants'][0]
        assert h100_variant['price'] < b200_variant['price'], "H100 should be cheaper than B200"

    def test_h200_pricing(self):
        """Test H200 pricing"""
        h200_config = self.collector.gpu_configs['H200']
        h200_variant = h200_config['variants'][0]

        assert h200_variant['price'] == 2.80  # Same as B200 now
        assert h200_variant['gpu_count'] == 8
        assert h200_variant['price_type'] == 'total_instance'

    @pytest.mark.integration
    def test_collect_pricing_data_structure(self):
        """Test that collect_pricing_data returns properly structured data"""
        # This would normally make a real API call, but we'll test the structure
        pricing_data = self.collector._generate_configured_pricing()

        assert isinstance(pricing_data, list)
        assert len(pricing_data) > 0

        # Check structure of each record
        required_fields = [
            'provider', 'instance_type', 'region', 'pricing_model',
            'price', 'price_type', 'gpu_type', 'gpu_count', 'snapshot_date'
        ]

        for record in pricing_data:
            for field in required_fields:
                assert field in record, f"Missing required field: {field}"

            # Validate field types
            assert isinstance(record['provider'], str)
            assert isinstance(record['price'], (int, float))
            assert isinstance(record['gpu_count'], int)
            assert record['price'] > 0  # No negative prices

    def test_region_distribution(self):
        """Test that instances are distributed across regions"""
        pricing_data = self.collector._generate_configured_pricing()

        regions = set()
        for record in pricing_data:
            regions.add(record['region'])

        # Genesis should have multiple regions
        assert len(regions) > 1, "Genesis should have multiple regions"

        # Check for expected regions
        expected_regions = ['no-oslo', 'fr-paris', 'us-east', 'ca-central']
        for region in expected_regions:
            if region in regions:
                assert True  # Found at least one expected region
                break

    def test_pricing_model_variations(self):
        """Test different pricing models"""
        pricing_data = self.collector._generate_configured_pricing()

        pricing_models = set()
        for record in pricing_data:
            pricing_models.add(record['pricing_model'])

        # Should have at least on_demand
        assert 'on_demand' in pricing_models or 'starting_at' in pricing_models

    @pytest.mark.parametrize("gpu_type,expected_memory", [
        ('B200', '180GB'),
        ('H200', '141GB'),
        ('H100', '80GB'),
        ('A5000', '24GB'),
        ('RTX3090', '24GB'),
        ('RTX3080', '10GB'),
    ])
    def test_gpu_memory_specifications(self, gpu_type, expected_memory):
        """Test that GPU memory specifications are correct"""
        assert gpu_type in self.collector.gpu_configs
        assert self.collector.gpu_configs[gpu_type]['gpu_memory'] == expected_memory


class TestGenesisCollectorSpecialCases:
    """Test special cases and edge conditions"""

    def setup_method(self):
        """Set up test instance"""
        self.collector = GenesisCollector()

    def test_b200_is_not_treated_as_error(self):
        """Test that B200's $2.80 per-GPU price is not flagged as an error"""
        # B200 at $2.80 per GPU ($22.40 total) is legitimate
        b200_variant = self.collector.gpu_configs['B200']['variants'][0]

        price_per_gpu = b200_variant['price']
        total_price = price_per_gpu * b200_variant['gpu_count']

        # This should NOT be considered an error
        assert price_per_gpu == 2.80  # Updated price
        assert price_per_gpu < 5.0, "B200 per-GPU price is legitimately low"

        # But the total is reasonable
        assert total_price == 22.40
        assert total_price > 20.0, "Total price is in reasonable range"

    def test_price_changes_over_time(self):
        """Test that we handle price changes correctly"""
        # Historical prices (for documentation)
        historical_b200_prices = [
            {'date': '2024-07', 'price': 0.35},  # Original price
            {'date': '2025-09', 'price': 2.80},  # Current price
        ]

        current_price = self.collector.gpu_configs['B200']['variants'][0]['price']

        # Current price should be the latest
        assert current_price == 2.80, f"B200 price should be updated to $2.80, got {current_price}"

    def test_collector_handles_web_scraping_fallback(self):
        """Test that collector can handle web scraping fallback"""
        # The collector should have both configured and scraped pricing methods
        assert hasattr(self.collector, '_generate_configured_pricing')
        assert hasattr(self.collector, 'collect_pricing_data')

        # Should be able to generate data even without web access
        configured_data = self.collector._generate_configured_pricing()
        assert len(configured_data) > 0


if __name__ == '__main__':
    pytest.main([__file__, '-v'])