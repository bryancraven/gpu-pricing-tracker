#!/usr/bin/env python3
"""
Collector Status Registry - Single Source of Truth

This file tracks the status of all GPU pricing collectors including:
- Whether the collector is enabled (running in daily collection)
- Whether it's excluded from analysis (due to data quality issues)
- Last modification date
- Notes on any issues or fixes

IMPORTANT: This is the authoritative source for collector status.
Other files (provider_tiers.py, price_monitor.py, CLAUDE.md) should reference this.

Updated: 2026-01-10
"""

from dataclasses import dataclass
from typing import Dict, Set, List, Optional
from enum import Enum
from datetime import date


class CollectorStatus(Enum):
    """Collector operational status"""
    ENABLED = "enabled"           # Running in daily collection
    DISABLED = "disabled"         # Not running (code issue, 100% hardcoded, etc.)
    DEPRECATED = "deprecated"     # Scheduled for removal


class AnalysisStatus(Enum):
    """Whether collector data is used in daily analyses"""
    INCLUDED = "included"         # Data used in reports/analyses
    EXCLUDED = "excluded"         # Data collected but excluded from analyses


class ProviderBehavior(Enum):
    """Provider behavior type for health check thresholds"""
    STABLE = "stable"           # CSPs - consistent daily counts, alert if <50% of yesterday
    VARIABLE = "variable"       # Established - some variance OK, alert if <30% of 7-day avg
    MARKETPLACE = "marketplace" # Dynamic inventory (VastAI) - any records is success
    VOLATILE = "volatile"       # Cluster configs, bookable - low OK, alert below expected_min


@dataclass
class CollectorInfo:
    """Metadata for a single collector"""
    name: str                              # Provider name (lowercase, matches DB)
    display_name: str                      # Human-readable name
    status: CollectorStatus                # Enabled/Disabled
    analysis_status: AnalysisStatus        # Included/Excluded from analyses
    tier: int                              # 1=CSP, 2=Established, 3=New/Volatile
    last_modified: str                     # YYYY-MM-DD of last code change
    exclusion_reason: Optional[str]        # Why excluded from analysis (if applicable)
    disabled_reason: Optional[str]         # Why disabled (if applicable)
    notes: Optional[str]                   # Additional notes
    collector_type: str                    # 'api' or 'web_scraper'
    behavior: str = 'variable'             # Health check behavior: stable, variable, marketplace, volatile
    expected_min: int = 0                  # Minimum expected records (0 = use behavior default)


# =============================================================================
# COLLECTOR REGISTRY - Single Source of Truth
# =============================================================================
#
# Status Key:
#   ENABLED   = Running in daily collection
#   DISABLED  = Not running (broken/hardcoded)
#
# Analysis Key:
#   INCLUDED  = Data used in daily reports
#   EXCLUDED  = Data collected but not in reports (quality concerns)
#
# =============================================================================

COLLECTOR_REGISTRY: Dict[str, CollectorInfo] = {

    # =========================================================================
    # TIER 1 - Major Cloud Service Providers (API-based)
    # =========================================================================

    'aws': CollectorInfo(
        name='aws',
        display_name='Amazon Web Services',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=1,
        last_modified='2025-12-15',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Primary data source. ~4800 records/day. Spot + reserved + capacity blocks.',
        collector_type='api',
        behavior='stable',
        expected_min=800
    ),

    'azure': CollectorInfo(
        name='azure',
        display_name='Microsoft Azure',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=1,
        last_modified='2025-09-12',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Azure Retail Prices API. ~275 records/day. Reserved pricing (1yr/3yr).',
        collector_type='api',
        behavior='stable',
        expected_min=200
    ),

    'gcp': CollectorInfo(
        name='gcp',
        display_name='Google Cloud Platform',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=1,
        last_modified='2025-10-22',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Cloud Billing API. ~790 records/day. CUD pricing.',
        collector_type='api',
        behavior='stable',
        expected_min=500
    ),

    'oci': CollectorInfo(
        name='oci',
        display_name='Oracle Cloud Infrastructure',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=1,
        last_modified='2026-01-28',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Rewritten Jan 28, 2026. Playwright scraping (no hardcoded fallback). B300, GB300, GB200, B200, H200, H100, MI355X, MI300X, A100, L40S, A10, V100. ~17 records/day.',
        collector_type='web_scraper',
        behavior='stable',
        expected_min=10
    ),

    # =========================================================================
    # TIER 2 - Established GPU Cloud Providers
    # =========================================================================

    'lambda_labs': CollectorInfo(
        name='lambda_labs',
        display_name='Lambda Labs',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-09-21',
        exclusion_reason=None,
        disabled_reason=None,
        notes='API-based. H100, H200, A100, A10.',
        collector_type='api'
    ),

    'coreweave': CollectorInfo(
        name='coreweave',
        display_name='CoreWeave',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-10-13',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. H100, H200, A100.',
        collector_type='web_scraper'
    ),

    'runpod': CollectorInfo(
        name='runpod',
        display_name='RunPod',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-09-11',
        exclusion_reason=None,
        disabled_reason=None,
        notes='API-based. Spot + on-demand. MI300X support.',
        collector_type='api'
    ),

    'paperspace': CollectorInfo(
        name='paperspace',
        display_name='Paperspace',
        status=CollectorStatus.DISABLED,
        analysis_status=AnalysisStatus.EXCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason='Redundant - acquired by DigitalOcean',
        disabled_reason='Paperspace acquired by DigitalOcean. DigitalOcean collector already covers this provider.',
        notes='DEPRECATED Jan 9, 2026. Old URLs broken. DigitalOcean collector handles GPU Droplets.',
        collector_type='web_scraper'
    ),

    'vastai': CollectorInfo(
        name='vastai',
        display_name='Vast.ai',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='CLI-based collector (vastai package) with HTTP fallback. Enterprise GPUs: H100, H200, A100, A800, B200, L40S, V100 + AMD (MI300X, MI325X when available). Reliability >0.95 filter. On-demand + interruptible pricing. ~450 records/day.',
        collector_type='api',
        behavior='marketplace'
    ),

    'verda': CollectorInfo(
        name='verda',
        display_name='Verda',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Formerly DataCrunch (rebranded Dec 2025). B300, B200, H200, H100.',
        collector_type='web_scraper'
    ),

    'nebius': CollectorInfo(
        name='nebius',
        display_name='Nebius',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-09-11',
        exclusion_reason=None,
        disabled_reason=None,
        notes='API-based. H200, H100. Per-GPU pricing.',
        collector_type='api'
    ),

    'vultr': CollectorInfo(
        name='vultr',
        display_name='Vultr',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-08',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. MI325X, MI300X, H100, B200. Per-GPU pricing. Fixed Dec 15, 2025. Re-verified Jan 8, 2026. Previously excluded: historical data quality issues.',
        collector_type='web_scraper'
    ),

    'digitalocean': CollectorInfo(
        name='digitalocean',
        display_name='DigitalOcean',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-08',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. H100, H200, MI300X, MI325X. Fixed Dec 15, 2025. Re-verified Jan 8, 2026. Previously excluded: collector was broken.',
        collector_type='web_scraper'
    ),

    'crusoe': CollectorInfo(
        name='crusoe',
        display_name='Crusoe Energy',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-08',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Clean energy. H100, H200, MI300X, A100, L40S, A40. Parser fixed Dec 4, 2025. Re-verified Jan 8, 2026. Previously excluded: historical data gaps Sept 3 - Dec 3, 2025.',
        collector_type='web_scraper'
    ),

    'scaleway': CollectorInfo(
        name='scaleway',
        display_name='Scaleway',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. European. H100 PCIe/SXM, L4, L40S, B300 SXM. EUR pricing. Jan 9 2026: Updated L4 (+25%), L40S (-7%) prices, added B300-SXM.',
        collector_type='web_scraper'
    ),

    'ovh': CollectorInfo(
        name='ovh',
        display_name='OVHcloud',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. European. Fixed Jan 9 2026: scraper now works, 15 records (H100, A100, L40S, A10, L4).',
        collector_type='web_scraper'
    ),

    'cirrascale': CollectorInfo(
        name='cirrascale',
        display_name='Cirrascale',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-12-15',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Re-enabled Dec 15, 2025. 4 contract terms. B200, H200, H100, MI300X.',
        collector_type='web_scraper'
    ),

    'oblivus': CollectorInfo(
        name='oblivus',
        display_name='Oblivus',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-09-11',
        exclusion_reason=None,
        disabled_reason=None,
        notes='API-based. H200, H100, A100.',
        collector_type='api'
    ),

    'globalscale': CollectorInfo(
        name='globalscale',
        display_name='Global Scale',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-10-22',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. French cloud. B200, H200, H100.',
        collector_type='web_scraper'
    ),

    'sharonai': CollectorInfo(
        name='sharonai',
        display_name='SharonAI',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2025-10-24',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. H100 NVL, H200, MI300X.',
        collector_type='web_scraper'
    ),

    'togetherai': CollectorInfo(
        name='togetherai',
        display_name='Together AI',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-10',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-verified Jan 10, 2026. Web scraping. Instant clusters (H100 $2.20-2.99, H200 $3.15-3.79, B200 $4.50-5.50), Reserved ($1.30-2.09), Dedicated endpoints ($2.10-4.99).',
        collector_type='web_scraper'
    ),

    'jarvislabs': CollectorInfo(
        name='jarvislabs',
        display_name='JarvisLabs',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-enabled Jan 9, 2026. Table parser rewritten for clean HTML tables. H200, H100, A100, A6000, A5000, RTX6000 Ada. Single and multi-GPU configs.',
        collector_type='web_scraper'
    ),

    'genesis': CollectorInfo(
        name='genesis',
        display_name='Genesis Cloud',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=2,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-enabled Jan 9, 2026. CSS selector parser fixed for pricing-two-price-item. H200, B200, H100, RTX4090, RTX3090, RTX3080. Multi-region support.',
        collector_type='web_scraper'
    ),

    # =========================================================================
    # TIER 3 - New/Volatile Providers
    # =========================================================================

    'sfcompute': CollectorInfo(
        name='sfcompute',
        display_name='SF Compute',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-10',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-verified Jan 10, 2026. Web scraping. H100 clusters at $1.35-1.70/GPU/hr. Multiple durations (1hr, 1d, 1w, 1mo) and cluster sizes (8-256 GPUs).',
        collector_type='web_scraper',
        behavior='volatile',
        expected_min=3
    ),

    'primeintellect': CollectorInfo(
        name='primeintellect',
        display_name='Prime Intellect',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.EXCLUDED,
        tier=3,
        last_modified='2026-01-09',
        exclusion_reason='GPU marketplace with aggregated pricing from datacenter partners',
        disabled_reason=None,
        notes='CLI-based collector (prime package). GPU marketplace aggregating 12+ datacenter partners (runpod, datacrunch, hyperstack, lambdalabs, crusoecloud, vultr, nebius, oblivus, massedcompute, etc). Queries 11 global regions. ~125 records/day. Instance format: {datacenter}:{cloud_id}. GPUs: H100, H200, B200, B300, GH200, A100, L40S, A6000, V100. Excluded from analysis to avoid double-counting.',
        collector_type='api',
        behavior='marketplace'
    ),

    'hotaisle': CollectorInfo(
        name='hotaisle',
        display_name='Hot Aisle',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-02-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='BeautifulSoup scraping. AMD MI300X only. Feb 9 2026: Removed MI355X (site only accepts reservations, no actual price — was producing bogus $1.99/GPU/hr data). Jan 9 2026: Rewrote collector to fix LLM extraction bug - now uses total_instance pricing.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'seeweb': CollectorInfo(
        name='seeweb',
        display_name='Seeweb',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. EUR pricing. Jan 9 2026: Fixed fallback prices (H100 was 38-51% high), added 8 new GPU types.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'ionstream': CollectorInfo(
        name='ionstream',
        display_name='Ionstream',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Starting-at pricing. Jan 9 2026: Updated B200/H200/L40S prices, removed MI300X (no hourly rate).',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'fluidstack': CollectorInfo(
        name='fluidstack',
        display_name='FluidStack',
        status=CollectorStatus.DISABLED,
        analysis_status=AnalysisStatus.EXCLUDED,
        tier=3,
        last_modified='2026-02-18',
        exclusion_reason='No public pricing - moved to sales-only model',
        disabled_reason='FluidStack removed all public pricing from website (Feb 2026). Page now shows only "Request Pricing" buttons. No API available.',
        notes='Web scraping. Disabled Feb 18, 2026: website converted to contact/sales page with zero prices displayed. Previously collected H200 $2.30, H100 $2.10, A100 $1.30 (per-GPU).',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'modal': CollectorInfo(
        name='modal',
        display_name='Modal',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2025-10-13',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Serverless GPU. Per-second billing.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'hyperbolic': CollectorInfo(
        name='hyperbolic',
        display_name='Hyperbolic',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2025-12-15',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. Open-access AI cloud. H100, A100.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'voltagepark': CollectorInfo(
        name='voltagepark',
        display_name='Voltage Park',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. US GPU cloud. Jan 9 2026: Prices verified (Ethernet $1.99, InfiniBand $2.49).',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'hyperstack': CollectorInfo(
        name='hyperstack',
        display_name='Hyperstack',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-28',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Rewritten Jan 28, 2026 (no hardcoded data). B300, H200, H100, A100, L40, A6000, A4000. On-demand + reserved. ~192 records/day.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'tensorwave': CollectorInfo(
        name='tensorwave',
        display_name='TensorWave',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2025-09-22',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Web scraping. AMD MI300X, MI325X, MI355X specialist.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'sesterce': CollectorInfo(
        name='sesterce',
        display_name='Sesterce',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-10',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-verified Jan 10, 2026. Web scraping. B300, B200, H200, H100, A100, L40S. Per-GPU pricing from top bar.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'baseten': CollectorInfo(
        name='baseten',
        display_name='Baseten',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-10',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-enabled Jan 10, 2026. Complete rewrite for HTML table parsing. T4, L4, A10G, A100, H100 MIG, H100, B200. Per-minute pricing converted to hourly.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'cudo': CollectorInfo(
        name='cudo',
        display_name='CUDO Compute',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-09',
        exclusion_reason=None,
        disabled_reason=None,
        notes='Re-enabled Jan 9, 2026. Complete rewrite with BeautifulSoup scraping. H100 SXM/PCIe, A100, L40S, A800, RTX A6000/A5000, A40, V100. On-demand + committed pricing.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'enverge': CollectorInfo(
        name='enverge',
        display_name='Enverge.ai',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-28',
        exclusion_reason=None,
        disabled_reason=None,
        notes='New collector Jan 28, 2026. BeautifulSoup scraping. B300, H200, H100, A100. ~16 records/day.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'arkane': CollectorInfo(
        name='arkane',
        display_name='Arkane Cloud',
        status=CollectorStatus.ENABLED,
        analysis_status=AnalysisStatus.INCLUDED,
        tier=3,
        last_modified='2026-01-28',
        exclusion_reason=None,
        disabled_reason=None,
        notes='New collector Jan 28, 2026. BeautifulSoup scraping. B300, B200, H200, H100, A100, L40S. ~24 records/day.',
        collector_type='web_scraper',
        behavior='volatile'
    ),

    'ibm_cloud': CollectorInfo(
        name='ibm_cloud',
        display_name='IBM Cloud',
        status=CollectorStatus.DISABLED,
        analysis_status=AnalysisStatus.EXCLUDED,
        tier=3,
        last_modified='2025-09-22',
        exclusion_reason='100% hardcoded data',
        disabled_reason='100% hardcoded fallback data, no web scraping',
        notes='Disabled Dec 1, 2025. MI300X, enterprise NVIDIA.',
        collector_type='api'
    ),
}


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_enabled_collectors() -> Set[str]:
    """Get set of collectors that are enabled for daily collection"""
    return {
        name for name, info in COLLECTOR_REGISTRY.items()
        if info.status == CollectorStatus.ENABLED
    }


def get_disabled_collectors() -> Set[str]:
    """Get set of collectors that are disabled"""
    return {
        name for name, info in COLLECTOR_REGISTRY.items()
        if info.status == CollectorStatus.DISABLED
    }


def get_excluded_from_analysis() -> Set[str]:
    """Get set of collectors excluded from daily analyses"""
    return {
        name for name, info in COLLECTOR_REGISTRY.items()
        if info.analysis_status == AnalysisStatus.EXCLUDED
    }


def get_included_in_analysis() -> Set[str]:
    """Get set of collectors included in daily analyses"""
    return {
        name for name, info in COLLECTOR_REGISTRY.items()
        if info.analysis_status == AnalysisStatus.INCLUDED
        and info.status == CollectorStatus.ENABLED
    }


def get_collectors_by_tier(tier: int) -> Set[str]:
    """Get set of collectors for a specific tier"""
    return {
        name for name, info in COLLECTOR_REGISTRY.items()
        if info.tier == tier
    }


def is_collector_enabled(name: str) -> bool:
    """Check if a collector is enabled"""
    info = COLLECTOR_REGISTRY.get(name.lower())
    return info is not None and info.status == CollectorStatus.ENABLED


def is_excluded_from_analysis(name: str) -> bool:
    """Check if a collector is excluded from daily analyses"""
    info = COLLECTOR_REGISTRY.get(name.lower())
    return info is not None and info.analysis_status == AnalysisStatus.EXCLUDED


def get_collector_info(name: str) -> Optional[CollectorInfo]:
    """Get full info for a collector"""
    return COLLECTOR_REGISTRY.get(name.lower())


def get_all_collector_names() -> List[str]:
    """Get list of all collector names"""
    return list(COLLECTOR_REGISTRY.keys())


def get_collector_summary() -> Dict[str, Dict]:
    """Get summary statistics about collectors"""
    enabled = get_enabled_collectors()
    disabled = get_disabled_collectors()
    excluded = get_excluded_from_analysis()
    included = get_included_in_analysis()

    return {
        'total_collectors': len(COLLECTOR_REGISTRY),
        'enabled_count': len(enabled),
        'disabled_count': len(disabled),
        'excluded_from_analysis': len(excluded),
        'included_in_analysis': len(included),
        'tier_1_count': len(get_collectors_by_tier(1)),
        'tier_2_count': len(get_collectors_by_tier(2)),
        'tier_3_count': len(get_collectors_by_tier(3)),
        'enabled_collectors': sorted(enabled),
        'disabled_collectors': sorted(disabled),
        'excluded_collectors': sorted(excluded),
    }


def print_status_report():
    """Print a formatted status report of all collectors"""
    summary = get_collector_summary()

    print("=" * 80)
    print("COLLECTOR STATUS REGISTRY")
    print("=" * 80)
    print(f"\nTotal Collectors: {summary['total_collectors']}")
    print(f"  Enabled: {summary['enabled_count']}")
    print(f"  Disabled: {summary['disabled_count']}")
    print(f"\nAnalysis Status:")
    print(f"  Included: {summary['included_in_analysis']}")
    print(f"  Excluded: {summary['excluded_from_analysis']}")
    print(f"\nBy Tier:")
    print(f"  Tier 1 (CSPs): {summary['tier_1_count']}")
    print(f"  Tier 2 (Established): {summary['tier_2_count']}")
    print(f"  Tier 3 (New/Volatile): {summary['tier_3_count']}")

    print("\n" + "-" * 80)
    print("DETAILED STATUS")
    print("-" * 80)

    for tier in [1, 2, 3]:
        tier_names = {1: "TIER 1 - CSPs", 2: "TIER 2 - Established", 3: "TIER 3 - New/Volatile"}
        print(f"\n{tier_names[tier]}")
        print("-" * 40)

        collectors = [
            (name, info) for name, info in COLLECTOR_REGISTRY.items()
            if info.tier == tier
        ]
        collectors.sort(key=lambda x: x[0])

        for name, info in collectors:
            status_icon = "✅" if info.status == CollectorStatus.ENABLED else "❌"
            analysis_icon = "📊" if info.analysis_status == AnalysisStatus.INCLUDED else "🚫"

            print(f"  {status_icon} {analysis_icon} {name:20} | {info.last_modified} | {info.display_name}")

            if info.disabled_reason:
                print(f"       └─ DISABLED: {info.disabled_reason}")
            elif info.exclusion_reason:
                print(f"       └─ EXCLUDED: {info.exclusion_reason}")


if __name__ == '__main__':
    print_status_report()
