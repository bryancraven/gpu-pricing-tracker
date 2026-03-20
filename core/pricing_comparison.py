#!/usr/bin/env python3
"""
Pricing Comparison Heuristics
Provides consistent rules for comparing AWS reserved pricing with other clouds
"""

import logging
from typing import Dict, List, Any, Optional, Tuple
from enum import Enum

logger = logging.getLogger(__name__)

class ComparisonHeuristic(Enum):
    """Available heuristics for AWS reserved pricing comparisons"""
    NO_UPFRONT = "no_upfront"           # Use only No Upfront prices (no capital required)
    BEST_VALUE = "best_value"           # Use lowest effective hourly rate (typically All Upfront)
    WEIGHTED_AVERAGE = "weighted_average"  # Average of all payment options
    MOST_COMMON = "most_common"         # No Upfront for 1yr, Partial for 3yr (most common choices)

class PricingComparison:
    """Handles fair pricing comparisons between AWS and other clouds"""
    
    # Default heuristic for comparisons
    DEFAULT_HEURISTIC = ComparisonHeuristic.NO_UPFRONT
    
    # Heuristic explanations for reports
    HEURISTIC_DESCRIPTIONS = {
        ComparisonHeuristic.NO_UPFRONT: "AWS No Upfront pricing (no capital commitment required)",
        ComparisonHeuristic.BEST_VALUE: "AWS best value pricing (lowest effective hourly rate)",
        ComparisonHeuristic.WEIGHTED_AVERAGE: "AWS average across all payment options",
        ComparisonHeuristic.MOST_COMMON: "AWS typical choice (No Upfront for 1yr, Partial for 3yr)"
    }
    
    @classmethod
    def get_comparable_aws_price(cls, 
                                 aws_prices: List[Dict[str, Any]], 
                                 heuristic: ComparisonHeuristic = None) -> Tuple[float, str]:
        """
        Get a single comparable AWS price from multiple payment options
        
        Args:
            aws_prices: List of AWS pricing records for same instance/region/contract
            heuristic: Which comparison heuristic to use
            
        Returns:
            Tuple of (price, description of heuristic used)
        """
        if not aws_prices:
            return (0.0, "No AWS pricing available")
        
        if heuristic is None:
            heuristic = cls.DEFAULT_HEURISTIC
        
        # Group by payment option
        by_payment = {}
        for record in aws_prices:
            payment_opt = record.get('payment_option', 'unknown')
            if payment_opt not in by_payment or record['price'] < by_payment[payment_opt]['price']:
                by_payment[payment_opt] = record
        
        # Apply heuristic
        if heuristic == ComparisonHeuristic.NO_UPFRONT:
            if 'no_upfront' in by_payment:
                price = by_payment['no_upfront']['price']
                desc = "No Upfront payment"
            else:
                # Fallback to highest price (most conservative)
                price = max(r['price'] for r in aws_prices)
                desc = "Highest rate (No Upfront unavailable)"
                
        elif heuristic == ComparisonHeuristic.BEST_VALUE:
            # Lowest hourly rate (typically All Upfront)
            price = min(r['price'] for r in aws_prices)
            payment_opt = next((r.get('payment_option') for r in aws_prices if r['price'] == price), 'unknown')
            desc = f"Best value ({payment_opt.replace('_', ' ').title()})"
            
        elif heuristic == ComparisonHeuristic.WEIGHTED_AVERAGE:
            # Simple average across all payment options
            price = sum(r['price'] for r in aws_prices) / len(aws_prices)
            desc = f"Average of {len(aws_prices)} payment options"
            
        elif heuristic == ComparisonHeuristic.MOST_COMMON:
            # Use typical customer choices
            contract = aws_prices[0].get('contract_length', '')
            if '1_year' in contract:
                # 1-year: typically No Upfront
                if 'no_upfront' in by_payment:
                    price = by_payment['no_upfront']['price']
                    desc = "1yr No Upfront (typical choice)"
                else:
                    price = max(r['price'] for r in aws_prices)
                    desc = "1yr highest rate"
            else:
                # 3-year: typically Partial Upfront
                if 'partial_upfront' in by_payment:
                    price = by_payment['partial_upfront']['price']
                    desc = "3yr Partial Upfront (typical choice)"
                elif 'no_upfront' in by_payment:
                    price = by_payment['no_upfront']['price']
                    desc = "3yr No Upfront"
                else:
                    price = sum(r['price'] for r in aws_prices) / len(aws_prices)
                    desc = "3yr average"
        
        return (price, desc)
    
    @classmethod
    def compare_providers(cls, 
                         aws_prices: List[Dict[str, Any]], 
                         other_price: float,
                         other_provider: str,
                         heuristic: ComparisonHeuristic = None) -> Dict[str, Any]:
        """
        Compare AWS pricing with another provider
        
        Returns:
            Comparison results with heuristic explanation
        """
        if heuristic is None:
            heuristic = cls.DEFAULT_HEURISTIC
        
        aws_price, aws_desc = cls.get_comparable_aws_price(aws_prices, heuristic)
        
        if aws_price > 0:
            savings_pct = ((aws_price - other_price) / aws_price) * 100
            price_ratio = other_price / aws_price
        else:
            savings_pct = 0
            price_ratio = 0
        
        return {
            "aws_price": aws_price,
            "aws_description": aws_desc,
            "other_price": other_price,
            "other_provider": other_provider,
            "savings_percent": savings_pct,
            "price_ratio": price_ratio,
            "heuristic": heuristic.value,
            "heuristic_description": cls.HEURISTIC_DESCRIPTIONS[heuristic],
            "comparison_note": cls._get_comparison_note(savings_pct, other_provider)
        }
    
    @classmethod
    def _get_comparison_note(cls, savings_pct: float, provider: str) -> str:
        """Generate a human-readable comparison note"""
        if savings_pct > 0:
            return f"{provider} is {abs(savings_pct):.1f}% cheaper than AWS"
        elif savings_pct < 0:
            return f"{provider} is {abs(savings_pct):.1f}% more expensive than AWS"
        else:
            return f"{provider} pricing matches AWS"
    
    @classmethod
    def get_heuristic_note(cls, heuristic: ComparisonHeuristic = None) -> str:
        """Get a note explaining which heuristic is being used"""
        if heuristic is None:
            heuristic = cls.DEFAULT_HEURISTIC
        
        return f"Note: AWS comparison uses {cls.HEURISTIC_DESCRIPTIONS[heuristic]}"
    
    @classmethod
    def filter_aws_for_comparison(cls, pricing_records: List[Dict[str, Any]], 
                                  heuristic: ComparisonHeuristic = None) -> List[Dict[str, Any]]:
        """
        Filter AWS pricing records for comparison based on heuristic
        Returns one price per instance/region/contract combination
        """
        if heuristic is None:
            heuristic = cls.DEFAULT_HEURISTIC
        
        # Group by instance/region/contract
        grouped = {}
        for record in pricing_records:
            if record.get('provider') != 'aws' or record.get('pricing_model') != 'reserved':
                # Pass through non-AWS or non-reserved records
                continue
                
            key = (record['instance_type'], record['region'], record.get('contract_length'))
            if key not in grouped:
                grouped[key] = []
            grouped[key].append(record)
        
        # Apply heuristic to each group
        filtered = []
        for key, group in grouped.items():
            comparable_price, description = cls.get_comparable_aws_price(group, heuristic)
            
            # Create a single representative record
            representative = group[0].copy()
            representative['price'] = comparable_price
            representative['payment_option'] = description
            representative['comparison_heuristic'] = heuristic.value
            filtered.append(representative)
        
        return filtered

# Convenience functions for common comparisons

def get_aws_comparable_price(aws_prices: List[Dict[str, Any]], 
                            heuristic: str = "no_upfront") -> Tuple[float, str]:
    """
    Get comparable AWS price using specified heuristic
    
    Args:
        aws_prices: List of AWS pricing records
        heuristic: "no_upfront", "best_value", "weighted_average", or "most_common"
    """
    heuristic_enum = ComparisonHeuristic(heuristic)
    return PricingComparison.get_comparable_aws_price(aws_prices, heuristic_enum)

def compare_aws_with_provider(aws_prices: List[Dict[str, Any]], 
                             other_price: float,
                             other_provider: str,
                             heuristic: str = "no_upfront") -> Dict[str, Any]:
    """
    Compare AWS with another provider using specified heuristic
    """
    heuristic_enum = ComparisonHeuristic(heuristic)
    return PricingComparison.compare_providers(aws_prices, other_price, other_provider, heuristic_enum)