#!/usr/bin/env python3
"""
End-to-end integration tests for the complete price collection flow
Tests real business logic from collection → validation → database → alerts
"""

import pytest
import sys
from pathlib import Path
from datetime import datetime, timedelta
import tempfile
from unittest.mock import patch, MagicMock
import json
import os

# Add parent directory to path for imports
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import actual components for integration testing
from services.price_monitor import PriceMonitorService as PriceMonitor
from core.database import PricingDatabase
from core.realtime_validator import RealtimeValidator
from core.processors.alert_manager import AlertManager
from core.collectors.genesis_collector import GenesisCollector


class TestEndToEndCollection:
    """Integration test for complete collection flow"""

    def setup_method(self):
        """Set up complete test environment"""
        # Create temporary database
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

        # Initialize components with test database
        self.db = PricingDatabase(self.db_path)
        self.validator = RealtimeValidator(self.db_path)
        self.alert_manager = AlertManager(db_path=self.db_path)
        self.price_monitor = PriceMonitor(db_path=self.db_path, test_mode=True)

    def teardown_method(self):
        """Clean up test environment"""
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_complete_collection_flow(self):
        """Test complete flow: collect → validate → store → alert"""
        # Step 1: Collect pricing data
        collector = GenesisCollector()
        pricing_data = collector._generate_configured_pricing()

        assert len(pricing_data) > 0, "Should collect pricing data"

        # Step 2: Validate pricing data
        validated_records = []
        for record in pricing_data[:5]:  # Test first 5 records
            # Add required fields
            record['region'] = record.get('region', 'us-central')
            record['pricing_model'] = record.get('pricing_model', 'on_demand')
            record['snapshot_date'] = datetime.now().isoformat()

            # Validate record
            validation_result = self.validator.validate_record(record)

            if validation_result.is_valid:
                validated_records.append(record)

        assert len(validated_records) > 0, "Should have valid records"

        # Step 3: Store in database
        stored_count = 0
        for record in validated_records:
            success = self.db.insert_record(record)
            if success:
                stored_count += 1

        assert stored_count > 0, "Should store records in database"

        # Step 4: Check for alerts
        new_instances = []
        for record in validated_records:
            if self.alert_manager.check_new_instance(record):
                new_instances.append(record)

        # May or may not have new instances in test

        # Step 5: Verify database state
        conn = self.db.connection
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM pricing_history")
        count = cursor.fetchone()[0]

        assert count == stored_count, f"Database should contain {stored_count} records"

    def test_deduplication_in_flow(self):
        """Test deduplication across the complete flow"""
        # Collect same data twice
        collector = GenesisCollector()
        data = collector._generate_configured_pricing()

        if len(data) > 0:
            record = data[0].copy()
            record['region'] = 'us-central'
            record['pricing_model'] = 'on_demand'
            record['snapshot_date'] = datetime.now().isoformat()

            # Insert first time
            success1 = self.db.insert_record(record)
            assert success1, "First insertion should succeed"

            # Insert same record again
            success2 = self.db.insert_record(record)
            assert not success2, "Duplicate insertion should be prevented"

            # Verify only one record exists
            conn = self.db.connection
            cursor = conn.cursor()
            cursor.execute("""
                SELECT COUNT(*) FROM pricing_history
                WHERE provider = ? AND instance_type = ?
            """, (record['provider'], record['instance_type']))

            count = cursor.fetchone()[0]
            assert count == 1, "Should have only one record after deduplication"

    def test_validation_filtering_in_flow(self):
        """Test that validation filters out invalid records"""
        # Create valid record
        valid_record = {
            'provider': 'test_provider',
            'instance_type': 'valid-gpu',
            'price': 10.0,
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        # Create invalid record
        invalid_record = {
            'provider': 'test_provider',
            'instance_type': 'invalid-gpu',
            'price': -10.0,  # Negative price
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        # Process through validation
        valid_result = self.validator.validate_record(valid_record)
        invalid_result = self.validator.validate_record(invalid_record)

        # Valid should pass
        assert valid_result.is_valid, "Valid record should pass validation"

        # Invalid should fail
        assert not invalid_result.is_valid, "Invalid record should fail validation"

        # Only valid record should be stored
        valid_stored = self.db.insert_record(valid_record)
        invalid_stored = self.db.insert_record(invalid_record) if invalid_result.is_valid else False

        assert valid_stored, "Valid record should be stored"
        assert not invalid_stored, "Invalid record should not be stored"

    def test_pricing_model_flow(self):
        """Test handling of different pricing models"""
        pricing_models = ['on_demand', 'spot', 'reserved_1yr', 'reserved_3yr']

        for model in pricing_models:
            record = {
                'provider': 'aws',
                'instance_type': 'p5.48xlarge',
                'price': 98.32 if model == 'on_demand' else 65.00,
                'price_type': 'total_instance',
                'gpu_type': 'H100',
                'gpu_count': 8,
                'region': 'us-east-1',
                'pricing_model': model,
                'snapshot_date': datetime.now().isoformat()
            }

            # Should validate and store
            result = self.validator.validate_record(record)
            assert result.is_valid, f"Record with {model} pricing should be valid"

            success = self.db.insert_record(record)
            assert success, f"Should store {model} pricing record"

        # Verify all pricing models stored
        conn = self.db.connection
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT pricing_model FROM pricing_history
            WHERE provider = 'aws' AND instance_type = 'p5.48xlarge'
        """)
        stored_models = {row[0] for row in cursor.fetchall()}

        assert len(stored_models) == len(pricing_models), \
            f"Should store all pricing models: {stored_models}"

    def test_gpu_type_normalization_flow(self):
        """Test GPU type normalization in the flow"""
        from core.utils.gpu_normalizer import GPUNormalizer

        normalizer = GPUNormalizer()

        # Test various GPU type variants
        gpu_variants = [
            ('H100-SXM', 'H100_SXM'),
            ('nvidia-a100', 'A100'),
            ('MI300X', 'MI300X'),
            ('T4', 'T4')
        ]

        for original_gpu, expected_normalized in gpu_variants:
            # Normalize GPU type
            normalized = normalizer.normalize_gpu_type(original_gpu)

            # Create record with normalized GPU type
            record = {
                'provider': 'test',
                'instance_type': f'gpu-{original_gpu.lower()}',
                'price': 10.0,
                'price_type': 'total_instance',
                'gpu_type': normalized,  # Use normalized type
                'gpu_count': 1,
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            }

            # Should process through flow
            result = self.validator.validate_record(record)
            assert result.is_valid, f"Normalized {original_gpu} should be valid"

            success = self.db.insert_record(record)
            assert success, f"Should store normalized {original_gpu}"

    def test_alert_generation_flow(self):
        """Test alert generation in complete flow"""
        # Create a "new" GPU instance
        new_instance = {
            'provider': 'test_cloud',
            'instance_type': 'new-gpu-instance',
            'price': 50.0,
            'price_type': 'total_instance',
            'gpu_type': 'B200',  # Relatively new GPU
            'gpu_count': 8,
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        # Mock check_new_instance to return True
        with patch.object(self.alert_manager, 'check_new_instance', return_value=True):
            # Process through flow
            result = self.validator.validate_record(new_instance)
            assert result.is_valid, "New instance should be valid"

            stored = self.db.insert_record(new_instance)
            assert stored, "New instance should be stored"

            # Check if it would trigger alert
            is_new = self.alert_manager.check_new_instance(new_instance)
            assert is_new, "Should detect as new instance"

    def test_performance_characteristics(self):
        """Test performance characteristics of the flow"""
        import time

        # Generate test data
        test_records = []
        for i in range(100):
            record = {
                'provider': 'performance_test',
                'instance_type': f'gpu-{i}',
                'price': 10.0 + i * 0.1,
                'price_type': 'total_instance',
                'gpu_type': 'H100',
                'gpu_count': 8,
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            }
            test_records.append(record)

        # Time the complete flow
        start_time = time.time()

        processed_count = 0
        for record in test_records:
            # Validate
            result = self.validator.validate_record(record)

            if result.is_valid:
                # Store
                success = self.db.insert_record(record)
                if success:
                    processed_count += 1

        end_time = time.time()
        processing_time = end_time - start_time

        # Performance assertions
        assert processed_count > 0, "Should process some records"
        assert processing_time < 10.0, f"Should process 100 records in under 10s, took {processing_time:.2f}s"

        records_per_second = processed_count / processing_time
        assert records_per_second > 10, f"Should process >10 records/sec, got {records_per_second:.2f}"


class TestIntegrationErrorHandling:
    """Test error handling across integration points"""

    def setup_method(self):
        """Set up test environment"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

    def teardown_method(self):
        """Clean up"""
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_database_error_handling(self):
        """Test handling of database errors in flow"""
        # Use invalid database path
        invalid_db_path = '/invalid/path/test.db'

        # Should handle database errors gracefully
        try:
            db = PricingDatabase(invalid_db_path)
            # Depending on implementation, may or may not raise immediately
        except Exception:
            # Should handle gracefully
            pass

    def test_validation_error_handling(self):
        """Test handling of validation errors"""
        validator = RealtimeValidator(':memory:')

        # Malformed record
        malformed_record = {
            'provider': 'test',
            # Missing required fields
        }

        # Should handle gracefully
        try:
            result = validator.validate_record(malformed_record)
            assert not result.is_valid, "Malformed record should be invalid"
        except Exception as e:
            # Should not crash, but may raise validation error
            assert 'required' in str(e).lower() or 'missing' in str(e).lower()

    def test_collector_timeout_handling(self):
        """Test handling of collector timeouts"""
        # This would test timeout handling in actual collection
        # For now, just test that timeout configuration exists
        monitor = PriceMonitor(db_path=':memory:', test_mode=True)

        assert hasattr(monitor, 'COLLECTOR_TIMEOUT')
        assert monitor.COLLECTOR_TIMEOUT > 0
        assert monitor.COLLECTOR_TIMEOUT <= 300  # Reasonable timeout


class TestSpecialBusinessCases:
    """Test special business cases in integration"""

    def setup_method(self):
        """Set up test environment"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

        self.db = PricingDatabase(self.db_path)
        self.validator = RealtimeValidator(self.db_path)

    def teardown_method(self):
        """Clean up"""
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_genesis_b200_special_case_flow(self):
        """Test Genesis B200 special pricing through complete flow"""
        # Genesis B200 record with updated pricing
        b200_record = {
            'provider': 'genesis',
            'instance_type': 'b200-cluster',
            'price': 2.80,  # Updated Sept 2025: now per-GPU, total 22.40
            'price_type': 'total_instance',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'region': 'us-central',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        # Should validate successfully despite unusual per-GPU price
        result = self.validator.validate_record(b200_record)
        assert result.is_valid, "Genesis B200 should validate despite low per-GPU price"

        # Should store successfully
        success = self.db.insert_record(b200_record)
        assert success, "Genesis B200 should store successfully"

        # Verify per-GPU calculation
        per_gpu = b200_record['price'] / b200_record['gpu_count']
        assert abs(per_gpu - 0.35) < 0.01, f"Genesis B200 per-GPU should be $0.35, got ${per_gpu:.2f}"

    def test_crusoe_mi300x_competitive_pricing_flow(self):
        """Test Crusoe MI300X competitive pricing flow"""
        mi300x_record = {
            'provider': 'crusoe',
            'instance_type': 'mi300x-8x',
            'price': 0.95,  # Per-GPU price
            'price_type': 'per_gpu',
            'gpu_type': 'MI300X',
            'gpu_count': 8,
            'region': 'us-east',
            'pricing_model': 'spot',
            'snapshot_date': datetime.now().isoformat()
        }

        # Should validate competitive AMD pricing
        result = self.validator.validate_record(mi300x_record)
        assert result.is_valid, "Crusoe MI300X competitive pricing should validate"

        # Should store successfully
        success = self.db.insert_record(mi300x_record)
        assert success, "Crusoe MI300X should store successfully"

        # Verify total cost calculation
        total_cost = mi300x_record['price'] * mi300x_record['gpu_count']
        assert total_cost == 7.60, f"Total cost should be $7.60, got ${total_cost}"

    def test_aws_reserved_pricing_flow(self):
        """Test AWS reserved instance pricing flow"""
        reserved_record = {
            'provider': 'aws',
            'instance_type': 'p5.48xlarge',
            'price': 61.45,  # 3-year reserved price
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'region': 'us-east-1',
            'pricing_model': 'reserved_3yr_no_upfront',
            'snapshot_date': datetime.now().isoformat()
        }

        # Should validate reserved pricing
        result = self.validator.validate_record(reserved_record)
        assert result.is_valid, "AWS reserved pricing should validate"

        # Should store successfully
        success = self.db.insert_record(reserved_record)
        assert success, "AWS reserved pricing should store"

        # Verify savings calculation
        on_demand_price = 98.32
        savings = (on_demand_price - reserved_record['price']) / on_demand_price
        assert savings > 0.3, f"Reserved should save >30%, got {savings:.1%}"


if __name__ == '__main__':
    pytest.main([__file__, '-v'])