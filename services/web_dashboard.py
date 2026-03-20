#!/usr/bin/env python3
"""
Web Dashboard for GPU Pricing Tracker
Provides real-time visualization of pricing data and alerts
"""

import logging
import sqlite3
import json
from datetime import datetime, timedelta
from flask import Flask, render_template, jsonify, request
from typing import Dict, List, Any
import os
import sys

# Add parent directories to path
price_tracker_home = os.environ.get('PRICE_TRACKER_HOME', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
price_tracker_root = os.environ.get('PRICE_TRACKER_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(price_tracker_home)
sys.path.append(price_tracker_root)

# Import centralized configuration
try:
    from config.pricing_config import get_dashboard_config, get_database_path, get_path_str
    dashboard_config = get_dashboard_config()
    config_available = True
except ImportError:
    dashboard_config = {'host': '0.0.0.0', 'port': 8080}
    config_available = False

from core.database import PricingDatabase
from core.processors.alert_manager import AlertManager
from core.data_quality_monitor import quality_monitor
from core.realtime_validator import validator

class DashboardService:
    """Web dashboard service for GPU pricing data"""
    
    def __init__(self):
        # Use centralized paths or fallback
        if config_available:
            template_folder = get_path_str('templates')
            static_folder = str(get_path_str('home') + '/static')
        else:
            template_folder = f'{price_tracker_home}/templates'
            static_folder = f'{price_tracker_home}/static'
            
        self.app = Flask(__name__, 
                        template_folder=template_folder,
                        static_folder=static_folder)
        self.db = PricingDatabase()
        self.alert_manager = AlertManager()
        self.logger = logging.getLogger(__name__)
        
        self.setup_routes()
    
    def get_db_connection(self):
        """Get database connection"""
        if config_available:
            db_path = get_database_path()
        else:
            db_path = f'{price_tracker_home}/data/pricing.db'
        conn = sqlite3.connect(db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    
    def setup_routes(self):
        """Setup Flask routes"""
        
        @self.app.route('/')
        def dashboard():
            """Main enhanced dashboard page"""
            return render_template('enhanced_dashboard.html')
        
        @self.app.route('/classic')
        def classic_dashboard():
            """Classic dashboard page"""
            return render_template('dashboard.html')
        
        @self.app.route('/quality')
        def quality_dashboard():
            """Enhanced data quality dashboard page"""
            return render_template('enhanced_quality_dashboard.html')
        
        @self.app.route('/quality/classic')
        def classic_quality_dashboard():
            """Classic data quality dashboard page"""
            return render_template('quality_dashboard.html')
        
        @self.app.route('/api/summary')
        def api_summary():
            """API endpoint for dashboard summary data"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Get basic statistics
                    cursor.execute("SELECT COUNT(*) FROM normalized_pricing")
                    total_records = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT COUNT(DISTINCT provider) FROM normalized_pricing")
                    active_providers = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT COUNT(DISTINCT instance_type) FROM normalized_pricing")
                    instance_types = cursor.fetchone()[0]
                    
                    cursor.execute("""
                        SELECT COUNT(*) FROM price_alerts 
                        WHERE triggered_at > datetime('now', '-24 hours')
                    """)
                    alerts_today = cursor.fetchone()[0]
                    
                    # Get recent activity
                    cursor.execute("""
                        SELECT COUNT(*) FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-1 hour')
                    """)
                    recent_activity = cursor.fetchone()[0]
                    
                    return jsonify({
                        'total_records': total_records,
                        'active_providers': active_providers,
                        'instance_types': instance_types,
                        'alerts_today': alerts_today,
                        'recent_activity': recent_activity,
                        'last_updated': datetime.now().isoformat()
                    })
            except Exception as e:
                self.logger.error(f"Error in summary API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/providers')
        def api_providers():
            """API endpoint for provider statistics"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT provider, 
                               COUNT(*) as total_records,
                               COUNT(DISTINCT instance_type) as instance_types,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               AVG(price_total_usd) as avg_price,
                               MAX(snapshot_date) as last_update
                        FROM normalized_pricing 
                        GROUP BY provider 
                        ORDER BY total_records DESC
                    """)
                    
                    providers = []
                    for row in cursor.fetchall():
                        providers.append({
                            'name': row['provider'],
                            'total_records': row['total_records'],
                            'instance_types': row['instance_types'],
                            'min_price': round(row['min_price'], 3) if row['min_price'] else 0,
                            'max_price': round(row['max_price'], 3) if row['max_price'] else 0,
                            'avg_price': round(row['avg_price'], 3) if row['avg_price'] else 0,
                            'last_update': row['last_update']
                        })
                    
                    return jsonify(providers)
            except Exception as e:
                self.logger.error(f"Error in providers API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/pricing')
        def api_pricing():
            """API endpoint for pricing data with filters"""
            try:
                provider = request.args.get('provider')
                instance_type = request.args.get('instance_type')
                gpu_type = request.args.get('gpu_type')
                limit = int(request.args.get('limit', 100))
                balanced = request.args.get('balanced', 'false').lower() == 'true'
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    if balanced and not provider:
                        # Get balanced sample across all providers for export
                        query = """
                            WITH provider_samples AS (
                                SELECT provider, instance_type, region, pricing_model,
                                       price, gpu_type, gpu_count, snapshot_date,
                                       price_per_gpu_usd, price_total_usd, is_reserved,
                                       normalized_pricing_model,
                                       ROW_NUMBER() OVER (PARTITION BY provider ORDER BY snapshot_date DESC) as rn
                                FROM normalized_pricing 
                                WHERE snapshot_date > datetime('now', '-7 days')
                            )
                            SELECT provider, instance_type, region, pricing_model,
                                   price, gpu_type, gpu_count, snapshot_date,
                                   price_per_gpu_usd, price_total_usd, is_reserved,
                                   normalized_pricing_model
                            FROM provider_samples
                            WHERE rn <= ?
                            ORDER BY provider, snapshot_date DESC
                        """
                        params = [max(1, limit // 11)]  # Distribute across ~11 providers
                    else:
                        query = """
                            SELECT provider, instance_type, region, pricing_model,
                                   price, gpu_type, gpu_count, snapshot_date,
                                   price_per_gpu_usd, price_total_usd, is_reserved,
                                   normalized_pricing_model
                            FROM normalized_pricing 
                            WHERE 1=1
                        """
                        params = []
                        
                        if provider:
                            query += " AND provider = ?"
                            params.append(provider)
                        
                        if instance_type:
                            query += " AND instance_type LIKE ?"
                            params.append(f"%{instance_type}%")
                        
                        if gpu_type:
                            query += " AND gpu_type LIKE ?"
                            params.append(f"%{gpu_type}%")
                        
                        query += " ORDER BY snapshot_date DESC LIMIT ?"
                        params.append(limit)
                    
                    cursor.execute(query, params)
                    
                    pricing_data = []
                    for row in cursor.fetchall():
                        # Check if we have normalized fields (when using normalized_pricing view)
                        has_normalized = 'normalized_pricing_model' in [desc[0] for desc in cursor.description]
                        
                        pricing_data.append({
                            'provider': row['provider'],
                            'instance_type': row['instance_type'],
                            'region': row['region'],
                            'pricing_model': row['pricing_model'],
                            'normalized_pricing_model': row['normalized_pricing_model'] if has_normalized else row['pricing_model'],
                            'price': row['price'],
                            'price_per_gpu_usd': round(row['price_per_gpu_usd'], 4) if has_normalized and row['price_per_gpu_usd'] else None,
                            'price_total_usd': round(row['price_total_usd'], 4) if has_normalized and row['price_total_usd'] else None,
                            'is_reserved': bool(row['is_reserved']) if has_normalized else False,
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'],
                            'snapshot_date': row['snapshot_date']
                        })
                    
                    return jsonify(pricing_data)
            except Exception as e:
                self.logger.error(f"Error in pricing API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/alerts')
        def api_alerts():
            """API endpoint for alerts data"""
            try:
                alert_type = request.args.get('type')
                limit = int(request.args.get('limit', 50))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT instance_type, region, provider, alert_type,
                               current_value, previous_value, change_percentage,
                               alert_message, triggered_at, status
                        FROM price_alerts 
                        WHERE 1=1
                    """
                    params = []
                    
                    if alert_type:
                        query += " AND alert_type = ?"
                        params.append(alert_type)
                    
                    query += " ORDER BY triggered_at DESC LIMIT ?"
                    params.append(limit)
                    
                    cursor.execute(query, params)
                    
                    alerts = []
                    for row in cursor.fetchall():
                        alerts.append({
                            'instance_type': row['instance_type'],
                            'region': row['region'],
                            'provider': row['provider'],
                            'alert_type': row['alert_type'],
                            'current_value': row['current_value'],
                            'previous_value': row['previous_value'],
                            'change_percentage': row['change_percentage'],
                            'message': row['alert_message'],
                            'triggered_at': row['triggered_at'],
                            'status': row['status']
                        })
                    
                    return jsonify(alerts)
            except Exception as e:
                self.logger.error(f"Error in alerts API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/price_trends')
        def api_price_trends():
            """API endpoint for price trend analysis with flexible options"""
            try:
                instance_type = request.args.get('instance_type')
                provider = request.args.get('provider')
                days = int(request.args.get('days', 7))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # If no specific instance/provider, get top instances by data volume
                    if not instance_type and not provider:
                        cursor.execute("""
                            SELECT provider, instance_type, gpu_type,
                                   COUNT(*) as data_points,
                                   AVG(price_total_usd) as avg_price,
                                   MIN(price_total_usd) as min_price,
                                   MAX(price_total_usd) as max_price,
                                   MAX(snapshot_date) as last_seen
                            FROM normalized_pricing 
                            WHERE snapshot_date > datetime('now', '-{} days')
                              AND gpu_type IS NOT NULL
                            GROUP BY provider, instance_type, gpu_type
                            HAVING data_points >= 3
                            ORDER BY data_points DESC
                            LIMIT 10
                        """.format(int(days)))
                        
                        trends = []
                        for row in cursor.fetchall():
                            trends.append({
                                'provider': row['provider'],
                                'instance_type': row['instance_type'], 
                                'gpu_type': row['gpu_type'],
                                'data_points': row['data_points'],
                                'avg_price': round(row['avg_price'], 3),
                                'min_price': round(row['min_price'], 3),
                                'max_price': round(row['max_price'], 3),
                                'last_seen': row['last_seen']
                            })
                        
                        return jsonify(trends)
                    
                    # Get specific instance/provider trend data
                    cursor.execute("""
                        SELECT DATE(snapshot_date) as date,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               COUNT(*) as samples
                        FROM normalized_pricing 
                        WHERE provider = ? AND instance_type = ?
                          AND snapshot_date > datetime('now', '-{} days')
                        GROUP BY DATE(snapshot_date)
                        ORDER BY date
                    """.format(int(days)), (provider, instance_type))
                    
                    trends = []
                    for row in cursor.fetchall():
                        trends.append({
                            'date': row['date'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'samples': row['samples']
                        })
                    
                    return jsonify(trends)
            except Exception as e:
                self.logger.error(f"Error in price trends API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/gpu_comparison')
        def api_gpu_comparison():
            """API endpoint for GPU price comparison"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        WITH latest_prices AS (
                            SELECT provider, gpu_type, gpu_count,
                                   AVG(price_per_gpu_usd) as avg_price,
                                   MIN(price_per_gpu_usd) as min_price,
                                   COUNT(*) as availability,
                                   MAX(snapshot_date) as last_seen
                            FROM normalized_pricing 
                            WHERE gpu_type IS NOT NULL 
                              AND snapshot_date > datetime('now', '-24 hours')
                            GROUP BY provider, gpu_type, gpu_count
                        )
                        SELECT gpu_type, gpu_count,
                               COUNT(DISTINCT provider) as provider_count,
                               MIN(min_price) as best_price,
                               AVG(avg_price) as market_avg,
                               MAX(min_price) as worst_price,
                               SUM(availability) as total_availability
                        FROM latest_prices
                        GROUP BY gpu_type, gpu_count
                        HAVING provider_count >= 2
                        ORDER BY gpu_type, gpu_count
                    """)
                    
                    comparisons = []
                    for row in cursor.fetchall():
                        comparisons.append({
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'],
                            'provider_count': row['provider_count'],
                            'best_price': round(row['best_price'], 3),
                            'market_avg': round(row['market_avg'], 3),
                            'worst_price': round(row['worst_price'], 3),
                            'total_availability': row['total_availability'],
                            'savings': round(((row['worst_price'] - row['best_price']) / row['best_price']) * 100, 1) if row['best_price'] > 0 else 0
                        })
                    
                    return jsonify(comparisons)
            except Exception as e:
                self.logger.error(f"Error in GPU comparison API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/regions')
        def api_regions():
            """API endpoint for regional pricing breakdown"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT provider, region,
                               COUNT(*) as instances,
                               COUNT(DISTINCT instance_type) as instance_types,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               MAX(snapshot_date) as last_update
                        FROM normalized_pricing 
                        WHERE region IS NOT NULL
                          AND snapshot_date > datetime('now', '-7 days')
                        GROUP BY provider, region
                        ORDER BY provider, instances DESC
                    """)
                    
                    regions = []
                    for row in cursor.fetchall():
                        regions.append({
                            'provider': row['provider'],
                            'region': row['region'],
                            'instances': row['instances'],
                            'instance_types': row['instance_types'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'last_update': row['last_update']
                        })
                    
                    return jsonify(regions)
            except Exception as e:
                self.logger.error(f"Error in regions API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/instance_types')
        def api_instance_types():
            """API endpoint for instance type breakdown"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT instance_type, gpu_type, gpu_count,
                               COUNT(DISTINCT provider) as provider_count,
                               COUNT(*) as total_records,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               MAX(snapshot_date) as last_seen
                        FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-7 days')
                        GROUP BY instance_type, gpu_type, gpu_count
                        ORDER BY total_records DESC
                    """)
                    
                    instance_types = []
                    for row in cursor.fetchall():
                        instance_types.append({
                            'instance_type': row['instance_type'],
                            'gpu_type': row['gpu_type'] or 'Unknown',
                            'gpu_count': row['gpu_count'] or 0,
                            'provider_count': row['provider_count'],
                            'total_records': row['total_records'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'last_seen': row['last_seen']
                        })
                    
                    return jsonify(instance_types)
            except Exception as e:
                self.logger.error(f"Error in instance types API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/availability_heatmap')
        def api_availability_heatmap():
            """API endpoint for instance availability heatmap data"""
            try:
                days = int(request.args.get('days', 1))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT provider, instance_type, gpu_type, gpu_count,
                               COUNT(*) as availability_count,
                               COUNT(DISTINCT region) as region_count,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price
                        FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-{} days')
                          AND gpu_type IS NOT NULL
                        GROUP BY provider, instance_type, gpu_type, gpu_count
                        HAVING availability_count >= 3
                        ORDER BY availability_count DESC
                    """.format(int(days)))
                    
                    heatmap_data = []
                    for row in cursor.fetchall():
                        heatmap_data.append({
                            'provider': row['provider'],
                            'instance_type': row['instance_type'],
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'] or 1,
                            'availability_count': row['availability_count'],
                            'region_count': row['region_count'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'gpu_label': f"{row['gpu_count'] or 1}x {row['gpu_type']}",
                            'display_name': f"{row['provider']}: {row['instance_type']}"
                        })
                    
                    return jsonify(heatmap_data)
            except Exception as e:
                self.logger.error(f"Error in availability heatmap API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/gpu_competitive_analysis')
        def api_gpu_competitive_analysis():
            """API endpoint for GPU competitive analysis across providers"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT gpu_type, gpu_count, provider,
                               COUNT(*) as data_points,
                               AVG(price) as avg_price,
                               MIN(price) as min_price,
                               MAX(price) as max_price,
                               AVG(price_per_gpu_usd) as avg_price_per_gpu,
                               MIN(price_per_gpu_usd) as min_price_per_gpu,
                               MAX(price_per_gpu_usd) as max_price_per_gpu,
                               COUNT(DISTINCT region) as region_count,
                               COUNT(DISTINCT instance_type) as instance_variants
                        FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-7 days')
                          AND gpu_type IS NOT NULL
                          AND price > 0
                        GROUP BY gpu_type, gpu_count, provider
                        HAVING data_points >= 5
                        ORDER BY gpu_type, gpu_count, avg_price
                    """)
                    
                    competitive_data = []
                    for row in cursor.fetchall():
                        competitive_data.append({
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'] or 1,
                            'provider': row['provider'],
                            'data_points': row['data_points'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'avg_price_per_gpu': round(row['avg_price_per_gpu'], 3),
                            'min_price_per_gpu': round(row['min_price_per_gpu'], 3),
                            'max_price_per_gpu': round(row['max_price_per_gpu'], 3),
                            'region_count': row['region_count'],
                            'instance_variants': row['instance_variants'],
                            'gpu_label': f"{row['gpu_count'] or 1}x {row['gpu_type']}",
                            'price_per_gpu': round(row['avg_price_per_gpu'], 3)  # Keep legacy field for compatibility
                        })
                    
                    return jsonify(competitive_data)
            except Exception as e:
                self.logger.error(f"Error in GPU competitive analysis API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/run_alerts')
        def api_run_alerts():
            """API endpoint to manually trigger alert processing"""
            try:
                results = self.alert_manager.process_all_alerts()
                return jsonify(results)
            except Exception as e:
                self.logger.error(f"Error running alerts: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/time_series')
        def api_time_series():
            """API endpoint for time series data with filters"""
            try:
                gpu_type = request.args.get('gpu_type')
                provider = request.args.get('provider')
                days = int(request.args.get('days', 7))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT DATE(snapshot_date) as date,
                               STRFTIME('%H', snapshot_date) as hour,
                               provider, instance_type, gpu_type, gpu_count,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               COUNT(*) as data_points,
                               region, normalized_pricing_model as pricing_model
                        FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-{} days')
                    """.format(int(days))
                    
                    params = []
                    if gpu_type:
                        query += " AND gpu_type = ?"
                        params.append(gpu_type)
                    if provider:
                        query += " AND provider = ?"
                        params.append(provider)
                    
                    query += " GROUP BY DATE(snapshot_date), STRFTIME('%H', snapshot_date), provider, instance_type, gpu_type ORDER BY date, hour"
                    
                    cursor.execute(query, params)
                    
                    time_series = []
                    for row in cursor.fetchall():
                        time_series.append({
                            'date': row['date'],
                            'hour': row['hour'],
                            'provider': row['provider'],
                            'instance_type': row['instance_type'],
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'data_points': row['data_points'],
                            'region': row['region'],
                            'pricing_model': row['pricing_model'],
                            'timestamp': f"{row['date']} {int(row['hour']):02d}:00"
                        })
                    
                    return jsonify(time_series)
            except Exception as e:
                self.logger.error(f"Error in time series API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/instance_types_hierarchical')
        def api_instance_types_hierarchical():
            """API endpoint for hierarchical instance types grouped by GPU"""
            try:
                provider_filter = request.args.get('provider')
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT gpu_type, gpu_count, instance_type, provider,
                               COUNT(*) as total_records,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               MAX(snapshot_date) as last_seen,
                               COUNT(DISTINCT region) as region_count
                        FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-7 days')
                          AND gpu_type IS NOT NULL
                    """
                    
                    params = []
                    if provider_filter:
                        query += " AND provider = ?"
                        params.append(provider_filter)
                    
                    query += " GROUP BY gpu_type, gpu_count, instance_type, provider ORDER BY gpu_type, total_records DESC"
                    
                    cursor.execute(query, params)
                    
                    # Group by GPU type
                    gpu_groups = {}
                    for row in cursor.fetchall():
                        gpu_key = f"{row['gpu_count'] or 1}x {row['gpu_type']}"
                        if gpu_key not in gpu_groups:
                            gpu_groups[gpu_key] = {
                                'gpu_type': row['gpu_type'],
                                'gpu_count': row['gpu_count'] or 1,
                                'total_instances': 0,
                                'total_records': 0,
                                'instances': []
                            }
                        
                        gpu_groups[gpu_key]['instances'].append({
                            'instance_type': row['instance_type'],
                            'provider': row['provider'],
                            'total_records': row['total_records'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'last_seen': row['last_seen'],
                            'region_count': row['region_count']
                        })
                        
                        gpu_groups[gpu_key]['total_instances'] += 1
                        gpu_groups[gpu_key]['total_records'] += row['total_records']
                    
                    # Sort instances within each GPU group by records
                    for gpu_key in gpu_groups:
                        gpu_groups[gpu_key]['instances'].sort(key=lambda x: x['total_records'], reverse=True)
                    
                    return jsonify(gpu_groups)
            except Exception as e:
                self.logger.error(f"Error in hierarchical instance types API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/daily_scrapes')
        def api_daily_scrapes():
            """API endpoint for most recent day's scrapes by provider"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Get the most recent scrape date
                    cursor.execute("SELECT MAX(DATE(snapshot_date)) as max_date FROM normalized_pricing")
                    max_date = cursor.fetchone()['max_date']
                    
                    cursor.execute("""
                        SELECT provider,
                               COUNT(*) as records_today,
                               COUNT(DISTINCT instance_type) as instance_types,
                               COUNT(DISTINCT gpu_type) as gpu_types,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               MIN(snapshot_date) as first_scrape,
                               MAX(snapshot_date) as last_scrape
                        FROM normalized_pricing 
                        WHERE DATE(snapshot_date) = ?
                        GROUP BY provider
                        ORDER BY records_today DESC
                    """, (max_date,))
                    
                    daily_scrapes = []
                    for row in cursor.fetchall():
                        daily_scrapes.append({
                            'provider': row['provider'],
                            'records_today': row['records_today'],
                            'instance_types': row['instance_types'],
                            'gpu_types': row['gpu_types'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'first_scrape': row['first_scrape'],
                            'last_scrape': row['last_scrape'],
                            'scrape_date': max_date
                        })
                    
                    return jsonify({
                        'scrape_date': max_date,
                        'providers': daily_scrapes,
                        'total_records': sum(p['records_today'] for p in daily_scrapes)
                    })
            except Exception as e:
                self.logger.error(f"Error in daily scrapes API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/competitive_intelligence')
        def api_competitive_intelligence():
            """API endpoint for competitive intelligence data"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Market share by GPU type
                    cursor.execute("""
                        SELECT gpu_type,
                               COUNT(*) as instance_count,
                               COUNT(DISTINCT provider) as provider_count,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM normalized_pricing WHERE gpu_type IS NOT NULL AND snapshot_date > datetime('now', '-7 days')), 2) as market_share
                        FROM normalized_pricing 
                        WHERE gpu_type IS NOT NULL 
                          AND snapshot_date > datetime('now', '-7 days')
                        GROUP BY gpu_type
                        ORDER BY instance_count DESC
                    """)
                    
                    market_share = []
                    for row in cursor.fetchall():
                        market_share.append({
                            'gpu_type': row['gpu_type'],
                            'instance_count': row['instance_count'],
                            'provider_count': row['provider_count'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'market_share': row['market_share']
                        })
                    
                    # Price trends over last 30 days by GPU type
                    cursor.execute("""
                        SELECT gpu_type, DATE(snapshot_date) as date,
                               AVG(price_total_usd) as avg_price,
                               COUNT(*) as data_points
                        FROM normalized_pricing 
                        WHERE gpu_type IN ('H100', 'H200', 'A100', 'V100', 'A10G')
                          AND snapshot_date > datetime('now', '-30 days')
                        GROUP BY gpu_type, DATE(snapshot_date)
                        ORDER BY gpu_type, date
                    """)
                    
                    price_trends = {}
                    for row in cursor.fetchall():
                        if row['gpu_type'] not in price_trends:
                            price_trends[row['gpu_type']] = []
                        price_trends[row['gpu_type']].append({
                            'date': row['date'],
                            'avg_price': round(row['avg_price'], 3),
                            'data_points': row['data_points']
                        })
                    
                    # Provider adoption patterns
                    cursor.execute("""
                        SELECT provider, gpu_type,
                               COUNT(*) as instances,
                               COUNT(DISTINCT instance_type) as instance_types
                        FROM normalized_pricing 
                        WHERE gpu_type IS NOT NULL 
                          AND snapshot_date > datetime('now', '-7 days')
                        GROUP BY provider, gpu_type
                        ORDER BY provider, instances DESC
                    """)
                    
                    adoption_patterns = {}
                    for row in cursor.fetchall():
                        if row['provider'] not in adoption_patterns:
                            adoption_patterns[row['provider']] = []
                        adoption_patterns[row['provider']].append({
                            'gpu_type': row['gpu_type'],
                            'instances': row['instances'],
                            'instance_types': row['instance_types']
                        })
                    
                    return jsonify({
                        'market_share': market_share,
                        'price_trends': price_trends,
                        'adoption_patterns': adoption_patterns
                    })
            except Exception as e:
                self.logger.error(f"Error in competitive intelligence API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/gpu_types')
        def api_gpu_types():
            """API endpoint for all available GPU types"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Get all distinct GPU types from the database
                    cursor.execute("""
                        SELECT DISTINCT gpu_type,
                               COUNT(*) as total_records,
                               COUNT(DISTINCT provider) as provider_count,
                               COUNT(DISTINCT instance_type) as instance_count,
                               AVG(price_total_usd) as avg_price,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               MAX(snapshot_date) as last_seen
                        FROM normalized_pricing 
                        WHERE gpu_type IS NOT NULL 
                          AND gpu_type != 'Unknown'
                        GROUP BY gpu_type
                        ORDER BY total_records DESC, gpu_type
                    """)
                    
                    gpu_types = []
                    for row in cursor.fetchall():
                        gpu_types.append({
                            'gpu_type': row['gpu_type'],
                            'total_records': row['total_records'],
                            'provider_count': row['provider_count'],
                            'instance_count': row['instance_count'],
                            'avg_price': round(row['avg_price'], 3),
                            'min_price': round(row['min_price'], 3),
                            'max_price': round(row['max_price'], 3),
                            'last_seen': row['last_seen']
                        })
                    
                    return jsonify(gpu_types)
            except Exception as e:
                self.logger.error(f"Error in GPU types API: {e}")
                return jsonify({'error': str(e)}), 500

        @self.app.route('/api/section_detail/<section>')
        def api_section_detail(section):
            """API endpoint for detailed data for specific sections"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    if section == 'alerts':
                        cursor.execute("""
                            SELECT * FROM price_alerts 
                            ORDER BY triggered_at DESC 
                            LIMIT 100
                        """)
                        alerts = []
                        for row in cursor.fetchall():
                            alerts.append(dict(row))
                        return jsonify(alerts)
                    
                    elif section == 'providers':
                        cursor.execute("""
                            SELECT provider,
                                   COUNT(*) as total_records,
                                   COUNT(DISTINCT instance_type) as instance_types,
                                   COUNT(DISTINCT gpu_type) as gpu_types,
                                   COUNT(DISTINCT region) as regions,
                                   MIN(price_total_usd) as min_price,
                                   MAX(price_total_usd) as max_price,
                                   AVG(price_total_usd) as avg_price,
                                   MIN(snapshot_date) as first_seen,
                                   MAX(snapshot_date) as last_update
                            FROM normalized_pricing 
                            GROUP BY provider 
                            ORDER BY total_records DESC
                        """)
                        providers = []
                        for row in cursor.fetchall():
                            providers.append(dict(row))
                        return jsonify(providers)
                    
                    elif section == 'regions':
                        cursor.execute("""
                            SELECT provider, region,
                                   COUNT(*) as instances,
                                   COUNT(DISTINCT instance_type) as instance_types,
                                   COUNT(DISTINCT gpu_type) as gpu_types,
                                   AVG(price_total_usd) as avg_price,
                                   MIN(price_total_usd) as min_price,
                                   MAX(price_total_usd) as max_price,
                                   MAX(snapshot_date) as last_update
                            FROM normalized_pricing 
                            WHERE region IS NOT NULL
                            GROUP BY provider, region
                            ORDER BY provider, instances DESC
                        """)
                        regions = []
                        for row in cursor.fetchall():
                            regions.append(dict(row))
                        return jsonify(regions)
                    
                    else:
                        return jsonify({'error': 'Invalid section'}), 400
                        
            except Exception as e:
                self.logger.error(f"Error in section detail API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/data_quality')
        def api_data_quality():
            """API endpoint for data quality metrics"""
            try:
                days = int(request.args.get('days', 7))
                metrics = quality_monitor.get_overall_quality_metrics(days)
                
                # Convert to JSON-serializable format
                return jsonify({
                    'timestamp': metrics.timestamp,
                    'total_records': metrics.total_records,
                    'validation_pass_rate': metrics.validation_pass_rate,
                    'average_confidence': metrics.average_confidence,
                    'quality_trends': metrics.quality_trends,
                    'alerts_count': metrics.alerts_count,
                    'critical_issues': metrics.critical_issues,
                    'provider_health': [
                        {
                            'provider_name': p.provider_name,
                            'collection_success_rate': p.collection_success_rate,
                            'data_quality_score': p.data_quality_score,
                            'last_successful_collection': p.last_successful_collection,
                            'consecutive_failures': p.consecutive_failures,
                            'total_records_today': p.total_records_today,
                            'validation_pass_rate': p.validation_pass_rate,
                            'status': p.status,
                            'common_issues': p.common_issues
                        } for p in metrics.provider_health
                    ]
                })
            except Exception as e:
                self.logger.error(f"Error in data quality API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/quality_report')
        def api_quality_report():
            """API endpoint for comprehensive quality report"""
            try:
                days = int(request.args.get('days', 7))
                report = quality_monitor.generate_quality_report(days)
                return jsonify(report)
            except Exception as e:
                self.logger.error(f"Error in quality report API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/validation_stats')
        def api_validation_stats():
            """API endpoint for real-time validation statistics"""
            try:
                stats = validator.get_quality_metrics()
                return jsonify(stats)
            except Exception as e:
                self.logger.error(f"Error in validation stats API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/provider_health')
        def api_provider_health():
            """API endpoint for detailed provider health metrics"""
            try:
                days = int(request.args.get('days', 7))
                provider_filter = request.args.get('provider')
                
                health_metrics = quality_monitor.get_provider_health_metrics(days)
                
                if provider_filter:
                    health_metrics = [p for p in health_metrics if p.provider_name == provider_filter]
                
                return jsonify([
                    {
                        'provider_name': p.provider_name,
                        'collection_success_rate': p.collection_success_rate,
                        'data_quality_score': p.data_quality_score,
                        'last_successful_collection': p.last_successful_collection,
                        'consecutive_failures': p.consecutive_failures,
                        'total_records_today': p.total_records_today,
                        'validation_pass_rate': p.validation_pass_rate,
                        'average_confidence': p.average_confidence,
                        'common_issues': p.common_issues,
                        'status': p.status
                    } for p in health_metrics
                ])
            except Exception as e:
                self.logger.error(f"Error in provider health API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/quality_alerts')
        def api_quality_alerts():
            """API endpoint for quality alerts"""
            try:
                severity = request.args.get('severity')
                limit = int(request.args.get('limit', 50))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT alert_type, provider, severity, message, details_json,
                               created_at, resolved, resolved_at
                        FROM quality_alerts 
                        WHERE 1=1
                    """
                    params = []
                    
                    if severity:
                        query += " AND severity = ?"
                        params.append(severity)
                    
                    query += " ORDER BY created_at DESC LIMIT ?"
                    params.append(limit)
                    
                    cursor.execute(query, params)
                    
                    alerts = []
                    for row in cursor.fetchall():
                        alerts.append({
                            'alert_type': row['alert_type'],
                            'provider': row['provider'],
                            'severity': row['severity'],
                            'message': row['message'],
                            'details': json.loads(row['details_json']) if row['details_json'] else {},
                            'created_at': row['created_at'],
                            'resolved': bool(row['resolved']),
                            'resolved_at': row['resolved_at']
                        })
                    
                    return jsonify(alerts)
            except Exception as e:
                self.logger.error(f"Error in quality alerts API: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/run_quality_check')
        def api_run_quality_check():
            """API endpoint to manually trigger quality threshold checks"""
            try:
                quality_monitor.check_quality_thresholds()
                return jsonify({'status': 'success', 'message': 'Quality checks completed'})
            except Exception as e:
                self.logger.error(f"Error running quality check: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/realtime_validation_metrics')
        def api_realtime_validation_metrics():
            """API endpoint for real-time validation metrics"""
            try:
                validation_health = validator.get_validation_health_status()
                provider_summaries = validator.get_provider_validation_summary()
                extreme_alerts = validator.get_extreme_price_alerts(hours=24)
                
                return jsonify({
                    'validation_health': validation_health,
                    'provider_summaries': provider_summaries,
                    'extreme_alerts': extreme_alerts,
                    'timestamp': datetime.now().isoformat()
                })
            except Exception as e:
                self.logger.error(f"Error getting realtime validation metrics: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/quality_dashboard_summary')
        def api_quality_dashboard_summary():
            """API endpoint for comprehensive quality dashboard summary"""
            try:
                # Get basic quality metrics
                quality_metrics = quality_monitor.get_overall_quality_metrics(days=1)
                validation_health = validator.get_validation_health_status()
                
                # Get collection status
                collection_status = self.db.get_collection_status_today()
                
                # Get provider performance scores
                provider_scores = []
                for provider in quality_metrics.provider_health:
                    provider_scores.append({
                        'provider': provider.provider_name,
                        'quality_score': provider.data_quality_score,
                        'success_rate': provider.collection_success_rate,
                        'validation_pass_rate': provider.validation_pass_rate,
                        'status': provider.status,
                        'records_today': provider.total_records_today,
                        'consecutive_failures': provider.consecutive_failures
                    })
                
                # Get recent alerts
                alerts_count_by_severity = self._get_alerts_by_severity()
                
                # Calculate overall system health score
                overall_health_score = self._calculate_overall_health_score(
                    quality_metrics, validation_health, collection_status
                )
                
                return jsonify({
                    'timestamp': datetime.now().isoformat(),
                    'overall_health_score': overall_health_score,
                    'validation_health': validation_health,
                    'collection_status': collection_status,
                    'provider_scores': provider_scores,
                    'quality_metrics': {
                        'total_records': quality_metrics.total_records,
                        'validation_pass_rate': quality_metrics.validation_pass_rate,
                        'average_confidence': quality_metrics.average_confidence,
                        'alerts_count': quality_metrics.alerts_count
                    },
                    'alerts_by_severity': alerts_count_by_severity,
                    'system_recommendations': self._get_system_recommendations(quality_metrics)
                })
            except Exception as e:
                self.logger.error(f"Error getting quality dashboard summary: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/provider_quality_details/<provider>')
        def api_provider_quality_details(provider):
            """API endpoint for detailed quality metrics for a specific provider"""
            try:
                # Get provider health metrics
                provider_health = quality_monitor.get_provider_health_metrics(days=7)
                provider_data = next((p for p in provider_health if p.provider_name == provider), None)
                
                if not provider_data:
                    return jsonify({'error': 'Provider not found'}), 404
                
                # Get validation summary
                validation_summary = validator.get_provider_validation_summary(provider)
                
                # Get recent collection history
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Collection history over last 7 days
                    cursor.execute("""
                        SELECT date, collection_attempts, collection_successes, 
                               records_collected, quality_score, status
                        FROM provider_health_history 
                        WHERE provider = ? AND date > date('now', '-7 days')
                        ORDER BY date DESC
                    """, (provider,))
                    
                    collection_history = [dict(row) for row in cursor.fetchall()]
                    
                    # Recent alerts for this provider
                    cursor.execute("""
                        SELECT alert_type, severity, message, created_at, resolved
                        FROM quality_alerts 
                        WHERE provider = ? AND created_at > datetime('now', '-7 days')
                        ORDER BY created_at DESC
                        LIMIT 20
                    """, (provider,))
                    
                    recent_alerts = [dict(row) for row in cursor.fetchall()]
                
                return jsonify({
                    'provider': provider,
                    'health_metrics': {
                        'provider_name': provider_data.provider_name,
                        'collection_success_rate': provider_data.collection_success_rate,
                        'data_quality_score': provider_data.data_quality_score,
                        'validation_pass_rate': provider_data.validation_pass_rate,
                        'total_records_today': provider_data.total_records_today,
                        'consecutive_failures': provider_data.consecutive_failures,
                        'status': provider_data.status,
                        'common_issues': provider_data.common_issues
                    },
                    'validation_summary': validation_summary,
                    'collection_history': collection_history,
                    'recent_alerts': recent_alerts,
                    'timestamp': datetime.now().isoformat()
                })
            except Exception as e:
                self.logger.error(f"Error getting provider quality details: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/quality_trends')
        def api_quality_trends():
            """API endpoint for quality trends over time"""
            try:
                days = int(request.args.get('days', 7))
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Daily quality trends
                    cursor.execute("""
                        SELECT date, 
                               AVG(quality_score) as avg_quality_score,
                               AVG(validation_pass_rate) as avg_validation_pass_rate,
                               SUM(records_collected) as total_records,
                               COUNT(DISTINCT provider) as active_providers
                        FROM provider_health_history 
                        WHERE date > date('now', '-{} days')
                        GROUP BY date
                        ORDER BY date
                    """.format(days))
                    
                    daily_trends = [dict(row) for row in cursor.fetchall()]
                    
                    # Provider quality trends
                    cursor.execute("""
                        SELECT provider, date, quality_score, validation_pass_rate, records_collected
                        FROM provider_health_history 
                        WHERE date > date('now', '-{} days')
                        ORDER BY provider, date
                    """.format(days))
                    
                    provider_trends = {}
                    for row in cursor.fetchall():
                        provider = row['provider']
                        if provider not in provider_trends:
                            provider_trends[provider] = []
                        provider_trends[provider].append(dict(row))
                    
                    # Alert trends
                    cursor.execute("""
                        SELECT DATE(created_at) as date, severity, COUNT(*) as count
                        FROM quality_alerts 
                        WHERE created_at > datetime('now', '-{} days')
                        GROUP BY DATE(created_at), severity
                        ORDER BY date, severity
                    """.format(days))
                    
                    alert_trends = {}
                    for row in cursor.fetchall():
                        date = row['date']
                        if date not in alert_trends:
                            alert_trends[date] = {'critical': 0, 'warning': 0, 'info': 0}
                        alert_trends[date][row['severity']] = row['count']
                
                return jsonify({
                    'period_days': days,
                    'daily_trends': daily_trends,
                    'provider_trends': provider_trends,
                    'alert_trends': alert_trends,
                    'timestamp': datetime.now().isoformat()
                })
            except Exception as e:
                self.logger.error(f"Error getting quality trends: {e}")
                return jsonify({'error': str(e)}), 500
    
    def _get_alerts_by_severity(self) -> Dict[str, int]:
        """Get count of alerts by severity level"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT severity, COUNT(*) as count
                    FROM quality_alerts 
                    WHERE created_at > datetime('now', '-24 hours') AND resolved = FALSE
                    GROUP BY severity
                """)
                
                alerts = {'critical': 0, 'warning': 0, 'info': 0}
                for row in cursor.fetchall():
                    alerts[row['severity']] = row['count']
                
                return alerts
        except Exception as e:
            self.logger.error(f"Error getting alerts by severity: {e}")
            return {'critical': 0, 'warning': 0, 'info': 0}
    
    def _calculate_overall_health_score(self, quality_metrics, validation_health, collection_status) -> float:
        """Calculate overall system health score (0-100)"""
        try:
            # Components of the health score
            validation_score = validation_health['pass_rate'] * 100 if validation_health['total_validations'] > 0 else 50
            confidence_score = validation_health['average_confidence'] * 100
            
            # Collection success rate
            if collection_status['total_providers'] > 0:
                collection_score = (collection_status['successful_providers'] / collection_status['total_providers']) * 100
            else:
                collection_score = 0
            
            # Provider health average
            if quality_metrics.provider_health:
                provider_scores = [p.data_quality_score for p in quality_metrics.provider_health]
                provider_avg_score = sum(provider_scores) / len(provider_scores)
            else:
                provider_avg_score = 0
            
            # Alert penalty
            alert_penalty = min(quality_metrics.alerts_count * 2, 20)  # Max 20 point penalty
            
            # Weighted average
            overall_score = (
                validation_score * 0.3 +
                confidence_score * 0.2 +
                collection_score * 0.3 +
                provider_avg_score * 0.2
            ) - alert_penalty
            
            return max(0, min(100, overall_score))  # Clamp between 0-100
            
        except Exception as e:
            self.logger.error(f"Error calculating health score: {e}")
            return 50.0  # Return neutral score on error
    
    def _get_system_recommendations(self, quality_metrics) -> List[str]:
        """Get system recommendations based on current metrics"""
        recommendations = []
        
        # Low validation pass rate
        if quality_metrics.validation_pass_rate < 0.8:
            recommendations.append("⚠️ Investigate data validation failures - check collection processes")
        
        # Critical providers
        critical_providers = [p for p in quality_metrics.provider_health if p.status == 'critical']
        if critical_providers:
            provider_names = [p.provider_name for p in critical_providers]
            recommendations.append(f"🚨 Critical provider issues: {', '.join(provider_names)}")
        
        # Low data volume
        if quality_metrics.total_records < 100:
            recommendations.append("📉 Low data collection volume - consider increasing collection frequency")
        
        # High alert count
        if quality_metrics.alerts_count > 10:
            recommendations.append("🔔 High alert volume - review and resolve quality issues")
        
        # Low confidence
        if quality_metrics.average_confidence < 0.7:
            recommendations.append("🎯 Low confidence scores - review validation rules and data quality")
        
        # Failing providers
        failing_providers = [p for p in quality_metrics.provider_health if p.consecutive_failures >= 3]
        if failing_providers:
            provider_names = [p.provider_name for p in failing_providers]
            recommendations.append(f"🔄 Collection failures: {', '.join(provider_names)}")
        
        if not recommendations:
            recommendations.append("✅ All systems operating normally")
        
        return recommendations
    
    def run(self, host=None, port=None, debug=False):
        """Run the dashboard server"""
        # Use centralized configuration or defaults
        if host is None:
            host = dashboard_config.get('host', '0.0.0.0')
        if port is None:
            port = dashboard_config.get('port', 8080)
            
        self.logger.info(f"Starting web dashboard on {host}:{port}")
        self.app.run(host=host, port=port, debug=debug)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    dashboard = DashboardService()
    dashboard.run(debug=True)