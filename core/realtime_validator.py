#!/usr/bin/env python3
"""
Real-time validation system for GPU pricing data
Implements validation hooks, anomaly detection, and data quality monitoring
"""

import logging
import sqlite3
import json
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from statistics import mean, stdev
import sys
import os

# Add path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

@dataclass
class ValidationResult:
    """Result of a validation check"""
    is_valid: bool
    confidence: float
    issues: List[str]
    warnings: List[str]
    metadata: Dict[str, Any] = None

class PriceRangeValidator:
    """Validates price ranges for different GPU types with T1/T2 provider distinctions"""
    
    def __init__(self):
        # T1 Cloud Service Providers (premium pricing)
        self.t1_providers = {'aws', 'azure', 'gcp', 'oci'}
        
        # Define expected price ranges for common GPU types (per GPU per hour in USD)
        # Structure: {'gpu_type': {'t1': {...}, 't2': {...}, 'serverless': {...}}}
        self.gpu_price_ranges = {
            # NVIDIA H100 Series
            'H100': {
                't1': {'min': 1.25, 'max': 16.0, 'typical_min': 2.0, 'typical_max': 10.0},
                't2': {'min': 0.50, 'max': 8.0, 'typical_min': 1.2, 'typical_max': 4.0},
                'serverless': {'min': 0.02, 'max': 10.0, 'typical_min': 1.0, 'typical_max': 5.0}
            },
            'H100_SXM': {
                't1': {'min': 1.25, 'max': 16.0, 'typical_min': 2.0, 'typical_max': 10.0},
                't2': {'min': 0.50, 'max': 8.0, 'typical_min': 1.2, 'typical_max': 4.0},
                'serverless': {'min': 0.02, 'max': 10.0, 'typical_min': 1.0, 'typical_max': 5.0}
            },
            'H100_PCIe': {
                't1': {'min': 1.0, 'max': 12.0, 'typical_min': 1.5, 'typical_max': 8.0},
                't2': {'min': 0.40, 'max': 6.0, 'typical_min': 0.8, 'typical_max': 3.0},
                'serverless': {'min': 0.02, 'max': 8.0, 'typical_min': 0.8, 'typical_max': 4.0}
            },
            
            # NVIDIA H200 Series
            'H200': {
                't1': {'min': 3.0, 'max': 18.0, 'typical_min': 4.5, 'typical_max': 15.0},
                't2': {'min': 0.50, 'max': 10.0, 'typical_min': 1.8, 'typical_max': 6.5},
                'serverless': {'min': 0.50, 'max': 12.0, 'typical_min': 2.0, 'typical_max': 8.0}
            },
            'H200_SXM': {
                't1': {'min': 3.0, 'max': 18.0, 'typical_min': 4.5, 'typical_max': 15.0},
                't2': {'min': 0.50, 'max': 10.0, 'typical_min': 1.8, 'typical_max': 6.5},
                'serverless': {'min': 0.50, 'max': 12.0, 'typical_min': 2.0, 'typical_max': 8.0}
            },
            
            # NVIDIA B200 Series (Blackwell)
            'B200': {
                't1': {'min': 0.10, 'max': 20.0, 'typical_min': 1.0, 'typical_max': 15.0},
                't2': {'min': 0.10, 'max': 12.0, 'typical_min': 0.5, 'typical_max': 9.0},
                'serverless': {'min': 0.10, 'max': 2.0, 'typical_min': 0.11, 'typical_max': 0.20}
            },
            'B200_SXM': {
                't1': {'min': 0.10, 'max': 20.0, 'typical_min': 1.0, 'typical_max': 15.0},
                't2': {'min': 0.10, 'max': 12.0, 'typical_min': 0.5, 'typical_max': 9.0},
                'serverless': {'min': 0.10, 'max': 2.0, 'typical_min': 0.11, 'typical_max': 0.20}
            },
            
            # NVIDIA A100 Series
            'A100': {
                't1': {'min': 0.30, 'max': 4.0, 'typical_min': 0.75, 'typical_max': 2.5},
                't2': {'min': 0.02, 'max': 6.0, 'typical_min': 0.5, 'typical_max': 3.5},  # VastAI marketplace has $0.03-0.68
                'serverless': {'min': 1.0, 'max': 8.0, 'typical_min': 2.0, 'typical_max': 5.0}
            },
            'A100_SXM': {
                't1': {'min': 0.55, 'max': 30.0, 'typical_min': 1.0, 'typical_max': 6.0},  # AWS has up to $23.65
                't2': {'min': 0.15, 'max': 8.0, 'typical_min': 0.5, 'typical_max': 4.0},
                'serverless': {'min': 2.0, 'max': 8.0, 'typical_min': 2.5, 'typical_max': 6.5}
            },
            'A100_PCIe': {
                't1': {'min': 0.40, 'max': 3.0, 'typical_min': 0.6, 'typical_max': 2.0},
                't2': {'min': 0.02, 'max': 2.5, 'typical_min': 0.1, 'typical_max': 1.5},  # VastAI marketplace has $0.03-0.15
                'serverless': {'min': 1.5, 'max': 6.0, 'typical_min': 2.0, 'typical_max': 4.0}
            },
            
            # NVIDIA V100 Series
            'V100': {
                't1': {'min': 0.35, 'max': 8.0, 'typical_min': 0.7, 'typical_max': 3.0},
                't2': {'min': 0.05, 'max': 2.0, 'typical_min': 0.3, 'typical_max': 1.5},  # VastAI marketplace has $0.08-0.18
                'serverless': {'min': 1.0, 'max': 4.0, 'typical_min': 1.5, 'typical_max': 3.0}
            },
            
            # NVIDIA Consumer/Professional GPUs
            'T4': {
                't1': {'min': 0.20, 'max': 1.0, 'typical_min': 0.25, 'typical_max': 0.6},
                't2': {'min': 0.05, 'max': 0.8, 'typical_min': 0.1, 'typical_max': 0.5},
                'serverless': {'min': 0.5, 'max': 2.0, 'typical_min': 0.8, 'typical_max': 1.5}
            },
            'A10G': {
                't1': {'min': 0.15, 'max': 1.5, 'typical_min': 0.3, 'typical_max': 1.0},
                't2': {'min': 0.10, 'max': 1.0, 'typical_min': 0.2, 'typical_max': 0.7},
                'serverless': {'min': 1.0, 'max': 2.5, 'typical_min': 1.2, 'typical_max': 2.0}
            },
            'L4': {
                't1': {'min': 0.15, 'max': 1.2, 'typical_min': 0.25, 'typical_max': 0.8},
                't2': {'min': 0.08, 'max': 1.0, 'typical_min': 0.35, 'typical_max': 0.6},
                'serverless': {'min': 0.5, 'max': 2.0, 'typical_min': 0.8, 'typical_max': 1.5}
            },
            'L40': {
                't1': {'min': 0.60, 'max': 3.5, 'typical_min': 1.0, 'typical_max': 2.5},
                't2': {'min': 0.50, 'max': 2.0, 'typical_min': 0.7, 'typical_max': 1.5},
                'serverless': {'min': 1.0, 'max': 3.0, 'typical_min': 1.5, 'typical_max': 2.5}
            },
            'L40S': {
                't1': {'min': 0.35, 'max': 12.0, 'typical_min': 1.0, 'typical_max': 6.0},  # AWS g6e ranges $0.39-$10.99/GPU
                't2': {'min': 0.50, 'max': 4.0, 'typical_min': 0.7, 'typical_max': 2.5},  # CUDO $0.65-0.87, expanded max
                'serverless': {'min': 1.2, 'max': 4.0, 'typical_min': 1.8, 'typical_max': 3.2}
            },
            'RTX_4090': {
                't1': {'min': 0.30, 'max': 2.0, 'typical_min': 0.5, 'typical_max': 1.5},
                't2': {'min': 0.15, 'max': 1.5, 'typical_min': 0.3, 'typical_max': 1.0},
                'serverless': {'min': 0.8, 'max': 3.0, 'typical_min': 1.2, 'typical_max': 2.5}
            },
            'RTX_3090': {
                't1': {'min': 0.25, 'max': 1.5, 'typical_min': 0.4, 'typical_max': 1.0},
                't2': {'min': 0.02, 'max': 1.0, 'typical_min': 0.1, 'typical_max': 0.5},  # VastAI has $0.07-0.17
                'serverless': {'min': 0.6, 'max': 2.5, 'typical_min': 1.0, 'typical_max': 2.0}
            },

            # NVIDIA Professional/Datacenter GPUs (older/marketplace)
            'P100': {
                't1': {'min': 0.10, 'max': 1.5, 'typical_min': 0.3, 'typical_max': 1.0},
                't2': {'min': 0.02, 'max': 1.0, 'typical_min': 0.05, 'typical_max': 0.5},  # VastAI has $0.07-0.18
                'serverless': {'min': 0.5, 'max': 2.0, 'typical_min': 0.8, 'typical_max': 1.5}
            },
            'P4': {
                't1': {'min': 0.05, 'max': 0.8, 'typical_min': 0.1, 'typical_max': 0.5},
                't2': {'min': 0.01, 'max': 0.5, 'typical_min': 0.03, 'typical_max': 0.3},  # VastAI has $0.02-0.14
                'serverless': {'min': 0.3, 'max': 1.5, 'typical_min': 0.5, 'typical_max': 1.0}
            },
            'P40': {
                't1': {'min': 0.10, 'max': 1.0, 'typical_min': 0.2, 'typical_max': 0.6},
                't2': {'min': 0.02, 'max': 0.5, 'typical_min': 0.05, 'typical_max': 0.3},  # VastAI has $0.09-0.11
                'serverless': {'min': 0.4, 'max': 1.5, 'typical_min': 0.6, 'typical_max': 1.0}
            },
            'Quadro_P2000': {
                't1': {'min': 0.02, 'max': 0.3, 'typical_min': 0.05, 'typical_max': 0.2},
                't2': {'min': 0.01, 'max': 0.2, 'typical_min': 0.02, 'typical_max': 0.1},  # Very cheap consumer GPU
                'serverless': {'min': 0.1, 'max': 0.5, 'typical_min': 0.2, 'typical_max': 0.4}
            },
            'Quadro_P4000': {
                't1': {'min': 0.05, 'max': 0.5, 'typical_min': 0.1, 'typical_max': 0.3},
                't2': {'min': 0.02, 'max': 0.3, 'typical_min': 0.05, 'typical_max': 0.2},  # VastAI has $0.05-0.16
                'serverless': {'min': 0.2, 'max': 0.8, 'typical_min': 0.3, 'typical_max': 0.6}
            },
            'RTX_A6000': {
                't1': {'min': 0.30, 'max': 2.0, 'typical_min': 0.5, 'typical_max': 1.5},
                't2': {'min': 0.10, 'max': 1.5, 'typical_min': 0.2, 'typical_max': 1.0},  # VastAI has $0.14-0.39
                'serverless': {'min': 0.8, 'max': 3.0, 'typical_min': 1.2, 'typical_max': 2.5}
            },
            'RTX_A5000': {
                't1': {'min': 0.20, 'max': 1.5, 'typical_min': 0.4, 'typical_max': 1.0},
                't2': {'min': 0.05, 'max': 1.0, 'typical_min': 0.1, 'typical_max': 0.5},  # VastAI has $0.17-0.19
                'serverless': {'min': 0.5, 'max': 2.0, 'typical_min': 0.8, 'typical_max': 1.5}
            },
            'RTX_A4000': {
                't1': {'min': 0.15, 'max': 1.0, 'typical_min': 0.3, 'typical_max': 0.7},
                't2': {'min': 0.02, 'max': 0.5, 'typical_min': 0.05, 'typical_max': 0.3},  # VastAI has $0.04-0.16
                'serverless': {'min': 0.3, 'max': 1.5, 'typical_min': 0.5, 'typical_max': 1.0}
            },
            'RTX_6000': {
                't1': {'min': 0.40, 'max': 2.5, 'typical_min': 0.6, 'typical_max': 1.8},
                't2': {'min': 0.10, 'max': 1.5, 'typical_min': 0.3, 'typical_max': 1.0},  # VastAI/Lambda $0.13-1.33
                'serverless': {'min': 0.8, 'max': 3.0, 'typical_min': 1.2, 'typical_max': 2.5}
            },
            'A40': {
                't1': {'min': 0.30, 'max': 2.0, 'typical_min': 0.5, 'typical_max': 1.5},
                't2': {'min': 0.05, 'max': 1.5, 'typical_min': 0.1, 'typical_max': 0.8},  # VastAI has $0.08-0.40
                'serverless': {'min': 0.6, 'max': 2.5, 'typical_min': 1.0, 'typical_max': 2.0}
            },

            # AMD GPUs
            'MI300X': {
                't1': {'min': 1.5, 'max': 12.0, 'typical_min': 2.5, 'typical_max': 8.0},
                't2': {'min': 1.0, 'max': 10.0, 'typical_min': 1.6, 'typical_max': 6.0},
                'serverless': {'min': 3.0, 'max': 15.0, 'typical_min': 5.0, 'typical_max': 12.0}
            },
            'MI325X': {
                't1': {'min': 2.0, 'max': 15.0, 'typical_min': 3.0, 'typical_max': 10.0},
                't2': {'min': 1.5, 'max': 12.0, 'typical_min': 2.2, 'typical_max': 8.0},
                'serverless': {'min': 4.0, 'max': 18.0, 'typical_min': 6.0, 'typical_max': 15.0}
            },
            
            # Grace Superchips (CPU+GPU integrated)
            'GH200': {
                't1': {'min': 8.0, 'max': 40.0, 'typical_min': 12.0, 'typical_max': 30.0},
                't2': {'min': 1.80, 'max': 25.0, 'typical_min': 3.0, 'typical_max': 20.0},  # Vultr $1.99/GPU reserved_1yr
                'serverless': {'min': 15.0, 'max': 60.0, 'typical_min': 20.0, 'typical_max': 45.0}
            },
            'GB200': {
                't1': {'min': 15.0, 'max': 80.0, 'typical_min': 25.0, 'typical_max': 60.0},
                't2': {'min': 10.0, 'max': 50.0, 'typical_min': 15.0, 'typical_max': 40.0},
                'serverless': {'min': 30.0, 'max': 120.0, 'typical_min': 40.0, 'typical_max': 90.0}
            },
            
            # AWS/Google Custom Chips
            'Inferentia_2': {
                't1': {'min': 0.10, 'max': 2.0, 'typical_min': 0.2, 'typical_max': 1.0},
                't2': {'min': 0.05, 'max': 1.0, 'typical_min': 0.1, 'typical_max': 0.5},
                'serverless': {'min': 0.5, 'max': 3.0, 'typical_min': 1.0, 'typical_max': 2.5}
            },
            'Trainium_v1': {
                't1': {'min': 0.15, 'max': 3.0, 'typical_min': 0.3, 'typical_max': 1.5},
                't2': {'min': 0.08, 'max': 1.5, 'typical_min': 0.15, 'typical_max': 0.8},
                'serverless': {'min': 0.8, 'max': 4.0, 'typical_min': 1.5, 'typical_max': 3.0}
            },
            'TPU_v5e': {
                't1': {'min': 0.20, 'max': 4.0, 'typical_min': 0.4, 'typical_max': 2.0},
                't2': {'min': 0.10, 'max': 2.0, 'typical_min': 0.2, 'typical_max': 1.0},
                'serverless': {'min': 1.0, 'max': 6.0, 'typical_min': 2.0, 'typical_max': 4.5}
            },
            'TPU_v5p': {
                't1': {'min': 0.50, 'max': 8.0, 'typical_min': 1.0, 'typical_max': 4.0},
                't2': {'min': 0.25, 'max': 4.0, 'typical_min': 0.5, 'typical_max': 2.0},
                'serverless': {'min': 2.5, 'max': 12.0, 'typical_min': 4.0, 'typical_max': 8.0}
            }
        }
        
        # Default ranges for unknown GPU types
        self.default_ranges = {
            't1': {'min': 0.05, 'max': 25.0, 'typical_min': 0.5, 'typical_max': 15.0},
            't2': {'min': 0.02, 'max': 15.0, 'typical_min': 0.2, 'typical_max': 10.0},
            'serverless': {'min': 0.10, 'max': 30.0, 'typical_min': 1.0, 'typical_max': 20.0}
        }

        # GPU type aliases for marketplace naming variations (VastAI, etc.)
        self.gpu_type_aliases = {
            # VastAI naming
            'Tesla V100': 'V100',
            'A100 PCIE': 'A100_PCIe',
            'A100 SXM': 'A100_SXM',
            'A100 SXM4': 'A100_SXM',
            'H100 PCIE': 'H100_PCIe',
            'H100 SXM': 'H100_SXM',
            'Tesla P100': 'P100',
            'Tesla P4': 'P4',
            'Tesla P40': 'P40',
            'Tesla T4': 'T4',
            'Quadro P2000': 'Quadro_P2000',
            'Quadro P4000': 'Quadro_P4000',
            'Quadro RTX 6000': 'RTX_6000',
            'Q RTX 6000': 'RTX_6000',
            # Common variations
            'RTX 4090': 'RTX_4090',
            'RTX 3090': 'RTX_3090',
            'RTX 3090 Ti': 'RTX_3090',
            'A6000': 'RTX_A6000',
            'RTX A6000': 'RTX_A6000',
            'RTX A5000': 'RTX_A5000',
            'RTX A4000': 'RTX_A4000',
        }

    def _normalize_gpu_type(self, gpu_type: str) -> str:
        """Normalize GPU type to match our threshold definitions"""
        if not gpu_type:
            return gpu_type
        # Check exact match first
        if gpu_type in self.gpu_type_aliases:
            return self.gpu_type_aliases[gpu_type]
        # Check case-insensitive match
        gpu_upper = gpu_type.upper()
        for alias, normalized in self.gpu_type_aliases.items():
            if alias.upper() == gpu_upper:
                return normalized
        return gpu_type

    def validate_price(self, gpu_type: str, gpu_count: int, price: float, 
                      provider: str = None, pricing_model: str = 'on_demand',
                      price_type: str = 'total_instance') -> ValidationResult:
        """Validate a price for a specific GPU configuration"""
        issues = []
        warnings = []
        
        # Calculate per-GPU price for validation based on price_type
        if price_type == 'per_gpu':
            per_gpu_price = price  # Price is already per-GPU
        else:
            # price_type == 'total_instance' or default
            per_gpu_price = price / (gpu_count if gpu_count and gpu_count > 0 else 1)
        
        # Determine provider tier and pricing model category
        provider_tier = 't1' if provider and provider.lower() in self.t1_providers else 't2'
        
        # For serverless pricing, use dedicated ranges
        if pricing_model == 'serverless':
            model_category = 'serverless'
        else:
            model_category = provider_tier
        
        # Normalize GPU type to handle VastAI and other marketplace naming variations
        gpu_type_normalized = self._normalize_gpu_type(gpu_type)

        # Get price ranges for this GPU type and configuration
        if gpu_type_normalized in self.gpu_price_ranges:
            gpu_ranges = self.gpu_price_ranges[gpu_type_normalized]
            if model_category in gpu_ranges:
                ranges = gpu_ranges[model_category]
            else:
                # Fallback to T2 ranges if specific model category not found
                ranges = gpu_ranges.get('t2', self.default_ranges['t2'])
        else:
            # Use default ranges for unknown GPU types
            ranges = self.default_ranges[model_category]
        
        expected_min = ranges['min']
        expected_max = ranges['max']
        typical_min = ranges['typical_min']
        typical_max = ranges['typical_max']
        
        # Special handling for pricing model variations
        price_adjustment = self._get_pricing_model_adjustment(pricing_model)
        if price_adjustment:
            expected_min *= price_adjustment['min_multiplier']
            expected_max *= price_adjustment['max_multiplier']
            typical_min *= price_adjustment['min_multiplier']
            typical_max *= price_adjustment['max_multiplier']
        
        # Check absolute bounds (per-GPU)
        if per_gpu_price < expected_min:
            issues.append(f"Price ${per_gpu_price:.3f}/GPU is below minimum expected ${expected_min:.3f} for {gpu_type} ({provider_tier} {pricing_model})")
        elif per_gpu_price > expected_max:
            issues.append(f"Price ${per_gpu_price:.3f}/GPU exceeds maximum expected ${expected_max:.3f} for {gpu_type} ({provider_tier} {pricing_model})")
        
        # Check typical bounds for warnings
        if expected_min <= per_gpu_price < typical_min:
            warnings.append(f"Price ${per_gpu_price:.3f}/GPU is unusually low for {gpu_type} (typical {provider_tier}: ${typical_min:.3f}-${typical_max:.3f})")
        elif typical_max < per_gpu_price <= expected_max:
            warnings.append(f"Price ${per_gpu_price:.3f}/GPU is unusually high for {gpu_type} (typical {provider_tier}: ${typical_min:.3f}-${typical_max:.3f})")
        
        # Calculate confidence based on how close to typical range
        if typical_min <= per_gpu_price <= typical_max:
            confidence = 1.0
        elif expected_min <= per_gpu_price <= expected_max:
            # Linear interpolation for confidence
            if per_gpu_price < typical_min:
                confidence = 0.5 + 0.5 * (per_gpu_price - expected_min) / (typical_min - expected_min)
            else:
                confidence = 0.5 + 0.5 * (expected_max - per_gpu_price) / (expected_max - typical_max)
        else:
            confidence = 0.0
        
        return ValidationResult(
            is_valid=len(issues) == 0,
            confidence=confidence,
            issues=issues,
            warnings=warnings,
            metadata={
                'gpu_type': gpu_type,
                'gpu_count': gpu_count,
                'total_price': price,
                'per_gpu_price': per_gpu_price,
                'provider_tier': provider_tier,
                'pricing_model': pricing_model,
                'model_category': model_category,
                'expected_range_per_gpu': [expected_min, expected_max],
                'typical_range_per_gpu': [typical_min, typical_max]
            }
        )
    
    def _get_pricing_model_adjustment(self, pricing_model: str) -> dict:
        """Get pricing adjustments based on pricing model"""
        adjustments = {
            'spot': {'min_multiplier': 0.2, 'max_multiplier': 0.8},  # Spot is 20-80% of on-demand
            'reserved_1yr': {'min_multiplier': 0.6, 'max_multiplier': 0.9},  # Reserved is 60-90% of on-demand
            'reserved_3yr': {'min_multiplier': 0.4, 'max_multiplier': 0.8},  # 3yr reserved is 40-80% of on-demand (Dec 2025: lowered from 0.5)
            'reserved_5yr': {'min_multiplier': 0.3, 'max_multiplier': 0.7},  # 5yr reserved is 30-70% of on-demand (Dec 2025: lowered from 0.4)
            'cud_1yr': {'min_multiplier': 0.5, 'max_multiplier': 0.9},  # Google CUD 1yr (Dec 2025: lowered from 0.6)
            'cud_3yr': {'min_multiplier': 0.4, 'max_multiplier': 0.8},  # Google CUD 3yr can be as low as 44% of on-demand (Dec 2025: lowered from 0.5)
            'clustered': {'min_multiplier': 0.2, 'max_multiplier': 0.7},  # Clustered pricing (bulk/volume discounts)
            'promotional': {'min_multiplier': 0.4, 'max_multiplier': 0.9},  # Promotional pricing
            '6_month': {'min_multiplier': 0.7, 'max_multiplier': 0.95},  # 6 month commitments
            'serverless': {'min_multiplier': 0.8, 'max_multiplier': 3.0},  # Serverless can be 80%-300% due to per-second billing
        }
        return adjustments.get(pricing_model)

class AnomalyDetector:
    """Detects price anomalies using historical data"""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.logger = logging.getLogger(__name__)
    
    def get_db_connection(self):
        """Get database connection"""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    
    def detect_price_anomaly(self, provider: str, instance_type: str,
                           current_price: float, pricing_model: str = None, days_back: int = 7) -> ValidationResult:
        """Detect if current price is anomalous compared to recent history"""
        issues = []
        warnings = []

        # Small providers that typically have very few records - skip statistical validation
        small_providers = {'tensorwave', 'hotaisle', 'seeweb'}
        if provider.lower() in small_providers:
            # For small providers, just do basic sanity checks
            if current_price <= 0 or current_price > 100:  # Basic sanity check
                issues.append(f"Price ${current_price:.3f} is outside reasonable range for small provider")
                return ValidationResult(
                    is_valid=False,
                    confidence=0.3,
                    issues=issues,
                    warnings=[],
                    metadata={'provider_type': 'small', 'skip_statistical': True}
                )
            return ValidationResult(
                is_valid=True,
                confidence=0.9,
                issues=[],
                warnings=[],
                metadata={'provider_type': 'small', 'skip_statistical': True}
            )

        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Get recent price history, filtering by pricing_model if provided
                if pricing_model:
                    cursor.execute("""
                        SELECT price, snapshot_date
                        FROM pricing_history 
                        WHERE provider = ? AND instance_type = ? AND pricing_model = ?
                          AND snapshot_date > datetime('now', '-{} days')
                          AND price > 0
                        ORDER BY snapshot_date DESC
                    """.format(days_back), (provider, instance_type, pricing_model))
                else:
                    cursor.execute("""
                        SELECT price, snapshot_date
                        FROM pricing_history 
                        WHERE provider = ? AND instance_type = ?
                          AND snapshot_date > datetime('now', '-{} days')
                          AND price > 0
                        ORDER BY snapshot_date DESC
                    """.format(days_back), (provider, instance_type))
                
                historical_prices = [row['price'] for row in cursor.fetchall()]
                
                # Check if we have enough historical data (need at least 20 samples for reliable z-score)
                if len(historical_prices) < 20:
                    # Not enough data for reliable statistical anomaly detection
                    # Just check absolute price ranges instead of z-scores
                    return ValidationResult(
                        is_valid=True,
                        confidence=0.8,  # Higher confidence since we're not applying strict statistical tests
                        issues=[],
                        warnings=[] if len(historical_prices) >= 7 else [f"New collector with limited history ({len(historical_prices)} samples)"],
                        metadata={'historical_samples': len(historical_prices), 'skip_zscore': True}
                    )
                
                # Calculate statistics
                hist_mean = mean(historical_prices)
                hist_stdev = stdev(historical_prices) if len(historical_prices) > 1 else 0
                
                # Calculate percentage change from mean
                if hist_mean > 0:
                    pct_change = ((current_price - hist_mean) / hist_mean) * 100
                else:
                    pct_change = 0
                
                # Check for anomalies
                is_anomaly = False
                confidence = 1.0
                
                # Price change > 50%
                if abs(pct_change) > 50:
                    issues.append(f"Price change of {pct_change:.1f}% from historical mean ${hist_mean:.3f}")
                    is_anomaly = True
                    confidence = 0.1
                elif abs(pct_change) > 25:
                    warnings.append(f"Significant price change of {pct_change:.1f}% from historical mean ${hist_mean:.3f}")
                    confidence = 0.6
                
                # Price outside standard deviations with dynamic thresholds based on sample size
                if hist_stdev > 0:
                    z_score = abs(current_price - hist_mean) / hist_stdev

                    # Dynamic thresholds based on sample size
                    if len(historical_prices) >= 100:
                        error_threshold = 5.0  # Strict for mature collectors
                        warning_threshold = 3.0
                    elif len(historical_prices) >= 50:
                        error_threshold = 6.0  # Moderate for developing history
                        warning_threshold = 3.5
                    else:
                        error_threshold = 7.0  # Lenient for new collectors
                        warning_threshold = 4.0

                    if z_score > warning_threshold:
                        if z_score > error_threshold:
                            # Flag as error if exceeds dynamic threshold
                            issues.append(f"Price ${current_price:.3f} is {z_score:.1f} standard deviations from mean (threshold: {error_threshold:.1f})")
                            is_anomaly = True
                            confidence = min(confidence, 0.2)
                        else:
                            # Warning range based on sample size
                            warnings.append(f"Price ${current_price:.3f} is {z_score:.1f} standard deviations from mean")
                            confidence = min(confidence, 0.7)
                
                return ValidationResult(
                    is_valid=not is_anomaly,
                    confidence=confidence,
                    issues=issues,
                    warnings=warnings,
                    metadata={
                        'current_price': current_price,
                        'historical_mean': hist_mean,
                        'historical_stdev': hist_stdev,
                        'percent_change': pct_change,
                        'z_score': z_score if hist_stdev > 0 else 0,
                        'sample_size': len(historical_prices)
                    }
                )
                
        except Exception as e:
            self.logger.error(f"Error detecting anomaly: {e}")
            return ValidationResult(
                is_valid=True,
                confidence=0.5,
                issues=[],
                warnings=[f"Anomaly detection failed: {str(e)}"],
                metadata={}
            )

class DuplicateDetector:
    """Detects duplicate records during insertion"""
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.logger = logging.getLogger(__name__)
    
    def get_db_connection(self):
        """Get database connection"""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    
    def check_duplicate(self, record: Dict[str, Any]) -> ValidationResult:
        """Check if a record is a duplicate of existing data"""
        issues = []
        warnings = []
        
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Check for exact duplicates (same provider, instance, region, price, pricing_model, within last hour)
                # This allows multiple collections per day but prevents rapid duplicates
                cursor.execute("""
                    SELECT COUNT(*) as count
                    FROM pricing_history 
                    WHERE provider = ? AND instance_type = ? AND region = ?
                      AND price = ? AND pricing_model = ?
                      AND datetime(created_at) > datetime('now', '-1 hour')
                """, (
                    record.get('provider'),
                    record.get('instance_type'),
                    record.get('region'),
                    record.get('price'),
                    record.get('pricing_model', 'on_demand')
                ))
                
                exact_count = cursor.fetchone()['count']
                
                if exact_count > 0:
                    # Make duplicates a warning instead of an error
                    warnings.append(f"Duplicate record: {exact_count} identical records found in last hour")
                    self.logger.debug(f"Duplicate detected for {record.get('provider')}:{record.get('instance_type')} "
                                    f"in {record.get('region')} at ${record.get('price')} - found {exact_count} matches in last hour")
                
                # Check for near-duplicates (same provider, instance, region, similar price, same day)
                today = datetime.now().strftime('%Y-%m-%d')
                price_tolerance = 0.01  # $0.01 tolerance
                
                cursor.execute("""
                    SELECT COUNT(*) as count, AVG(price) as avg_price
                    FROM pricing_history 
                    WHERE provider = ? AND instance_type = ? AND region = ?
                      AND date(snapshot_date) = ?
                      AND ABS(price - ?) < ?
                """, (
                    record.get('provider'),
                    record.get('instance_type'),
                    record.get('region'),
                    today,
                    record.get('price'),
                    price_tolerance
                ))
                
                result = cursor.fetchone()
                near_count = result['count']
                
                if near_count > 0 and exact_count == 0:
                    warnings.append(f"Near-duplicate found: {near_count} similar records for today (avg price: ${result['avg_price']:.3f})")
                
                return ValidationResult(
                    is_valid=True,  # Duplicates are now just warnings, not failures
                    confidence=1.0 if exact_count == 0 and near_count == 0 else 0.8 if exact_count > 0 else 0.9,
                    issues=issues,
                    warnings=warnings,
                    metadata={
                        'exact_duplicates': exact_count,
                        'near_duplicates': near_count,
                        'record_key': f"{record.get('provider')}:{record.get('instance_type')}:{record.get('region')}"
                    }
                )
                
        except Exception as e:
            self.logger.error(f"Error checking duplicates: {e}")
            return ValidationResult(
                is_valid=True,
                confidence=0.5,
                issues=[],
                warnings=[f"Duplicate check failed: {str(e)}"],
                metadata={}
            )

class DataQualityValidator:
    """Validates data completeness and quality"""
    
    def validate_record_completeness(self, record: Dict[str, Any]) -> ValidationResult:
        """Validate that a record has all required fields"""
        issues = []
        warnings = []
        
        # Required fields
        required_fields = ['provider', 'instance_type', 'pricing_model', 'price', 'snapshot_date']
        for field in required_fields:
            if not record.get(field):
                issues.append(f"Missing required field: {field}")
        
        # Important optional fields
        important_fields = ['gpu_type', 'region', 'gpu_count']
        for field in important_fields:
            if not record.get(field):
                warnings.append(f"Missing important field: {field}")
        
        # Data format validation
        if record.get('price'):
            try:
                price = float(record['price'])
                if price <= 0:
                    issues.append(f"Invalid price: {price} (must be positive)")
            except (ValueError, TypeError):
                issues.append(f"Invalid price format: {record['price']}")
        
        if record.get('gpu_count'):
            try:
                gpu_count = int(record['gpu_count'])
                if gpu_count <= 0:
                    issues.append(f"Invalid GPU count: {gpu_count} (must be positive)")
            except (ValueError, TypeError):
                issues.append(f"Invalid GPU count format: {record['gpu_count']}")
        
        # Calculate completeness score
        total_fields = len(required_fields) + len(important_fields)
        complete_fields = sum(1 for field in required_fields + important_fields if record.get(field))
        completeness_score = complete_fields / total_fields
        
        return ValidationResult(
            is_valid=len(issues) == 0,
            confidence=completeness_score,
            issues=issues,
            warnings=warnings,
            metadata={
                'completeness_score': completeness_score,
                'required_fields_complete': all(record.get(field) for field in required_fields),
                'total_fields': total_fields,
                'complete_fields': complete_fields
            }
        )

class RealtimeValidator:
    """Main real-time validation system"""
    
    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")
        
        self.db_path = db_path
        self.logger = logging.getLogger(__name__)
        
        # Initialize sub-validators
        self.price_validator = PriceRangeValidator()
        self.anomaly_detector = AnomalyDetector(db_path)
        self.duplicate_detector = DuplicateDetector(db_path)
        self.quality_validator = DataQualityValidator()
        
        # Initialize quality metrics tracking
        self.quality_metrics = {
            'total_validations': 0,
            'passed_validations': 0,
            'failed_validations': 0,
            'average_confidence': 0.0,
            'common_issues': {},
            'last_updated': datetime.now().isoformat(),
            'provider_metrics': {},
            'hourly_stats': {},
            'extreme_price_alerts': [],
            'validation_trends': []
        }
        
        # Enhanced validation thresholds
        self.validation_thresholds = {
            'price_change_critical': 100.0,  # 100% price change triggers critical alert
            'price_change_warning': 50.0,    # 50% price change triggers warning
            'confidence_critical': 0.3,      # Confidence below 30% is critical
            'confidence_warning': 0.6,       # Confidence below 60% is warning
            'duplicate_tolerance': 0.01,     # $0.01 tolerance for duplicate detection
            'anomaly_z_score_critical': 3.0, # Z-score above 3 is critical
            'anomaly_z_score_warning': 2.0   # Z-score above 2 is warning
        }
    
    def validate_record(self, record: Dict[str, Any], 
                       enable_anomaly_detection: bool = True,
                       enable_duplicate_detection: bool = True) -> ValidationResult:
        """Perform comprehensive validation on a single record"""
        # TEMPORARY: Skip validation for AWS to rebuild baseline
        provider = record.get('provider', '')
        if provider.lower() == 'aws':
            self.logger.info(f"Skipping validation for AWS record: provider='{provider}'")
            return ValidationResult(
                is_valid=True,
                confidence=1.0,
                issues=[],
                warnings=["AWS validation temporarily disabled for baseline rebuild"],
                metadata={'skip_reason': 'aws_baseline_rebuild'}
            )
        
        all_issues = []
        all_warnings = []
        confidences = []
        metadata = {}
        
        # 1. Data completeness validation
        completeness_result = self.quality_validator.validate_record_completeness(record)
        all_issues.extend(completeness_result.issues)
        all_warnings.extend(completeness_result.warnings)
        confidences.append(completeness_result.confidence)
        metadata['completeness'] = completeness_result.metadata
        
        # 2. Price range validation
        if record.get('gpu_type') and record.get('price'):
            try:
                price = float(record['price'])
                gpu_count = int(record.get('gpu_count', 1))
                provider = record.get('provider', '')
                pricing_model = record.get('pricing_model', 'on_demand')
                price_type = record.get('price_type', 'total_instance')  # Get price_type from record
                price_result = self.price_validator.validate_price(
                    record['gpu_type'], gpu_count, price, provider, pricing_model, price_type
                )
                all_issues.extend(price_result.issues)
                all_warnings.extend(price_result.warnings)
                confidences.append(price_result.confidence)
                metadata['price_validation'] = price_result.metadata
            except (ValueError, TypeError) as e:
                all_issues.append(f"Price validation failed: {e}")
                confidences.append(0.0)
        
        # 3. Anomaly detection
        if enable_anomaly_detection and record.get('provider') and record.get('instance_type') and record.get('price'):
            try:
                price = float(record['price'])
                anomaly_result = self.anomaly_detector.detect_price_anomaly(
                    record['provider'], record['instance_type'], price, 
                    pricing_model=record.get('pricing_model')
                )
                all_issues.extend(anomaly_result.issues)
                all_warnings.extend(anomaly_result.warnings)
                confidences.append(anomaly_result.confidence)
                metadata['anomaly_detection'] = anomaly_result.metadata
            except Exception as e:
                all_warnings.append(f"Anomaly detection failed: {e}")
                confidences.append(0.8)
        
        # 4. Duplicate detection
        if enable_duplicate_detection:
            duplicate_result = self.duplicate_detector.check_duplicate(record)
            all_issues.extend(duplicate_result.issues)
            all_warnings.extend(duplicate_result.warnings)
            confidences.append(duplicate_result.confidence)
            metadata['duplicate_detection'] = duplicate_result.metadata
        
        # Calculate overall confidence
        overall_confidence = mean(confidences) if confidences else 0.5
        
        # Update quality metrics
        self.quality_metrics['total_validations'] += 1
        if len(all_issues) == 0:
            self.quality_metrics['passed_validations'] += 1
        else:
            self.quality_metrics['failed_validations'] += 1
            
            # Track common issues
            for issue in all_issues:
                issue_type = issue.split(':')[0] if ':' in issue else issue
                self.quality_metrics['common_issues'][issue_type] = \
                    self.quality_metrics['common_issues'].get(issue_type, 0) + 1
        
        # Update average confidence
        total_vals = self.quality_metrics['total_validations']
        current_avg = self.quality_metrics['average_confidence']
        self.quality_metrics['average_confidence'] = \
            (current_avg * (total_vals - 1) + overall_confidence) / total_vals
        
        self.quality_metrics['last_updated'] = datetime.now().isoformat()
        
        return ValidationResult(
            is_valid=len(all_issues) == 0,
            confidence=overall_confidence,
            issues=all_issues,
            warnings=all_warnings,
            metadata=metadata
        )
    
    def validate_batch(self, records: List[Dict[str, Any]]) -> List[ValidationResult]:
        """Validate a batch of records"""
        results = []
        
        for record in records:
            try:
                result = self.validate_record(record)
                results.append(result)
            except Exception as e:
                self.logger.error(f"Error validating record: {e}")
                results.append(ValidationResult(
                    is_valid=False,
                    confidence=0.0,
                    issues=[f"Validation error: {str(e)}"],
                    warnings=[],
                    metadata={'record': record}
                ))
        
        return results
    
    def get_quality_metrics(self) -> Dict[str, Any]:
        """Get current quality metrics"""
        return self.quality_metrics.copy()
    
    def reset_quality_metrics(self):
        """Reset quality metrics counters"""
        self.quality_metrics = {
            'total_validations': 0,
            'passed_validations': 0,
            'failed_validations': 0,
            'average_confidence': 0.0,
            'common_issues': {},
            'last_updated': datetime.now().isoformat()
        }
    
    def log_validation_result(self, result: ValidationResult, record: Dict[str, Any]):
        """Log validation results for monitoring"""
        provider = record.get('provider', 'unknown')
        instance_type = record.get('instance_type', 'unknown')
        
        if result.issues:
            self.logger.warning(f"Validation issues for {provider}:{instance_type}: {'; '.join(result.issues)}")
        
        if result.warnings:
            self.logger.info(f"Validation warnings for {provider}:{instance_type}: {'; '.join(result.warnings)}")
        
        if result.confidence < self.validation_thresholds['confidence_critical']:
            self.logger.error(f"Critical low confidence validation ({result.confidence:.2f}) for {provider}:{instance_type}")
        elif result.confidence < self.validation_thresholds['confidence_warning']:
            self.logger.warning(f"Low confidence validation ({result.confidence:.2f}) for {provider}:{instance_type}")
        
        # Update provider-specific metrics
        self._update_provider_metrics(provider, result)
        
        # Check for extreme price changes that need immediate alerting
        self._check_extreme_price_changes(record, result)
    
    def _update_provider_metrics(self, provider: str, result: ValidationResult):
        """Update provider-specific validation metrics"""
        if provider not in self.quality_metrics['provider_metrics']:
            self.quality_metrics['provider_metrics'][provider] = {
                'total_validations': 0,
                'passed_validations': 0,
                'failed_validations': 0,
                'average_confidence': 0.0,
                'last_validation': datetime.now().isoformat(),
                'common_issues': {}
            }
        
        provider_metrics = self.quality_metrics['provider_metrics'][provider]
        provider_metrics['total_validations'] += 1
        provider_metrics['last_validation'] = datetime.now().isoformat()
        
        if result.is_valid:
            provider_metrics['passed_validations'] += 1
        else:
            provider_metrics['failed_validations'] += 1
            
            # Track common issues per provider
            for issue in result.issues:
                issue_type = issue.split(':')[0] if ':' in issue else issue
                provider_metrics['common_issues'][issue_type] = \
                    provider_metrics['common_issues'].get(issue_type, 0) + 1
        
        # Update average confidence
        total = provider_metrics['total_validations']
        current_avg = provider_metrics['average_confidence']
        provider_metrics['average_confidence'] = \
            (current_avg * (total - 1) + result.confidence) / total
    
    def _check_extreme_price_changes(self, record: Dict[str, Any], result: ValidationResult):
        """Check for extreme price changes that need immediate alerting"""
        if not result.metadata or 'anomaly_detection' not in result.metadata:
            return
        
        anomaly_data = result.metadata['anomaly_detection']
        percent_change = anomaly_data.get('percent_change', 0)
        
        if abs(percent_change) > self.validation_thresholds['price_change_critical']:
            alert = {
                'timestamp': datetime.now().isoformat(),
                'provider': record.get('provider'),
                'instance_type': record.get('instance_type'),
                'price': record.get('price'),
                'percent_change': percent_change,
                'severity': 'critical',
                'message': f"Extreme price change: {percent_change:.1f}% for {record.get('provider')}:{record.get('instance_type')}"
            }
            
            self.quality_metrics['extreme_price_alerts'].append(alert)
            self.logger.error(alert['message'])
            
            # Keep only last 50 alerts
            if len(self.quality_metrics['extreme_price_alerts']) > 50:
                self.quality_metrics['extreme_price_alerts'] = \
                    self.quality_metrics['extreme_price_alerts'][-50:]
    
    def get_provider_validation_summary(self, provider: str = None) -> Dict[str, Any]:
        """Get validation summary for a specific provider or all providers"""
        if provider:
            return self.quality_metrics['provider_metrics'].get(provider, {})
        else:
            return self.quality_metrics['provider_metrics']
    
    def get_validation_trends(self, hours: int = 24) -> List[Dict[str, Any]]:
        """Get validation trends over the last N hours"""
        return self.quality_metrics['validation_trends'][-hours:]
    
    def get_extreme_price_alerts(self, hours: int = 24) -> List[Dict[str, Any]]:
        """Get extreme price change alerts from the last N hours"""
        cutoff_time = datetime.now() - timedelta(hours=hours)
        return [
            alert for alert in self.quality_metrics['extreme_price_alerts']
            if datetime.fromisoformat(alert['timestamp']) > cutoff_time
        ]
    
    def get_validation_health_status(self) -> Dict[str, Any]:
        """Get overall validation system health status"""
        total_validations = self.quality_metrics['total_validations']
        passed_validations = self.quality_metrics['passed_validations']
        
        if total_validations == 0:
            pass_rate = 0.0
            status = 'no_data'
        else:
            pass_rate = passed_validations / total_validations
            
            if pass_rate >= 0.95:
                status = 'excellent'
            elif pass_rate >= 0.90:
                status = 'good'
            elif pass_rate >= 0.80:
                status = 'fair'
            elif pass_rate >= 0.60:
                status = 'poor'
            else:
                status = 'critical'
        
        return {
            'status': status,
            'pass_rate': pass_rate,
            'total_validations': total_validations,
            'passed_validations': passed_validations,
            'failed_validations': self.quality_metrics['failed_validations'],
            'average_confidence': self.quality_metrics['average_confidence'],
            'last_updated': self.quality_metrics['last_updated'],
            'active_providers': len(self.quality_metrics['provider_metrics']),
            'extreme_alerts_count': len(self.quality_metrics['extreme_price_alerts'])
        }

# Global validator instance
validator = RealtimeValidator()