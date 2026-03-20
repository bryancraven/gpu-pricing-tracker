#!/usr/bin/env python3
"""
Provider Trust Tier Classification
Defines validation strictness levels based on provider reliability and data maturity

NOTE: For collector status (enabled/disabled, analysis exclusion, last modified),
see config/collector_status.py which is the single source of truth.
"""

from typing import Dict, List, Tuple
from enum import Enum

# Import analysis exclusion list from the collector registry (single source of truth)
from config.collector_status import get_excluded_from_analysis as _get_excluded_from_registry


class ProviderTier(Enum):
    """Provider trust tiers for validation"""
    TIER_1 = "tier_1"  # Major CSPs - trust their data, loose validation
    TIER_2 = "tier_2"  # Established GPU clouds - normal validation
    TIER_3 = "tier_3"  # New/volatile providers - lenient validation until matured


class ProviderTierConfig:
    """Provider tier configuration with validation settings"""

    # Provider classifications
    TIER_1_PROVIDERS = {
        'aws', 'azure', 'gcp', 'oci'
    }

    TIER_2_PROVIDERS = {
        'lambda_labs', 'coreweave', 'runpod', 'paperspace', 'vastai',
        'crusoe', 'vultr', 'digitalocean', 'scaleway', 'ovh',
        'nebius', 'genesis', 'oblivus', 'jarvislabs', 'globalscale',
        'sharonai', 'togetherai', 'cirrascale'  # cirrascale moved from T3, Dec 15 2025
    }

    TIER_3_PROVIDERS = {
        'verda', 'sfcompute', 'primeintellect',
        'hotaisle', 'baseten', 'seeweb', 'ionstream', 'fluidstack',
        'modal', 'hyperbolic', 'voltagepark', 'cudo', 'ibm_cloud',
        'hyperstack', 'tensorwave', 'sesterce'
    }

    # Providers to EXCLUDE from daily analyses due to data quality issues
    # NOTE: This is now sourced from config/collector_status.py (single source of truth)
    # To modify the exclusion list, update collector_status.py and set analysis_status=EXCLUDED
    # Updated: 2025-12-15
    EXCLUDED_FROM_ANALYSIS = _get_excluded_from_registry()

    # Validation thresholds by tier
    TIER_SETTINGS = {
        ProviderTier.TIER_1: {
            'z_score_threshold': 8.0,      # Very lenient - trust T1 data
            'min_samples_required': 10,     # Low barrier
            'price_change_threshold': 200,  # Allow large changes
            'confidence_floor': 0.7,        # High base confidence
            'description': 'Major cloud providers - trusted data, loose validation'
        },
        ProviderTier.TIER_2: {
            'z_score_threshold': 5.0,      # Normal validation
            'min_samples_required': 20,     # Standard barrier
            'price_change_threshold': 100,  # Moderate change tolerance
            'confidence_floor': 0.5,        # Moderate base confidence
            'description': 'Established GPU clouds - standard validation'
        },
        ProviderTier.TIER_3: {
            'z_score_threshold': 7.0,      # Lenient for new providers
            'min_samples_required': 5,      # Very low barrier
            'price_change_threshold': 150,  # Allow volatility
            'confidence_floor': 0.6,        # Good base confidence
            'description': 'New/volatile providers - lenient validation'
        }
    }

    @classmethod
    def get_provider_tier(cls, provider: str) -> ProviderTier:
        """Get the tier for a provider"""
        provider_lower = provider.lower()

        if provider_lower in cls.TIER_1_PROVIDERS:
            return ProviderTier.TIER_1
        elif provider_lower in cls.TIER_2_PROVIDERS:
            return ProviderTier.TIER_2
        else:
            return ProviderTier.TIER_3

    @classmethod
    def get_validation_settings(cls, provider: str) -> Dict:
        """Get validation settings for a provider"""
        tier = cls.get_provider_tier(provider)
        return cls.TIER_SETTINGS[tier]

    @classmethod
    def should_use_lenient_validation(cls, provider: str, pricing_model: str = None) -> bool:
        """
        Determine if lenient validation should be used

        Args:
            provider: Provider name
            pricing_model: Pricing model (optional)

        Returns:
            True if lenient validation should be used
        """
        tier = cls.get_provider_tier(provider)

        # Tier 1 always uses lenient validation (we trust them)
        if tier == ProviderTier.TIER_1:
            return True

        # Tier 3 uses lenient validation (new/volatile)
        if tier == ProviderTier.TIER_3:
            return True

        # Special case: reserved/contract pricing is more stable, use normal validation
        if pricing_model and 'reserved' in pricing_model.lower():
            return False

        return False

    @classmethod
    def get_all_providers_by_tier(cls) -> Dict[ProviderTier, List[str]]:
        """Get all providers organized by tier"""
        return {
            ProviderTier.TIER_1: sorted(list(cls.TIER_1_PROVIDERS)),
            ProviderTier.TIER_2: sorted(list(cls.TIER_2_PROVIDERS)),
            ProviderTier.TIER_3: sorted(list(cls.TIER_3_PROVIDERS))
        }

    @classmethod
    def get_provider_info(cls, provider: str) -> Dict:
        """Get comprehensive info about a provider's tier and settings"""
        tier = cls.get_provider_tier(provider)
        settings = cls.get_validation_settings(provider)

        return {
            'provider': provider,
            'tier': tier.value,
            'tier_name': tier.name,
            'settings': settings,
            'is_trusted': tier == ProviderTier.TIER_1,
            'is_established': tier == ProviderTier.TIER_2,
            'is_new_volatile': tier == ProviderTier.TIER_3
        }


# Convenience functions for direct import
def get_provider_tier(provider: str) -> ProviderTier:
    """Get the tier for a provider"""
    return ProviderTierConfig.get_provider_tier(provider)


def get_validation_settings(provider: str) -> Dict:
    """Get validation settings for a provider"""
    return ProviderTierConfig.get_validation_settings(provider)


def is_tier1_provider(provider: str) -> bool:
    """Check if provider is Tier 1 (major CSP)"""
    return provider.lower() in ProviderTierConfig.TIER_1_PROVIDERS


def is_tier2_provider(provider: str) -> bool:
    """Check if provider is Tier 2 (established GPU cloud)"""
    return provider.lower() in ProviderTierConfig.TIER_2_PROVIDERS


def is_tier3_provider(provider: str) -> bool:
    """Check if provider is Tier 3 (new/volatile)"""
    return provider.lower() in ProviderTierConfig.TIER_3_PROVIDERS


def is_excluded_from_analysis(provider: str) -> bool:
    """Check if provider should be excluded from daily analyses"""
    return provider.lower() in ProviderTierConfig.EXCLUDED_FROM_ANALYSIS


def get_excluded_providers() -> set:
    """Get set of providers excluded from daily analyses"""
    return ProviderTierConfig.EXCLUDED_FROM_ANALYSIS.copy()


def get_analysis_providers() -> set:
    """Get set of all providers INCLUDED in daily analyses (excludes problem providers)"""
    all_providers = (
        ProviderTierConfig.TIER_1_PROVIDERS |
        ProviderTierConfig.TIER_2_PROVIDERS |
        ProviderTierConfig.TIER_3_PROVIDERS
    )
    return all_providers - ProviderTierConfig.EXCLUDED_FROM_ANALYSIS


if __name__ == '__main__':
    # Test and display tier information
    print("=== Provider Tier Classification ===\n")

    tiers = ProviderTierConfig.get_all_providers_by_tier()

    for tier, providers in tiers.items():
        settings = ProviderTierConfig.TIER_SETTINGS[tier]
        print(f"\n{tier.name} ({len(providers)} providers)")
        print(f"  Description: {settings['description']}")
        print(f"  Z-score threshold: {settings['z_score_threshold']}")
        print(f"  Min samples: {settings['min_samples_required']}")
        print(f"  Price change tolerance: {settings['price_change_threshold']}%")
        print(f"  Providers: {', '.join(providers[:5])}{'...' if len(providers) > 5 else ''}")

    # Test specific providers
    print("\n=== Example Provider Info ===")
    for provider in ['aws', 'runpod', 'tensorwave']:
        info = ProviderTierConfig.get_provider_info(provider)
        print(f"\n{provider}:")
        print(f"  Tier: {info['tier_name']}")
        print(f"  Trusted: {info['is_trusted']}")
        print(f"  Z-score: {info['settings']['z_score_threshold']}")

    # Display exclusion list
    print("\n=== Providers EXCLUDED from Daily Analyses ===")
    excluded = get_excluded_providers()
    print(f"Total excluded: {len(excluded)}")
    for p in sorted(excluded):
        print(f"  - {p}")

    print("\n=== Providers INCLUDED in Daily Analyses ===")
    included = get_analysis_providers()
    print(f"Total included: {len(included)}")
    for p in sorted(included):
        tier = get_provider_tier(p)
        print(f"  - {p} ({tier.name})")
