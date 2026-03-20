#!/usr/bin/env python3
"""
New Instance Detection and Alerting System
Monitors for new GPU instance types across all cloud providers
"""

import sys
import os
import logging
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Set
from dataclasses import dataclass
import hashlib

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from core.database import PricingDatabase

@dataclass
class NewInstanceAlert:
    """Alert for newly detected instance type"""
    provider: str
    instance_type: str
    gpu_type: Optional[str]
    price: float
    detection_method: str
    confidence_score: float
    first_seen: str
    metadata: Dict[str, Any]

class NewInstanceDetector:
    """Detects new GPU instance types and generates alerts"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.db = PricingDatabase()
        
        # Historical data tracking
        self.instance_catalog_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "instance_catalog.json")
        self.new_instances_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "new_instances_detected.json")
        
        # Load existing catalogs
        self.known_instances = self._load_instance_catalog()
        self.detection_history = self._load_detection_history()
        
        # Detection thresholds
        self.confidence_threshold = 0.7
        self.price_change_threshold = 0.15  # 15% price change triggers investigation
        
        # GPU type patterns for new instance identification
        self.new_gpu_indicators = {
            'next_gen_nvidia': ['H300', 'H400', 'H500', 'RTX50', 'RTX60', 'RTX70'],
            'next_gen_amd': ['MI400', 'MI500', 'RX8', 'RX9'],
            'intel_gpu': ['Xe2', 'Arc2', 'Falcon'],
            'unknown_patterns': [r'[A-Z]+[0-9]{3,4}[A-Z]*', r'RTX[0-9]{4,}']
        }
    
    def _load_instance_catalog(self) -> Dict[str, Set[str]]:
        """Load known instance catalog from file"""
        if os.path.exists(self.instance_catalog_file):
            try:
                with open(self.instance_catalog_file, 'r') as f:
                    data = json.load(f)
                # Convert lists back to sets for faster lookups
                return {provider: set(instances) for provider, instances in data.items()}
            except Exception as e:
                self.logger.warning(f"Failed to load instance catalog: {e}")
        
        return {}
    
    def _save_instance_catalog(self):
        """Save instance catalog to file"""
        try:
            os.makedirs(os.path.dirname(self.instance_catalog_file), exist_ok=True)
            # Convert sets to lists for JSON serialization
            data = {provider: list(instances) for provider, instances in self.known_instances.items()}
            with open(self.instance_catalog_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            self.logger.error(f"Failed to save instance catalog: {e}")
    
    def _load_detection_history(self) -> List[Dict]:
        """Load detection history from file"""
        if os.path.exists(self.new_instances_file):
            try:
                with open(self.new_instances_file, 'r') as f:
                    return json.load(f)
            except Exception as e:
                self.logger.warning(f"Failed to load detection history: {e}")
        
        return []
    
    def _save_detection_history(self):
        """Save detection history to file"""
        try:
            os.makedirs(os.path.dirname(self.new_instances_file), exist_ok=True)
            with open(self.new_instances_file, 'w') as f:
                json.dump(self.detection_history, f, indent=2)
        except Exception as e:
            self.logger.error(f"Failed to save detection history: {e}")
    
    def detect_new_instances(self, pricing_records: List[Dict[str, Any]], provider: str) -> List[NewInstanceAlert]:
        """Detect new instances from pricing records"""
        alerts = []
        
        # Get known instances for this provider
        known = self.known_instances.get(provider, set())
        
        # Track instances in current collection
        current_instances = set()
        
        for record in pricing_records:
            instance_type = record.get('instance_type', '').strip()
            if not instance_type:
                continue
            
            current_instances.add(instance_type)
            
            # Check if this is a new instance
            if instance_type not in known:
                alert = self._create_new_instance_alert(record, provider)
                if alert and alert.confidence_score >= self.confidence_threshold:
                    alerts.append(alert)
                    self.logger.info(f"New instance detected: {provider} {instance_type}")
        
        # Update known instances catalog
        if provider not in self.known_instances:
            self.known_instances[provider] = set()
        
        # Add new instances to catalog
        new_instances_count = len(current_instances - known)
        self.known_instances[provider].update(current_instances)
        
        if new_instances_count > 0:
            self.logger.info(f"Added {new_instances_count} new instances to {provider} catalog")
            self._save_instance_catalog()
        
        # Save alerts to detection history
        for alert in alerts:
            self.detection_history.append({
                'timestamp': datetime.now().isoformat(),
                'provider': alert.provider,
                'instance_type': alert.instance_type,
                'gpu_type': alert.gpu_type,
                'price': alert.price,
                'detection_method': alert.detection_method,
                'confidence_score': alert.confidence_score,
                'metadata': alert.metadata
            })
        
        if alerts:
            self._save_detection_history()
        
        return alerts
    
    def _create_new_instance_alert(self, record: Dict[str, Any], provider: str) -> Optional[NewInstanceAlert]:
        """Create alert for new instance"""
        try:
            instance_type = record.get('instance_type', '').strip()
            gpu_type = record.get('gpu_type', '').strip()
            price = float(record.get('price', 0))
            
            if not instance_type or price <= 0:
                return None
            
            # Calculate confidence score
            confidence = self._calculate_detection_confidence(record, provider)
            
            # Detect special characteristics
            metadata = self._analyze_instance_characteristics(record, provider)
            
            return NewInstanceAlert(
                provider=provider,
                instance_type=instance_type,
                gpu_type=gpu_type,
                price=price,
                detection_method=record.get('detection_method', 'standard_collection'),
                confidence_score=confidence,
                first_seen=datetime.now().isoformat(),
                metadata=metadata
            )
            
        except Exception as e:
            self.logger.error(f"Error creating new instance alert: {e}")
            return None
    
    def _calculate_detection_confidence(self, record: Dict[str, Any], provider: str) -> float:
        """Calculate confidence score for new instance detection"""
        confidence = 0.5  # Base confidence
        
        # Instance type format validation
        instance_type = record.get('instance_type', '')
        if self._validate_instance_format(instance_type, provider):
            confidence += 0.2
        
        # GPU type validation
        gpu_type = record.get('gpu_type', '')
        if gpu_type and len(gpu_type) > 1:
            confidence += 0.1
            
            # Bonus for known GPU patterns
            if any(gpu in gpu_type.upper() for gpu in ['H100', 'H200', 'A100', 'RTX']):
                confidence += 0.1
        
        # Price reasonableness
        price = record.get('price', 0)
        if 0.1 <= price <= 100:  # Reasonable GPU pricing range
            confidence += 0.1
        elif price > 100:
            confidence -= 0.1  # Suspiciously high
        
        # Detection method bonus
        detection_method = record.get('detection_method', '')
        if detection_method in ['smart_matching', 'llm_extraction']:
            confidence += 0.1
        
        # Record completeness
        complete_fields = sum(1 for field in ['gpu_type', 'gpu_count', 'region', 'pricing_model'] 
                            if record.get(field))
        confidence += (complete_fields / 4) * 0.1
        
        return min(confidence, 1.0)
    
    def _validate_instance_format(self, instance_type: str, provider: str) -> bool:
        """Validate instance type format for provider"""
        if not instance_type:
            return False
        
        # Provider-specific validation
        import re
        
        patterns = {
            'aws': r'^[a-z][0-9]*\.[0-9]*x?[a-z]+$',
            'azure': r'^Standard_[A-Z]+[0-9]+',
            'gcp': r'^[a-z]+-[a-z]+-[0-9]+$',
            'lambda_labs': r'^[0-9]+x[_-][a-z0-9]+$|^gpu_[0-9]+x_[a-z0-9]+$',
            'vastai': r'^[0-9]+x[A-Z0-9]+$',
            'runpod': r'^[A-Z0-9]+-[0-9]+GB$',
            'coreweave': r'^[a-z0-9\-]+$',
            'paperspace': r'^[A-Z]+[0-9]*$',
            'verda': r'^[a-z0-9\-\.]+$'
        }
        
        pattern = patterns.get(provider)
        if pattern:
            return bool(re.match(pattern, instance_type, re.IGNORECASE))
        
        # Generic validation for unknown providers
        return len(instance_type) >= 3 and not instance_type.isspace()
    
    def _analyze_instance_characteristics(self, record: Dict[str, Any], provider: str) -> Dict[str, Any]:
        """Analyze instance characteristics for metadata"""
        metadata = {
            'is_high_end': False,
            'is_new_gpu_type': False,
            'has_special_features': False,
            'price_category': 'unknown'
        }
        
        price = record.get('price', 0)
        gpu_type = record.get('gpu_type', '').upper()
        instance_type = record.get('instance_type', '')
        
        # Price categorization
        if price > 50:
            metadata['price_category'] = 'premium'
            metadata['is_high_end'] = True
        elif price > 10:
            metadata['price_category'] = 'mid_range'
        elif price > 0.5:
            metadata['price_category'] = 'budget'
        else:
            metadata['price_category'] = 'suspicious_low'
        
        # New GPU type detection
        for category, indicators in self.new_gpu_indicators.items():
            if any(indicator in gpu_type for indicator in indicators):
                metadata['is_new_gpu_type'] = True
                metadata['gpu_category'] = category
                break
        
        # Special features detection
        special_features = []
        full_text = f"{instance_type} {gpu_type} {record.get('special_features', '')}"
        
        feature_patterns = {
            'nvlink': r'nvlink|nv-link',
            'infiniband': r'infiniband|ib',
            'high_memory': r'hbm|high.?memory',
            'multi_gpu': r'[0-9]+x|multi.?gpu',
            'enterprise': r'enterprise|professional'
        }
        
        import re
        for feature, pattern in feature_patterns.items():
            if re.search(pattern, full_text, re.IGNORECASE):
                special_features.append(feature)
        
        if special_features:
            metadata['has_special_features'] = True
            metadata['special_features'] = special_features
        
        return metadata
    
    def check_for_instance_changes(self, provider: str) -> List[NewInstanceAlert]:
        """Check for changes in existing instances (price changes, availability)"""
        alerts = []
        
        try:
            # Get recent pricing data for provider
            recent_data = self.db.connection.execute('''
                SELECT instance_type, AVG(price_total_usd) as avg_price, COUNT(*) as count
                FROM normalized_pricing 
                WHERE provider = ? AND created_at > datetime('now', '-24 hours')
                GROUP BY instance_type
            ''', (provider,)).fetchall()
            
            # Get historical average prices
            historical_data = self.db.connection.execute('''
                SELECT instance_type, AVG(price_total_usd) as avg_price, COUNT(*) as count
                FROM normalized_pricing 
                WHERE provider = ? AND created_at > datetime('now', '-30 days') 
                AND created_at <= datetime('now', '-24 hours')
                GROUP BY instance_type
            ''', (provider,)).fetchall()
            
            # Convert to dictionaries for easier lookup
            recent_prices = {row[0]: row[1] for row in recent_data}
            historical_prices = {row[0]: row[1] for row in historical_data}
            
            # Check for significant price changes
            for instance_type, recent_price in recent_prices.items():
                if instance_type in historical_prices:
                    historical_price = historical_prices[instance_type]
                    if historical_price > 0:
                        change_ratio = abs(recent_price - historical_price) / historical_price
                        
                        if change_ratio >= self.price_change_threshold:
                            alert = NewInstanceAlert(
                                provider=provider,
                                instance_type=instance_type,
                                gpu_type=None,
                                price=recent_price,
                                detection_method='price_change_detection',
                                confidence_score=0.8,
                                first_seen=datetime.now().isoformat(),
                                metadata={
                                    'previous_price': historical_price,
                                    'price_change_percent': change_ratio * 100,
                                    'change_type': 'increase' if recent_price > historical_price else 'decrease'
                                }
                            )
                            alerts.append(alert)
            
        except Exception as e:
            self.logger.error(f"Error checking instance changes for {provider}: {e}")
        
        return alerts
    
    def generate_detection_report(self) -> Dict[str, Any]:
        """Generate comprehensive detection report"""
        
        # Get recent detections (last 7 days)
        recent_cutoff = (datetime.now() - timedelta(days=7)).isoformat()
        recent_detections = [
            d for d in self.detection_history 
            if d.get('timestamp', '') > recent_cutoff
        ]
        
        # Analyze detection patterns
        providers_with_new = set(d['provider'] for d in recent_detections)
        gpu_types_detected = set(d.get('gpu_type', 'unknown') for d in recent_detections)
        
        # Calculate detection statistics
        total_instances = sum(len(instances) for instances in self.known_instances.values())
        new_this_week = len(recent_detections)
        
        report = {
            'generated_at': datetime.now().isoformat(),
            'summary': {
                'total_known_instances': total_instances,
                'providers_monitored': len(self.known_instances),
                'new_instances_this_week': new_this_week,
                'providers_with_new_instances': len(providers_with_new)
            },
            'recent_detections': recent_detections,
            'providers_summary': {
                provider: len(instances) 
                for provider, instances in self.known_instances.items()
            },
            'new_gpu_types_detected': list(gpu_types_detected),
            'detection_confidence_avg': sum(d.get('confidence_score', 0) for d in recent_detections) / max(len(recent_detections), 1)
        }
        
        return report
    
    def create_new_instance_database_alert(self, alert: NewInstanceAlert) -> int:
        """Create database alert for new instance"""
        try:
            alert_data = {
                'instance_type': alert.instance_type,
                'region': 'global',
                'provider': alert.provider,
                'alert_type': 'new_instance',
                'threshold_value': alert.confidence_score,
                'current_value': alert.price,
                'previous_value': None,
                'change_percentage': None,
                'alert_message': f"New {alert.gpu_type or 'GPU'} instance detected: {alert.provider} {alert.instance_type} at ${alert.price:.3f}/hr (confidence: {alert.confidence_score:.2f})"
            }
            
            return self.db.insert_alert(alert_data)
            
        except Exception as e:
            self.logger.error(f"Error creating database alert: {e}")
            return 0
    
    def cleanup_old_detections(self, retention_days: int = 90):
        """Clean up old detection history"""
        cutoff_date = (datetime.now() - timedelta(days=retention_days)).isoformat()
        
        original_count = len(self.detection_history)
        self.detection_history = [
            d for d in self.detection_history 
            if d.get('timestamp', '') > cutoff_date
        ]
        
        removed_count = original_count - len(self.detection_history)
        if removed_count > 0:
            self.logger.info(f"Cleaned up {removed_count} old detection records")
            self._save_detection_history()
        
        return removed_count