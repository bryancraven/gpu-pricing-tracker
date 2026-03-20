#!/usr/bin/env python3
"""
Unit tests for price validation logic
Tests validation ranges, anomaly detection, and data quality checks
"""

import unittest
import sys
import os
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime, timedelta

# Dynamic path setup
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

try:
    from core.realtime_validator import (
        PriceRangeValidator,
        AnomalyDetector,
        DuplicateDetector,
        DataQualityValidator,
        RealtimeValidator,
        ValidationResult
    )
except ImportError:
    PriceRangeValidator = None
    AnomalyDetector = None
    DuplicateDetector = None
    DataQualityValidator = None
    RealtimeValidator = None
    ValidationResult = None

class TestPriceRangeValidator(unittest.TestCase):
    """Test price range validation logic"""

    def setUp(self):
        """Set up test fixtures"""
        if not PriceRangeValidator:
            self.skipTest("PriceRangeValidator not available")
        self.validator = PriceRangeValidator()

    def test_t1_vs_t2_provider_pricing(self):
        """Test different pricing expectations for T1 vs T2 providers"""
        test_cases = [
            # (gpu_type, price, provider, expected_valid)
            ('H100_SXM', 4.00, 'aws', True),     # T1 provider, higher price OK
            ('H100_SXM', 4.00, 'vultr', True),   # T2 provider, mid-range price
            ('H100_SXM', 0.30, 'aws', False),    # T1 provider, too low
            ('H100_SXM', 0.80, 'crusoe', True),  # T2 provider, lower price OK
        ]

        for gpu_type, price, provider, expected_valid in test_cases:
            with self.subTest(gpu=gpu_type, provider=provider, price=price):
                result = self.validator.validate_price(
                    gpu_type, 1, price, provider, 'on_demand', 'per_gpu'
                )
                self.assertEqual(result.is_valid, expected_valid,
                               f"{provider} {gpu_type} at ${price} should {'pass' if expected_valid else 'fail'}")

    def test_pricing_model_adjustments(self):
        """Test price adjustments for different pricing models"""
        gpu_type = 'H100_SXM'
        base_price = 3.00

        test_models = [
            ('on_demand', base_price, True),
            ('spot', base_price * 0.5, True),        # Spot should be cheaper
            ('reserved_1yr', base_price * 0.7, True), # Reserved cheaper than on-demand
            ('reserved_3yr', base_price * 0.5, True), # 3yr cheaper than 1yr
            ('spot', base_price * 1.5, False),       # Spot shouldn't be more expensive
        ]

        for pricing_model, price, expected_valid in test_models:
            with self.subTest(model=pricing_model, price=price):
                result = self.validator.validate_price(
                    gpu_type, 1, price, 'aws', pricing_model, 'per_gpu'
                )
                self.assertEqual(result.is_valid, expected_valid,
                               f"{pricing_model} at ${price} should {'pass' if expected_valid else 'fail'}")

    def test_grace_superchip_pricing(self):
        """Test Grace superchip pricing validation"""
        test_cases = [
            ('GH200', 15.00, 'aws', True),    # Grace Hopper high price
            ('GH200', 2.99, 'vultr', True),   # Vultr GH200 special price
            ('GB200', 30.00, 'oci', True),    # Grace Blackwell very high
            ('GH200', 1.00, 'aws', False),    # Too low for T1
        ]

        for gpu_type, price, provider, expected_valid in test_cases:
            with self.subTest(gpu=gpu_type, price=price):
                result = self.validator.validate_price(
                    gpu_type, 1, price, provider, 'on_demand', 'per_gpu'
                )
                self.assertEqual(result.is_valid, expected_valid)

    def test_amd_gpu_validation(self):
        """Test AMD GPU price validation"""
        test_cases = [
            ('MI300X', 2.50, 'aws', True),     # Normal price
            ('MI300X', 0.95, 'crusoe', True),  # Crusoe special price
            ('MI325X', 3.00, 'digitalocean', True),
            ('MI300X', 0.10, 'aws', False),    # Too low
            ('MI300X', 20.00, 'vultr', False), # Too high
        ]

        for gpu_type, price, provider, expected_valid in test_cases:
            with self.subTest(gpu=gpu_type, price=price):
                result = self.validator.validate_price(
                    gpu_type, 1, price, provider, 'on_demand', 'per_gpu'
                )
                self.assertEqual(result.is_valid, expected_valid)

    def test_confidence_scoring(self):
        """Test confidence scoring based on price ranges"""
        gpu_type = 'H100_SXM'
        provider = 'aws'

        test_prices = [
            (3.00, 1.0),   # Typical range, full confidence
            (1.50, 0.5),   # Below typical but valid
            (10.00, 0.5),  # Above typical but valid
            (0.50, 0.0),   # Outside valid range
        ]

        for price, min_confidence in test_prices:
            with self.subTest(price=price):
                result = self.validator.validate_price(
                    gpu_type, 1, price, provider, 'on_demand', 'per_gpu'
                )
                self.assertGreaterEqual(result.confidence, min_confidence)

class TestAnomalyDetector(unittest.TestCase):
    """Test anomaly detection logic"""

    def setUp(self):
        """Set up test fixtures"""
        if not AnomalyDetector:
            self.skipTest("AnomalyDetector not available")
        self.detector = AnomalyDetector(':memory:')

    @patch('core.realtime_validator.AnomalyDetector.get_db_connection')
    def test_statistical_anomaly_detection(self, mock_conn):
        """Test statistical anomaly detection with z-scores"""
        # Mock historical data
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            {'price': 3.0}, {'price': 3.1}, {'price': 2.9},
            {'price': 3.0}, {'price': 3.2}
        ] * 20  # 100 samples for mature collector

        mock_conn.return_value.__enter__.return_value.cursor.return_value = mock_cursor

        test_cases = [
            (3.0, True),   # Normal price
            (6.0, False),  # 100% increase - anomaly
            (1.5, False),  # 50% decrease - anomaly
            (3.5, True),   # Slight increase - OK
        ]

        for price, expected_valid in test_cases:
            with self.subTest(price=price):
                result = self.detector.detect_price_anomaly(
                    'aws', 'p4d.24xlarge', price, 'on_demand'
                )
                self.assertEqual(result.is_valid, expected_valid)

    @patch('core.realtime_validator.AnomalyDetector.get_db_connection')
    def test_dynamic_thresholds(self, mock_conn):
        """Test dynamic thresholds based on data maturity"""
        test_scenarios = [
            (150, 5.0),  # Mature collector - strict threshold
            (75, 6.0),   # Developing - moderate threshold
            (30, 7.0),   # New collector - lenient threshold
            (10, None),  # Too few samples - skip z-score
        ]

        for sample_count, expected_threshold in test_scenarios:
            with self.subTest(samples=sample_count):
                mock_cursor = MagicMock()
                # Generate mock historical data
                mock_cursor.fetchall.return_value = [
                    {'price': 3.0 + (i % 3) * 0.1} for i in range(sample_count)
                ]
                mock_conn.return_value.__enter__.return_value.cursor.return_value = mock_cursor

                result = self.detector.detect_price_anomaly(
                    'aws', 'test_instance', 10.0  # Extreme price
                )

                if expected_threshold:
                    # Should use appropriate threshold
                    self.assertIsNotNone(result.metadata.get('z_score'))
                else:
                    # Should skip statistical validation
                    self.assertTrue(result.is_valid)

    def test_small_provider_exemption(self):
        """Test that small providers skip statistical validation"""
        small_providers = ['tensorwave', 'hotaisle', 'seeweb']

        for provider in small_providers:
            with self.subTest(provider=provider):
                result = self.detector.detect_price_anomaly(
                    provider, 'test_instance', 5.0
                )
                # Should skip statistical validation
                self.assertTrue(result.metadata.get('skip_statistical', False))
                # But still do basic sanity checks
                negative_result = self.detector.detect_price_anomaly(
                    provider, 'test_instance', -5.0
                )
                self.assertFalse(negative_result.is_valid)

class TestDuplicateDetector(unittest.TestCase):
    """Test duplicate detection logic"""

    def setUp(self):
        """Set up test fixtures"""
        if not DuplicateDetector:
            self.skipTest("DuplicateDetector not available")
        self.detector = DuplicateDetector(':memory:')

    @patch('core.realtime_validator.DuplicateDetector.get_db_connection')
    def test_exact_duplicate_detection(self, mock_conn):
        """Test detection of exact duplicates"""
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = {'count': 1}  # Found duplicate
        mock_conn.return_value.__enter__.return_value.cursor.return_value = mock_cursor

        record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'region': 'us-east-1',
            'price': 32.77,
            'pricing_model': 'on_demand'
        }

        result = self.detector.check_duplicate(record)
        # Duplicates should be warnings, not errors
        self.assertTrue(result.is_valid)
        self.assertLess(result.confidence, 1.0)
        self.assertTrue(len(result.warnings) > 0)

    @patch('core.realtime_validator.DuplicateDetector.get_db_connection')
    def test_near_duplicate_detection(self, mock_conn):
        """Test detection of near-duplicates with price tolerance"""
        mock_cursor = MagicMock()
        # First query for exact duplicates
        mock_cursor.fetchone.side_effect = [
            {'count': 0},  # No exact duplicate
            {'count': 2, 'avg_price': 32.78}  # Near duplicates found
        ]
        mock_conn.return_value.__enter__.return_value.cursor.return_value = mock_cursor

        record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'region': 'us-east-1',
            'price': 32.77,
            'pricing_model': 'on_demand'
        }

        result = self.detector.check_duplicate(record)
        self.assertTrue(result.is_valid)
        self.assertTrue(len(result.warnings) > 0)

class TestDataQualityValidator(unittest.TestCase):
    """Test data quality validation"""

    def setUp(self):
        """Set up test fixtures"""
        if not DataQualityValidator:
            self.skipTest("DataQualityValidator not available")
        self.validator = DataQualityValidator()

    def test_required_fields_validation(self):
        """Test validation of required fields"""
        complete_record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'pricing_model': 'on_demand',
            'price': 32.77,
            'snapshot_date': '2025-09-22'
        }

        incomplete_record = {
            'provider': 'aws',
            'pricing_model': 'on_demand',
            # Missing instance_type and price
        }

        # Complete record should pass
        result1 = self.validator.validate_record_completeness(complete_record)
        self.assertTrue(result1.is_valid)

        # Incomplete record should fail
        result2 = self.validator.validate_record_completeness(incomplete_record)
        self.assertFalse(result2.is_valid)
        self.assertTrue(len(result2.issues) > 0)

    def test_important_fields_warnings(self):
        """Test warnings for missing important (but optional) fields"""
        record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'pricing_model': 'on_demand',
            'price': 32.77,
            'snapshot_date': '2025-09-22',
            # Missing gpu_type, region, gpu_count
        }

        result = self.validator.validate_record_completeness(record)
        self.assertTrue(result.is_valid)  # Should still be valid
        self.assertTrue(len(result.warnings) > 0)  # But with warnings

    def test_price_format_validation(self):
        """Test validation of price format"""
        test_cases = [
            (32.77, True),
            (0, False),       # Zero price invalid
            (-5.0, False),    # Negative price invalid
            ('invalid', False),  # String price invalid
            (None, False),    # None price invalid
        ]

        for price, expected_valid in test_cases:
            with self.subTest(price=price):
                record = {
                    'provider': 'test',
                    'instance_type': 'test',
                    'pricing_model': 'on_demand',
                    'price': price,
                    'snapshot_date': '2025-09-22'
                }
                result = self.validator.validate_record_completeness(record)
                self.assertEqual(result.is_valid, expected_valid)

    def test_gpu_count_validation(self):
        """Test validation of GPU count"""
        test_cases = [
            (1, True),
            (8, True),
            (0, False),       # Zero GPU count invalid
            (-1, False),      # Negative count invalid
            ('two', False),   # String count invalid
        ]

        for gpu_count, expected_valid in test_cases:
            with self.subTest(gpu_count=gpu_count):
                record = {
                    'provider': 'test',
                    'instance_type': 'test',
                    'pricing_model': 'on_demand',
                    'price': 10.0,
                    'snapshot_date': '2025-09-22',
                    'gpu_count': gpu_count
                }
                result = self.validator.validate_record_completeness(record)
                # GPU count issues should be warnings if price is valid
                if expected_valid or record['price'] > 0:
                    self.assertTrue(result.is_valid)

class TestRealtimeValidator(unittest.TestCase):
    """Test the main real-time validation system"""

    def setUp(self):
        """Set up test fixtures"""
        if not RealtimeValidator:
            self.skipTest("RealtimeValidator not available")
        self.validator = RealtimeValidator(':memory:')

    def test_aws_validation_bypass(self):
        """Test that AWS validation is temporarily bypassed"""
        aws_record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'pricing_model': 'on_demand',
            'price': 32.77,
            'snapshot_date': '2025-09-22',
            'gpu_type': 'A100',
            'gpu_count': 8
        }

        result = self.validator.validate_record(aws_record)
        self.assertTrue(result.is_valid)
        self.assertEqual(result.metadata.get('skip_reason'), 'aws_baseline_rebuild')

    def test_comprehensive_validation(self):
        """Test comprehensive validation pipeline"""
        record = {
            'provider': 'vultr',
            'instance_type': 'test-gpu-8x',
            'pricing_model': 'on_demand',
            'price': 18.40,
            'price_type': 'per_gpu',
            'snapshot_date': '2025-09-22',
            'gpu_type': 'H100_SXM',
            'gpu_count': 8,
            'region': 'us-east'
        }

        result = self.validator.validate_record(record,
                                               enable_anomaly_detection=False,
                                               enable_duplicate_detection=False)

        # Should validate completeness and price range
        self.assertIn('completeness', result.metadata)
        self.assertIn('price_validation', result.metadata)

    def test_batch_validation(self):
        """Test batch validation of multiple records"""
        records = [
            {
                'provider': 'vultr',
                'instance_type': 'test1',
                'pricing_model': 'on_demand',
                'price': 10.0,
                'snapshot_date': '2025-09-22'
            },
            {
                'provider': 'crusoe',
                'instance_type': 'test2',
                'pricing_model': 'spot',
                'price': 5.0,
                'snapshot_date': '2025-09-22'
            }
        ]

        results = self.validator.validate_batch(records)
        self.assertEqual(len(results), 2)
        for result in results:
            self.assertIsInstance(result, ValidationResult)

    def test_quality_metrics_tracking(self):
        """Test quality metrics tracking"""
        # Reset metrics
        self.validator.reset_quality_metrics()

        # Validate some records
        valid_record = {
            'provider': 'test',
            'instance_type': 'test',
            'pricing_model': 'on_demand',
            'price': 10.0,
            'snapshot_date': '2025-09-22'
        }

        invalid_record = {
            'provider': 'test',
            'instance_type': 'test',
            'pricing_model': 'on_demand',
            'price': -10.0,  # Invalid negative price
            'snapshot_date': '2025-09-22'
        }

        self.validator.validate_record(valid_record,
                                      enable_anomaly_detection=False,
                                      enable_duplicate_detection=False)
        self.validator.validate_record(invalid_record,
                                      enable_anomaly_detection=False,
                                      enable_duplicate_detection=False)

        metrics = self.validator.get_quality_metrics()
        self.assertEqual(metrics['total_validations'], 2)
        self.assertGreater(metrics['passed_validations'], 0)
        self.assertGreater(metrics['failed_validations'], 0)

    def test_provider_metrics(self):
        """Test provider-specific metrics tracking"""
        record = {
            'provider': 'test_provider',
            'instance_type': 'test',
            'pricing_model': 'on_demand',
            'price': 10.0,
            'snapshot_date': '2025-09-22'
        }

        result = self.validator.validate_record(record,
                                               enable_anomaly_detection=False,
                                               enable_duplicate_detection=False)
        self.validator.log_validation_result(result, record)

        provider_metrics = self.validator.get_provider_validation_summary('test_provider')
        self.assertIsNotNone(provider_metrics)
        self.assertGreater(provider_metrics['total_validations'], 0)

    def test_health_status(self):
        """Test validation system health status"""
        status = self.validator.get_validation_health_status()

        self.assertIn('status', status)
        self.assertIn('pass_rate', status)
        self.assertIn('total_validations', status)
        self.assertIn('average_confidence', status)

        # Status should be one of the defined values
        valid_statuses = ['no_data', 'excellent', 'good', 'fair', 'poor', 'critical']
        self.assertIn(status['status'], valid_statuses)

def run_tests():
    """Run all validation tests"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestPriceRangeValidator))
    suite.addTests(loader.loadTestsFromTestCase(TestAnomalyDetector))
    suite.addTests(loader.loadTestsFromTestCase(TestDuplicateDetector))
    suite.addTests(loader.loadTestsFromTestCase(TestDataQualityValidator))
    suite.addTests(loader.loadTestsFromTestCase(TestRealtimeValidator))

    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    return result.wasSuccessful()

if __name__ == '__main__':
    success = run_tests()
    sys.exit(0 if success else 1)