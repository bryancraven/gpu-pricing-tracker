#!/usr/bin/env python3
"""
Data Quality Monitoring System
Tracks data quality metrics, provider health, and generates quality reports
"""

import logging
import sqlite3
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, asdict
import sys
import os

# Add path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

@dataclass
class ProviderHealthMetrics:
    """Health metrics for a provider"""
    provider_name: str
    collection_success_rate: float
    data_quality_score: float
    last_successful_collection: Optional[str]
    consecutive_failures: int
    total_records_today: int
    validation_pass_rate: float
    average_confidence: float
    common_issues: Dict[str, int]
    status: str  # 'healthy', 'warning', 'critical'

@dataclass
class DataQualityMetrics:
    """Overall data quality metrics"""
    timestamp: str
    total_records: int
    validation_pass_rate: float
    average_confidence: float
    provider_health: List[ProviderHealthMetrics]
    quality_trends: Dict[str, List[float]]
    alerts_count: int
    critical_issues: List[str]

class DataQualityMonitor:
    """Monitors and tracks data quality across the system"""
    
    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")
        
        self.db_path = db_path
        self.logger = logging.getLogger(__name__)
        
        # Initialize database tables for quality tracking
        self._ensure_quality_tables()
    
    def get_db_connection(self):
        """Get database connection"""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    
    def _ensure_quality_tables(self):
        """Ensure quality tracking tables exist"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Table for tracking daily quality metrics
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS data_quality_metrics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        date TEXT NOT NULL,
                        provider TEXT,
                        total_records INTEGER DEFAULT 0,
                        validation_passes INTEGER DEFAULT 0,
                        validation_failures INTEGER DEFAULT 0,
                        average_confidence REAL DEFAULT 0.0,
                        quality_score REAL DEFAULT 0.0,
                        issues_json TEXT,
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(date, provider)
                    )
                """)
                
                # Table for tracking provider health over time
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS provider_health_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        provider TEXT NOT NULL,
                        date TEXT NOT NULL,
                        collection_attempts INTEGER DEFAULT 0,
                        collection_successes INTEGER DEFAULT 0,
                        records_collected INTEGER DEFAULT 0,
                        validation_pass_rate REAL DEFAULT 0.0,
                        quality_score REAL DEFAULT 0.0,
                        status TEXT DEFAULT 'unknown',
                        issues_json TEXT,
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(provider, date)
                    )
                """)
                
                # Table for quality alerts
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS quality_alerts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        alert_type TEXT NOT NULL,
                        provider TEXT,
                        severity TEXT NOT NULL,
                        message TEXT NOT NULL,
                        details_json TEXT,
                        resolved BOOLEAN DEFAULT FALSE,
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        resolved_at TEXT
                    )
                """)
                
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error ensuring quality tables: {e}")
    
    def record_validation_metrics(self, provider: str, validation_results: List[Any]):
        """Record validation results for a provider"""
        today = datetime.now().strftime('%Y-%m-%d')
        
        # Calculate metrics
        total_validations = len(validation_results)
        passed_validations = sum(1 for r in validation_results if r.is_valid)
        failed_validations = total_validations - passed_validations
        
        confidences = [r.confidence for r in validation_results if hasattr(r, 'confidence')]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
        
        # Collect issues
        all_issues = {}
        for result in validation_results:
            if hasattr(result, 'issues'):
                for issue in result.issues:
                    issue_type = issue.split(':')[0] if ':' in issue else issue
                    all_issues[issue_type] = all_issues.get(issue_type, 0) + 1
        
        # Calculate quality score (0-100)
        pass_rate = passed_validations / total_validations if total_validations > 0 else 0
        quality_score = (pass_rate * 0.7 + avg_confidence * 0.3) * 100
        
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT OR REPLACE INTO data_quality_metrics (
                        date, provider, total_records, validation_passes, 
                        validation_failures, average_confidence, quality_score, issues_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    today, provider, total_validations, passed_validations,
                    failed_validations, avg_confidence, quality_score, 
                    json.dumps(all_issues)
                ))
                
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error recording validation metrics: {e}")
    
    def update_provider_health(self, provider: str, collection_success: bool, 
                             records_collected: int, validation_stats: Dict[str, int]):
        """Update provider health metrics"""
        today = datetime.now().strftime('%Y-%m-%d')
        
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Get existing record for today
                cursor.execute("""
                    SELECT * FROM provider_health_history 
                    WHERE provider = ? AND date = ?
                """, (provider, today))
                
                existing = cursor.fetchone()
                
                if existing:
                    # Update existing record
                    new_attempts = existing['collection_attempts'] + 1
                    new_successes = existing['collection_successes'] + (1 if collection_success else 0)
                    new_records = existing['records_collected'] + records_collected
                    
                    # Calculate validation pass rate
                    total_validations = validation_stats.get('passed', 0) + validation_stats.get('failed', 0)
                    pass_rate = validation_stats.get('passed', 0) / total_validations if total_validations > 0 else 0
                    
                    # Calculate quality score
                    success_rate = new_successes / new_attempts
                    quality_score = (success_rate * 0.5 + pass_rate * 0.5) * 100
                    
                    # Determine status
                    if quality_score >= 90:
                        status = 'healthy'
                    elif quality_score >= 70:
                        status = 'warning'
                    else:
                        status = 'critical'
                    
                    cursor.execute("""
                        UPDATE provider_health_history 
                        SET collection_attempts = ?, collection_successes = ?,
                            records_collected = ?, validation_pass_rate = ?,
                            quality_score = ?, status = ?
                        WHERE provider = ? AND date = ?
                    """, (
                        new_attempts, new_successes, new_records, pass_rate,
                        quality_score, status, provider, today
                    ))
                else:
                    # Insert new record
                    attempts = 1
                    successes = 1 if collection_success else 0
                    
                    total_validations = validation_stats.get('passed', 0) + validation_stats.get('failed', 0)
                    pass_rate = validation_stats.get('passed', 0) / total_validations if total_validations > 0 else 0
                    
                    success_rate = successes / attempts
                    quality_score = (success_rate * 0.5 + pass_rate * 0.5) * 100
                    
                    status = 'healthy' if quality_score >= 90 else 'warning' if quality_score >= 70 else 'critical'
                    
                    cursor.execute("""
                        INSERT INTO provider_health_history (
                            provider, date, collection_attempts, collection_successes,
                            records_collected, validation_pass_rate, quality_score, status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        provider, today, attempts, successes, records_collected,
                        pass_rate, quality_score, status
                    ))
                
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error updating provider health: {e}")
    
    def get_provider_health_metrics(self, days: int = 7) -> List[ProviderHealthMetrics]:
        """Get health metrics for all providers"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Get provider health for the specified period
                cursor.execute("""
                    SELECT provider,
                           AVG(collection_successes * 1.0 / collection_attempts) as success_rate,
                           AVG(quality_score) as avg_quality_score,
                           MAX(date) as last_activity,
                           SUM(records_collected) as total_records,
                           AVG(validation_pass_rate) as avg_pass_rate,
                           MAX(status) as current_status
                    FROM provider_health_history 
                    WHERE date > date('now', '-{} days')
                    GROUP BY provider
                    ORDER BY provider
                """.format(days))
                
                providers = []
                for row in cursor.fetchall():
                    # Get recent failures
                    cursor.execute("""
                        SELECT COUNT(*) FROM provider_health_history 
                        WHERE provider = ? AND date > date('now', '-3 days')
                          AND collection_successes = 0
                        ORDER BY date DESC
                    """, (row['provider'],))
                    consecutive_failures = cursor.fetchone()[0]
                    
                    # Get last successful collection
                    cursor.execute("""
                        SELECT MAX(date) FROM provider_health_history 
                        WHERE provider = ? AND collection_successes > 0
                    """, (row['provider'],))
                    last_success = cursor.fetchone()[0]
                    
                    # Get today's records
                    today = datetime.now().strftime('%Y-%m-%d')
                    cursor.execute("""
                        SELECT records_collected FROM provider_health_history 
                        WHERE provider = ? AND date = ?
                    """, (row['provider'], today))
                    today_records = cursor.fetchone()
                    today_records = today_records[0] if today_records else 0
                    
                    # Get common issues from validation metrics
                    cursor.execute("""
                        SELECT issues_json FROM data_quality_metrics 
                        WHERE provider = ? AND date > date('now', '-{} days')
                    """.format(row['provider'], days))
                    
                    all_issues = {}
                    for issue_row in cursor.fetchall():
                        if issue_row[0]:
                            try:
                                issues = json.loads(issue_row[0])
                                for issue, count in issues.items():
                                    all_issues[issue] = all_issues.get(issue, 0) + count
                            except json.JSONDecodeError:
                                pass
                    
                    providers.append(ProviderHealthMetrics(
                        provider_name=row['provider'],
                        collection_success_rate=row['success_rate'] or 0.0,
                        data_quality_score=row['avg_quality_score'] or 0.0,
                        last_successful_collection=last_success,
                        consecutive_failures=consecutive_failures,
                        total_records_today=today_records,
                        validation_pass_rate=row['avg_pass_rate'] or 0.0,
                        average_confidence=0.0,  # This would need to be calculated separately
                        common_issues=all_issues,
                        status=row['current_status'] or 'unknown'
                    ))
                
                return providers
                
        except Exception as e:
            self.logger.error(f"Error getting provider health metrics: {e}")
            return []
    
    def get_overall_quality_metrics(self, days: int = 7) -> DataQualityMetrics:
        """Get overall system data quality metrics"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                # Get overall statistics
                cursor.execute("""
                    SELECT 
                        SUM(total_records) as total_records,
                        SUM(validation_passes) as total_passes,
                        SUM(validation_failures) as total_failures,
                        AVG(quality_score) as avg_quality
                    FROM data_quality_metrics 
                    WHERE date > date('now', '-{} days')
                """.format(days))
                
                overall_stats = cursor.fetchone()
                
                total_records = overall_stats['total_records'] or 0
                total_passes = overall_stats['total_passes'] or 0
                total_failures = overall_stats['total_failures'] or 0
                total_validations = total_passes + total_failures
                
                validation_pass_rate = total_passes / total_validations if total_validations > 0 else 0
                avg_quality = overall_stats['avg_quality'] or 0
                
                # Get quality trends (daily averages over the period)
                cursor.execute("""
                    SELECT date, AVG(quality_score) as daily_quality
                    FROM data_quality_metrics 
                    WHERE date > date('now', '-{} days')
                    GROUP BY date
                    ORDER BY date
                """.format(days))
                
                quality_trends = {
                    'daily_quality': [row['daily_quality'] for row in cursor.fetchall()]
                }
                
                # Get recent alerts
                cursor.execute("""
                    SELECT COUNT(*) FROM quality_alerts 
                    WHERE created_at > datetime('now', '-{} days')
                      AND resolved = FALSE
                """.format(days))
                
                alerts_count = cursor.fetchone()[0]
                
                # Get critical issues
                cursor.execute("""
                    SELECT message FROM quality_alerts 
                    WHERE severity = 'critical' 
                      AND created_at > datetime('now', '-1 days')
                      AND resolved = FALSE
                    LIMIT 10
                """)
                
                critical_issues = [row['message'] for row in cursor.fetchall()]
                
                return DataQualityMetrics(
                    timestamp=datetime.now().isoformat(),
                    total_records=total_records,
                    validation_pass_rate=validation_pass_rate,
                    average_confidence=avg_quality / 100.0,  # Convert back to 0-1 scale
                    provider_health=self.get_provider_health_metrics(days),
                    quality_trends=quality_trends,
                    alerts_count=alerts_count,
                    critical_issues=critical_issues
                )
                
        except Exception as e:
            self.logger.error(f"Error getting overall quality metrics: {e}")
            return DataQualityMetrics(
                timestamp=datetime.now().isoformat(),
                total_records=0,
                validation_pass_rate=0.0,
                average_confidence=0.0,
                provider_health=[],
                quality_trends={'daily_quality': []},
                alerts_count=0,
                critical_issues=[f"Error getting metrics: {str(e)}"]
            )
    
    def create_quality_alert(self, alert_type: str, severity: str, message: str, 
                           provider: str = None, details: Dict[str, Any] = None):
        """Create a quality alert"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO quality_alerts (
                        alert_type, provider, severity, message, details_json
                    ) VALUES (?, ?, ?, ?, ?)
                """, (
                    alert_type, provider, severity, message,
                    json.dumps(details) if details else None
                ))
                
                conn.commit()
                
                self.logger.warning(f"Quality alert created: {severity} - {message}")
                
        except Exception as e:
            self.logger.error(f"Error creating quality alert: {e}")
    
    def check_quality_thresholds(self):
        """Check quality metrics against thresholds and create alerts"""
        metrics = self.get_overall_quality_metrics(days=1)  # Check today's data
        
        # Check overall validation pass rate
        if metrics.validation_pass_rate < 0.8:  # Less than 80% pass rate
            self.create_quality_alert(
                'validation_failure',
                'critical' if metrics.validation_pass_rate < 0.6 else 'warning',
                f"Low validation pass rate: {metrics.validation_pass_rate:.1%}",
                details={'pass_rate': metrics.validation_pass_rate, 'total_records': metrics.total_records}
            )
        
        # Check provider health
        for provider in metrics.provider_health:
            if provider.status == 'critical':
                self.create_quality_alert(
                    'provider_health',
                    'critical',
                    f"Provider {provider.provider_name} in critical state",
                    provider=provider.provider_name,
                    details=asdict(provider)
                )
            elif provider.consecutive_failures >= 3:
                self.create_quality_alert(
                    'collection_failure',
                    'warning',
                    f"Provider {provider.provider_name} has {provider.consecutive_failures} consecutive failures",
                    provider=provider.provider_name,
                    details={'consecutive_failures': provider.consecutive_failures}
                )
        
        # Check for data volume issues
        if metrics.total_records < 100:  # Expect at least 100 records per day
            self.create_quality_alert(
                'low_data_volume',
                'warning',
                f"Low data collection volume: {metrics.total_records} records today",
                details={'total_records': metrics.total_records}
            )
        
        # Check real-time validator metrics if available
        try:
            from .realtime_validator import validator
            validation_health = validator.get_validation_health_status()
            
            if validation_health['status'] == 'critical':
                self.create_quality_alert(
                    'realtime_validation_critical',
                    'critical',
                    f"Real-time validation system in critical state: {validation_health['pass_rate']:.1%} pass rate",
                    details=validation_health
                )
            elif validation_health['status'] == 'poor':
                self.create_quality_alert(
                    'realtime_validation_poor',
                    'warning',
                    f"Real-time validation performance degraded: {validation_health['pass_rate']:.1%} pass rate",
                    details=validation_health
                )
            
            # Check for extreme price alerts
            extreme_alerts = validator.get_extreme_price_alerts(hours=1)
            if len(extreme_alerts) > 0:
                self.create_quality_alert(
                    'extreme_price_changes',
                    'warning',
                    f"{len(extreme_alerts)} extreme price changes detected in the last hour",
                    details={'extreme_alerts': extreme_alerts[:5]}  # Include first 5 for details
                )
                
        except ImportError:
            self.logger.warning("Real-time validator not available for quality check")
    
    def generate_quality_report(self, days: int = 7) -> Dict[str, Any]:
        """Generate comprehensive quality report"""
        metrics = self.get_overall_quality_metrics(days)
        
        report = {
            'report_date': datetime.now().isoformat(),
            'period_days': days,
            'executive_summary': {
                'overall_health': 'good' if metrics.validation_pass_rate > 0.9 else 'fair' if metrics.validation_pass_rate > 0.7 else 'poor',
                'total_records': metrics.total_records,
                'validation_pass_rate': f"{metrics.validation_pass_rate:.1%}",
                'active_alerts': metrics.alerts_count,
                'critical_issues_count': len(metrics.critical_issues)
            },
            'provider_health': [asdict(p) for p in metrics.provider_health],
            'quality_trends': metrics.quality_trends,
            'alerts': {
                'active_count': metrics.alerts_count,
                'critical_issues': metrics.critical_issues
            },
            'recommendations': self._generate_recommendations(metrics)
        }
        
        return report
    
    def _generate_recommendations(self, metrics: DataQualityMetrics) -> List[str]:
        """Generate recommendations based on quality metrics"""
        recommendations = []
        
        if metrics.validation_pass_rate < 0.8:
            recommendations.append("Investigate validation failures and improve data collection quality")
        
        critical_providers = [p for p in metrics.provider_health if p.status == 'critical']
        if critical_providers:
            recommendations.append(f"Address critical issues with providers: {', '.join(p.provider_name for p in critical_providers)}")
        
        failing_providers = [p for p in metrics.provider_health if p.consecutive_failures >= 3]
        if failing_providers:
            recommendations.append(f"Review collection failures for: {', '.join(p.provider_name for p in failing_providers)}")
        
        if metrics.total_records < 500:  # Low volume for a week
            recommendations.append("Increase data collection frequency or add more providers")
        
        if len(metrics.critical_issues) > 0:
            recommendations.append("Resolve critical quality issues immediately")
        
        if not recommendations:
            recommendations.append("System operating within normal quality parameters")
        
        return recommendations

# Global monitor instance
quality_monitor = DataQualityMonitor()