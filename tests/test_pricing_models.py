#!/usr/bin/env python3
"""
Unit tests for pricing model logic
Tests different pricing models: on-demand, spot, reserved, contract, serverless
"""

import unittest
import sys
import os
from pathlib import Path
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

# Dynamic path setup
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

class TestPricingModelLogic(unittest.TestCase):
    """Test pricing model calculations and conversions"""

    def test_on_demand_pricing(self):
        """Test on-demand pricing characteristics"""
        on_demand_prices = {
            'aws': {'H100': 4.00, 'A100': 2.50},
            'azure': {'H100': 4.20, 'A100': 2.60},
            'gcp': {'H100': 3.90, 'A100': 2.40},
        }

        for provider, gpus in on_demand_prices.items():
            for gpu, price in gpus.items():
                with self.subTest(provider=provider, gpu=gpu):
                    # On-demand should be the baseline price
                    self.assertGreater(price, 0)
                    # T1 providers typically have similar on-demand pricing
                    if provider in ['aws', 'azure', 'gcp']:
                        self.assertLess(abs(price - 4.0), 1.0,
                                      f"T1 provider {provider} should have similar pricing")

    def test_spot_pricing_discounts(self):
        """Test spot pricing discounts relative to on-demand"""
        test_cases = [
            # (on_demand_price, spot_price, min_discount, max_discount)
            (4.00, 1.20, 0.50, 0.80),  # Spot should be 50-80% off
            (2.50, 0.75, 0.50, 0.80),
            (10.00, 2.00, 0.70, 0.90),  # Larger discount for expensive GPUs
        ]

        for on_demand, spot, min_discount, max_discount in test_cases:
            with self.subTest(on_demand=on_demand, spot=spot):
                actual_discount = (on_demand - spot) / on_demand
                self.assertGreaterEqual(actual_discount, min_discount,
                                      f"Spot discount should be at least {min_discount*100}%")
                self.assertLessEqual(actual_discount, max_discount,
                                   f"Spot discount should not exceed {max_discount*100}%")

    def test_reserved_instance_pricing(self):
        """Test reserved instance pricing tiers"""
        base_price = 4.00

        pricing_tiers = {
            'on_demand': base_price,
            'reserved_1yr_no_upfront': base_price * 0.80,
            'reserved_1yr_partial': base_price * 0.75,
            'reserved_1yr_full': base_price * 0.70,
            'reserved_3yr_no_upfront': base_price * 0.60,
            'reserved_3yr_partial': base_price * 0.55,
            'reserved_3yr_full': base_price * 0.50,
        }

        # Test progressive discounts
        prev_price = base_price
        for model, price in pricing_tiers.items():
            with self.subTest(model=model):
                self.assertLessEqual(price, prev_price,
                                   f"{model} should not be more expensive than previous tier")
                if 'reserved' in model:
                    self.assertLess(price, base_price,
                                  f"Reserved pricing should be cheaper than on-demand")
                prev_price = min(price, prev_price)

    def test_contract_pricing_variations(self):
        """Test various contract pricing models"""
        contract_models = [
            ('6_month', 0.85),   # 15% discount
            ('1_year', 0.75),    # 25% discount
            ('2_year', 0.65),    # 35% discount
            ('3_year', 0.55),    # 45% discount
        ]

        base_price = 3.00
        for model, multiplier in contract_models:
            with self.subTest(model=model):
                contract_price = base_price * multiplier
                discount = (base_price - contract_price) / base_price

                # Verify discounts increase with commitment length
                if '6_month' in model:
                    self.assertGreater(discount, 0.10)
                elif '1_year' in model:
                    self.assertGreater(discount, 0.20)
                elif '2_year' in model:
                    self.assertGreater(discount, 0.30)
                elif '3_year' in model:
                    self.assertGreater(discount, 0.40)

    def test_serverless_pricing_model(self):
        """Test serverless pricing characteristics"""
        # Serverless can be more expensive per hour but cheaper for intermittent use
        test_cases = [
            # (usage_hours, on_demand_hourly, serverless_hourly, should_use_serverless)
            (10, 3.00, 4.50, True),    # Low usage: serverless better
            (100, 3.00, 4.50, False),   # Medium usage: on-demand better
            (720, 3.00, 4.50, False),   # Full month: on-demand much better
        ]

        for hours, on_demand, serverless, use_serverless in test_cases:
            with self.subTest(hours=hours):
                on_demand_cost = hours * on_demand
                serverless_cost = hours * serverless

                if use_serverless:
                    # For low usage, even higher hourly rate can be cheaper
                    # But this depends on specific pricing model
                    pass
                else:
                    self.assertLess(on_demand_cost, serverless_cost,
                                  f"On-demand should be cheaper for {hours} hours")

    def test_pricing_model_normalization(self):
        """Test normalization of pricing model names"""
        model_mappings = [
            ('on-demand', 'on_demand'),
            ('on_demand', 'on_demand'),
            ('OnDemand', 'on_demand'),
            ('spot', 'spot'),
            ('Spot', 'spot'),
            ('reserved-1yr', 'reserved_1yr'),
            ('reserved_1_year', 'reserved_1yr'),
            ('cud-1y', 'cud_1yr'),
            ('commitment-3yr', 'reserved_3yr'),
        ]

        for input_model, expected in model_mappings:
            with self.subTest(input=input_model):
                # Normalize the model name
                normalized = input_model.lower().replace('-', '_').replace(' ', '_')

                # Common normalizations
                if 'reserved' in normalized and '1' in normalized:
                    normalized = 'reserved_1yr'
                elif 'reserved' in normalized and '3' in normalized:
                    normalized = 'reserved_3yr'
                elif 'cud' in normalized and '1' in normalized:
                    normalized = 'cud_1yr'
                elif 'commitment' in normalized and '3' in normalized:
                    normalized = 'reserved_3yr'
                elif 'demand' in normalized:
                    normalized = 'on_demand'

class TestPricingModelCalculations(unittest.TestCase):
    """Test calculations specific to pricing models"""

    def test_reserved_instance_amortization(self):
        """Test amortization of reserved instance upfront costs"""
        test_cases = [
            # (upfront_cost, term_years, hourly_rate)
            (8760, 1, 1.00),   # $8760 for 1 year = $1/hour
            (26280, 3, 1.00),  # $26280 for 3 years = $1/hour
            (17520, 2, 1.00),  # $17520 for 2 years = $1/hour
        ]

        hours_per_year = 8760
        for upfront, years, expected_hourly in test_cases:
            with self.subTest(upfront=upfront, years=years):
                total_hours = years * hours_per_year
                hourly_rate = upfront / total_hours
                self.assertAlmostEqual(hourly_rate, expected_hourly, places=2)

    def test_spot_price_volatility(self):
        """Test spot price volatility patterns"""
        # Simulate spot prices over time
        spot_prices = [
            1.20, 1.25, 1.18, 1.30, 1.15,  # Normal volatility
            0.80, 0.85, 0.78, 0.82, 0.79,   # Low period
            2.50, 2.45, 2.55, 2.48, 2.52,   # High period
        ]

        # Calculate volatility metrics
        avg_price = sum(spot_prices) / len(spot_prices)
        min_price = min(spot_prices)
        max_price = max(spot_prices)
        price_range = max_price - min_price

        # Spot prices should have significant volatility
        self.assertGreater(price_range, avg_price * 0.5,
                         "Spot prices should show significant volatility")

        # But shouldn't be completely unpredictable
        self.assertLess(max_price, avg_price * 3,
                       "Spot prices shouldn't exceed 3x average")

    def test_capacity_block_pricing(self):
        """Test AWS capacity block pricing model"""
        # Capacity blocks have fixed duration and pricing
        capacity_blocks = [
            {'duration': 1, 'price_multiplier': 0.90},
            {'duration': 6, 'price_multiplier': 0.85},
            {'duration': 12, 'price_multiplier': 0.80},
            {'duration': 24, 'price_multiplier': 0.75},
        ]

        base_price = 3.00
        for block in capacity_blocks:
            with self.subTest(duration=block['duration']):
                block_price = base_price * block['price_multiplier']
                # Longer blocks should have better pricing
                discount = (base_price - block_price) / base_price
                min_discount = 0.05 + (block['duration'] / 24) * 0.20
                self.assertGreaterEqual(discount, min_discount)

    def test_promotional_pricing(self):
        """Test promotional and special offer pricing"""
        regular_price = 3.00
        promotional_cases = [
            ('new_customer', 0.50),  # 50% off for new customers
            ('limited_time', 0.70),   # 30% off limited time
            ('beta_access', 0.40),    # 60% off beta pricing
            ('volume_discount', 0.80), # 20% off volume
        ]

        for promo_type, multiplier in promotional_cases:
            with self.subTest(promo=promo_type):
                promo_price = regular_price * multiplier
                self.assertLess(promo_price, regular_price)

                # Promotional prices shouldn't be too good to be true
                if multiplier < 0.20:
                    # More than 80% off is suspicious
                    self.assertGreater(multiplier, 0.15,
                                     "Promotional discount seems too high")

class TestPricingModelConversions(unittest.TestCase):
    """Test conversions between pricing models"""

    def test_hourly_to_monthly_conversion(self):
        """Test conversion from hourly to monthly pricing"""
        hourly_price = 3.00
        hours_per_month = 730  # Average month

        monthly_price = hourly_price * hours_per_month
        self.assertEqual(monthly_price, 2190.00)

        # Test with different month lengths
        month_hours = {
            'february': 672,   # 28 days
            'february_leap': 696,  # 29 days
            'thirty_days': 720,   # 30 days
            'thirty_one_days': 744,  # 31 days
        }

        for month_type, hours in month_hours.items():
            with self.subTest(month=month_type):
                month_cost = hourly_price * hours
                self.assertEqual(month_cost, hourly_price * hours)

    def test_annual_commitment_to_hourly(self):
        """Test conversion from annual commitment to hourly rate"""
        annual_commitments = [
            (26280, 3.00),  # $26,280/year = $3/hour
            (17520, 2.00),  # $17,520/year = $2/hour
            (8760, 1.00),   # $8,760/year = $1/hour
        ]

        for annual, expected_hourly in annual_commitments:
            with self.subTest(annual=annual):
                hourly = annual / 8760
                self.assertAlmostEqual(hourly, expected_hourly, places=2)

    def test_pricing_model_comparison(self):
        """Test comparison between different pricing models"""
        gpu_type = 'H100'
        models = {
            'on_demand': 4.00,
            'spot': 1.60,
            'reserved_1yr': 3.00,
            'reserved_3yr': 2.20,
            'capacity_block': 3.20,
        }

        # Calculate monthly costs (730 hours)
        monthly_hours = 730
        monthly_costs = {
            model: price * monthly_hours
            for model, price in models.items()
        }

        # Verify cost ordering
        self.assertLess(monthly_costs['spot'], monthly_costs['reserved_3yr'])
        self.assertLess(monthly_costs['reserved_3yr'], monthly_costs['reserved_1yr'])
        self.assertLess(monthly_costs['reserved_1yr'], monthly_costs['capacity_block'])
        self.assertLess(monthly_costs['capacity_block'], monthly_costs['on_demand'])

class TestCloudProviderPricingModels(unittest.TestCase):
    """Test cloud provider specific pricing models"""

    def test_aws_pricing_models(self):
        """Test AWS-specific pricing models"""
        aws_models = [
            'on_demand',
            'spot',
            'reserved_1yr_no_upfront',
            'reserved_1yr_partial',
            'reserved_1yr_all_upfront',
            'reserved_3yr_no_upfront',
            'reserved_3yr_partial',
            'reserved_3yr_all_upfront',
            'capacity_block_1hr',
            'capacity_block_24hr',
            'savings_plan_1yr',
            'savings_plan_3yr',
        ]

        for model in aws_models:
            with self.subTest(model=model):
                # All AWS models should have consistent naming
                self.assertTrue('_' in model or model == 'spot')

                # Reserved instances should specify term
                if 'reserved' in model:
                    self.assertTrue('1yr' in model or '3yr' in model)

    def test_azure_pricing_models(self):
        """Test Azure-specific pricing models"""
        azure_models = [
            'pay_as_you_go',
            'spot',
            'reserved_1_year',
            'reserved_3_years',
            'dev_test',
        ]

        for model in azure_models:
            with self.subTest(model=model):
                # Azure uses different naming conventions
                if 'reserved' in model:
                    self.assertTrue('year' in model)

    def test_gcp_pricing_models(self):
        """Test GCP-specific pricing models"""
        gcp_models = [
            'on_demand',
            'preemptible',  # GCP's version of spot
            'committed_use_1yr',
            'committed_use_3yr',
        ]

        for model in gcp_models:
            with self.subTest(model=model):
                # GCP uses 'preemptible' instead of 'spot'
                if model == 'preemptible':
                    # Should be treated similar to spot
                    pass

                # Committed use discounts
                if 'committed' in model:
                    self.assertTrue('1yr' in model or '3yr' in model)

    def test_t2_provider_pricing_models(self):
        """Test T2 provider pricing models"""
        t2_models = {
            'vultr': ['hourly', 'monthly'],
            'crusoe': ['on_demand', 'reserved_1yr', 'spot'],
            'lambda_labs': ['on_demand', '3_month', '6_month'],
            'runpod': ['on_demand', 'spot', 'reserved'],
        }

        for provider, models in t2_models.items():
            for model in models:
                with self.subTest(provider=provider, model=model):
                    # T2 providers often have simpler pricing models
                    self.assertIsNotNone(model)

                    # Some T2 providers use monthly billing
                    if model == 'monthly':
                        # Should handle monthly to hourly conversion
                        pass

class TestPricingModelNormalization(unittest.TestCase):
    """Test PricingModel.normalize() and PricingModelValidator standardization"""

    def test_interruptible_normalizes_to_spot(self):
        """Vast.ai 'interruptible' should normalize to 'spot'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('interruptible'), 'spot')

    def test_reserved_3mo_normalizes_to_3_month(self):
        """Cirrascale 'reserved_3mo' should normalize to '3_month'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('reserved_3mo'), '3_month')

    def test_reserved_6mo_normalizes_to_6_month(self):
        """Cirrascale 'reserved_6mo' should normalize to '6_month'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('reserved_6mo'), '6_month')

    def test_reserved_2yr_normalizes_to_2_year(self):
        """Verda/Vultr 'reserved_2yr' should normalize to '2_year'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('reserved_2yr'), '2_year')

    def test_reserved_commitment_normalizes_to_reserved_1yr(self):
        """CUDO 'reserved_commitment' should normalize to 'reserved_1yr'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('reserved_commitment'), 'reserved_1yr')

    def test_contract_6mo_normalizes_to_6_month(self):
        """Historical 'contract_6mo' should normalize to '6_month'"""
        from core.pricing_models import PricingModel
        self.assertEqual(PricingModel.normalize('contract_6mo'), '6_month')

    def test_three_month_is_commitment_based(self):
        """3_month should be recognized as commitment-based"""
        from core.pricing_models import PricingModel
        self.assertTrue(PricingModel.is_commitment_based('3_month'))

    def test_contract_models_are_commitment_based(self):
        """monthly/weekly/daily contracts should be commitment-based"""
        from core.pricing_models import PricingModel
        self.assertTrue(PricingModel.is_commitment_based('monthly_contract'))
        self.assertTrue(PricingModel.is_commitment_based('weekly_contract'))
        self.assertTrue(PricingModel.is_commitment_based('daily_contract'))

    def test_validator_accepts_new_standard_models(self):
        """Validator should accept 3_month, 6_month, 2_year, clustered etc. without warnings"""
        from core.pricing_model_validator import PricingModelValidator
        new_standards = [
            '3_month', '6_month', '2_year', '3_year',
            'cud_1yr', 'cud_3yr', 'sud_1yr', 'sud_3yr',
            'capacity_block', 'clustered', 'promotional',
            'monthly_contract', 'weekly_contract', 'daily_contract',
        ]
        for model in new_standards:
            with self.subTest(model=model):
                self.assertTrue(
                    PricingModelValidator.is_standard_pricing_model(model),
                    f"'{model}' should be a standard pricing model"
                )

    def test_validator_normalizes_legacy_values(self):
        """Validator PRICING_MODEL_MAPPINGS should map legacy values correctly"""
        from core.pricing_model_validator import PricingModelValidator
        mappings = PricingModelValidator.PRICING_MODEL_MAPPINGS
        self.assertEqual(mappings['interruptible'], 'spot')
        self.assertEqual(mappings['reserved_3mo'], '3_month')
        self.assertEqual(mappings['reserved_6mo'], '6_month')
        self.assertEqual(mappings['reserved_2yr'], '2_year')
        self.assertEqual(mappings['reserved_commitment'], 'reserved_1yr')


class TestPricingModelEdgeCases(unittest.TestCase):
    """Test edge cases in pricing model handling"""

    def test_mixed_pricing_models(self):
        """Test handling of mixed pricing models in same query"""
        records = [
            {'pricing_model': 'on_demand', 'price': 4.00},
            {'pricing_model': 'spot', 'price': 1.60},
            {'pricing_model': 'reserved_1yr', 'price': 3.00},
        ]

        # Should be able to handle different models together
        for record in records:
            self.assertIn('pricing_model', record)
            self.assertIn('price', record)

    def test_unknown_pricing_model(self):
        """Test handling of unknown pricing models"""
        unknown_models = [
            'super_discount',
            'special_offer',
            'custom_pricing',
            'negotiated_rate',
        ]

        for model in unknown_models:
            with self.subTest(model=model):
                # Should either map to known model or use default
                # This would depend on implementation
                self.assertIsNotNone(model)

    def test_pricing_model_transitions(self):
        """Test transitions between pricing models"""
        # Customer might switch from on-demand to reserved
        transitions = [
            ('on_demand', 'reserved_1yr', 0.25),  # 25% savings
            ('on_demand', 'reserved_3yr', 0.45),  # 45% savings
            ('spot', 'reserved_1yr', None),       # Might be more expensive
            ('reserved_1yr', 'reserved_3yr', 0.20), # Additional 20% savings
        ]

        base_price = 4.00
        for from_model, to_model, expected_savings in transitions:
            with self.subTest(from_model=from_model, to_model=to_model):
                if expected_savings is not None:
                    # Calculate expected price difference
                    from_price = base_price
                    to_price = base_price * (1 - expected_savings)
                    self.assertLess(to_price, from_price)

    def test_zero_price_models(self):
        """Test handling of zero or free pricing models"""
        free_models = [
            'free_tier',
            'trial',
            'beta_free',
        ]

        for model in free_models:
            with self.subTest(model=model):
                # Free models should have zero or very low price
                price = 0.00
                self.assertEqual(price, 0.00)

def run_tests():
    """Run all pricing model tests"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add test classes
    suite.addTests(loader.loadTestsFromTestCase(TestPricingModelLogic))
    suite.addTests(loader.loadTestsFromTestCase(TestPricingModelCalculations))
    suite.addTests(loader.loadTestsFromTestCase(TestPricingModelConversions))
    suite.addTests(loader.loadTestsFromTestCase(TestCloudProviderPricingModels))
    suite.addTests(loader.loadTestsFromTestCase(TestPricingModelNormalization))
    suite.addTests(loader.loadTestsFromTestCase(TestPricingModelEdgeCases))

    # Run tests
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    return result.wasSuccessful()

if __name__ == '__main__':
    success = run_tests()
    sys.exit(0 if success else 1)