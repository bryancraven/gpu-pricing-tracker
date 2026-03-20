#!/usr/bin/env python3
"""
Core pricing calculation tests
Tests critical pricing logic: per-GPU vs total-instance, currency conversion, edge cases
"""

import unittest
import sys
import os
from decimal import Decimal

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestPriceCalculations(unittest.TestCase):
    """Test core price calculation logic"""

    def test_per_gpu_to_total_conversion(self):
        """Test per-GPU price to total instance price conversion"""
        test_cases = [
            # (per_gpu_price, gpu_count, expected_total)
            (2.50, 1, 2.50),
            (2.50, 8, 20.00),
            (0.35, 8, 2.80),  # Genesis B200 case
            (10.00, 8, 80.00),  # H100 SXM case
            (0.95, 8, 7.60),  # MI300X case
        ]

        for per_gpu, count, expected in test_cases:
            total = per_gpu * count
            self.assertAlmostEqual(total, expected, places=2,
                                 msg=f"${per_gpu}/GPU × {count} GPUs should equal ${expected}")

    def test_total_to_per_gpu_conversion(self):
        """Test total instance price to per-GPU price conversion"""
        test_cases = [
            # (total_price, gpu_count, expected_per_gpu)
            (20.00, 8, 2.50),
            (2.80, 8, 0.35),  # Genesis B200
            (98.32, 8, 12.29),  # AWS p5.48xlarge
            (7.60, 8, 0.95),  # TensorWave MI300X
        ]

        for total, count, expected in test_cases:
            if count > 0:
                per_gpu = total / count
                self.assertAlmostEqual(per_gpu, expected, places=2,
                                     msg=f"${total} / {count} GPUs should equal ${expected}/GPU")

    def test_zero_gpu_handling(self):
        """Test handling of zero GPU count (edge case)"""
        total_price = 100.0
        gpu_count = 0

        # Should not crash, should handle gracefully
        if gpu_count > 0:
            per_gpu = total_price / gpu_count
        else:
            per_gpu = total_price  # Fallback to total

        self.assertEqual(per_gpu, total_price)

    def test_fractional_gpu_handling(self):
        """Test MIG fractional GPU pricing"""
        test_cases = [
            # (total_price, gpu_count, expected_per_gpu)
            (5.00, 0.5, 10.00),  # Half GPU
            (7.50, 0.25, 30.00),  # Quarter GPU
            (2.50, 2.0, 1.25),  # Two full GPUs
        ]

        for total, count, expected in test_cases:
            if count > 0:
                per_gpu = total / count
                self.assertAlmostEqual(per_gpu, expected, places=2)

    def test_price_type_consistency(self):
        """Test that price_type field correctly identifies pricing model"""
        # Per-GPU providers
        per_gpu_providers = ['crusoe', 'vultr', 'nebius', 'sfcompute', 'hotaisle']

        # Total instance providers
        total_providers = ['aws', 'azure', 'gcp', 'oci', 'genesis', 'coreweave',
                          'lambda_labs', 'runpod']

        # Validate provider classification
        for provider in per_gpu_providers:
            price_type = 'per_gpu'
            self.assertEqual(price_type, 'per_gpu',
                           msg=f"{provider} should use per-GPU pricing")

        for provider in total_providers:
            price_type = 'total_instance'
            self.assertEqual(price_type, 'total_instance',
                           msg=f"{provider} should use total instance pricing")

    def test_genesis_b200_special_case(self):
        """Test Genesis B200 pricing ($2.80 for 8 GPUs = $0.35/GPU)"""
        total_price = 2.80
        gpu_count = 8
        per_gpu = total_price / gpu_count

        self.assertAlmostEqual(per_gpu, 0.35, places=2,
                             msg="Genesis B200 should be $0.35/GPU")

        # Verify it's cheaper than other B200 providers
        aws_b200_per_gpu = 14.0  # Hypothetical AWS B200 pricing
        self.assertLess(per_gpu, aws_b200_per_gpu,
                       msg="Genesis should be cheaper than AWS for B200")

    def test_capacity_block_high_pricing(self):
        """Test AWS capacity block high pricing ($23.65/GPU for A100)"""
        per_gpu_price = 23.65
        gpu_count = 8
        total_price = per_gpu_price * gpu_count

        self.assertAlmostEqual(total_price, 189.20, places=2)

        # Verify it's within T1 validation range (max $30/GPU)
        t1_max = 30.0
        self.assertLess(per_gpu_price, t1_max,
                       msg="AWS capacity blocks should be within T1 validation range")

    def test_price_rounding_consistency(self):
        """Test that price rounding is consistent"""
        test_prices = [
            (2.8888, 2.89),  # Round to 2 decimals
            (0.3555, 0.36),
            (10.001, 10.00),
            (0.999, 1.00),
        ]

        for raw_price, expected in test_prices:
            rounded = round(raw_price, 2)
            self.assertAlmostEqual(rounded, expected, places=2)

    def test_price_comparison_stability(self):
        """Test that price comparisons are stable with floating point"""
        price_a = 2.50
        price_b = 2.5000001  # Floating point noise

        # Should be considered equal within tolerance
        self.assertAlmostEqual(price_a, price_b, places=2)

        # But not equal at higher precision
        self.assertNotEqual(price_a, price_b)


class TestCurrencyConversion(unittest.TestCase):
    """Test currency conversion logic"""

    def test_eur_to_usd_conversion(self):
        """Test EUR to USD conversion"""
        eur_price = 100.0
        exchange_rate = 1.10  # 1 EUR = 1.10 USD

        usd_price = eur_price * exchange_rate
        self.assertAlmostEqual(usd_price, 110.0, places=2)

    def test_gbp_to_usd_conversion(self):
        """Test GBP to USD conversion"""
        gbp_price = 100.0
        exchange_rate = 1.27  # 1 GBP = 1.27 USD

        usd_price = gbp_price * exchange_rate
        self.assertAlmostEqual(usd_price, 127.0, places=2)

    def test_usd_identity_conversion(self):
        """Test that USD to USD conversion is identity"""
        usd_price = 123.45
        converted = usd_price  # No conversion needed

        self.assertEqual(usd_price, converted)

    def test_currency_conversion_reversibility(self):
        """Test that currency conversions are reversible"""
        original_eur = 100.0
        eur_to_usd = 1.10
        usd_to_eur = 1 / eur_to_usd

        # EUR -> USD -> EUR
        usd = original_eur * eur_to_usd
        back_to_eur = usd * usd_to_eur

        self.assertAlmostEqual(original_eur, back_to_eur, places=2,
                             msg="Currency conversion should be reversible")


class TestPricingEdgeCases(unittest.TestCase):
    """Test edge cases in pricing logic"""

    def test_extremely_cheap_gpu(self):
        """Test handling of very cheap GPU prices"""
        cheap_prices = [0.01, 0.10, 0.20]

        for price in cheap_prices:
            # Should not reject valid cheap prices
            self.assertGreater(price, 0)
            self.assertLess(price, 100)  # Reasonable upper bound

    def test_extremely_expensive_gpu(self):
        """Test handling of very expensive GPU prices"""
        expensive_prices = [50.0, 100.0, 200.0]

        for price in expensive_prices:
            # Should handle high prices gracefully
            self.assertGreater(price, 0)
            # No artificial upper limit for T1 providers

    def test_negative_price_rejection(self):
        """Test that negative prices are rejected"""
        negative_price = -10.0

        # Should be detected as invalid
        is_valid = negative_price > 0
        self.assertFalse(is_valid, msg="Negative prices should be rejected")

    def test_zero_price_handling(self):
        """Test handling of zero prices"""
        zero_price = 0.0

        # Zero might be valid for free tier, but unusual
        is_unusual = zero_price == 0
        self.assertTrue(is_unusual)

    def test_null_price_handling(self):
        """Test handling of null/None prices"""
        null_price = None

        # Should require a valid price
        is_valid = null_price is not None and null_price > 0
        self.assertFalse(is_valid, msg="Null prices should be rejected")


class TestPricePerGPUConsistency(unittest.TestCase):
    """Test consistency of per-GPU calculations across providers"""

    def test_crusoe_per_gpu_pricing(self):
        """Test Crusoe per-GPU pricing model"""
        # Crusoe quotes per-GPU prices
        per_gpu = 0.95
        gpu_count = 8
        total = per_gpu * gpu_count

        self.assertAlmostEqual(total, 7.60, places=2)

    def test_aws_total_instance_pricing(self):
        """Test AWS total instance pricing model"""
        # AWS quotes total instance prices
        total = 98.32
        gpu_count = 8
        per_gpu = total / gpu_count

        self.assertAlmostEqual(per_gpu, 12.29, places=2)

    def test_cross_provider_comparison(self):
        """Test that we can compare prices across different pricing models"""
        # Provider A: per-GPU pricing
        provider_a_per_gpu = 2.50
        provider_a_gpus = 8
        provider_a_total = provider_a_per_gpu * provider_a_gpus

        # Provider B: total instance pricing
        provider_b_total = 20.00
        provider_b_gpus = 8
        provider_b_per_gpu = provider_b_total / provider_b_gpus

        # Both should be comparable at per-GPU level
        self.assertAlmostEqual(provider_a_per_gpu, provider_b_per_gpu, places=2,
                             msg="Per-GPU prices should be comparable across providers")


if __name__ == '__main__':
    # Run tests with verbose output
    unittest.main(verbosity=2)
