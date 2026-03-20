#!/usr/bin/env python3
"""
Provider Registry - Single Source of Truth
Centralizes all provider metadata, configuration, and classification
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum


class CollectorType(Enum):
    """Type of collector implementation"""
    API = "api"              # REST API with JSON responses
    WEB_SCRAPING = "scraping"  # HTML scraping
    HYBRID = "hybrid"        # Mix of API and scraping
    PLAYWRIGHT = "playwright"  # JavaScript rendering required


class PricingType(Enum):
    """How provider quotes prices"""
    PER_GPU = "per_gpu"           # Price is per GPU (multiply by count)
    TOTAL_INSTANCE = "total_instance"  # Price is for entire instance


@dataclass
class ProviderMetadata:
    """Complete metadata for a GPU pricing provider"""

    # Basic Information
    name: str                    # Internal name (lowercase, e.g., 'aws')
    display_name: str            # Public display name (e.g., 'Amazon Web Services')
    collector_type: CollectorType
    pricing_type: PricingType

    # URLs
    base_url: str
    pricing_url: Optional[str] = None
    api_url: Optional[str] = None
    docs_url: Optional[str] = None

    # Collection Configuration
    rate_limit_per_hour: int = 100
    timeout_seconds: int = 30
    retry_attempts: int = 3
    delay_between_requests: float = 0.5  # seconds

    # Regions
    regions: List[str] = field(default_factory=list)
    default_region: Optional[str] = None

    # GPU Support
    supports_nvidia: bool = True
    supports_amd: bool = False
    supports_intel: bool = False

    # Features
    supports_spot_pricing: bool = False
    supports_reserved_pricing: bool = False
    supports_contract_pricing: bool = False
    supports_per_second_billing: bool = False

    # Status
    is_active: bool = True
    last_successful_collection: Optional[str] = None
    consecutive_failures: int = 0

    # Notes
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            'name': self.name,
            'display_name': self.display_name,
            'collector_type': self.collector_type.value,
            'pricing_type': self.pricing_type.value,
            'base_url': self.base_url,
            'pricing_url': self.pricing_url,
            'regions': self.regions,
            'supports_nvidia': self.supports_nvidia,
            'supports_amd': self.supports_amd,
            'is_active': self.is_active,
        }


class ProviderRegistry:
    """Central registry of all GPU pricing providers"""

    # Registry of all providers
    PROVIDERS: Dict[str, ProviderMetadata] = {}

    @classmethod
    def register(cls, provider: ProviderMetadata):
        """Register a provider"""
        cls.PROVIDERS[provider.name] = provider

    @classmethod
    def get(cls, name: str) -> Optional[ProviderMetadata]:
        """Get provider by name"""
        return cls.PROVIDERS.get(name.lower())

    @classmethod
    def get_all(cls) -> Dict[str, ProviderMetadata]:
        """Get all registered providers"""
        return cls.PROVIDERS.copy()

    @classmethod
    def get_active(cls) -> Dict[str, ProviderMetadata]:
        """Get only active providers"""
        return {name: p for name, p in cls.PROVIDERS.items() if p.is_active}

    @classmethod
    def get_by_type(cls, collector_type: CollectorType) -> Dict[str, ProviderMetadata]:
        """Get providers by collector type"""
        return {name: p for name, p in cls.PROVIDERS.items() if p.collector_type == collector_type}


# ============================================================================
# TIER 1 PROVIDERS - Major Cloud Service Providers
# ============================================================================

ProviderRegistry.register(ProviderMetadata(
    name="aws",
    display_name="Amazon Web Services",
    collector_type=CollectorType.API,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://aws.amazon.com",
    pricing_url="https://pricing.us-east-1.amazonaws.com",
    api_url="https://pricing.us-east-1.amazonaws.com",
    rate_limit_per_hour=1000,
    regions=['us-east-1', 'us-west-2', 'eu-west-1', 'ap-southeast-1'],
    supports_spot_pricing=True,
    supports_reserved_pricing=True,
    notes="T1 CSP - Most comprehensive GPU instance coverage"
))

ProviderRegistry.register(ProviderMetadata(
    name="azure",
    display_name="Microsoft Azure",
    collector_type=CollectorType.API,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://azure.microsoft.com",
    pricing_url="https://prices.azure.com/api/retail/prices",
    api_url="https://prices.azure.com/api/retail/prices",
    rate_limit_per_hour=1000,
    regions=['eastus', 'westus2', 'northeurope', 'southeastasia'],
    supports_spot_pricing=True,
    supports_reserved_pricing=True,
    notes="T1 CSP - ND-series GPU instances"
))

ProviderRegistry.register(ProviderMetadata(
    name="gcp",
    display_name="Google Cloud Platform",
    collector_type=CollectorType.API,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://cloud.google.com",
    pricing_url="https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus",
    api_url="https://cloudbilling.googleapis.com/v1",
    rate_limit_per_hour=1000,
    regions=['us-central1', 'us-east4', 'europe-west4', 'asia-southeast1'],
    supports_spot_pricing=True,
    supports_contract_pricing=True,
    notes="T1 CSP - A3 GPU instances with custom TPUs"
))

ProviderRegistry.register(ProviderMetadata(
    name="oci",
    display_name="Oracle Cloud Infrastructure",
    collector_type=CollectorType.PLAYWRIGHT,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.oracle.com",
    pricing_url="https://www.oracle.com/cloud/price-list/",
    rate_limit_per_hour=100,
    timeout_seconds=60,
    regions=['us-ashburn-1', 'us-phoenix-1'],
    supports_amd=True,
    notes="T1 CSP - Uses Playwright for JavaScript rendering"
))

# ============================================================================
# TIER 2 PROVIDERS - Established GPU Clouds
# ============================================================================

ProviderRegistry.register(ProviderMetadata(
    name="runpod",
    display_name="RunPod",
    collector_type=CollectorType.API,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.runpod.io",
    api_url="https://api.runpod.io",
    rate_limit_per_hour=200,
    regions=['us-ca', 'us-or', 'eu-nl'],
    supports_spot_pricing=True,
    notes="T2 - Popular GPU cloud with spot pricing"
))

ProviderRegistry.register(ProviderMetadata(
    name="lambda_labs",
    display_name="Lambda Labs",
    collector_type=CollectorType.API,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://cloud.lambdalabs.com",
    api_url="https://cloud.lambdalabs.com/api/v1",
    rate_limit_per_hour=100,
    regions=['us-west-1', 'us-south-1', 'us-east-1'],
    notes="T2 - ML-focused GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="coreweave",
    display_name="CoreWeave",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.coreweave.com",
    pricing_url="https://www.coreweave.com/pricing",
    rate_limit_per_hour=100,
    regions=['us-east', 'us-west', 'eu-west'],
    notes="T2 - Kubernetes-native GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="crusoe",
    display_name="Crusoe Cloud",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://crusoe.ai",
    pricing_url="https://crusoe.ai/cloud/pricing",
    rate_limit_per_hour=50,
    regions=['us-east', 'us-west'],
    notes="T2 - Energy-efficient GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="vultr",
    display_name="VULTR",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.vultr.com",
    pricing_url="https://www.vultr.com/pricing/",
    rate_limit_per_hour=200,
    regions=['ewr', 'ord', 'dfw', 'sea', 'lax'],
    notes="T2 - Infrastructure cloud with GPU offerings"
))

# ============================================================================
# TIER 3 PROVIDERS - New/Volatile Providers
# ============================================================================

ProviderRegistry.register(ProviderMetadata(
    name="genesis",
    display_name="Genesis Cloud",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.genesiscloud.com",
    pricing_url="https://www.genesiscloud.com/pricing",
    rate_limit_per_hour=50,
    regions=['no-oslo', 'fr-paris', 'es-madrid', 'fi-helsinki', 'us-east'],
    notes="T3 - European GPU cloud, competitive B200 pricing ($0.35/GPU)"
))

ProviderRegistry.register(ProviderMetadata(
    name="tensorwave",
    display_name="TensorWave",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.tensorwave.com",
    pricing_url="https://www.tensorwave.com/pricing",
    rate_limit_per_hour=30,
    regions=['us-east'],
    supports_amd=True,
    notes="T3 - AMD MI300X specialist"
))

ProviderRegistry.register(ProviderMetadata(
    name="sfcompute",
    display_name="SF Compute",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.sfcompute.com",
    pricing_url="https://www.sfcompute.com/pricing",
    rate_limit_per_hour=50,
    regions=['us-west'],
    notes="T3 - Volatile pricing, known for V100 deals"
))

# ============================================================================
# TIER 2 PROVIDERS - Additional Established GPU Clouds
# ============================================================================

ProviderRegistry.register(ProviderMetadata(
    name="paperspace",
    display_name="Paperspace",
    collector_type=CollectorType.HYBRID,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.paperspace.com",
    pricing_url="https://www.paperspace.com/pricing",
    api_url="https://api.paperspace.io",
    rate_limit_per_hour=200,
    regions=['East Coast (NY2)', 'West Coast (CA1)', 'Europe (AMS1)'],
    notes="T2 - GPU cloud with Gradient ML platform"
))

ProviderRegistry.register(ProviderMetadata(
    name="vastai",
    display_name="Vast.ai",
    collector_type=CollectorType.API,
    pricing_type=PricingType.PER_GPU,
    base_url="https://vast.ai",
    api_url="https://console.vast.ai/api/v0",
    rate_limit_per_hour=200,
    supports_spot_pricing=True,
    notes="T2 - Peer-to-peer GPU marketplace"
))

ProviderRegistry.register(ProviderMetadata(
    name="digitalocean",
    display_name="DigitalOcean",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.digitalocean.com",
    pricing_url="https://www.digitalocean.com/pricing/gpu-droplets",
    rate_limit_per_hour=200,
    regions=['nyc1', 'nyc3', 'sfo3', 'tor1'],
    supports_amd=True,
    notes="T2 - Infrastructure cloud with AMD MI300X and NVIDIA GPUs"
))

ProviderRegistry.register(ProviderMetadata(
    name="scaleway",
    display_name="Scaleway",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.scaleway.com",
    pricing_url="https://www.scaleway.com/en/pricing/",
    rate_limit_per_hour=100,
    regions=['fr-par', 'nl-ams', 'pl-waw'],
    notes="T2 - European cloud provider with GPU instances"
))

ProviderRegistry.register(ProviderMetadata(
    name="ovh",
    display_name="OVH Cloud",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.ovhcloud.com",
    pricing_url="https://www.ovhcloud.com/en/public-cloud/prices/",
    rate_limit_per_hour=100,
    regions=['GRA', 'BHS', 'SBG'],
    notes="T2 - European cloud with GPU offerings"
))

ProviderRegistry.register(ProviderMetadata(
    name="nebius",
    display_name="Nebius",
    collector_type=CollectorType.HYBRID,
    pricing_type=PricingType.PER_GPU,
    base_url="https://nebius.com",
    pricing_url="https://nebius.com/prices",
    rate_limit_per_hour=100,
    regions=['eu-west', 'eu-north'],
    notes="T2 - European GPU cloud (formerly Yandex Cloud AI)"
))

ProviderRegistry.register(ProviderMetadata(
    name="oblivus",
    display_name="Oblivus Cloud",
    collector_type=CollectorType.PLAYWRIGHT,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.oblivus.com",
    pricing_url="https://www.oblivus.com/pricing",
    rate_limit_per_hour=50,
    timeout_seconds=60,
    regions=['us-central'],
    notes="T2 - GPU cloud with modern instances"
))

ProviderRegistry.register(ProviderMetadata(
    name="jarvislabs",
    display_name="Jarvis Labs",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://jarvislabs.ai",
    pricing_url="https://jarvislabs.ai/pricing",
    rate_limit_per_hour=100,
    regions=['us-east', 'eu-west'],
    notes="T2 - ML-focused GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="globalscale",
    display_name="Global Scale",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://global-scale.io",
    pricing_url="https://global-scale.io/pricing/",
    rate_limit_per_hour=100,
    regions=['france'],
    supports_reserved_pricing=True,
    notes="T2 - French GPU cloud with B200/H200/H100 and consumer GPU support"
))

ProviderRegistry.register(ProviderMetadata(
    name="sharonai",
    display_name="SharonAI",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://sharonai.com",
    pricing_url="https://sharonai.com/cloud-pricing/",
    rate_limit_per_hour=100,
    regions=['us-central'],
    supports_amd=True,
    notes="T2 - GPU cloud with H100 NVL, H200, MI300X, A40, L40s"
))

# ============================================================================
# TIER 3 PROVIDERS - Additional New/Volatile Providers
# ============================================================================

ProviderRegistry.register(ProviderMetadata(
    name="verda",
    display_name="Verda",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://verda.com",
    pricing_url="https://verda.com/products",
    rate_limit_per_hour=50,
    regions=['europe-north'],
    notes="T2 - Nordic GPU cloud (formerly DataCrunch). B300, B200, H200, H100."
))

ProviderRegistry.register(ProviderMetadata(
    name="primeintellect",
    display_name="PrimeIntellect",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.primeintellect.ai",
    pricing_url="https://www.primeintellect.ai/pricing",
    rate_limit_per_hour=50,
    regions=['us-east'],
    notes="T3 - Distributed AI training platform"
))

ProviderRegistry.register(ProviderMetadata(
    name="cirrascale",
    display_name="Cirrascale Cloud Services",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.cirrascale.com",
    pricing_url="https://www.cirrascale.com/pricing",
    rate_limit_per_hour=30,
    regions=['us-west'],
    notes="T3 - High-performance GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="hotaisle",
    display_name="Hotaisle",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://hotaisle.xyz",
    pricing_url="https://hotaisle.xyz/pricing/",
    rate_limit_per_hour=30,
    regions=['us-central'],
    notes="T3 - AMD MI300X specialist, per-GPU pricing converted to total_instance"
))

ProviderRegistry.register(ProviderMetadata(
    name="baseten",
    display_name="Baseten",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.baseten.co",
    pricing_url="https://www.baseten.co/pricing",
    rate_limit_per_hour=100,
    regions=['us-east', 'us-west'],
    supports_per_second_billing=True,
    notes="T3 - Serverless ML inference platform"
))

ProviderRegistry.register(ProviderMetadata(
    name="togetherai",
    display_name="Together AI",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.together.ai",
    pricing_url="https://www.together.ai/pricing",
    rate_limit_per_hour=100,
    regions=['us-central'],
    supports_contract_pricing=True,
    notes="T2 - GPU clusters with instant and reserved pricing tiers"
))

ProviderRegistry.register(ProviderMetadata(
    name="seeweb",
    display_name="Seeweb",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.seeweb.it",
    pricing_url="https://www.seeweb.it/en/gpu-computing",
    rate_limit_per_hour=30,
    timeout_seconds=90,
    regions=['IT-RM1', 'IT-MI1'],
    notes="T3 - Italian GPU cloud provider"
))

ProviderRegistry.register(ProviderMetadata(
    name="ionstream",
    display_name="Ionstream",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://ionstream.io",
    pricing_url="https://ionstream.io/products",
    rate_limit_per_hour=50,
    regions=['us-central'],
    notes="T3 - GPU-focused cloud provider"
))

ProviderRegistry.register(ProviderMetadata(
    name="fluidstack",
    display_name="FluidStack",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.fluidstack.io",
    pricing_url="https://www.fluidstack.io/pricing",
    rate_limit_per_hour=100,
    regions=['us-east', 'eu-west'],
    notes="T3 - Distributed GPU cloud"
))

ProviderRegistry.register(ProviderMetadata(
    name="modal",
    display_name="Modal",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://modal.com",
    pricing_url="https://modal.com/pricing",
    rate_limit_per_hour=100,
    supports_per_second_billing=True,
    regions=['us-east', 'us-west'],
    notes="T3 - Serverless GPU platform with per-second billing"
))

ProviderRegistry.register(ProviderMetadata(
    name="hyperbolic",
    display_name="Hyperbolic",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.PER_GPU,
    base_url="https://www.hyperbolic.xyz",
    pricing_url="https://www.hyperbolic.xyz/pricing",
    rate_limit_per_hour=100,
    regions=['us-east'],
    notes="T3 - AI inference platform"
))

ProviderRegistry.register(ProviderMetadata(
    name="voltagepark",
    display_name="Voltage Park",
    collector_type=CollectorType.PLAYWRIGHT,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.voltagepark.com",
    pricing_url="https://www.voltagepark.com/pricing",
    rate_limit_per_hour=50,
    timeout_seconds=60,
    regions=['us-west'],
    notes="T3 - Large-scale GPU clusters"
))

ProviderRegistry.register(ProviderMetadata(
    name="cudo",
    display_name="CUDO Compute",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.cudocompute.com",
    pricing_url="https://www.cudocompute.com/pricing",
    rate_limit_per_hour=100,
    supports_amd=True,
    regions=['us-east', 'eu-west'],
    notes="T3 - Distributed cloud with AMD MI300X support"
))

ProviderRegistry.register(ProviderMetadata(
    name="ibm_cloud",
    display_name="IBM Cloud",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://cloud.ibm.com",
    pricing_url="https://cloud.ibm.com/catalog",
    rate_limit_per_hour=200,
    supports_amd=True,
    regions=['us-south', 'us-east', 'eu-gb'],
    notes="T3 - Enterprise cloud with AMD MI300X and NVIDIA GPUs"
))

ProviderRegistry.register(ProviderMetadata(
    name="hyperstack",
    display_name="Hyperstack",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.hyperstack.cloud",
    pricing_url="https://www.hyperstack.cloud/pricing",
    rate_limit_per_hour=100,
    supports_amd=True,
    regions=['us-east', 'eu-west'],
    notes="T3 - GPU cloud with AMD MI300X speculation"
))

ProviderRegistry.register(ProviderMetadata(
    name="sesterce",
    display_name="Sesterce",
    collector_type=CollectorType.WEB_SCRAPING,
    pricing_type=PricingType.TOTAL_INSTANCE,
    base_url="https://www.sesterce.com",
    pricing_url="https://cloud.sesterce.com",
    rate_limit_per_hour=100,
    regions=['europe'],
    supports_amd=False,
    supports_intel=True,
    notes="T3 - GPU cloud with B200/H200, RTX series, Intel GAUDI2, competitive pricing"
))


# ============================================================================
# Utility Functions
# ============================================================================

def get_provider(name: str) -> Optional[ProviderMetadata]:
    """Get provider metadata by name"""
    return ProviderRegistry.get(name)


def get_all_providers() -> Dict[str, ProviderMetadata]:
    """Get all providers"""
    return ProviderRegistry.get_all()


def get_active_providers() -> Dict[str, ProviderMetadata]:
    """Get active providers only"""
    return ProviderRegistry.get_active()


def get_provider_names() -> List[str]:
    """Get list of all provider names"""
    return list(ProviderRegistry.PROVIDERS.keys())


if __name__ == '__main__':
    # Display registry information
    print("=== GPU Pricing Provider Registry ===\n")

    providers = ProviderRegistry.get_all()
    print(f"Total Providers: {len(providers)}\n")

    # Group by tier
    import sys
    import os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from config.provider_tiers import get_provider_tier, ProviderTier

    tier_counts = {ProviderTier.TIER_1: 0, ProviderTier.TIER_2: 0, ProviderTier.TIER_3: 0}

    for name in providers:
        tier = get_provider_tier(name)
        tier_counts[tier] += 1

    print("Provider Distribution:")
    print(f"  Tier 1 (Major CSPs): {tier_counts[ProviderTier.TIER_1]}")
    print(f"  Tier 2 (Established): {tier_counts[ProviderTier.TIER_2]}")
    print(f"  Tier 3 (New/Volatile): {tier_counts[ProviderTier.TIER_3]}")

    print("\nCollector Types:")
    for ctype in CollectorType:
        count = len(ProviderRegistry.get_by_type(ctype))
        print(f"  {ctype.value}: {count} providers")

    print("\nExample Providers:")
    for name in ['aws', 'runpod', 'genesis']:
        provider = ProviderRegistry.get(name)
        if provider:
            print(f"\n{provider.display_name} ({name}):")
            print(f"  Type: {provider.collector_type.value}")
            print(f"  Pricing: {provider.pricing_type.value}")
            print(f"  AMD Support: {provider.supports_amd}")
            print(f"  Regions: {len(provider.regions)}")
