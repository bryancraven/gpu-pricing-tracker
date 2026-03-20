#!/usr/bin/env python3
"""
Pricing Monitor - Logs anomalies without blocking data collection
"""

import logging
from typing import Dict, Any, List
from datetime import datetime
from .pricing_validator import get_validator

logger = logging.getLogger(__name__)

class PricingMonitor:
    """Monitor pricing data for anomalies and log warnings"""
    
    def __init__(self):
        self.validator = get_validator()
        self.anomaly_log = []
        self.warning_count = 0
        
    def check_records(self, records: List[Dict[str, Any]], provider: str) -> List[Dict[str, Any]]:
        """
        Check pricing records for anomalies and log warnings
        Returns the same records (doesn't filter them)
        """
        anomalies = []
        
        for record in records:
            is_valid, warning_msg = self.validator.validate_pricing(record)

            if not is_valid and warning_msg:
                anomaly = {
                    "timestamp": datetime.now().isoformat(),
                    "provider": provider,
                    "instance_type": record.get("instance_type"),
                    "gpu_type": record.get("gpu_type"),
                    "price": record.get("price"),
                    "gpu_count": record.get("gpu_count"),
                    "warning": warning_msg
                }
                anomalies.append(anomaly)
                self.anomaly_log.append(anomaly)
                self.warning_count += 1
                
                # Log as warning (not error)
                logger.warning(f"Pricing anomaly detected: {warning_msg}")
        
        if anomalies:
            logger.info(f"Found {len(anomalies)} pricing anomalies in {provider} data")
            
            # Log summary of anomalies
            gpu_types = {}
            for anomaly in anomalies:
                gpu_type = anomaly.get("gpu_type", "Unknown")
                gpu_types[gpu_type] = gpu_types.get(gpu_type, 0) + 1
            
            logger.info(f"Anomalies by GPU type: {gpu_types}")
        
        # Always return all records - we don't filter anything
        return records
    
    def get_anomaly_summary(self) -> Dict[str, Any]:
        """Get summary of all anomalies detected"""
        if not self.anomaly_log:
            return {
                "total_warnings": 0,
                "providers_affected": [],
                "message": "No pricing anomalies detected"
            }
        
        providers = {}
        gpu_types = {}
        
        for anomaly in self.anomaly_log:
            provider = anomaly["provider"]
            gpu_type = anomaly.get("gpu_type", "Unknown")
            
            providers[provider] = providers.get(provider, 0) + 1
            gpu_types[gpu_type] = gpu_types.get(gpu_type, 0) + 1
        
        return {
            "total_warnings": self.warning_count,
            "providers_affected": list(providers.keys()),
            "provider_counts": providers,
            "gpu_type_counts": gpu_types,
            "recent_anomalies": self.anomaly_log[-10:]  # Last 10 anomalies
        }
    
    def clear_log(self):
        """Clear the anomaly log"""
        self.anomaly_log = []
        self.warning_count = 0

# Singleton instance
_monitor = None

def get_monitor() -> PricingMonitor:
    """Get or create the pricing monitor instance"""
    global _monitor
    if _monitor is None:
        _monitor = PricingMonitor()
    return _monitor

def monitor_pricing_records(records: List[Dict[str, Any]], provider: str) -> List[Dict[str, Any]]:
    """Convenience function to monitor pricing records"""
    monitor = get_monitor()
    return monitor.check_records(records, provider)