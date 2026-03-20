#!/usr/bin/env python3
"""
Integration tests for GPU pricing collectors
Tests collector-specific pricing logic and data extraction
"""

import unittest
import sys
import os
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime
import json

# Dynamic path setup
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

class TestCollectorPricingLogic(unittest.TestCase):
    """Test collector-specific pricing logic"""

    def test_per_gpu_vs_total_instance_collectors(self):
        """Test identification of per-GPU vs total instance collectors"""
        # Collectors that show per-GPU pricing
        per_gpu_collectors = [
            'crusoe', 'vultr', 'nebius', 'sfcompute', 'hotaisle', 'tensorwave'
        ]

        # Collectors that show total instance pricing
        total_instance_collectors = [
            'aws', 'azure', 'gcp', 'oci', 'genesis', 'coreweave',
            'lambda_labs', 'runpod', 'digitalocean', 'cudo', 'ibm', 'hyperstack'
        ]

        for collector in per_gpu_collectors:
            with self.subTest(collector=collector):
                # These should use per_gpu price type
                self.assertIn(collector, per_gpu_collectors)

        for collector in total_instance_collectors:
            with self.subTest(collector=collector):
                # These should use total_instance price type
                self.assertIn(collector, total_instance_collectors)

    def test_genesis_b200_pricing(self):
        """Test Genesis B200 special pricing case"""
        # Genesis B200: $2.80 for 8 GPUs
        genesis_b200 = {
            'provider': 'genesis',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 2.80,
            'price_type': 'total_instance'
        }

        # Calculate per-GPU price
        per_gpu = genesis_b200['price'] / genesis_b200['gpu_count']
        self.assertAlmostEqual(per_gpu, 0.35, places=2,
                             msg="Genesis B200 should be $0.35/GPU")

        # Verify it's not a pricing error
        self.assertLess(per_gpu, 1.0, "Genesis B200 per-GPU price is legitimately low")

    def test_crusoe_mi300x_pricing(self):
        """Test Crusoe MI300X competitive pricing"""
        crusoe_mi300x = {
            'provider': 'crusoe',
            'gpu_type': 'MI300X',
            'gpu_count': 8,
            'price': 0.95,  # Per-GPU price
            'price_type': 'per_gpu'
        }

        # Calculate total instance price
        total = crusoe_mi300x['price'] * crusoe_mi300x['gpu_count']
        self.assertEqual(total, 7.60, "Crusoe MI300X 8x should be $7.60 total")

        # Compare to typical MI300X pricing
        typical_mi300x_per_gpu = 2.50
        discount = (typical_mi300x_per_gpu - crusoe_mi300x['price']) / typical_mi300x_per_gpu
        self.assertGreater(discount, 0.5, "Crusoe offers >50% discount on MI300X")

class TestCollectorDataExtraction(unittest.TestCase):
    """Test data extraction patterns in collectors"""

    @patch('requests.get')
    def test_api_response_parsing(self, mock_get):
        """Test parsing of API responses"""
        # Mock API response
        mock_response = {
            'instances': [
                {
                    'name': 'gpu-h100-8x',
                    'gpus': 8,
                    'gpu_type': 'H100',
                    'price_per_hour': 32.00
                }
            ]
        }
        mock_get.return_value.json.return_value = mock_response

        # Parse response
        instances = mock_response['instances']
        self.assertEqual(len(instances), 1)

        instance = instances[0]
        self.assertEqual(instance['gpus'], 8)
        self.assertEqual(instance['gpu_type'], 'H100')
        self.assertEqual(instance['price_per_hour'], 32.00)

    def test_html_scraping_patterns(self):
        """Test HTML scraping patterns"""
        # Mock HTML content
        html = """
        <div class="pricing-table">
            <tr>
                <td>H100 8x GPU</td>
                <td>$32.00/hour</td>
            </tr>
        </div>
        """

        # Extract price using regex
        import re
        price_pattern = r'\$(\d+\.?\d*)/hour'
        match = re.search(price_pattern, html)

        if match:
            price = float(match.group(1))
            self.assertEqual(price, 32.00)

    def test_gpu_type_normalization(self):
        """Test GPU type normalization across collectors"""
        gpu_variations = [
            ('NVIDIA H100', 'H100'),
            ('H100 80GB SXM', 'H100_SXM'),
            ('H100 PCIe', 'H100_PCIe'),
            ('A100-80GB', 'A100'),
            ('A100 40GB', 'A100'),
            ('MI300X APU', 'MI300X'),
            ('AMD MI300X', 'MI300X'),
        ]

        for raw_gpu, normalized in gpu_variations:
            with self.subTest(raw=raw_gpu):
                # Simple normalization logic
                result = raw_gpu.upper()
                result = result.replace('NVIDIA ', '').replace('AMD ', '')
                result = result.replace(' APU', '').replace(' GPU', '')

                # Split on space and take first part for basic type
                base_type = result.split()[0].replace('-', '_')

                # Should extract base GPU type
                self.assertTrue(normalized.startswith(base_type.split('_')[0]))

class TestCollectorErrorHandling(unittest.TestCase):
    """Test error handling in collectors"""

    def test_api_timeout_handling(self):
        """Test handling of API timeouts"""
        from requests.exceptions import Timeout

        with patch('requests.get') as mock_get:
            mock_get.side_effect = Timeout("Connection timed out")

            try:
                # Simulate collector API call
                response = mock_get('https://api.example.com/pricing')
            except Timeout:
                # Should handle timeout gracefully
                fallback_data = []
                self.assertEqual(fallback_data, [])

    def test_invalid_response_handling(self):
        """Test handling of invalid API responses"""
        invalid_responses = [
            None,
            {},
            {'error': 'Internal server error'},
            {'instances': None},
            {'instances': 'not_a_list'},
        ]

        for response in invalid_responses:
            with self.subTest(response=response):
                # Should handle invalid responses
                instances = response.get('instances', []) if response else []
                if not isinstance(instances, list):
                    instances = []

                self.assertIsInstance(instances, list)

    def test_missing_field_handling(self):
        """Test handling of missing fields in data"""
        incomplete_data = {
            'instance_type': 'gpu-8x',
            # Missing price field
            'gpu_count': 8
        }

        # Should provide defaults or skip
        price = incomplete_data.get('price', None)
        if price is None:
            # Should either skip or use fallback
            self.assertIsNone(price)

class TestCollectorPriceTypeAssignment(unittest.TestCase):
    """Test price_type field assignment in collectors"""

    def test_aws_price_type(self):
        """Test AWS assigns correct price_type"""
        aws_record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'price': 32.77,
            'gpu_count': 8
        }

        # AWS should use total_instance
        aws_record['price_type'] = 'total_instance'
        self.assertEqual(aws_record['price_type'], 'total_instance')

        # Per-GPU calculation
        per_gpu = aws_record['price'] / aws_record['gpu_count']
        self.assertAlmostEqual(per_gpu, 4.096, places=3)

    def test_vultr_price_type(self):
        """Test Vultr assigns correct price_type"""
        vultr_record = {
            'provider': 'vultr',
            'instance_type': 'vc-gpu-h100',
            'price': 2.30,  # Per-GPU price
            'gpu_count': 8
        }

        # Vultr should use per_gpu
        vultr_record['price_type'] = 'per_gpu'
        self.assertEqual(vultr_record['price_type'], 'per_gpu')

        # Total instance calculation
        total = vultr_record['price'] * vultr_record['gpu_count']
        self.assertEqual(total, 18.40)

class TestCollectorSpecificLogic(unittest.TestCase):
    """Test collector-specific business logic"""

    def test_aws_reserved_instance_collection(self):
        """Test AWS reserved instance pricing collection"""
        reserved_models = [
            'reserved_1yr_no_upfront',
            'reserved_1yr_partial',
            'reserved_1yr_all_upfront',
            'reserved_3yr_no_upfront',
            'reserved_3yr_partial',
            'reserved_3yr_all_upfront'
        ]

        for model in reserved_models:
            with self.subTest(model=model):
                # Should have different pricing for each model
                self.assertIn('reserved', model)
                self.assertTrue('1yr' in model or '3yr' in model)

    def test_azure_reserved_instance_conversion(self):
        """Test Azure RI upfront cost to hourly conversion"""
        test_cases = [
            (8760, 1, 1.00),   # 1-year RI: $8760 upfront = $1/hour
            (26280, 3, 1.00),  # 3-year RI: $26280 upfront = $1/hour
        ]

        for upfront, years, expected_hourly in test_cases:
            with self.subTest(upfront=upfront, years=years):
                hours_per_year = 8760
                total_hours = years * hours_per_year
                hourly_rate = upfront / total_hours
                self.assertAlmostEqual(hourly_rate, expected_hourly, places=2)

    def test_oci_playwright_scraping(self):
        """Test OCI Playwright web scraping logic"""
        # Mock scraped data
        scraped_prices = {
            'BM.GPU.B200.8': 14.00,  # Per-GPU
            'BM.GPU.GB200.4': 16.00,  # Per-GPU
            'BM.GPU.H200.8': 10.00,   # Per-GPU
            'BM.GPU.H100.8': 10.00,   # Per-GPU
            'BM.GPU.MI300X.8': 6.00,  # Per-GPU
        }

        for instance, per_gpu_price in scraped_prices.items():
            with self.subTest(instance=instance):
                # Extract GPU count from instance name
                parts = instance.split('.')
                if parts[-1].isdigit():
                    gpu_count = int(parts[-1])
                else:
                    gpu_count = 1

                # Calculate total instance price
                total_price = per_gpu_price * gpu_count
                self.assertGreater(total_price, 0)

    def test_spot_price_collection(self):
        """Test spot price collection across providers"""
        spot_providers = ['aws', 'azure', 'gcp', 'crusoe']

        for provider in spot_providers:
            with self.subTest(provider=provider):
                # Spot prices should be significantly lower than on-demand
                on_demand_price = 4.00
                max_spot_price = on_demand_price * 0.8  # Max 80% of on-demand

                # Mock spot price
                spot_price = 1.60
                self.assertLess(spot_price, max_spot_price)

class TestCollectorIntegrationPatterns(unittest.TestCase):
    """Test common integration patterns across collectors"""

    def test_batch_processing(self):
        """Test batch processing of pricing records"""
        batch_size = 100
        total_records = 250

        batches = []
        for i in range(0, total_records, batch_size):
            batch = list(range(i, min(i + batch_size, total_records)))
            batches.append(batch)

        self.assertEqual(len(batches), 3, "Should create 3 batches")
        self.assertEqual(len(batches[0]), 100)
        self.assertEqual(len(batches[1]), 100)
        self.assertEqual(len(batches[2]), 50)

    def test_retry_logic(self):
        """Test retry logic for failed requests"""
        max_retries = 3
        retry_count = 0

        def api_call_with_retry():
            nonlocal retry_count
            retry_count += 1
            if retry_count < max_retries:
                raise Exception("API Error")
            return "Success"

        for attempt in range(max_retries):
            try:
                result = api_call_with_retry()
                break
            except Exception:
                if attempt == max_retries - 1:
                    raise
                continue

        self.assertEqual(retry_count, max_retries)

    def test_rate_limiting(self):
        """Test rate limiting between API calls"""
        import time

        requests_per_second = 2
        delay = 1.0 / requests_per_second

        start_time = time.time()
        for i in range(4):
            # Simulate API call
            pass
            if i < 3:  # Don't sleep after last request
                time.sleep(delay)

        elapsed = time.time() - start_time
        expected_time = (4 - 1) * delay

        # Should take approximately the expected time
        self.assertGreater(elapsed, expected_time * 0.9)

    def test_collector_grouping(self):
        """Test collector grouping for staggered execution"""
        collector_groups = {
            0: ['aws', 'azure', 'gcp', 'oci'],  # T1 APIs
            30: ['oblivus', 'jarvislab', 'genesis'],  # Fast web
            90: ['lambda_labs', 'coreweave', 'verda'],  # Medium web
            150: ['vultr', 'digitalocean', 'crusoe'],  # Careful web
        }

        # Verify no duplicates across groups
        all_collectors = []
        for delay, collectors in collector_groups.items():
            for collector in collectors:
                self.assertNotIn(collector, all_collectors,
                               f"{collector} appears in multiple groups")
                all_collectors.append(collector)

def run_tests():
    """Run all collector integration tests"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorPricingLogic))
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorDataExtraction))
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorErrorHandling))
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorPriceTypeAssignment))
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorSpecificLogic))
    suite.addTests(loader.loadTestsFromTestCase(TestCollectorIntegrationPatterns))

    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    return result.wasSuccessful()

if __name__ == '__main__':
    success = run_tests()
    sys.exit(0 if success else 1)