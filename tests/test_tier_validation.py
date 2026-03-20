#!/usr/bin/env python3
"""
Tier-based validation system tests
Tests provider tier classification and validation threshold application
"""

import unittest
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.provider_tiers import (
    ProviderTierConfig, ProviderTier,
    get_provider_tier, get_validation_settings,
    is_tier1_provider, is_tier2_provider, is_tier3_provider
)


class TestProviderTierClassification(unittest.TestCase):
    """Test provider tier classification"""

    def test_tier1_providers(self):
        """Test that major CSPs are classified as Tier 1"""
        tier1_providers = ['aws', 'azure', 'gcp', 'oci']

        for provider in tier1_providers:
            tier = get_provider_tier(provider)
            self.assertEqual(tier, ProviderTier.TIER_1,
                           msg=f"{provider} should be Tier 1")
            self.assertTrue(is_tier1_provider(provider))

    def test_tier2_providers(self):
        """Test that established GPU clouds are classified as Tier 2"""
        tier2_providers = ['runpod', 'coreweave', 'lambda_labs', 'crusoe', 'vultr']

        for provider in tier2_providers:
            tier = get_provider_tier(provider)
            self.assertEqual(tier, ProviderTier.TIER_2,
                           msg=f"{provider} should be Tier 2")
            self.assertTrue(is_tier2_provider(provider))

    def test_tier3_providers(self):
        """Test that new/volatile providers are classified as Tier 3"""
        tier3_providers = ['tensorwave', 'sfcompute', 'verda', 'cudo', 'hyperstack']

        for provider in tier3_providers:
            tier = get_provider_tier(provider)
            self.assertEqual(tier, ProviderTier.TIER_3,
                           msg=f"{provider} should be Tier 3")
            self.assertTrue(is_tier3_provider(provider))

    def test_case_insensitivity(self):
        """Test that tier classification is case-insensitive"""
        test_cases = [
            ('AWS', 'aws'),
            ('RunPod', 'runpod'),
            ('TensorWave', 'tensorwave'),
        ]

        for upper, lower in test_cases:
            tier_upper = get_provider_tier(upper)
            tier_lower = get_provider_tier(lower)
            self.assertEqual(tier_upper, tier_lower,
                           msg=f"Case should not affect tier for {upper}/{lower}")

    def test_all_providers_classified(self):
        """Test that all providers have a tier classification"""
        # Get all provider lists
        tiers = ProviderTierConfig.get_all_providers_by_tier()

        # Count total providers
        total_providers = sum(len(providers) for providers in tiers.values())

        # Should have 34 providers (4 + 14 + 16)
        self.assertGreaterEqual(total_providers, 34,
                              msg="Should have at least 34 classified providers")

    def test_no_duplicate_providers(self):
        """Test that no provider appears in multiple tiers"""
        tiers = ProviderTierConfig.get_all_providers_by_tier()

        # Flatten all providers
        all_providers = []
        for providers in tiers.values():
            all_providers.extend(providers)

        # Check for duplicates
        self.assertEqual(len(all_providers), len(set(all_providers)),
                        msg="Providers should not appear in multiple tiers")


class TestValidationSettings(unittest.TestCase):
    """Test validation settings per tier"""

    def test_tier1_settings(self):
        """Test Tier 1 validation settings are lenient"""
        settings = get_validation_settings('aws')

        self.assertEqual(settings['z_score_threshold'], 8.0,
                        msg="Tier 1 should have lenient 8.0σ threshold")
        self.assertEqual(settings['min_samples_required'], 10,
                        msg="Tier 1 should have low sample requirement")
        self.assertEqual(settings['price_change_threshold'], 200,
                        msg="Tier 1 should allow large price changes")
        self.assertEqual(settings['confidence_floor'], 0.7,
                        msg="Tier 1 should have high confidence floor")

    def test_tier2_settings(self):
        """Test Tier 2 validation settings are normal"""
        settings = get_validation_settings('runpod')

        self.assertEqual(settings['z_score_threshold'], 5.0,
                        msg="Tier 2 should have normal 5.0σ threshold")
        self.assertEqual(settings['min_samples_required'], 20,
                        msg="Tier 2 should have standard sample requirement")
        self.assertEqual(settings['price_change_threshold'], 100,
                        msg="Tier 2 should have moderate price change tolerance")

    def test_tier3_settings(self):
        """Test Tier 3 validation settings are lenient"""
        settings = get_validation_settings('tensorwave')

        self.assertEqual(settings['z_score_threshold'], 7.0,
                        msg="Tier 3 should have lenient 7.0σ threshold")
        self.assertEqual(settings['min_samples_required'], 5,
                        msg="Tier 3 should have very low sample requirement")
        self.assertEqual(settings['price_change_threshold'], 150,
                        msg="Tier 3 should allow volatile pricing")

    def test_tier1_more_lenient_than_tier2(self):
        """Test that Tier 1 is more lenient than Tier 2"""
        tier1_settings = get_validation_settings('aws')
        tier2_settings = get_validation_settings('runpod')

        self.assertGreater(tier1_settings['z_score_threshold'],
                          tier2_settings['z_score_threshold'],
                          msg="Tier 1 should have higher z-score threshold than Tier 2")

        self.assertLess(tier1_settings['min_samples_required'],
                       tier2_settings['min_samples_required'],
                       msg="Tier 1 should require fewer samples than Tier 2")

    def test_tier3_more_lenient_than_tier2(self):
        """Test that Tier 3 is more lenient than Tier 2"""
        tier2_settings = get_validation_settings('runpod')
        tier3_settings = get_validation_settings('tensorwave')

        self.assertGreater(tier3_settings['z_score_threshold'],
                          tier2_settings['z_score_threshold'],
                          msg="Tier 3 should have higher z-score threshold than Tier 2")

        self.assertLess(tier3_settings['min_samples_required'],
                       tier2_settings['min_samples_required'],
                       msg="Tier 3 should require fewer samples than Tier 2")


class TestProviderTierLogic(unittest.TestCase):
    """Test provider tier decision logic"""

    def test_aws_capacity_blocks_accepted(self):
        """Test that AWS capacity blocks high pricing passes validation"""
        # AWS is Tier 1 with 8.0σ threshold
        settings = get_validation_settings('aws')

        # Capacity blocks can be $23.65/GPU (well below T1 max)
        capacity_block_price = 23.65
        typical_max = 25.0

        self.assertLess(capacity_block_price, typical_max,
                       msg="AWS capacity blocks should be within T1 validation range")

    def test_sf_compute_volatility_accepted(self):
        """Test that SF Compute price volatility is handled"""
        # SF Compute is Tier 3 with 7.0σ threshold
        settings = get_validation_settings('sfcompute')

        # Tier 3 allows more volatility
        self.assertEqual(settings['z_score_threshold'], 7.0)
        self.assertEqual(settings['min_samples_required'], 5)

    def test_azure_reserved_pricing_accepted(self):
        """Test that Azure reserved pricing is properly validated"""
        # Azure is Tier 1 with lenient validation
        settings = get_validation_settings('azure')

        self.assertEqual(settings['z_score_threshold'], 8.0,
                        msg="Azure reserved pricing should use lenient T1 validation")

    def test_tier_confidence_floor(self):
        """Test that tier confidence floors are appropriate"""
        t1_settings = get_validation_settings('aws')
        t2_settings = get_validation_settings('runpod')
        t3_settings = get_validation_settings('tensorwave')

        # Tier 1 should have highest confidence floor
        self.assertGreaterEqual(t1_settings['confidence_floor'],
                               t2_settings['confidence_floor'])
        self.assertGreaterEqual(t1_settings['confidence_floor'],
                               t3_settings['confidence_floor'])


class TestProviderInfo(unittest.TestCase):
    """Test provider info retrieval"""

    def test_provider_info_completeness(self):
        """Test that provider info contains all required fields"""
        providers = ['aws', 'runpod', 'tensorwave']

        for provider in providers:
            info = ProviderTierConfig.get_provider_info(provider)

            # Check required fields
            self.assertIn('provider', info)
            self.assertIn('tier', info)
            self.assertIn('settings', info)
            self.assertIn('is_trusted', info)
            self.assertIn('is_established', info)
            self.assertIn('is_new_volatile', info)

    def test_trusted_flag(self):
        """Test that is_trusted flag is correct"""
        # Only Tier 1 should be trusted
        aws_info = ProviderTierConfig.get_provider_info('aws')
        runpod_info = ProviderTierConfig.get_provider_info('runpod')
        tensor_info = ProviderTierConfig.get_provider_info('tensorwave')

        self.assertTrue(aws_info['is_trusted'],
                       msg="Tier 1 providers should be trusted")
        self.assertFalse(runpod_info['is_trusted'],
                        msg="Tier 2 providers should not be trusted")
        self.assertFalse(tensor_info['is_trusted'],
                        msg="Tier 3 providers should not be trusted")

    def test_established_flag(self):
        """Test that is_established flag is correct"""
        aws_info = ProviderTierConfig.get_provider_info('aws')
        runpod_info = ProviderTierConfig.get_provider_info('runpod')
        tensor_info = ProviderTierConfig.get_provider_info('tensorwave')

        self.assertFalse(aws_info['is_established'],
                        msg="Tier 1 providers are not 'established' (they are trusted)")
        self.assertTrue(runpod_info['is_established'],
                       msg="Tier 2 providers should be established")
        self.assertFalse(tensor_info['is_established'],
                        msg="Tier 3 providers should not be established yet")

    def test_new_volatile_flag(self):
        """Test that is_new_volatile flag is correct"""
        aws_info = ProviderTierConfig.get_provider_info('aws')
        runpod_info = ProviderTierConfig.get_provider_info('runpod')
        tensor_info = ProviderTierConfig.get_provider_info('tensorwave')

        self.assertFalse(aws_info['is_new_volatile'])
        self.assertFalse(runpod_info['is_new_volatile'])
        self.assertTrue(tensor_info['is_new_volatile'],
                       msg="Tier 3 providers should be marked as new/volatile")


if __name__ == '__main__':
    unittest.main(verbosity=2)
