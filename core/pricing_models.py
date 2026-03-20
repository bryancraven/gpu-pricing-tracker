#!/usr/bin/env python3
"""
Standardized pricing model definitions for consistency across all collectors
"""

from enum import Enum
from typing import Optional

class PricingModel:
    """Standard pricing model names to use across all collectors"""
    
    # Primary pricing models
    ON_DEMAND = 'on_demand'          # Pay as you go, no commitment
    SPOT = 'spot'                     # Variable pricing, can be terminated
    SERVERLESS = 'serverless'         # Pay per request/execution
    
    # Reserved/Commitment models (time-based)
    RESERVED_1YR = 'reserved_1yr'     # 1 year commitment
    RESERVED_3YR = 'reserved_3yr'     # 3 year commitment
    THREE_MONTH = '3_month'           # 3 month commitment
    SIX_MONTH = '6_month'             # 6 month commitment
    TWO_YEAR = '2_year'               # 2 year commitment
    THREE_YEAR = '3_year'             # 3 year commitment
    
    # Cloud-specific commitment models
    CUD_1YR = 'cud_1yr'              # Google Cloud Committed Use Discount 1yr
    CUD_3YR = 'cud_3yr'              # Google Cloud Committed Use Discount 3yr
    SUD_1YR = 'sud_1yr'              # Google Cloud Sustained Use Discount 1yr
    SUD_3YR = 'sud_3yr'              # Google Cloud Sustained Use Discount 3yr
    
    # AWS-specific reserved options
    RESERVED_NO_UPFRONT_1YR = 'reserved_no_upfront_1yr'
    RESERVED_NO_UPFRONT_3YR = 'reserved_no_upfront_3yr'
    RESERVED_PARTIAL_UPFRONT_1YR = 'reserved_partial_upfront_1yr'
    RESERVED_PARTIAL_UPFRONT_3YR = 'reserved_partial_upfront_3yr'
    RESERVED_ALL_UPFRONT_1YR = 'reserved_all_upfront_1yr'
    RESERVED_ALL_UPFRONT_3YR = 'reserved_all_upfront_3yr'
    
    # AWS Capacity Blocks - fixed time blocks with specific start/end
    CAPACITY_BLOCK = 'capacity_block'  # AWS EC2 Capacity Blocks for ML
    
    # Contract-based pricing models
    MONTHLY_CONTRACT = 'monthly_contract'   # Monthly contract commitment
    WEEKLY_CONTRACT = 'weekly_contract'     # Weekly contract commitment
    DAILY_CONTRACT = 'daily_contract'       # Daily contract commitment

    # Special pricing models
    PROMOTIONAL = 'promotional'       # Special promotional pricing
    CLUSTERED = 'clustered'           # Multi-node cluster pricing
    
    @classmethod
    def normalize(cls, value: str) -> Optional[str]:
        """
        Normalize various pricing model strings to standard values
        
        Args:
            value: Raw pricing model string
            
        Returns:
            Standardized pricing model string or None if unrecognized
        """
        if not value:
            return cls.ON_DEMAND
        
        # Convert to lowercase and strip whitespace
        normalized = value.lower().strip()
        
        # Map common variations to standard values
        mappings = {
            # On-demand variations
            'on-demand': cls.ON_DEMAND,
            'on demand': cls.ON_DEMAND,
            'ondemand': cls.ON_DEMAND,
            'on_demand': cls.ON_DEMAND,
            
            # Spot variations
            'spot': cls.SPOT,
            'spot-instance': cls.SPOT,
            'spot_instance': cls.SPOT,
            'preemptible': cls.SPOT,  # GCP terminology
            'interruptible': cls.SPOT,  # Vast.ai terminology
            
            # Serverless variations
            'serverless': cls.SERVERLESS,
            'server-less': cls.SERVERLESS,
            'pay-per-use': cls.SERVERLESS,
            
            # Reserved variations
            'reserved': cls.RESERVED_1YR,
            'reserved_1yr': cls.RESERVED_1YR,
            'reserved-1yr': cls.RESERVED_1YR,
            'reserved_1_year': cls.RESERVED_1YR,
            'reserved_3yr': cls.RESERVED_3YR,
            'reserved-3yr': cls.RESERVED_3YR,
            'reserved_3_year': cls.RESERVED_3YR,
            'reserved_commitment': cls.RESERVED_1YR,
            
            # Commitment variations
            '3_month': cls.THREE_MONTH,
            '3month': cls.THREE_MONTH,
            '3-month': cls.THREE_MONTH,
            'three_month': cls.THREE_MONTH,
            'reserved_3mo': cls.THREE_MONTH,
            '6_month': cls.SIX_MONTH,
            '6month': cls.SIX_MONTH,
            '6-month': cls.SIX_MONTH,
            'six_month': cls.SIX_MONTH,
            'reserved_6mo': cls.SIX_MONTH,
            'contract_6mo': cls.SIX_MONTH,
            '2_year': cls.TWO_YEAR,
            '2year': cls.TWO_YEAR,
            '2-year': cls.TWO_YEAR,
            'two_year': cls.TWO_YEAR,
            'reserved_2yr': cls.TWO_YEAR,
            '3_year': cls.THREE_YEAR,
            '3year': cls.THREE_YEAR,
            '3-year': cls.THREE_YEAR,
            'three_year': cls.THREE_YEAR,
            
            # Cloud-specific
            'cud_1yr': cls.CUD_1YR,
            'cud-1yr': cls.CUD_1YR,
            'cud_3yr': cls.CUD_3YR,
            'cud-3yr': cls.CUD_3YR,
            'sud_1yr': cls.SUD_1YR,
            'sud_3yr': cls.SUD_3YR,
            
            # AWS Capacity Blocks
            'capacity_block': cls.CAPACITY_BLOCK,
            'capacity_blocks': cls.CAPACITY_BLOCK,
            'capacity-block': cls.CAPACITY_BLOCK,
            'capacity-blocks': cls.CAPACITY_BLOCK,
            
            # Contract-based
            'monthly_contract': cls.MONTHLY_CONTRACT,
            'weekly_contract': cls.WEEKLY_CONTRACT,
            'daily_contract': cls.DAILY_CONTRACT,

            # Special
            'promotional': cls.PROMOTIONAL,
            'promo': cls.PROMOTIONAL,
            'clustered': cls.CLUSTERED,
            'cluster': cls.CLUSTERED,
        }
        
        return mappings.get(normalized, normalized)
    
    @classmethod
    def is_commitment_based(cls, model: str) -> bool:
        """Check if a pricing model involves a time commitment"""
        commitment_models = {
            cls.RESERVED_1YR, cls.RESERVED_3YR,
            cls.THREE_MONTH, cls.SIX_MONTH, cls.TWO_YEAR, cls.THREE_YEAR,
            cls.MONTHLY_CONTRACT, cls.WEEKLY_CONTRACT, cls.DAILY_CONTRACT,
            cls.CUD_1YR, cls.CUD_3YR,
            cls.RESERVED_NO_UPFRONT_1YR, cls.RESERVED_NO_UPFRONT_3YR,
            cls.RESERVED_PARTIAL_UPFRONT_1YR, cls.RESERVED_PARTIAL_UPFRONT_3YR,
            cls.RESERVED_ALL_UPFRONT_1YR, cls.RESERVED_ALL_UPFRONT_3YR,
            cls.CAPACITY_BLOCK  # AWS Capacity Blocks are time-based commitments
        }
        return model in commitment_models
    
    @classmethod
    def is_variable_pricing(cls, model: str) -> bool:
        """Check if a pricing model has variable/dynamic pricing"""
        variable_models = {cls.SPOT, cls.SERVERLESS}
        return model in variable_models


class PriceType:
    """Standard price type definitions"""
    
    TOTAL_INSTANCE = 'total_instance'  # Price for the entire instance
    PER_GPU = 'per_gpu'                # Price per individual GPU
    PER_REQUEST = 'per_request'         # Price per request (serverless)
    PER_TOKEN = 'per_token'             # Price per token (LLM services)
    
    @classmethod
    def normalize(cls, value: str) -> str:
        """Normalize price type strings"""
        if not value:
            return cls.TOTAL_INSTANCE
        
        normalized = value.lower().strip()
        
        mappings = {
            'total': cls.TOTAL_INSTANCE,
            'total_instance': cls.TOTAL_INSTANCE,
            'instance': cls.TOTAL_INSTANCE,
            'per_gpu': cls.PER_GPU,
            'per-gpu': cls.PER_GPU,
            'gpu': cls.PER_GPU,
            'per_request': cls.PER_REQUEST,
            'per-request': cls.PER_REQUEST,
            'request': cls.PER_REQUEST,
            'per_token': cls.PER_TOKEN,
            'per-token': cls.PER_TOKEN,
            'token': cls.PER_TOKEN,
        }
        
        return mappings.get(normalized, cls.TOTAL_INSTANCE)