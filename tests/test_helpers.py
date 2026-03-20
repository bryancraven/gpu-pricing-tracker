#!/usr/bin/env python3
"""
Test helper utilities for GPU Pricing Tracker tests
Provides import fixes, mock helpers, and resilient assertion utilities
"""

import sys
import unittest.mock as mock
from pathlib import Path

# ============================================================================
# Import Fixes
# ============================================================================

# Mock external dependencies that may not be available in test environment
sys.modules['playwright'] = mock.MagicMock()
sys.modules['playwright.sync_api'] = mock.MagicMock()
sys.modules['playwright.async_api'] = mock.MagicMock()
sys.modules['crawl4ai'] = mock.MagicMock()
sys.modules['bs4'] = mock.MagicMock()

# Add project root to path for imports
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# ============================================================================
# Price Validation Helpers
# ============================================================================

def assert_price_in_range(price, min_price, max_price, msg=None):
    """
    Assert that a price is within a reasonable range

    Args:
        price: The price to check
        min_price: Minimum acceptable price
        max_price: Maximum acceptable price
        msg: Optional custom error message
    """
    assert min_price <= price <= max_price, \
           msg or f"Price ${price:.2f} outside range ${min_price:.2f}-${max_price:.2f}"

def assert_competitive_pricing(provider1_price, provider2_price, max_ratio=2.0, msg=None):
    """
    Assert that pricing is competitive between providers

    Args:
        provider1_price: Price from first provider
        provider2_price: Price from second provider
        max_ratio: Maximum acceptable price ratio
        msg: Optional custom error message
    """
    if provider2_price > 0:
        ratio = provider1_price / provider2_price
        assert ratio <= max_ratio, \
               msg or f"Price ratio {ratio:.2f} exceeds maximum {max_ratio}"

def assert_per_gpu_price_valid(total_price, gpu_count, expected_range, msg=None):
    """
    Assert that per-GPU price calculation is valid

    Args:
        total_price: Total instance price
        gpu_count: Number of GPUs
        expected_range: Tuple of (min_price, max_price) per GPU
        msg: Optional custom error message
    """
    if gpu_count > 0:
        per_gpu = total_price / gpu_count
        min_price, max_price = expected_range
        assert_price_in_range(per_gpu, min_price, max_price,
                            msg or f"Per-GPU price ${per_gpu:.2f} outside expected range")

# ============================================================================
# Expected Price Ranges (Updated Sept 2025)
# ============================================================================

EXPECTED_PRICE_RANGES = {
    'genesis_b200': {
        'total': (20.0, 25.0),     # Was $2.80, now ~$22.40
        'per_gpu': (2.5, 3.5)       # Was $0.35/GPU, now ~$2.80/GPU
    },
    'vultr_h100': {
        'total': (15.0, 25.0),      # 8x H100 total
        'per_gpu': (1.8, 3.0)       # Per H100
    },
    'aws_h100': {
        'total': (90.0, 110.0),     # p5.48xlarge with 8x H100
        'per_gpu': (11.0, 14.0)     # AWS premium pricing
    },
    'crusoe_mi300x': {
        'total': (6.0, 10.0),       # 8x MI300X spot
        'per_gpu': (0.8, 1.3)       # Competitive AMD pricing
    },
    'azure_a100': {
        'total': (30.0, 40.0),      # NC24ads_A100_v4
        'per_gpu': (7.5, 10.0)      # 4x A100
    },
    'gcp_a100': {
        'total': (25.0, 35.0),      # a2-highgpu-8g
        'per_gpu': (3.0, 4.5)       # 8x A100
    }
}

def get_expected_price_range(provider, gpu_type, pricing_type='per_gpu'):
    """
    Get expected price range for a provider/GPU combination

    Args:
        provider: Provider name (e.g., 'genesis', 'aws')
        gpu_type: GPU type (e.g., 'B200', 'H100')
        pricing_type: 'per_gpu' or 'total'

    Returns:
        Tuple of (min_price, max_price) or None if not found
    """
    key = f"{provider.lower()}_{gpu_type.lower()}"
    if key in EXPECTED_PRICE_RANGES:
        return EXPECTED_PRICE_RANGES[key].get(pricing_type)

    # Default ranges by GPU type
    default_ranges = {
        'h100': {'per_gpu': (1.5, 15.0), 'total': (12.0, 120.0)},
        'h200': {'per_gpu': (2.0, 18.0), 'total': (16.0, 144.0)},
        'b200': {'per_gpu': (2.0, 20.0), 'total': (16.0, 160.0)},
        'a100': {'per_gpu': (0.8, 10.0), 'total': (6.4, 80.0)},
        'mi300x': {'per_gpu': (0.6, 8.0), 'total': (4.8, 64.0)},
        'rtx4090': {'per_gpu': (0.4, 1.0), 'total': (0.4, 1.0)},
        'rtx3090': {'per_gpu': (0.15, 0.4), 'total': (0.15, 0.4)}
    }

    gpu_key = gpu_type.lower().replace('_', '').replace('-', '')
    for gpu_prefix, ranges in default_ranges.items():
        if gpu_prefix in gpu_key:
            return ranges.get(pricing_type)

    # Ultimate fallback
    return (0.1, 100.0) if pricing_type == 'per_gpu' else (0.8, 800.0)

# ============================================================================
# Mock Collectors for Testing
# ============================================================================

def create_mock_collector(provider, return_data=None):
    """
    Create a mock collector for testing

    Args:
        provider: Provider name
        return_data: Optional data to return from collect_pricing_data()

    Returns:
        Mock collector object
    """
    collector = mock.MagicMock()
    collector.provider = provider
    collector.name = f"{provider}_collector"

    if return_data is None:
        return_data = [
            {
                'provider': provider,
                'instance_type': f'{provider}-gpu-8x',
                'price': 24.00,
                'price_type': 'total_instance',
                'gpu_type': 'H100',
                'gpu_count': 8,
                'pricing_model': 'on_demand',
                'region': 'us-east-1'
            }
        ]

    collector.collect_pricing_data.return_value = return_data
    return collector

# ============================================================================
# Database Testing Helpers
# ============================================================================

def create_test_schema():
    """
    Get SQL for creating test database schema

    Returns:
        String containing CREATE TABLE statements
    """
    return """
        CREATE TABLE IF NOT EXISTS pricing_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            instance_type TEXT,
            alias TEXT,
            region TEXT,
            availability_zone TEXT,
            pricing_model TEXT DEFAULT 'on_demand',
            price REAL NOT NULL,
            price_type TEXT DEFAULT 'total_instance',
            payment_option TEXT,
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
        );

        CREATE INDEX IF NOT EXISTS idx_provider_date ON pricing_history(provider, snapshot_date);
        CREATE INDEX IF NOT EXISTS idx_gpu_type ON pricing_history(gpu_type);
        CREATE INDEX IF NOT EXISTS idx_pricing_model ON pricing_history(pricing_model);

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
        FROM pricing_history;
    """

# ============================================================================
# VCR Testing Helpers
# ============================================================================

def update_cassette_prices(cassette_path, price_updates):
    """
    Update prices in VCR cassette to match current expectations

    Args:
        cassette_path: Path to cassette YAML file
        price_updates: Dict of pattern -> new_price mappings

    Note: This is a placeholder - actual implementation would parse YAML
    """
    # This would parse the YAML and update prices
    # For now, just document what needs updating
    print(f"Cassette {cassette_path} needs price updates:")
    for pattern, new_price in price_updates.items():
        print(f"  {pattern}: ${new_price}")

# ============================================================================
# Test Data Generation
# ============================================================================

def generate_test_pricing_data(provider='test', count=10):
    """
    Generate test pricing data

    Args:
        provider: Provider name
        count: Number of records to generate

    Returns:
        List of pricing records
    """
    import random
    from datetime import datetime, timedelta

    gpu_types = ['H100', 'A100', 'B200', 'MI300X', 'H200']
    pricing_models = ['on_demand', 'spot', 'reserved_1yr']
    regions = ['us-east-1', 'us-west-2', 'eu-central-1', 'ap-southeast-1']

    data = []
    base_date = datetime.now()

    for i in range(count):
        gpu_type = random.choice(gpu_types)
        pricing_model = random.choice(pricing_models)
        region = random.choice(regions)
        gpu_count = random.choice([1, 2, 4, 8])

        # Generate price based on GPU type
        base_prices = {
            'H100': 12.0,
            'H200': 14.0,
            'B200': 16.0,
            'A100': 8.0,
            'MI300X': 6.0
        }

        base_price = base_prices.get(gpu_type, 10.0)

        # Adjust for pricing model
        if pricing_model == 'spot':
            price = base_price * random.uniform(0.4, 0.7)
        elif 'reserved' in pricing_model:
            price = base_price * random.uniform(0.6, 0.8)
        else:
            price = base_price * random.uniform(0.9, 1.1)

        # Total price for instance
        total_price = price * gpu_count

        data.append({
            'provider': provider,
            'instance_type': f'{provider}-{gpu_type.lower()}-{gpu_count}x',
            'region': region,
            'pricing_model': pricing_model,
            'price': total_price,
            'price_type': 'total_instance',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'snapshot_date': (base_date - timedelta(hours=i)).isoformat(),
            'currency': 'USD',
            'price_usd': total_price
        })

    return data

# ============================================================================
# Performance Testing Helpers
# ============================================================================

def assert_performance(func, max_time_seconds=1.0):
    """
    Assert that a function executes within time limit

    Args:
        func: Function to execute
        max_time_seconds: Maximum execution time

    Returns:
        Function result
    """
    import time

    start = time.time()
    result = func()
    elapsed = time.time() - start

    assert elapsed < max_time_seconds, \
           f"Function took {elapsed:.2f}s, expected < {max_time_seconds}s"

    return result

# ============================================================================
# Test Skip Conditions
# ============================================================================

def skip_if_no_database(test_func):
    """Decorator to skip test if database is not available"""
    import unittest
    import sqlite3

    def wrapper(*args, **kwargs):
        try:
            conn = sqlite3.connect(':memory:')
            conn.close()
            return test_func(*args, **kwargs)
        except Exception:
            raise unittest.SkipTest("SQLite not available")

    return wrapper

def skip_if_slow(test_func):
    """Decorator to skip slow tests unless explicitly enabled"""
    import unittest
    import os

    def wrapper(*args, **kwargs):
        if not os.environ.get('RUN_SLOW_TESTS'):
            raise unittest.SkipTest("Slow test skipped (set RUN_SLOW_TESTS=1 to run)")
        return test_func(*args, **kwargs)

    return wrapper

if __name__ == '__main__':
    # Test the helpers
    print("Testing helper functions...")

    # Test price range validation
    assert_price_in_range(10.0, 5.0, 15.0)
    print("✓ Price range validation works")

    # Test competitive pricing
    assert_competitive_pricing(10.0, 8.0, max_ratio=1.5)
    print("✓ Competitive pricing validation works")

    # Test expected ranges
    range_b200 = get_expected_price_range('genesis', 'B200', 'per_gpu')
    print(f"✓ Genesis B200 per-GPU range: ${range_b200[0]:.2f}-${range_b200[1]:.2f}")

    # Test data generation
    test_data = generate_test_pricing_data('test', count=5)
    print(f"✓ Generated {len(test_data)} test records")

    print("\nAll helper functions working correctly!")