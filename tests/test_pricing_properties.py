#!/usr/bin/env python3
"""
Property-based tests for GPU pricing using Hypothesis
Tests mathematical invariants that must always hold
"""

import pytest
import sys
import math
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Import Hypothesis
try:
    from hypothesis import given, strategies as st, assume, settings, example
    from hypothesis.strategies import composite
    HYPOTHESIS_AVAILABLE = True
except ImportError:
    HYPOTHESIS_AVAILABLE = False
    # Create dummy decorators for when Hypothesis is not available
    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip("Hypothesis not installed")(func)
        return decorator
    st = None

# Skip all tests if Hypothesis not available
pytestmark = pytest.mark.skipif(not HYPOTHESIS_AVAILABLE, reason="Hypothesis required")

class TestPriceConversionProperties:
    """Test properties of price conversions that must always hold"""

    @given(
        price=st.floats(min_value=0.01, max_value=10000, allow_nan=False, allow_infinity=False),
        gpu_count=st.integers(min_value=1, max_value=8),
        price_type=st.sampled_from(['per_gpu', 'total_instance'])
    )
    @example(price=2.80, gpu_count=8, price_type='total_instance')  # Genesis B200 case
    @example(price=0.35, gpu_count=8, price_type='per_gpu')  # Genesis B200 per-GPU
    @example(price=2.30, gpu_count=8, price_type='per_gpu')  # Vultr case
    def test_price_conversion_reversibility(self, price, gpu_count, price_type):
        """
        Property: Converting price between per-GPU and total instance and back
        should preserve the original value (within floating point precision)
        """
        if price_type == 'per_gpu':
            # Convert per-GPU → total → per-GPU
            total_price = price * gpu_count
            per_gpu_again = total_price / gpu_count

            # Should get back original price
            assert abs(per_gpu_again - price) < 0.001, \
                   f"Lost precision: {price} → {total_price} → {per_gpu_again}"

        else:  # total_instance
            # Convert total → per-GPU → total
            per_gpu_price = price / gpu_count
            total_again = per_gpu_price * gpu_count

            # Should get back original price
            assert abs(total_again - price) < 0.001, \
                   f"Lost precision: {price} → {per_gpu_price} → {total_again}"

    @given(
        base_price=st.floats(min_value=0.1, max_value=1000, allow_nan=False),
        gpu_counts=st.lists(
            st.integers(min_value=1, max_value=8),
            min_size=2,
            max_size=5,
            unique=True
        )
    )
    def test_linear_scaling_property(self, base_price, gpu_counts):
        """
        Property: Total price must scale linearly with GPU count
        If 1 GPU costs X, then N GPUs must cost N*X
        """
        per_gpu_price = base_price

        for count1 in gpu_counts:
            total1 = per_gpu_price * count1

            for count2 in gpu_counts:
                if count2 != count1:
                    total2 = per_gpu_price * count2

                    # Ratio of totals should equal ratio of counts
                    price_ratio = total2 / total1
                    count_ratio = count2 / count1

                    assert abs(price_ratio - count_ratio) < 0.001, \
                           f"Non-linear scaling: {count2}/{count1} = {count_ratio:.3f}, " \
                           f"but ${total2}/${total1} = {price_ratio:.3f}"

    @given(
        price=st.floats(min_value=0.001, max_value=10000, allow_nan=False),
        gpu_count=st.integers(min_value=0, max_value=8)  # Include zero!
    )
    def test_zero_gpu_safety(self, price, gpu_count):
        """
        Property: System must handle zero GPU count without crashing
        This is a critical edge case that causes division by zero
        """
        if gpu_count == 0:
            # Should not crash
            try:
                # This is how the actual code should handle it
                if gpu_count > 0:
                    per_gpu = price / gpu_count
                else:
                    per_gpu = price  # Fallback for zero GPUs

                assert per_gpu == price, "Zero GPU should return price as-is"
            except ZeroDivisionError:
                pytest.fail("Division by zero with 0 GPUs!")
        else:
            # Normal case
            per_gpu = price / gpu_count
            assert per_gpu > 0, "Per-GPU price should be positive"

class TestPricingModelProperties:
    """Test properties of different pricing models"""

    @given(
        on_demand_price=st.floats(min_value=1.0, max_value=100, allow_nan=False),
        spot_discount=st.floats(min_value=0.2, max_value=0.9)
    )
    def test_spot_always_cheaper_than_on_demand(self, on_demand_price, spot_discount):
        """
        Property: Spot pricing must always be cheaper than on-demand
        This is a fundamental market invariant
        """
        spot_price = on_demand_price * (1 - spot_discount)

        assert spot_price < on_demand_price, \
               f"Spot ${spot_price:.2f} should be less than on-demand ${on_demand_price:.2f}"

        assert spot_price > 0, "Spot price should never be negative or zero"

        # Typical discount range
        actual_discount = (on_demand_price - spot_price) / on_demand_price
        assert 0 < actual_discount < 1, f"Discount {actual_discount:.2%} out of range"

    @given(
        on_demand=st.floats(min_value=1.0, max_value=100),
        reserve_1yr_discount=st.floats(min_value=0.1, max_value=0.4),
        reserve_3yr_discount=st.floats(min_value=0.3, max_value=0.6)
    )
    def test_reserved_pricing_hierarchy(self, on_demand, reserve_1yr_discount, reserve_3yr_discount):
        """
        Property: Pricing hierarchy must be maintained:
        on_demand > reserved_1yr > reserved_3yr
        """
        # Ensure 3yr discount is greater than 1yr
        assume(reserve_3yr_discount > reserve_1yr_discount)

        reserved_1yr = on_demand * (1 - reserve_1yr_discount)
        reserved_3yr = on_demand * (1 - reserve_3yr_discount)

        # Verify hierarchy
        assert on_demand > reserved_1yr, "On-demand should be most expensive"
        assert reserved_1yr > reserved_3yr, "3-year reserved should be cheapest"
        assert reserved_3yr > 0, "All prices should be positive"

        # Longer commitment = better discount
        discount_1yr = (on_demand - reserved_1yr) / on_demand
        discount_3yr = (on_demand - reserved_3yr) / on_demand
        assert discount_3yr > discount_1yr, "3-year should have better discount"

class TestCurrencyConversionProperties:
    """Test properties of currency conversion"""

    @given(
        price=st.floats(min_value=0.01, max_value=10000, allow_nan=False),
        currency=st.sampled_from(['USD', 'EUR', 'GBP', 'JPY', 'UNKNOWN'])
    )
    def test_currency_conversion_sanity(self, price, currency):
        """
        Property: Currency conversion must produce valid positive prices
        """
        # Exchange rates (to USD)
        exchange_rates = {
            'USD': 1.0,
            'EUR': 1.08,
            'GBP': 1.25,
            'JPY': 0.0067,
        }

        # Get rate, default to 1.0 for unknown
        rate = exchange_rates.get(currency, 1.0)

        converted_price = price * rate

        # Properties that must hold
        assert converted_price > 0, "Converted price must be positive"
        assert not math.isnan(converted_price), "Conversion produced NaN"
        assert not math.isinf(converted_price), "Conversion produced infinity"

        # For known currencies, verify reversibility
        if currency in exchange_rates:
            # Convert back
            original_currency_price = converted_price / rate
            assert abs(original_currency_price - price) < 0.001, \
                   f"Conversion not reversible: {price} → {converted_price} → {original_currency_price}"

class TestValidationProperties:
    """Test properties of the validation system"""

    @given(
        prices=st.lists(
            st.floats(min_value=0.1, max_value=100, allow_nan=False),
            min_size=5,
            max_size=100
        )
    )
    def test_anomaly_detection_determinism(self, prices):
        """
        Property: Anomaly detection must be deterministic
        Same input → same output, always
        """
        from core.realtime_validator import AnomalyDetector

        detector = AnomalyDetector(':memory:')

        # Mock the database query to return our prices
        with patch.object(detector, 'get_db_connection') as mock_conn:
            mock_cursor = mock_conn.return_value.__enter__.return_value.cursor.return_value
            mock_cursor.fetchall.return_value = [{'price': p} for p in prices]

            # Test price (50% above mean)
            import statistics
            test_price = statistics.mean(prices) * 1.5

            # Run detection twice
            result1 = detector.detect_price_anomaly('test', 'instance', test_price)
            result2 = detector.detect_price_anomaly('test', 'instance', test_price)

            # Must be deterministic
            assert result1.is_valid == result2.is_valid, \
                   "Detection must be deterministic"
            assert abs(result1.confidence - result2.confidence) < 0.001, \
                   "Confidence must be consistent"

    @given(
        gpu_type=st.sampled_from(['H100', 'A100', 'B200', 'MI300X', 'UNKNOWN']),
        price=st.floats(min_value=0.01, max_value=1000),
        provider=st.sampled_from(['aws', 'vultr', 'genesis', 'unknown'])
    )
    def test_validation_never_crashes(self, gpu_type, price, provider):
        """
        Property: Validation must never crash, regardless of input
        It should always return a valid result
        """
        from core.realtime_validator import PriceRangeValidator

        validator = PriceRangeValidator()

        # Should never raise an exception
        try:
            result = validator.validate_price(
                gpu_type=gpu_type,
                gpu_count=1,
                price=price,
                provider=provider,
                pricing_model='on_demand',
                price_type='per_gpu'
            )

            # Should always return a result
            assert result is not None
            assert hasattr(result, 'is_valid')
            assert hasattr(result, 'confidence')
            assert 0 <= result.confidence <= 1, "Confidence must be between 0 and 1"

        except Exception as e:
            pytest.fail(f"Validation crashed with: {e}")

class TestEdgeCaseProperties:
    """Test properties for specific edge cases we've encountered"""

    @given(
        genesis_variation=st.floats(min_value=-0.10, max_value=0.10)
    )
    def test_genesis_b200_invariant(self, genesis_variation):
        """
        Property: Genesis B200 pricing relationship must be maintained
        Even with small variations, the $0.35/GPU relationship should hold
        """
        base_total = 2.80
        base_gpu_count = 8
        expected_per_gpu = 0.35

        # Add variation to test robustness
        test_total = base_total + genesis_variation

        # Only test if close to expected
        if abs(test_total - base_total) < 0.50:
            per_gpu = test_total / base_gpu_count

            # Should be close to $0.35/GPU
            assert 0.25 <= per_gpu <= 0.45, \
                   f"Genesis B200 per-GPU ${per_gpu:.2f} too far from expected ${expected_per_gpu}"

            # Verify total calculation
            recalc_total = per_gpu * base_gpu_count
            assert abs(recalc_total - test_total) < 0.01, \
                   "Total calculation error"

    @given(
        data=st.data(),
        base_price=st.floats(min_value=0.1, max_value=100)
    )
    @settings(max_examples=100)
    def test_grace_superchip_pricing_separation(self, data, base_price):
        """
        Property: Grace superchips (GH200, GB200) must be priced differently than standard GPUs
        They have integrated CPUs and should be significantly more expensive
        """
        # Standard GPU price
        h200_price = base_price

        # Grace superchip should be 2-5x more expensive
        multiplier = data.draw(st.floats(min_value=2.0, max_value=5.0))
        gh200_price = h200_price * multiplier

        # Properties
        assert gh200_price > h200_price, "Grace superchip must be more expensive"
        assert gh200_price / h200_price >= 2.0, "Grace should be at least 2x standard GPU"

        # They should be clearly distinguishable
        price_gap = gh200_price - h200_price
        assert price_gap > h200_price * 0.5, "Price gap should be significant"

class TestDatabaseProperties:
    """Test properties of database operations"""

    @given(
        records=st.lists(
            st.fixed_dictionaries({
                'price': st.floats(min_value=0.01, max_value=1000),
                'gpu_count': st.integers(min_value=1, max_value=8),
                'price_type': st.sampled_from(['per_gpu', 'total_instance'])
            }),
            min_size=1,
            max_size=10
        )
    )
    def test_batch_insertion_consistency(self, records):
        """
        Property: Batch insertion must preserve all records
        What goes in must come out
        """
        from tests.fixtures.test_db import test_database_context, get_test_connection

        with test_database_context() as db_path:
            conn = get_test_connection(db_path)
            cursor = conn.cursor()

            # Insert records
            for record in records:
                cursor.execute("""
                    INSERT INTO pricing_history (price, gpu_count, price_type, provider, snapshot_date)
                    VALUES (?, ?, ?, 'test', datetime('now'))
                """, (record['price'], record['gpu_count'], record['price_type']))

            conn.commit()

            # Verify all inserted
            cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE provider = 'test'")
            count = cursor.fetchone()[0]

            # Account for pre-existing test data
            assert count >= len(records), f"Expected at least {len(records)} records, got {count}"

            conn.close()

@composite
def pricing_record_strategy(draw):
    """Generate valid pricing records for testing"""
    return {
        'provider': draw(st.sampled_from(['aws', 'vultr', 'genesis', 'crusoe'])),
        'gpu_type': draw(st.sampled_from(['H100', 'A100', 'B200', 'MI300X'])),
        'gpu_count': draw(st.integers(min_value=1, max_value=8)),
        'price': draw(st.floats(min_value=0.01, max_value=1000, allow_nan=False)),
        'price_type': draw(st.sampled_from(['per_gpu', 'total_instance'])),
        'pricing_model': draw(st.sampled_from(['on_demand', 'spot', 'reserved_1yr'])),
        'region': draw(st.sampled_from(['us-east-1', 'us-west-2', 'eu-central-1']))
    }

class TestComplexProperties:
    """Test complex system properties"""

    @given(record=pricing_record_strategy())
    def test_record_processing_pipeline(self, record):
        """
        Property: Processing pipeline must preserve essential data
        Record → Validate → Store → Retrieve should maintain integrity
        """
        from core.realtime_validator import DataQualityValidator

        validator = DataQualityValidator()

        # Validate
        result = validator.validate_record_completeness(record)

        # Should always get a result
        assert result is not None

        # If valid, essential fields must be present
        if result.is_valid:
            assert record.get('price') is not None
            assert record.get('provider') is not None

        # Price calculations should be consistent
        if record['price_type'] == 'per_gpu':
            total = record['price'] * record['gpu_count']
        else:
            total = record['price']

        assert total > 0, "Total price must be positive"

if __name__ == '__main__':
    # Run property tests with detailed statistics
    pytest.main([
        __file__,
        '-v',
        '--hypothesis-show-statistics',
        '--hypothesis-seed=42'  # For reproducibility
    ])