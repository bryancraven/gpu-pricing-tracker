#!/usr/bin/env python3
"""
Pytest configuration and fixtures for GPU pricing tests
Provides reusable test fixtures and mock data
"""

import pytest
import tempfile
import sqlite3
import os
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, MagicMock

# Add parent directory to path for imports
import sys
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# ============================================================================
# Database Fixtures
# ============================================================================

@pytest.fixture
def temp_database():
    """Create a temporary SQLite database for testing"""
    temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
    db_path = temp_db.name
    temp_db.close()

    # Create schema
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pricing_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            instance_type TEXT NOT NULL,
            alias TEXT,
            region TEXT,
            availability_zone TEXT,
            pricing_model TEXT,
            price REAL NOT NULL,
            price_type TEXT DEFAULT 'total_instance',
            unit TEXT DEFAULT '1 Hour',
            gpu_type TEXT,
            gpu_count INTEGER,
            gpu_memory TEXT,
            vcpu_count INTEGER,
            ram_gb REAL,
            storage_gb REAL,
            network_performance TEXT,
            effective_date TEXT,
            snapshot_date TEXT,
            currency TEXT DEFAULT 'USD',
            price_usd REAL,
            contract_length TEXT,
            collected_at TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Create normalized view
    cursor.execute("""
        CREATE VIEW IF NOT EXISTS normalized_pricing AS
        SELECT *,
            CASE
                WHEN price_type = 'per_gpu' THEN price
                WHEN gpu_count > 0 THEN price / gpu_count
                ELSE price
            END as price_per_gpu_usd,
            CASE
                WHEN price_type = 'per_gpu' AND gpu_count > 0 THEN price * gpu_count
                ELSE price
            END as price_total_usd
        FROM pricing_history
    """)

    conn.commit()
    conn.close()

    yield db_path

    # Cleanup
    if os.path.exists(db_path):
        os.unlink(db_path)

@pytest.fixture
def populated_database(temp_database):
    """Create a database populated with sample pricing data"""
    conn = sqlite3.connect(temp_database)
    cursor = conn.cursor()

    # Sample data
    sample_data = [
        ('aws', 'p4d.24xlarge', 'us-east-1', 'on_demand', 32.77, 'total_instance', 'A100', 8),
        ('aws', 'p4d.24xlarge', 'us-east-1', 'spot', 16.00, 'total_instance', 'A100', 8),
        ('aws', 'p5.48xlarge', 'us-east-1', 'on_demand', 98.32, 'total_instance', 'H100', 8),
        ('azure', 'NC24ads_A100_v4', 'eastus', 'on_demand', 36.96, 'total_instance', 'A100', 4),
        ('gcp', 'a2-highgpu-8g', 'us-central1', 'on_demand', 29.36, 'total_instance', 'A100', 8),
        ('vultr', 'vc-gpu-h100', 'ewr', 'on_demand', 2.30, 'per_gpu', 'H100_SXM', 8),
        ('crusoe', 'mi300x-8x', 'us-east', 'spot', 0.95, 'per_gpu', 'MI300X', 8),
        ('genesis', 'b200-cluster', 'us-central', 'on_demand', 2.80, 'total_instance', 'B200', 8),
    ]

    for data in sample_data:
        cursor.execute("""
            INSERT INTO pricing_history
            (provider, instance_type, region, pricing_model, price, price_type, gpu_type, gpu_count, snapshot_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, data + (datetime.now().isoformat(),))

    conn.commit()
    conn.close()

    return temp_database

# ============================================================================
# Mock Data Fixtures
# ============================================================================

@pytest.fixture
def mock_pricing_record():
    """Provide a mock pricing record"""
    return {
        'provider': 'aws',
        'instance_type': 'p4d.24xlarge',
        'region': 'us-east-1',
        'pricing_model': 'on_demand',
        'price': 32.77,
        'price_type': 'total_instance',
        'gpu_type': 'A100',
        'gpu_count': 8,
        'snapshot_date': datetime.now().isoformat(),
        'currency': 'USD'
    }

@pytest.fixture
def mock_api_response():
    """Provide a mock API response for collector testing"""
    return {
        'instances': [
            {
                'name': 'gpu-h100-8x',
                'gpu_count': 8,
                'gpu_type': 'H100',
                'price_per_hour': 32.00,
                'region': 'us-east-1',
                'availability': 'available'
            },
            {
                'name': 'gpu-a100-4x',
                'gpu_count': 4,
                'gpu_type': 'A100',
                'price_per_hour': 16.00,
                'region': 'us-west-2',
                'availability': 'limited'
            }
        ],
        'status': 'success',
        'timestamp': datetime.now().isoformat()
    }

@pytest.fixture
def gpu_price_ranges():
    """Provide GPU price range data for validation testing"""
    return {
        'H100': {'t1': {'min': 2.0, 'max': 10.0}, 't2': {'min': 1.2, 'max': 4.0}},
        'A100': {'t1': {'min': 0.75, 'max': 2.5}, 't2': {'min': 0.5, 'max': 2.0}},
        'MI300X': {'t1': {'min': 2.5, 'max': 8.0}, 't2': {'min': 1.6, 'max': 6.0}},
        'B200': {'t1': {'min': 1.0, 'max': 15.0}, 't2': {'min': 0.5, 'max': 9.0}},
    }

# ============================================================================
# Collector Fixtures
# ============================================================================

@pytest.fixture
def mock_collector():
    """Provide a mock collector for testing"""
    collector = Mock()
    collector.provider = 'test_provider'
    collector.collect_pricing_data = MagicMock(return_value=[
        {
            'provider': 'test_provider',
            'instance_type': 'test-gpu-8x',
            'price': 24.00,
            'price_type': 'total_instance',
            'gpu_type': 'H100',
            'gpu_count': 8
        }
    ])
    return collector

@pytest.fixture
def collector_configs():
    """Provide collector configuration data"""
    return {
        'per_gpu_collectors': ['crusoe', 'vultr', 'nebius', 'sfcompute', 'hotaisle'],
        'total_instance_collectors': ['aws', 'azure', 'gcp', 'oci', 'genesis'],
        'special_cases': {
            'genesis_b200': {'price': 2.80, 'gpu_count': 8, 'per_gpu': 0.35},
            'crusoe_mi300x': {'price': 0.95, 'gpu_count': 8, 'total': 7.60}
        }
    }

# ============================================================================
# Validation Fixtures
# ============================================================================

@pytest.fixture
def mock_validator():
    """Provide a mock validator for testing"""
    from unittest.mock import MagicMock

    validator = MagicMock()
    validator.validate_record.return_value = MagicMock(
        is_valid=True,
        confidence=0.95,
        issues=[],
        warnings=[],
        metadata={'test': 'data'}
    )
    return validator

@pytest.fixture
def validation_test_cases():
    """Provide validation test cases"""
    return [
        {
            'description': 'Valid AWS on-demand',
            'record': {'provider': 'aws', 'price': 32.77, 'gpu_type': 'A100', 'gpu_count': 8},
            'expected_valid': True
        },
        {
            'description': 'Negative price',
            'record': {'provider': 'test', 'price': -10.0, 'gpu_type': 'A100', 'gpu_count': 1},
            'expected_valid': False
        },
        {
            'description': 'Zero GPU count',
            'record': {'provider': 'test', 'price': 10.0, 'gpu_type': 'A100', 'gpu_count': 0},
            'expected_valid': True  # Should handle gracefully
        },
    ]

# ============================================================================
# Time Series Fixtures
# ============================================================================

@pytest.fixture
def time_series_data():
    """Provide time series pricing data"""
    base_date = datetime.now() - timedelta(days=7)
    data = []

    for day in range(7):
        date = base_date + timedelta(days=day)
        # Simulate price fluctuation
        base_price = 32.77
        variation = (day % 3) * 0.5 - 0.5  # -0.5, 0, 0.5 pattern
        price = base_price + variation

        data.append({
            'date': date.isoformat(),
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'price': price,
            'pricing_model': 'on_demand'
        })

    return data

# ============================================================================
# Helper Functions
# ============================================================================

@pytest.fixture
def price_calculator():
    """Provide price calculation helper functions"""
    def calculate_per_gpu(price, gpu_count, price_type):
        if price_type == 'per_gpu':
            return price
        elif gpu_count > 0:
            return price / gpu_count
        else:
            return price

    def calculate_total(price, gpu_count, price_type):
        if price_type == 'per_gpu' and gpu_count > 0:
            return price * gpu_count
        else:
            return price

    return {
        'per_gpu': calculate_per_gpu,
        'total': calculate_total
    }

@pytest.fixture
def exchange_rates():
    """Provide currency exchange rates"""
    return {
        'USD': 1.0,
        'EUR': 1.08,
        'GBP': 1.25,
        'JPY': 0.0067,
        'CAD': 0.74
    }

# ============================================================================
# Test Environment Setup
# ============================================================================

@pytest.fixture(autouse=True)
def setup_test_environment(monkeypatch):
    """Set up test environment variables"""
    monkeypatch.setenv('PRICE_TRACKER_HOME', str(price_tracker_dir))
    monkeypatch.setenv('TEST_MODE', '1')
    monkeypatch.setenv('LOG_LEVEL', 'ERROR')  # Reduce log noise during tests

# ============================================================================
# Cleanup Fixtures
# ============================================================================

@pytest.fixture
def cleanup_files():
    """Provide cleanup functionality for test files"""
    files_to_cleanup = []

    def add_file(filepath):
        files_to_cleanup.append(filepath)

    yield add_file

    # Cleanup
    for filepath in files_to_cleanup:
        if os.path.exists(filepath):
            try:
                os.unlink(filepath)
            except:
                pass

# ============================================================================
# Performance Testing Fixtures
# ============================================================================

@pytest.fixture
def performance_timer():
    """Provide performance timing utility"""
    import time

    class Timer:
        def __init__(self):
            self.start_time = None
            self.elapsed = None

        def start(self):
            self.start_time = time.time()

        def stop(self):
            if self.start_time:
                self.elapsed = time.time() - self.start_time
                return self.elapsed
            return None

        def assert_under(self, seconds):
            assert self.elapsed is not None, "Timer not stopped"
            assert self.elapsed < seconds, f"Operation took {self.elapsed:.2f}s, expected under {seconds}s"

    return Timer()

# ============================================================================
# Mock External Services
# ============================================================================

@pytest.fixture
def mock_requests(monkeypatch):
    """Mock requests library for API testing"""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.json.return_value = {'status': 'success'}
    mock_response.text = '{"status": "success"}'

    mock_get = Mock(return_value=mock_response)
    mock_post = Mock(return_value=mock_response)

    monkeypatch.setattr('requests.get', mock_get)
    monkeypatch.setattr('requests.post', mock_post)

    return {'get': mock_get, 'post': mock_post, 'response': mock_response}

# ============================================================================
# VCR (API Response Recording) Fixtures
# ============================================================================

@pytest.fixture
def vcr_cassette():
    """
    VCR cassette fixture for recorded API responses

    Usage in tests:
        def test_collector_with_vcr(vcr_cassette):
            with vcr_cassette.use_cassette('provider_name_pricing.yaml'):
                collector = ProviderCollector()
                data = collector.collect_pricing_data()
                assert len(data) > 0
    """
    import vcr

    # Configure VCR
    my_vcr = vcr.VCR(
        cassette_library_dir=str(test_dir / 'cassettes'),
        record_mode='once',  # Fail if cassette missing (strict testing)
        match_on=['uri', 'method'],
        filter_headers=[
            'authorization',  # Remove API keys from recordings
            'x-api-key',
            'api-key',
            'bearer',
        ],
        filter_post_data_parameters=[
            'api_key',
            'password',
            'secret',
        ],
    )
    return my_vcr

@pytest.fixture
def vcr_cassette_rerecord():
    """
    VCR cassette fixture for re-recording API responses
    Use when you need to update cassettes with new API responses

    Usage:
        pytest tests/test_collectors.py --vcr-rerecord
    """
    import vcr

    my_vcr = vcr.VCR(
        cassette_library_dir=str(test_dir / 'cassettes'),
        record_mode='all',  # Re-record all requests
        match_on=['uri', 'method'],
        filter_headers=['authorization', 'x-api-key', 'api-key', 'bearer'],
        filter_post_data_parameters=['api_key', 'password', 'secret'],
    )
    return my_vcr