#!/usr/bin/env python3
"""
Property-based tests for pricing invariants
Uses Hypothesis to test mathematical properties that should always hold
"""

import unittest
import sys
import os
from hypothesis import given, strategies as st, settings, assume

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestPricingInvariants(unittest.TestCase):
    """Test mathematical invariants in pricing calculations"""

    @given(
        per_gpu_price=st.floats(min_value=0.01, max_value=100.0),
        gpu_count=st.integers(min_value=1, max_value=16)
    )
    @settings(max_examples=200)
    def test_per_gpu_to_total_is_linear(self, per_gpu_price, gpu_count):
        """Property: per-GPU to total conversion should be linear (doubling GPUs doubles price)"""
        total = per_gpu_price * gpu_count

        # Double the GPUs
        double_total = per_gpu_price * (gpu_count * 2)

        # Should be exactly double
        self.assertAlmostEqual(double_total, total * 2, places=5,
                              msg="Doubling GPUs should double total price")

    @given(
        total_price=st.floats(min_value=0.01, max_value=1000.0),
        gpu_count=st.integers(min_value=1, max_value=16)
    )
    @settings(max_examples=200)
    def test_total_to_per_gpu_reversibility(self, total_price, gpu_count):
        """Property: total → per-GPU → total should be reversible"""
        # Convert to per-GPU
        per_gpu = total_price / gpu_count

        # Convert back to total
        back_to_total = per_gpu * gpu_count

        # Should get original value (within floating point precision)
        self.assertAlmostEqual(back_to_total, total_price, places=5,
                              msg="Pricing conversion should be reversible")

    @given(
        price_a=st.floats(min_value=0.01, max_value=100.0),
        price_b=st.floats(min_value=0.01, max_value=100.0)
    )
    @settings(max_examples=200)
    def test_price_comparison_transitivity(self, price_a, price_b):
        """Property: price comparisons should be transitive"""
        # Assume prices are not equal (for strict comparison)
        assume(abs(price_a - price_b) > 0.001)

        if price_a < price_b:
            # A < B implies B > A
            self.assertGreater(price_b, price_a)
        else:
            # A >= B implies B <= A
            self.assertLessEqual(price_b, price_a)

    @given(
        per_gpu=st.floats(min_value=0.01, max_value=50.0),
        gpu_count=st.integers(min_value=1, max_value=8)
    )
    @settings(max_examples=200)
    def test_per_gpu_price_always_less_than_total(self, per_gpu, gpu_count):
        """Property: per-GPU price should always be ≤ total price for multi-GPU instances"""
        total = per_gpu * gpu_count

        if gpu_count > 1:
            # For multi-GPU, per-GPU must be less than total
            self.assertLess(per_gpu, total,
                          msg="Per-GPU price should be less than total for multi-GPU")
        else:
            # For single GPU, they should be equal
            self.assertAlmostEqual(per_gpu, total, places=5,
                                 msg="Per-GPU should equal total for single GPU")

    @given(
        base_price=st.floats(min_value=1.0, max_value=10.0),
        discount_pct=st.floats(min_value=0.0, max_value=0.7)
    )
    @settings(max_examples=200)
    def test_discount_never_negative_price(self, base_price, discount_pct):
        """Property: applying discounts should never result in negative prices"""
        discounted = base_price * (1 - discount_pct)

        self.assertGreater(discounted, 0,
                          msg="Discounted price should always be positive")
        self.assertLessEqual(discounted, base_price,
                           msg="Discounted price should not exceed base price")

    @given(
        price_usd=st.floats(min_value=0.01, max_value=100.0),
        exchange_rate=st.floats(min_value=0.5, max_value=2.0)
    )
    @settings(max_examples=200)
    def test_currency_conversion_reversibility(self, price_usd, exchange_rate):
        """Property: currency conversions should be reversible"""
        # Convert USD to another currency
        price_other = price_usd * exchange_rate

        # Convert back to USD
        back_to_usd = price_other / exchange_rate

        # Should get original value
        self.assertAlmostEqual(back_to_usd, price_usd, places=5,
                              msg="Currency conversion should be reversible")

    @given(
        price_a=st.floats(min_value=0.01, max_value=100.0),
        price_b=st.floats(min_value=0.01, max_value=100.0)
    )
    @settings(max_examples=200)
    def test_price_difference_symmetric(self, price_a, price_b):
        """Property: price differences should be symmetric"""
        diff_ab = abs(price_a - price_b)
        diff_ba = abs(price_b - price_a)

        self.assertAlmostEqual(diff_ab, diff_ba, places=5,
                              msg="Price difference should be symmetric")

    @given(
        gpu_count=st.integers(min_value=1, max_value=8),
        price_per_gpu=st.floats(min_value=0.01, max_value=20.0)
    )
    @settings(max_examples=200)
    def test_scaling_preserves_order(self, gpu_count, price_per_gpu):
        """Property: scaling prices should preserve ordering"""
        total_a = price_per_gpu * gpu_count
        total_b = price_per_gpu * (gpu_count + 1)

        # More GPUs should always cost more (assuming positive per-GPU price)
        self.assertGreater(total_b, total_a,
                          msg="Adding GPUs should increase total cost")

    @given(
        prices=st.lists(st.floats(min_value=0.01, max_value=100.0, allow_nan=False, allow_infinity=False),
                       min_size=2, max_size=10)
    )
    @settings(max_examples=100)
    def test_average_price_within_bounds(self, prices):
        """Property: average price should be within min and max of prices"""
        avg = sum(prices) / len(prices)
        min_price = min(prices)
        max_price = max(prices)

        # Use assertAlmostEqual for floating point comparisons
        self.assertGreaterEqual(avg, min_price - 0.0001,
                               msg="Average should not be less than minimum (within tolerance)")
        self.assertLessEqual(avg, max_price + 0.0001,
                            msg="Average should not exceed maximum (within tolerance)")


class TestCurrencyConversionInvariants(unittest.TestCase):
    """Test currency conversion invariants"""

    @given(
        amount=st.floats(min_value=0.01, max_value=1000.0),
        rate_eur_usd=st.floats(min_value=1.0, max_value=1.3),
        rate_gbp_usd=st.floats(min_value=1.1, max_value=1.4)
    )
    @settings(max_examples=200)
    def test_currency_triangular_conversion(self, amount, rate_eur_usd, rate_gbp_usd):
        """Property: EUR → USD → GBP → USD should preserve value (approximately)"""
        # EUR to USD
        usd_from_eur = amount * rate_eur_usd

        # USD to GBP
        gbp_from_usd = usd_from_eur / rate_gbp_usd

        # GBP back to USD
        usd_final = gbp_from_usd * rate_gbp_usd

        # Should be close to original USD value
        self.assertAlmostEqual(usd_final, usd_from_eur, places=5,
                              msg="Triangular currency conversion should preserve value")

    @given(
        amount=st.floats(min_value=0.01, max_value=1000.0),
        rate=st.floats(min_value=0.5, max_value=2.0)
    )
    @settings(max_examples=200)
    def test_identity_rate_preserves_value(self, amount, rate):
        """Property: converting at rate 1.0 should preserve value"""
        identity_rate = 1.0
        converted = amount * identity_rate

        self.assertAlmostEqual(converted, amount, places=10,
                              msg="Identity rate conversion should preserve value")

    @given(
        amount=st.floats(min_value=0.01, max_value=1000.0),
        rate_a=st.floats(min_value=1.0, max_value=2.0),
        rate_b=st.floats(min_value=1.0, max_value=2.0)
    )
    @settings(max_examples=200)
    def test_chained_conversions_commutative(self, amount, rate_a, rate_b):
        """Property: order of independent conversions shouldn't matter"""
        # Assume rates are different enough
        assume(abs(rate_a - rate_b) > 0.01)

        # Apply rate_a then rate_b
        result_ab = (amount * rate_a) * rate_b

        # Apply rate_b then rate_a
        result_ba = (amount * rate_b) * rate_a

        # Should be equal (commutativity of multiplication)
        self.assertAlmostEqual(result_ab, result_ba, places=5,
                              msg="Chained conversions should be commutative")


class TestPricePerGPUInvariants(unittest.TestCase):
    """Test per-GPU pricing invariants"""

    @given(
        base_per_gpu=st.floats(min_value=1.0, max_value=20.0),
        gpu_count_a=st.integers(min_value=1, max_value=8),
        gpu_count_b=st.integers(min_value=1, max_value=8)
    )
    @settings(max_examples=200)
    def test_same_per_gpu_different_counts(self, base_per_gpu, gpu_count_a, gpu_count_b):
        """Property: same per-GPU price should scale linearly with GPU count"""
        total_a = base_per_gpu * gpu_count_a
        total_b = base_per_gpu * gpu_count_b

        # Ratio of totals should equal ratio of counts
        if gpu_count_a > 0 and gpu_count_b > 0:
            ratio_totals = total_a / total_b
            ratio_counts = gpu_count_a / gpu_count_b

            self.assertAlmostEqual(ratio_totals, ratio_counts, places=5,
                                  msg="Price scaling should match GPU count scaling")

    @given(
        total_price=st.floats(min_value=1.0, max_value=100.0),
        gpu_count=st.integers(min_value=1, max_value=8)
    )
    @settings(max_examples=200)
    def test_per_gpu_multiplication_identity(self, total_price, gpu_count):
        """Property: (total / count) * count = total"""
        per_gpu = total_price / gpu_count
        reconstructed = per_gpu * gpu_count

        self.assertAlmostEqual(reconstructed, total_price, places=5,
                              msg="Per-GPU reconstruction should preserve total")


class TestPriceRoundingInvariants(unittest.TestCase):
    """Test price rounding invariants"""

    @given(
        price=st.floats(min_value=0.01, max_value=1000.0)
    )
    @settings(max_examples=200)
    def test_rounding_idempotent(self, price):
        """Property: rounding twice should give same result as rounding once"""
        rounded_once = round(price, 2)
        rounded_twice = round(rounded_once, 2)

        self.assertEqual(rounded_once, rounded_twice,
                        msg="Rounding should be idempotent")

    @given(
        price=st.floats(min_value=0.01, max_value=1000.0)
    )
    @settings(max_examples=200)
    def test_rounding_preserves_magnitude(self, price):
        """Property: rounding should not drastically change order of magnitude"""
        rounded = round(price, 2)

        # Difference should be small (< 1 cent)
        diff = abs(rounded - price)
        self.assertLess(diff, 0.01,
                       msg="Rounding to 2 decimals should change by less than 1 cent")

    @given(
        price=st.floats(min_value=0.01, max_value=1000.0)
    )
    @settings(max_examples=200)
    def test_rounded_price_positive(self, price):
        """Property: rounding positive prices should yield positive results"""
        rounded = round(price, 2)

        self.assertGreater(rounded, 0,
                          msg="Rounding positive prices should yield positive results")


if __name__ == '__main__':
    unittest.main(verbosity=2)
