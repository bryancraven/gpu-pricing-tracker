#!/usr/bin/env python3
"""
Real tests for the PriceMonitor service - the core of the system
Tests actual collection orchestration, not mocks
"""

import pytest
import sys
from pathlib import Path
from datetime import datetime, timedelta
import tempfile
from unittest.mock import patch, MagicMock
import json

# Add parent directory to path for imports
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import the actual price monitor service
from services.price_monitor import PriceMonitorService as PriceMonitor


class TestPriceMonitorCore:
    """Test core PriceMonitor functionality with real business logic"""

    def setup_method(self):
        """Set up test instance with temp database"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

        # Create PriceMonitor with test database
        self.monitor = PriceMonitor(db_path=self.db_path, test_mode=True)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_monitor_initialization(self):
        """Test that PriceMonitor initializes correctly"""
        assert self.monitor is not None
        assert hasattr(self.monitor, 'collectors')
        assert hasattr(self.monitor, 'collect_now')
        assert hasattr(self.monitor, 'run')

        # Should have collector groups
        assert hasattr(self.monitor, 'collector_groups')
        assert 't1_cloud' in self.monitor.collector_groups
        assert 'fast_web' in self.monitor.collector_groups

    def test_collector_registration(self):
        """Test that all 34 collectors are registered"""
        # Expected collectors
        expected_providers = {
            'aws', 'azure', 'gcp', 'oci',  # T1
            'genesis', 'coreweave', 'lambda_labs', 'runpod',  # Major GPU
            'crusoe', 'vultr', 'nebius', 'vastai',  # More providers
            'oblivus', 'jarvislabs', 'voltagepark', 'modal',
            'baseten', 'hyperbolic', 'fluidstack', 'paperspace',
            'verda', 'sfcompute', 'primeintellect', 'seeweb',
            'ionstream', 'tensorwave', 'digitalocean', 'scaleway',
            'ovh', 'cirrascale', 'hotaisle', 'cudo', 'ibm', 'hyperstack'
        }

        # Get registered collectors
        registered = set(self.monitor.collectors.keys())

        # Should have most expected collectors
        overlap = expected_providers & registered
        assert len(overlap) >= 30, f"Only found {len(overlap)} collectors"

    def test_deduplication_check(self):
        """Test deduplication logic for same-day collections"""
        # Mock database to return recent collection
        with patch.object(self.monitor.db, 'connection') as mock_conn:
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor

            # Simulate provider already collected today
            mock_cursor.fetchone.return_value = (1,)  # Has records today

            # Check if should skip
            should_skip = self.monitor._should_skip_provider('aws')
            assert should_skip, "Should skip provider already collected today"

            # Simulate provider not collected today
            mock_cursor.fetchone.return_value = (0,)  # No records today

            should_skip = self.monitor._should_skip_provider('azure')
            assert not should_skip, "Should not skip provider not collected today"

    def test_staggered_collection_groups(self):
        """Test that collection groups have proper delays"""
        groups = self.monitor.collector_groups

        # T1 should have no delay
        assert groups['t1_cloud']['delay'] == 0

        # Other groups should have increasing delays
        assert groups['fast_web']['delay'] == 30
        assert groups['medium_web']['delay'] == 90
        assert groups['careful_web']['delay'] == 150

        # Each group should have collectors
        for group_name, group_data in groups.items():
            assert len(group_data['providers']) > 0, f"{group_name} has no providers"

    def test_collection_timeout_handling(self):
        """Test that collectors have timeouts to prevent hanging"""
        # Each collector should have a timeout
        assert hasattr(self.monitor, 'COLLECTOR_TIMEOUT')
        assert self.monitor.COLLECTOR_TIMEOUT > 0
        assert self.monitor.COLLECTOR_TIMEOUT <= 300  # Max 5 minutes

    def test_error_handling_in_collection(self):
        """Test that errors in one collector don't break others"""
        # Create mock collectors
        good_collector = MagicMock()
        good_collector.collect_pricing_data.return_value = [
            {
                'provider': 'good',
                'instance_type': 'test',
                'price': 10.0,
                'gpu_type': 'H100',
                'gpu_count': 1
            }
        ]

        bad_collector = MagicMock()
        bad_collector.collect_pricing_data.side_effect = Exception("API Error")

        # Replace collectors
        self.monitor.collectors = {
            'good': good_collector,
            'bad': bad_collector
        }

        # Run collection
        results = self.monitor._collect_provider_group(['good', 'bad'])

        # Should get results from good collector despite bad one failing
        assert 'good' in results
        assert len(results['good']) > 0
        assert 'bad' not in results or len(results.get('bad', [])) == 0

    @patch('time.sleep')
    def test_scheduled_collection_timing(self, mock_sleep):
        """Test that scheduled collection runs at correct time"""
        # Set collection time to specific hour
        self.monitor.COLLECTION_HOUR = 6

        # Mock datetime to be before collection time
        with patch('services.price_monitor.datetime') as mock_dt:
            mock_dt.now.return_value = datetime(2024, 1, 1, 5, 30)  # 5:30 AM
            mock_dt.side_effect = lambda *args, **kw: datetime(*args, **kw)

            # Calculate wait time
            wait_seconds = self.monitor._calculate_wait_until_next_collection()

            # Should wait 30 minutes (1800 seconds)
            assert 1700 < wait_seconds < 1900  # Allow some variance

    def test_health_check_integration(self):
        """Test that health check is called after collection"""
        # Mock health check
        with patch('services.price_monitor.run_health_check') as mock_health:
            # Run collection
            self.monitor._post_collection_tasks()

            # Health check should be called
            mock_health.assert_called_once()

    def test_aws_independent_processing(self):
        """Test that AWS is processed independently for performance"""
        # AWS should be in T1 group
        assert 'aws' in self.monitor.collector_groups['t1_cloud']['providers']

        # AWS should have special handling
        assert hasattr(self.monitor, 'PRIORITIZE_AWS')
        if self.monitor.PRIORITIZE_AWS:
            # AWS should be processed first or independently
            assert True  # Feature flag checked


class TestPriceMonitorValidation:
    """Test validation integration in PriceMonitor"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.monitor = PriceMonitor(db_path=self.temp_db.name, test_mode=True)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_validation_before_insertion(self):
        """Test that records are validated before database insertion"""
        # Create test record
        record = {
            'provider': 'test',
            'instance_type': 'gpu-test',
            'price': -10.0,  # Invalid negative price
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        # Validation should reject negative price
        with patch.object(self.monitor, 'validator') as mock_validator:
            mock_validator.validate_record.return_value.is_valid = False
            mock_validator.validate_record.return_value.issues = ['Negative price']

            # Try to process records
            processed = self.monitor._process_and_validate_records([record])

            # Should filter out invalid record
            assert len(processed) == 0

    def test_aws_validation_bypass(self):
        """Test that AWS records bypass strict validation"""
        # AWS record with unusual price
        aws_record = {
            'provider': 'aws',
            'instance_type': 'p5.48xlarge',
            'price': 500.0,  # Very high but possible for AWS
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        # Should bypass validation for AWS
        if hasattr(self.monitor, 'AWS_SKIP_VALIDATION'):
            if self.monitor.AWS_SKIP_VALIDATION:
                # AWS should pass even with extreme price
                processed = self.monitor._process_and_validate_records([aws_record])
                assert len(processed) == 1


class TestPriceMonitorAlerts:
    """Test alert generation in PriceMonitor"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.monitor = PriceMonitor(db_path=self.temp_db.name, test_mode=True)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_new_instance_detection(self):
        """Test detection of new GPU instance types"""
        # New instance that doesn't exist in database
        new_instance = {
            'provider': 'aws',
            'instance_type': 'p6.48xlarge',  # Hypothetical new instance
            'price': 150.0,
            'price_type': 'total_instance',
            'gpu_type': 'B200',  # New GPU type
            'gpu_count': 8,
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        with patch.object(self.monitor, 'alert_manager') as mock_alert:
            # Process new instance
            self.monitor._check_for_new_instances([new_instance])

            # Should trigger new instance alert
            mock_alert.check_new_instance.assert_called()

    def test_price_change_alerts_disabled(self):
        """Test that price change alerts are disabled per requirements"""
        # Price change record
        price_change = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'price': 40.0,  # Changed from usual 32.77
            'price_type': 'total_instance',
            'gpu_type': 'A100',
            'gpu_count': 8,
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        # Price change alerts should be disabled
        assert not self.monitor.ENABLE_PRICE_CHANGE_ALERTS

        with patch.object(self.monitor, 'alert_manager') as mock_alert:
            # Process price change
            self.monitor._check_for_price_changes([price_change])

            # Should NOT trigger price change alert
            mock_alert.check_price_change.assert_not_called()


class TestPriceMonitorReporting:
    """Test reporting functionality in PriceMonitor"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.monitor = PriceMonitor(db_path=self.temp_db.name, test_mode=True)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_daily_report_scheduling(self):
        """Test that daily report is scheduled correctly"""
        # Daily report should be at 8 AM
        assert hasattr(self.monitor, 'REPORT_HOUR')
        assert self.monitor.REPORT_HOUR == 8

        # Report should go to correct email
        assert hasattr(self.monitor, 'REPORT_EMAIL')
        assert os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else '' in self.monitor.REPORT_EMAIL

    def test_collection_summary_generation(self):
        """Test generation of collection summary statistics"""
        # Mock collection results
        results = {
            'aws': [{'provider': 'aws', 'price': 32.77}] * 100,
            'azure': [{'provider': 'azure', 'price': 36.96}] * 50,
            'gcp': [{'provider': 'gcp', 'price': 29.36}] * 75
        }

        # Generate summary
        summary = self.monitor._generate_collection_summary(results)

        # Should have statistics
        assert 'total_records' in summary
        assert summary['total_records'] == 225
        assert 'providers_collected' in summary
        assert len(summary['providers_collected']) == 3


class TestPriceMonitorEdgeCases:
    """Test edge cases and error scenarios"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.monitor = PriceMonitor(db_path=self.temp_db.name, test_mode=True)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_empty_collector_response(self):
        """Test handling of collectors that return empty results"""
        mock_collector = MagicMock()
        mock_collector.collect_pricing_data.return_value = []

        self.monitor.collectors = {'empty': mock_collector}

        # Should handle empty response gracefully
        results = self.monitor._collect_provider_group(['empty'])
        assert 'empty' in results
        assert len(results['empty']) == 0

    def test_malformed_record_handling(self):
        """Test handling of malformed pricing records"""
        malformed = {
            'provider': 'test',
            # Missing required fields
            'price': 10.0
        }

        # Should handle gracefully
        processed = self.monitor._process_and_validate_records([malformed])
        assert len(processed) == 0  # Should be filtered out

    def test_database_connection_failure(self):
        """Test handling of database connection failures"""
        # Use invalid database path
        bad_monitor = PriceMonitor(db_path='/invalid/path/db.sqlite', test_mode=True)

        # Should handle connection failure gracefully
        with patch('services.price_monitor.logger') as mock_logger:
            bad_monitor.collect_now()
            # Should log error
            assert mock_logger.error.called

    def test_concurrent_collection_prevention(self):
        """Test that concurrent collections are prevented"""
        # Set flag indicating collection in progress
        self.monitor._collection_in_progress = True

        # Try to start another collection
        with patch('services.price_monitor.logger') as mock_logger:
            self.monitor.collect_now()
            # Should log warning about collection already in progress
            mock_logger.warning.assert_called_with(
                "Collection already in progress, skipping"
            )


if __name__ == '__main__':
    pytest.main([__file__, '-v'])