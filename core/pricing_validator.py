#!/usr/bin/env python3
"""
GPU Pricing Validator
Validates pricing data to catch anomalies and prevent bad data from entering the database
"""

import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

class PricingValidator:
    """Validates GPU pricing data for reasonableness"""
    
    def __init__(self):
        # Define reasonable price boundaries per GPU per hour
        # Format: (min_price, max_price, typical_range)
        # Updated August 2025 based on actual data analysis
        # Note: T1 CSPs (AWS/Azure/GCP/OCI) typically have higher prices than T2 providers
        self.gpu_price_boundaries = {
            # Latest generation GPUs - adjusted for T1 premium pricing
            "B200": (0.10, 20.00, (3.50, 8.00)),           # NVIDIA Blackwell (T1 can go high)
            "GB200": (8.00, 25.00, (10.00, 15.00)),        # Grace Blackwell Superchip
            "H200": (0.50, 18.00, (3.00, 8.00)),           # NVIDIA H200 (T1 up to $14.44 seen)
            "H200_SXM": (0.50, 18.00, (3.00, 8.00)),       # NVIDIA H200 SXM
            "GH200": (3.00, 20.00, (4.00, 10.00)),         # Grace Hopper Superchip
            "H100": (0.50, 16.00, (2.00, 6.00)),           # NVIDIA H100 (T1 up to $15.98 seen)
            "H100_SXM": (0.50, 16.00, (2.00, 6.00)),       # NVIDIA H100 SXM
            "H100_PCIe": (0.50, 12.00, (1.80, 5.00)),      # NVIDIA H100 PCIe
            
            # AMD GPUs
            "MI300X": (1.50, 8.00, (2.00, 4.00)),          # AMD MI300X
            "MI325X": (2.00, 10.00, (3.00, 5.00)),         # AMD MI325X
            "MI250X": (1.00, 5.00, (1.50, 3.00)),          # AMD MI250X
            
            # Previous generation high-end - adjusted for actual data
            "A100": (0.50, 8.00, (1.00, 3.00)),            # NVIDIA A100 (T1 can be lower)
            "A100_SXM": (0.20, 25.00, (1.00, 4.00)),       # NVIDIA A100 SXM (AWS up to $23.65!)
            "A100_PCIe": (0.15, 8.00, (0.90, 2.50)),       # NVIDIA A100 PCIe (T2 competitive)
            "A100_80GB_SXM": (0.20, 10.00, (1.50, 4.00)),  # A100 80GB SXM
            "A100_80GB_PCIE": (0.20, 8.00, (1.20, 3.00)),  # A100 80GB PCIe
            "A100_40GB_PCIE": (0.15, 6.00, (0.90, 2.50)),  # A100 40GB PCIe
            
            # Mid-range professional - adjusted for competitive T2 pricing
            "V100": (0.35, 6.00, (0.50, 1.50)),            # NVIDIA V100 (T1 premium seen)
            "V100_SXM": (0.35, 6.00, (0.50, 1.50)),        # NVIDIA V100 SXM
            "L40S": (0.05, 7.00, (0.80, 2.00)),            # NVIDIA L40S (Wide range seen)
            "L40": (0.10, 5.00, (0.70, 1.80)),             # NVIDIA L40
            "A40": (0.05, 4.00, (0.60, 1.50)),             # NVIDIA A40 (T2 very competitive)
            "A6000": (0.20, 4.00, (0.70, 2.00)),           # NVIDIA A6000
            "A10": (0.20, 3.00, (0.40, 1.20)),             # NVIDIA A10
            
            # Consumer/Gaming GPUs
            "RTX_4090": (0.30, 2.00, (0.40, 1.00)),        # RTX 4090
            "RTX_4080": (0.25, 1.50, (0.35, 0.80)),        # RTX 4080
            "RTX_4070": (0.20, 1.20, (0.30, 0.60)),        # RTX 4070
            "RTX_3090": (0.20, 1.50, (0.30, 0.80)),        # RTX 3090
            "RTX_6000": (0.40, 2.50, (0.50, 1.50)),        # RTX 6000
            "RTX_PRO_6000": (0.50, 3.00, (0.60, 1.80)),    # RTX Pro 6000
            "RTX_PRO_6000_Server": (0.60, 3.50, (0.70, 2.00)),  # RTX Pro 6000 Server
            
            # AWS custom chips
            "Trainium_v1": (0.20, 2.00, (0.30, 1.00)),     # AWS Trainium v1
            "Trainium_v2": (0.30, 3.00, (0.50, 1.50)),     # AWS Trainium v2
            "Inferentia_2": (0.10, 1.00, (0.15, 0.50)),    # AWS Inferentia 2
            
            # Google TPUs
            "TPU_v5e": (0.50, 3.00, (0.70, 1.50)),         # Google TPU v5e
            "TPU_v4": (1.00, 5.00, (1.50, 3.00)),          # Google TPU v4
            
            # Older/Budget GPUs
            "T4": (0.10, 1.00, (0.15, 0.50)),              # NVIDIA T4
            "P100": (0.30, 2.00, (0.40, 1.00)),            # NVIDIA P100
        }
        
        # Pricing model adjustments (relative to on-demand)
        self.pricing_model_factors = {
            "on_demand": 1.0,
            "spot": (0.20, 0.80),          # Spot is typically 20-80% of on-demand
            "reserved": (0.50, 0.90),       # Reserved is typically 50-90% of on-demand
            "reserved_1yr": (0.60, 0.85),   # 1-year reserved
            "reserved_3yr": (0.40, 0.70),   # 3-year reserved
            "capacity_block": (0.60, 0.90), # Capacity blocks
            "cud_1yr": (0.60, 0.85),        # GCP committed use 1yr
            "cud_3yr": (0.40, 0.70),        # GCP committed use 3yr
        }
        
    def validate_pricing(self, record: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """
        Validate a pricing record - generates warnings but doesn't reject data

        Returns:
            Tuple of (is_valid, warning_message) where:
            - is_valid (bool): True if price passes validation, False if anomalous
            - warning_message (Optional[str]): Description of anomaly if is_valid=False, None otherwise
        """
        try:
            provider = record.get('provider', 'unknown')
            instance_type = record.get('instance_type', 'unknown')
            gpu_type = record.get('gpu_type')
            gpu_count = record.get('gpu_count', 0)
            price = record.get('price', 0)
            pricing_model = record.get('pricing_model', 'on_demand')
            
            # Skip validation if essential fields are missing
            if not gpu_type or gpu_count <= 0 or price <= 0:
                return True, None  # Don't reject, just skip validation
            
            # Calculate per-GPU price
            price_per_gpu = price / gpu_count
            
            # Determine provider tier
            is_t1_provider = provider in ['aws', 'azure', 'gcp', 'oci']
            
            # Get boundaries for this GPU type
            if gpu_type not in self.gpu_price_boundaries:
                # Unknown GPU type - use lenient boundaries
                min_price, max_price = 0.05, 30.00
                logger.debug(f"Unknown GPU type {gpu_type}, using default boundaries")
            else:
                min_price, max_price, _ = self.gpu_price_boundaries[gpu_type]
                
            # Adjust boundaries for T1 vs T2 providers
            if is_t1_provider:
                # T1 providers can have higher prices (premium)
                max_price *= 1.2  # Allow 20% higher for T1
            else:
                # T2 providers often have lower prices (competitive)
                min_price *= 0.7  # Allow 30% lower for T2
            
            # Adjust boundaries based on pricing model
            if pricing_model in self.pricing_model_factors and pricing_model != "on_demand":
                factor = self.pricing_model_factors[pricing_model]
                if isinstance(factor, tuple):
                    min_factor, max_factor = factor
                else:
                    min_factor = max_factor = factor
                min_price *= min_factor
                max_price *= max_factor
            
            # Check if price is within boundaries
            if price_per_gpu < min_price:
                error_msg = (f"{provider} {instance_type}: ${price_per_gpu:.4f}/GPU "
                           f"below minimum ${min_price:.2f} for {gpu_type} {pricing_model}")
                logger.warning(error_msg)
                return False, error_msg
                
            if price_per_gpu > max_price:
                error_msg = (f"{provider} {instance_type}: ${price_per_gpu:.4f}/GPU "
                           f"above maximum ${max_price:.2f} for {gpu_type} {pricing_model}")
                logger.warning(error_msg)
                return False, error_msg
            
            # Additional checks for extreme values
            if price > 5000:  # No instance should cost more than $5000/hour total
                error_msg = f"{provider} {instance_type}: Total price ${price}/hr unrealistic"
                logger.warning(error_msg)
                return False, error_msg
            
            # Check for reserved > on-demand pricing anomaly
            if pricing_model in ["reserved", "reserved_1yr", "reserved_3yr"]:
                # Reserved should never be more expensive than on-demand typical range
                if gpu_type in self.gpu_price_boundaries:
                    _, _, typical_range = self.gpu_price_boundaries[gpu_type]
                    typical_max = typical_range[1]
                    if price_per_gpu > typical_max * 1.2:  # Allow 20% margin
                        error_msg = (f"{provider} {instance_type}: Reserved price ${price_per_gpu:.2f}/GPU "
                                   f"exceeds typical on-demand max ${typical_max:.2f}")
                        logger.warning(error_msg)
                        return False, error_msg
            
            return True, None
            
        except Exception as e:
            logger.error(f"Error validating pricing record: {e}")
            return True, None  # Don't reject on validation errors
    
    def suggest_correction(self, record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Suggest a corrected price if the current one is invalid
        
        Returns:
            Corrected record or None if no correction possible
        """
        gpu_type = record.get('gpu_type')
        gpu_count = record.get('gpu_count', 0)
        price = record.get('price', 0)
        pricing_model = record.get('pricing_model', 'on_demand')
        
        if not gpu_type or gpu_count <= 0:
            return None
        
        price_per_gpu = price / gpu_count
        
        # Get typical range for this GPU
        if gpu_type in self.gpu_price_boundaries:
            _, _, typical_range = self.gpu_price_boundaries[gpu_type]
            typical_min, typical_max = typical_range
            
            # Adjust for pricing model
            if pricing_model in self.pricing_model_factors and pricing_model != "on_demand":
                factor = self.pricing_model_factors[pricing_model]
                if isinstance(factor, tuple):
                    min_factor, max_factor = factor
                    typical_min *= (min_factor + max_factor) / 2
                    typical_max *= (min_factor + max_factor) / 2
            
            # If price is way off, suggest typical price
            if price_per_gpu < typical_min * 0.5 or price_per_gpu > typical_max * 2:
                suggested_per_gpu = (typical_min + typical_max) / 2
                corrected_record = record.copy()
                corrected_record['price'] = suggested_per_gpu * gpu_count
                corrected_record['validation_note'] = f"Price corrected from ${price:.2f} to ${corrected_record['price']:.2f}"
                return corrected_record
        
        return None
    
    def get_price_statistics(self, gpu_type: str) -> Dict[str, Any]:
        """Get price statistics for a GPU type"""
        if gpu_type not in self.gpu_price_boundaries:
            return {"error": f"Unknown GPU type: {gpu_type}"}
        
        min_price, max_price, typical_range = self.gpu_price_boundaries[gpu_type]
        
        return {
            "gpu_type": gpu_type,
            "min_price": min_price,
            "max_price": max_price,
            "typical_min": typical_range[0],
            "typical_max": typical_range[1],
            "typical_average": (typical_range[0] + typical_range[1]) / 2
        }

# Singleton instance
_validator = None

def get_validator() -> PricingValidator:
    """Get or create the pricing validator instance"""
    global _validator
    if _validator is None:
        _validator = PricingValidator()
    return _validator

def validate_pricing_record(record: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Convenience function to validate a pricing record"""
    validator = get_validator()
    return validator.validate_pricing(record)

def suggest_price_correction(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convenience function to suggest a price correction"""
    validator = get_validator()
    return validator.suggest_correction(record)

if __name__ == "__main__":
    # Test the validator
    logging.basicConfig(level=logging.INFO)
    
    validator = PricingValidator()
    
    # Test cases
    test_records = [
        {"provider": "test", "instance_type": "h100-8x", "gpu_type": "H100", "gpu_count": 8, "price": 0.05, "pricing_model": "on_demand"},  # Too low
        {"provider": "test", "instance_type": "h100-8x", "gpu_type": "H100", "gpu_count": 8, "price": 24.0, "pricing_model": "on_demand"},  # Good
        {"provider": "test", "instance_type": "h100-8x", "gpu_type": "H100", "gpu_count": 8, "price": 200.0, "pricing_model": "on_demand"},  # Too high
        {"provider": "test", "instance_type": "h100-8x", "gpu_type": "H100", "gpu_count": 8, "price": 12.0, "pricing_model": "spot"},  # Good spot
        {"provider": "test", "instance_type": "mi300x-8x", "gpu_type": "MI300X", "gpu_count": 8, "price": 20.0, "pricing_model": "reserved_1yr"},  # Good reserved
    ]
    
    for record in test_records:
        is_valid, error = validator.validate_pricing(record)
        status = "✓" if is_valid else "✗"
        print(f"{status} {record['instance_type']}: ${record['price']:.2f} ({record['pricing_model']}) - {error or 'Valid'}")
        
        if not is_valid:
            correction = validator.suggest_correction(record)
            if correction:
                print(f"  → Suggested: ${correction['price']:.2f}")