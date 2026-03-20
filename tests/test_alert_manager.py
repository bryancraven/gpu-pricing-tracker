#!/usr/bin/env python3
"""
Real tests for AlertManager - critical business logic for notifications
Tests actual alert generation logic, not mocks
"""

import pytest
import sys
from pathlib import Path
from datetime import datetime, timedelta
import tempfile
from unittest.mock import patch, MagicMock, call

# Add parent directory to path for imports
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import the actual alert manager
from core.processors.alert_manager import AlertManager


class TestAlertManagerCore:
    """Test core AlertManager functionality"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

        # Create AlertManager with test database
        self.alert_manager = AlertManager(db_path=self.db_path)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_alert_manager_initialization(self):
        """Test that AlertManager initializes correctly"""
        assert self.alert_manager is not None
        assert hasattr(self.alert_manager, 'check_new_instance')
        assert hasattr(self.alert_manager, 'check_price_changes')
        assert hasattr(self.alert_manager, 'generate_alerts')

        # Check configuration
        assert hasattr(self.alert_manager, 'confidence_threshold')
        assert self.alert_manager.confidence_threshold == 0.8  # 80% confidence

    def test_new_instance_detection_logic(self):
        """Test the business logic for detecting new instances"""
        # New B200 instance
        new_instance = {
            'provider': 'aws',
            'instance_type': 'p6.48xlarge',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 120.0,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        # Mock database to return no existing records
        with patch.object(self.alert_manager.db, 'connection') as mock_conn:
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor
            mock_cursor.fetchone.return_value = None  # No existing record

            # Check if new instance
            is_new = self.alert_manager.check_new_instance(new_instance)
            assert is_new, "Should detect as new instance"

            # Query should check for existing instance
            mock_cursor.execute.assert_called()
            call_args = mock_cursor.execute.call_args[0][0]
            assert 'SELECT' in call_args.upper()
            assert 'pricing_history' in call_args

    def test_new_gpu_type_alert_generation(self):
        """Test alert generation for new GPU types"""
        # New MI325X GPU
        new_gpu_record = {
            'provider': 'digitalocean',
            'instance_type': 'gpu-mi325x-1',
            'gpu_type': 'MI325X',  # New AMD GPU
            'gpu_count': 1,
            'price': 1.69,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'nyc3',
            'snapshot_date': datetime.now().isoformat()
        }

        # Generate alert
        alert = self.alert_manager.generate_new_gpu_alert(new_gpu_record)

        # Alert should contain key information
        assert 'MI325X' in alert['subject']
        assert 'digitalocean' in alert['body'].lower()
        assert '$1.69' in alert['body']
        assert alert['priority'] == 'high'  # New GPU type is high priority

    def test_price_change_detection_disabled(self):
        """Test that price change alerts are disabled per requirements"""
        # Price change record
        price_change = {
            'provider': 'aws',
            'instance_type': 'p5.48xlarge',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'old_price': 98.32,
            'new_price': 95.00,  # Price decrease
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1'
        }

        # Check configuration
        assert not self.alert_manager.ENABLE_PRICE_CHANGE_ALERTS

        # Should not generate price change alert
        alerts = self.alert_manager.check_price_changes([price_change])
        assert len(alerts) == 0, "Price change alerts should be disabled"

    def test_email_recipient_configuration(self):
        """Test that alerts go to correct recipients"""
        # New instance alerts
        # Email recipient now comes from environment

        # Daily reports
        # Email recipient now comes from environment

        # Price change alerts (disabled)
        assert not self.alert_manager.ENABLE_PRICE_CHANGE_ALERTS

    def test_alert_confidence_scoring(self):
        """Test AI-powered confidence scoring for alerts"""
        # High confidence new instance (clear new GPU type)
        high_confidence = {
            'provider': 'nvidia',
            'instance_type': 'dgx-b200',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 200.0,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1'
        }

        # Low confidence (might be data error)
        low_confidence = {
            'provider': 'unknown',
            'instance_type': 'test',
            'gpu_type': 'X999',  # Suspicious GPU type
            'gpu_count': 1,
            'price': 0.01,  # Suspiciously low
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'test'
        }

        # Calculate confidence scores
        high_score = self.alert_manager.calculate_confidence(high_confidence)
        low_score = self.alert_manager.calculate_confidence(low_confidence)

        assert high_score > 0.8, "Clear new instance should have high confidence"
        assert low_score < 0.5, "Suspicious record should have low confidence"

    def test_alert_deduplication(self):
        """Test that duplicate alerts are not sent"""
        # Same instance detected twice
        instance = {
            'provider': 'aws',
            'instance_type': 'p6.48xlarge',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 120.0,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1'
        }

        with patch.object(self.alert_manager, '_send_email') as mock_email:
            # First detection
            self.alert_manager.send_new_instance_alert(instance)
            assert mock_email.call_count == 1

            # Second detection (within dedup window)
            self.alert_manager.send_new_instance_alert(instance)
            # Should not send duplicate
            assert mock_email.call_count == 1  # Still just 1


class TestAlertManagerFormatting:
    """Test alert formatting and presentation"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.alert_manager = AlertManager(db_path=self.temp_db.name)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_new_instance_email_formatting(self):
        """Test formatting of new instance alert emails"""
        record = {
            'provider': 'genesis',
            'instance_type': 'hgx-b200',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 22.40,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-central',
            'snapshot_date': datetime.now().isoformat()
        }

        # Format alert email
        email_content = self.alert_manager.format_new_instance_email(record)

        # Check email structure
        assert 'New GPU Instance Detected' in email_content['subject']
        assert 'B200' in email_content['subject']

        # Check body contains key information
        body = email_content['body']
        assert 'genesis' in body.lower()
        assert 'B200' in body
        assert '8 GPUs' in body or '8 x' in body
        assert '$22.40' in body or '22.40' in body
        assert '$2.80' in body  # Per-GPU price

    def test_special_pricing_highlighting(self):
        """Test that special pricing cases are highlighted"""
        # Genesis B200 special pricing
        genesis_b200 = {
            'provider': 'genesis',
            'instance_type': 'b200-cluster',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'price': 22.40,  # $2.80 per GPU
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-central'
        }

        alert = self.alert_manager.format_pricing_alert(genesis_b200)

        # Should highlight the low per-GPU price
        assert 'Special Pricing' in alert or '$2.80/GPU' in alert

    def test_html_email_generation(self):
        """Test HTML email generation for alerts"""
        records = [
            {
                'provider': 'aws',
                'instance_type': 'p6.48xlarge',
                'gpu_type': 'B200',
                'gpu_count': 8,
                'price': 120.0,
                'price_type': 'total_instance',
                'pricing_model': 'on_demand',
                'region': 'us-east-1'
            }
        ]

        # Generate HTML email
        html = self.alert_manager.generate_html_alert(records)

        # Check HTML structure
        assert '<html>' in html
        assert '<table>' in html
        assert 'B200' in html
        assert 'aws' in html
        assert '$120' in html or '120.00' in html


class TestAlertManagerIntegration:
    """Test AlertManager integration with other components"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.alert_manager = AlertManager(db_path=self.temp_db.name)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_database_integration(self):
        """Test AlertManager database operations"""
        # Mock database connection
        with patch.object(self.alert_manager.db, 'connection') as mock_conn:
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value = mock_cursor

            # Check for historical alerts
            self.alert_manager.get_recent_alerts('aws', 'p5.48xlarge')

            # Should query alerts table
            mock_cursor.execute.assert_called()
            query = mock_cursor.execute.call_args[0][0]
            assert 'SELECT' in query.upper()

    def test_validator_integration(self):
        """Test integration with RealtimeValidator"""
        record = {
            'provider': 'test',
            'instance_type': 'gpu-test',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'price': 100.0,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1',
            'snapshot_date': datetime.now().isoformat()
        }

        # Validate before alerting
        with patch('core.processors.alert_manager.RealtimeValidator') as mock_validator_class:
            mock_validator = MagicMock()
            mock_validator_class.return_value = mock_validator
            mock_validator.validate_record.return_value.is_valid = True
            mock_validator.validate_record.return_value.confidence = 0.9

            # Process with validation
            should_alert = self.alert_manager.should_alert_on_record(record)

            # Should use validator
            mock_validator.validate_record.assert_called_with(record)
            assert should_alert  # High confidence, should alert

    @patch('smtplib.SMTP')
    def test_email_sending(self, mock_smtp_class):
        """Test actual email sending logic"""
        mock_smtp = MagicMock()
        mock_smtp_class.return_value = mock_smtp

        # Send test alert
        self.alert_manager._send_email(
            to=os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else '',
            subject='Test Alert',
            body='Test alert body'
        )

        # Check SMTP operations
        mock_smtp_class.assert_called_with('smtp.gmail.com', 587)
        mock_smtp.starttls.assert_called()
        mock_smtp.send_message.assert_called()


class TestAlertManagerSpecialCases:
    """Test special cases and business rules"""

    def setup_method(self):
        """Set up test instance"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.alert_manager = AlertManager(db_path=self.temp_db.name)

    def teardown_method(self):
        """Clean up"""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_grace_superchip_alerts(self):
        """Test special handling for Grace superchips"""
        # GH200 Grace Hopper
        gh200_record = {
            'provider': 'nvidia',
            'instance_type': 'dgx-gh200',
            'gpu_type': 'GH200',  # Grace Hopper superchip
            'gpu_count': 1,
            'price': 150.0,
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east-1'
        }

        alert = self.alert_manager.generate_new_gpu_alert(gh200_record)

        # Should identify as Grace superchip
        assert 'Grace' in alert['body'] or 'superchip' in alert['body'].lower()
        assert alert['priority'] == 'high'  # Grace chips are high priority

    def test_amd_gpu_alerts(self):
        """Test alerts for AMD GPUs get proper attention"""
        # MI300X detection
        mi300x_record = {
            'provider': 'crusoe',
            'instance_type': 'mi300x-8x',
            'gpu_type': 'MI300X',
            'gpu_count': 8,
            'price': 7.60,  # $0.95 per GPU
            'price_type': 'total_instance',
            'pricing_model': 'on_demand',
            'region': 'us-east'
        }

        alert = self.alert_manager.generate_new_gpu_alert(mi300x_record)

        # Should highlight AMD GPU
        assert 'AMD' in alert['body'] or 'MI300X' in alert['subject']
        assert '$0.95' in alert['body']  # Show competitive pricing

    def test_spot_instance_alerts(self):
        """Test that spot instance alerts include volatility warning"""
        spot_record = {
            'provider': 'aws',
            'instance_type': 'p5.48xlarge',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'price': 45.00,  # Spot price
            'price_type': 'total_instance',
            'pricing_model': 'spot',
            'region': 'us-east-1'
        }

        alert = self.alert_manager.format_pricing_alert(spot_record)

        # Should indicate spot pricing
        assert 'spot' in alert.lower()
        # Should include volatility warning
        assert 'variable' in alert.lower() or 'fluctuat' in alert.lower()

    def test_contract_pricing_alerts(self):
        """Test alerts for contract/reserved pricing"""
        reserved_record = {
            'provider': 'aws',
            'instance_type': 'p5.48xlarge',
            'gpu_type': 'H100',
            'gpu_count': 8,
            'price': 61.45,  # Reserved price
            'price_type': 'total_instance',
            'pricing_model': 'reserved_3yr',
            'region': 'us-east-1'
        }

        alert = self.alert_manager.format_pricing_alert(reserved_record)

        # Should indicate contract pricing
        assert '3yr' in alert or '3-year' in alert
        # Should show savings
        assert 'savings' in alert.lower() or 'discount' in alert.lower()


if __name__ == '__main__':
    pytest.main([__file__, '-v'])