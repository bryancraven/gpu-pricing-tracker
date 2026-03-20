#!/usr/bin/env python3
"""
Failure detector for GPU pricing collection
Tracks known instances for each provider to distinguish between real failures and expected empty results
"""

import logging
from datetime import datetime, timedelta
from typing import Dict, List, Set, Optional, Tuple
from collections import defaultdict

from ..database import PricingDatabase

logger = logging.getLogger(__name__)


class FailureDetector:
    """
    Detects significant collection failures by tracking historical instance types per provider.
    
    Distinguishes between:
    - New providers with no historical data (not a failure)
    - Existing providers with temporary collection issues (real failure)
    - Providers that never had certain instance types (not a failure)
    """
    
    def __init__(self, db: PricingDatabase = None):
        """Initialize the failure detector with database connection"""
        self.db = db or PricingDatabase()
        self.known_instances: Dict[str, Set[str]] = defaultdict(set)
        self.provider_history: Dict[str, Dict[str, any]] = {}
        self._initialized = False
        
    def initialize(self) -> None:
        """Load historical data from database"""
        if self._initialized:
            return
            
        logger.info("Initializing failure detector with historical data")
        
        try:
            # Query for distinct provider/instance combinations from last 30 days
            cursor = self.db.connection.cursor()
            
            # Get provider history statistics
            cursor.execute("""
                SELECT 
                    provider,
                    COUNT(DISTINCT instance_type) as instance_count,
                    COUNT(DISTINCT date(snapshot_date)) as days_with_data,
                    MIN(date(snapshot_date)) as first_seen,
                    MAX(date(snapshot_date)) as last_seen,
                    COUNT(*) as total_records
                FROM pricing_history
                WHERE snapshot_date >= date('now', '-30 days')
                GROUP BY provider
            """)
            
            for row in cursor.fetchall():
                self.provider_history[row['provider']] = {
                    'instance_count': row['instance_count'],
                    'days_with_data': row['days_with_data'],
                    'first_seen': row['first_seen'],
                    'last_seen': row['last_seen'],
                    'total_records': row['total_records']
                }
            
            # Get known instance types per provider
            cursor.execute("""
                SELECT DISTINCT provider, instance_type
                FROM pricing_history
                WHERE snapshot_date >= date('now', '-30 days')
                ORDER BY provider, instance_type
            """)
            
            for row in cursor.fetchall():
                self.known_instances[row['provider']].add(row['instance_type'])
            
            self._initialized = True
            
            # Log summary
            logger.info(f"Loaded historical data for {len(self.provider_history)} providers")
            for provider, stats in self.provider_history.items():
                logger.debug(f"{provider}: {stats['instance_count']} instances, "
                           f"{stats['days_with_data']} days of data, "
                           f"last seen {stats['last_seen']}")
                           
        except Exception as e:
            logger.error(f"Failed to initialize failure detector: {e}")
            self._initialized = False
    
    def is_significant_failure(self, provider: str, current_data: List[Dict] = None) -> Tuple[bool, str]:
        """
        Check if a collection result represents a significant failure.
        
        Args:
            provider: Provider name
            current_data: Current collection results (empty list or None for no data)
            
        Returns:
            Tuple of (is_failure, reason)
        """
        if not self._initialized:
            self.initialize()
        
        # Get provider history
        history = self.provider_history.get(provider, {})
        
        # New provider - no historical data
        if not history:
            return (False, "New provider with no historical data")
        
        # Check if provider had data recently
        last_seen = history.get('last_seen')
        if last_seen:
            last_seen_date = datetime.strptime(last_seen, '%Y-%m-%d').date()
            days_since_data = (datetime.now().date() - last_seen_date).days
            
            # Provider hasn't had data in over 7 days - might be decommissioned
            if days_since_data > 7:
                return (False, f"Provider hasn't had data in {days_since_data} days")
        
        # Check current data
        current_instance_count = len(current_data) if current_data else 0
        historical_instance_count = history.get('instance_count', 0)
        
        # No current data but had historical data
        if current_instance_count == 0 and historical_instance_count > 0:
            # Check if this provider typically has intermittent data
            days_with_data = history.get('days_with_data', 0)
            if days_with_data < 5:  # Less than 5 days of data in last 30 days
                return (False, f"Provider has intermittent data (only {days_with_data} days in last 30)")
            
            return (True, f"Provider returned no data but historically had {historical_instance_count} instance types")
        
        # Significant reduction in instance types (more than 80% drop)
        if historical_instance_count > 0:
            reduction_percentage = (historical_instance_count - current_instance_count) / historical_instance_count * 100
            if reduction_percentage > 80:
                return (True, f"Significant reduction: {current_instance_count} instances vs historical {historical_instance_count} ({reduction_percentage:.0f}% drop)")
        
        # Check for missing critical instance types
        if current_data:
            current_types = {record.get('instance_type') for record in current_data}
            known_types = self.known_instances.get(provider, set())
            
            if known_types:
                missing_types = known_types - current_types
                missing_percentage = len(missing_types) / len(known_types) * 100
                
                # Only flag if missing >50% AND collected fewer than 10 records
                # This prevents false positives when providers consolidate offerings
                if missing_percentage > 50 and len(current_types) < 10:
                    critical_missing = list(missing_types)[:5]  # Show first 5 missing
                    return (True, f"Missing {len(missing_types)}/{len(known_types)} known instance types ({missing_percentage:.0f}%), including: {', '.join(critical_missing)}")
        
        return (False, "Collection results within normal parameters")
    
    def update_known_instances(self, provider: str, instance_types: List[str]) -> None:
        """
        Update the known instance types for a provider after successful collection.
        
        Args:
            provider: Provider name
            instance_types: List of instance types collected
        """
        if not instance_types:
            return
            
        # Update in-memory cache
        self.known_instances[provider].update(instance_types)
        
        # Update provider history
        if provider not in self.provider_history:
            self.provider_history[provider] = {
                'instance_count': 0,
                'days_with_data': 0,
                'first_seen': datetime.now().strftime('%Y-%m-%d'),
                'last_seen': datetime.now().strftime('%Y-%m-%d'),
                'total_records': 0
            }
        
        self.provider_history[provider]['instance_count'] = len(self.known_instances[provider])
        self.provider_history[provider]['last_seen'] = datetime.now().strftime('%Y-%m-%d')
        
        logger.debug(f"Updated {provider} with {len(instance_types)} instance types")
    
    def get_provider_reliability_score(self, provider: str) -> float:
        """
        Calculate a reliability score for a provider based on historical data.
        
        Returns:
            Score between 0.0 and 1.0 (1.0 being most reliable)
        """
        if not self._initialized:
            self.initialize()
        
        history = self.provider_history.get(provider, {})
        
        if not history:
            return 0.0  # No history
        
        # Factors for reliability:
        # 1. Days with data / 30 (consistency)
        days_score = min(history.get('days_with_data', 0) / 30, 1.0)
        
        # 2. Instance count (more instances = more established)
        instance_score = min(history.get('instance_count', 0) / 10, 1.0)
        
        # 3. Recency (how recently seen)
        last_seen = history.get('last_seen')
        if last_seen:
            last_seen_date = datetime.strptime(last_seen, '%Y-%m-%d').date()
            days_since = (datetime.now().date() - last_seen_date).days
            recency_score = max(0, 1.0 - (days_since / 7))  # Drops to 0 after 7 days
        else:
            recency_score = 0.0
        
        # Weighted average
        reliability_score = (days_score * 0.4) + (instance_score * 0.3) + (recency_score * 0.3)
        
        return round(reliability_score, 2)
    
    def get_provider_summary(self, provider: str) -> Dict[str, any]:
        """Get a summary of provider collection history"""
        if not self._initialized:
            self.initialize()
        
        history = self.provider_history.get(provider, {})
        known_types = self.known_instances.get(provider, set())
        
        return {
            'provider': provider,
            'has_history': bool(history),
            'instance_count': history.get('instance_count', 0),
            'days_with_data': history.get('days_with_data', 0),
            'first_seen': history.get('first_seen'),
            'last_seen': history.get('last_seen'),
            'total_records': history.get('total_records', 0),
            'known_instance_types': sorted(list(known_types))[:10],  # First 10 for brevity
            'reliability_score': self.get_provider_reliability_score(provider)
        }
    
    def check_collection_results(self, collection_results: Dict[str, Dict]) -> Dict[str, List[Dict]]:
        """
        Check collection results for all providers and categorize failures.
        
        Args:
            collection_results: Dict mapping provider to their collection results
                               Format: {provider: {'data': [...], 'status': 'success/failed/no_data'}}
        
        Returns:
            Dict with categorized results:
            {
                'significant_failures': [...],
                'expected_empty': [...],
                'successful': [...],
                'new_providers': [...]
            }
        """
        if not self._initialized:
            self.initialize()
        
        results = {
            'significant_failures': [],
            'expected_empty': [],
            'successful': [],
            'new_providers': []
        }
        
        for provider, result in collection_results.items():
            data = result.get('data', [])
            status = result.get('status', 'unknown')
            
            # Check if this is a significant failure
            is_failure, reason = self.is_significant_failure(provider, data)
            
            provider_info = {
                'provider': provider,
                'status': status,
                'record_count': len(data) if data else 0,
                'reason': reason,
                'reliability_score': self.get_provider_reliability_score(provider)
            }
            
            if is_failure:
                results['significant_failures'].append(provider_info)
            elif not self.provider_history.get(provider):
                results['new_providers'].append(provider_info)
            elif len(data) == 0:
                results['expected_empty'].append(provider_info)
            else:
                results['successful'].append(provider_info)
                # Update known instances for successful collections
                instance_types = [record.get('instance_type') for record in data if record.get('instance_type')]
                self.update_known_instances(provider, instance_types)
        
        return results


if __name__ == "__main__":
    # Test the failure detector
    detector = FailureDetector()
    detector.initialize()
    
    # Test with some example scenarios
    test_cases = [
        ("aws", []),  # AWS with no data (should be significant failure)
        ("new_provider", []),  # New provider with no data (should not be failure)
        ("lambda_labs", [{"instance_type": "gpu_1x_a100", "price": 1.10}]),  # Some data
    ]
    
    for provider, data in test_cases:
        is_failure, reason = detector.is_significant_failure(provider, data)
        print(f"\n{provider}:")
        print(f"  Is failure: {is_failure}")
        print(f"  Reason: {reason}")
        print(f"  Summary: {detector.get_provider_summary(provider)}")