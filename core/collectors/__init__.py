#!/usr/bin/env python3
"""
Pricing data collectors for GPU pricing tracker
"""

# Phase 1 collectors (AWS, Azure, GCP) - imported on demand to avoid dependencies
# from .aws_collector import AWSPricingCollector
# from .azure_collector import AzurePricingCollector
# from .gcp_collector import GCPPricingCollector

# Phase 2 collectors (Tier 2 providers) - available for direct import
# from .lambda_collector import LambdaLabsCollector
# from .coreweave_collector import CoreWeaveCollector
# from .runpod_collector import RunPodCollector
# from .paperspace_collector import PaperspaceCollector

__all__ = []