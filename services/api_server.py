#!/usr/bin/env python3
"""
API Server for GPU Pricing Tracker
Provides REST API endpoints for pricing data and analysis
"""

import logging
import sqlite3
import json
from datetime import datetime, timedelta
from flask import Flask, jsonify, request, make_response, Response
from flask_cors import CORS
from flask_compress import Compress
from flask_caching import Cache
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
    from config.pricing_config import get_api_config, get_database_path
    api_config = get_api_config()
    config_available = True
except ImportError:
    api_config = {'host': '0.0.0.0', 'port': 8081}
    config_available = False

from core.database import PricingDatabase
from core.processors.alert_manager import AlertManager

class APIServer:
    """REST API server for GPU pricing data"""
    
    def __init__(self, port=None, host=None):
        self.app = Flask(__name__)
        CORS(self.app)  # Enable CORS for web dashboard

        # Enable gzip compression (80-90% size reduction)
        Compress(self.app)

        # Enable caching (1-hour TTL, perfect for daily updates)
        cache_config = {
            'CACHE_TYPE': 'SimpleCache',
            'CACHE_DEFAULT_TIMEOUT': 3600  # 1 hour cache
        }
        self.cache = Cache(self.app, config=cache_config)

        # Use centralized configuration or defaults
        self.port = port if port is not None else api_config.get('port', 8081)
        self.host = host if host is not None else api_config.get('host', '0.0.0.0')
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
        """Setup all API routes"""
        
        @self.app.route('/api/v1/health')
        def health_check():
            """Health check endpoint"""
            return jsonify({
                'status': 'healthy',
                'service': 'gpu-pricing-tracker-api',
                'version': '2.0.0',
                'timestamp': datetime.now().isoformat()
            })
        
        @self.app.route('/api/v1/summary')
        def get_summary():
            """Get system summary statistics"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Basic statistics
                    stats = {}
                    
                    cursor.execute("SELECT COUNT(*) FROM normalized_pricing")
                    stats['total_records'] = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT COUNT(DISTINCT provider) FROM normalized_pricing")
                    stats['active_providers'] = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT COUNT(DISTINCT instance_type) FROM normalized_pricing")
                    stats['instance_types'] = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT COUNT(DISTINCT gpu_type) FROM normalized_pricing WHERE gpu_type IS NOT NULL")
                    stats['gpu_types'] = cursor.fetchone()[0]
                    
                    cursor.execute("""
                        SELECT COUNT(*) FROM price_alerts 
                        WHERE DATE(triggered_at) = DATE('now')
                    """)
                    stats['alerts_today'] = cursor.fetchone()[0]
                    
                    cursor.execute("""
                        SELECT COUNT(*) FROM normalized_pricing 
                        WHERE snapshot_date > datetime('now', '-1 hour')
                    """)
                    stats['recent_updates'] = cursor.fetchone()[0]
                    
                    cursor.execute("SELECT MAX(snapshot_date) FROM normalized_pricing")
                    last_update = cursor.fetchone()[0]
                    stats['last_update'] = last_update
                    
                    return jsonify(stats)
                    
            except Exception as e:
                self.logger.error(f"Error in summary endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/providers')
        def get_providers():
            """Get provider statistics and status"""
            try:
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT provider,
                               COUNT(*) as total_records,
                               COUNT(DISTINCT instance_type) as instance_types,
                               COUNT(DISTINCT gpu_type) as gpu_types,
                               MIN(price_total_usd) as min_price,
                               MAX(price_total_usd) as max_price,
                               AVG(price_total_usd) as avg_price,
                               MAX(snapshot_date) as last_update,
                               COUNT(CASE WHEN snapshot_date > datetime('now', '-24 hours') THEN 1 END) as recent_records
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
                            'gpu_types': row['gpu_types'],
                            'min_price': round(row['min_price'], 4),
                            'max_price': round(row['max_price'], 4),
                            'avg_price': round(row['avg_price'], 4),
                            'last_update': row['last_update'],
                            'recent_records': row['recent_records'],
                            'status': 'active' if row['recent_records'] > 0 else 'stale'
                        })
                    
                    return jsonify(providers)
                    
            except Exception as e:
                self.logger.error(f"Error in providers endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/pricing')
        @self.cache.cached(timeout=3600, query_string=True)  # Cache based on query params
        def get_pricing():
            """Get pricing data with advanced filters"""
            try:
                # Parse query parameters
                provider = request.args.get('provider')
                instance_type = request.args.get('instance_type')
                gpu_type = request.args.get('gpu_type')
                region = request.args.get('region')
                pricing_model = request.args.get('pricing_model')  # No default - show all pricing models
                min_price = request.args.get('min_price', type=float)
                max_price = request.args.get('max_price', type=float)
                limit = request.args.get('limit', 100, type=int)
                offset = request.args.get('offset', 0, type=int)
                sort_by = request.args.get('sort_by', 'price_per_gpu_usd')
                sort_order = request.args.get('sort_order', 'asc')
                
                # Validate parameters (increased for bulk fetching - 500K to handle all 400K records)
                if limit > 500000:
                    limit = 500000

                # Log large requests for monitoring
                if limit > 50000:
                    self.logger.info(f"Large data request: limit={limit}, offset={offset}")
                
                valid_sort_fields = ['price', 'price_per_gpu_usd', 'price_total_usd', 'provider', 'instance_type', 'gpu_type', 'snapshot_date', 'region', 'gpu_count', 'normalized_pricing_model']
                if sort_by not in valid_sort_fields:
                    sort_by = 'price_per_gpu_usd'
                
                if sort_order not in ['asc', 'desc']:
                    sort_order = 'asc'
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    # Build query - use normalized_pricing view
                    query = """
                        SELECT provider, instance_type, region, pricing_model,
                               price, gpu_type, gpu_count, gpu_memory,
                               vcpu_count, ram_gb, storage_gb,
                               snapshot_date, effective_date,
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
                    
                    if region:
                        query += " AND region LIKE ?"
                        params.append(f"%{region}%")
                    
                    if pricing_model:
                        query += " AND pricing_model = ?"
                        params.append(pricing_model)
                    
                    if min_price is not None:
                        query += " AND price >= ?"
                        params.append(min_price)
                    
                    if max_price is not None:
                        query += " AND price <= ?"
                        params.append(max_price)
                    
                    # Add sorting and pagination
                    query += f" ORDER BY {sort_by} {sort_order.upper()}"
                    query += " LIMIT ? OFFSET ?"
                    params.extend([limit, offset])
                    
                    cursor.execute(query, params)
                    
                    pricing_data = []
                    for row in cursor.fetchall():
                        pricing_data.append({
                            'provider': row['provider'],
                            'instance_type': row['instance_type'],
                            'region': row['region'],
                            'pricing_model': row['pricing_model'],
                            'normalized_pricing_model': row['normalized_pricing_model'],
                            'price': row['price'],
                            'price_per_gpu_usd': round(row['price_per_gpu_usd'], 4) if row['price_per_gpu_usd'] else None,
                            'price_total_usd': round(row['price_total_usd'], 4) if row['price_total_usd'] else None,
                            'is_reserved': bool(row['is_reserved']),
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'],
                            'gpu_memory': row['gpu_memory'],
                            'vcpu_count': row['vcpu_count'],
                            'ram_gb': row['ram_gb'],
                            'storage_gb': row['storage_gb'],
                            'snapshot_date': row['snapshot_date'],
                            'effective_date': row['effective_date']
                        })
                    
                    # Get total count for pagination
                    count_query = query.replace(
                        "SELECT provider, instance_type, region, pricing_model,\n                               price, gpu_type, gpu_count, gpu_memory,\n                               vcpu_count, ram_gb, storage_gb,\n                               snapshot_date, effective_date,\n                               price_per_gpu_usd, price_total_usd, is_reserved,\n                               normalized_pricing_model",
                        "SELECT COUNT(*)"
                    ).split(" ORDER BY")[0]
                    cursor.execute(count_query, params[:-2])  # Remove LIMIT and OFFSET params
                    total_count = cursor.fetchone()[0]
                    
                    return jsonify({
                        'data': pricing_data,
                        'pagination': {
                            'total': total_count,
                            'limit': limit,
                            'offset': offset,
                            'has_next': offset + limit < total_count
                        }
                    })
                    
            except Exception as e:
                self.logger.error(f"Error in pricing endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/best-prices')
        def get_best_prices():
            """Get best prices by GPU type"""
            try:
                gpu_type = request.args.get('gpu_type')
                min_gpu_count = request.args.get('min_gpu_count', 1, type=int)
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        WITH latest_prices AS (
                            SELECT *,
                                   price_per_gpu_usd, price_total_usd, is_reserved,
                                   ROW_NUMBER() OVER (
                                       PARTITION BY provider, instance_type, region 
                                       ORDER BY snapshot_date DESC
                                   ) as rn
                            FROM normalized_pricing 
                            WHERE snapshot_date > datetime('now', '-24 hours')
                              AND gpu_count >= ?
                        ),
                        ranked_prices AS (
                            SELECT *,
                                   ROW_NUMBER() OVER (
                                       PARTITION BY gpu_type, gpu_count 
                                       ORDER BY price ASC
                                   ) as price_rank
                            FROM latest_prices 
                            WHERE rn = 1
                        )
                        SELECT gpu_type, gpu_count, provider, instance_type, region,
                               price, gpu_memory, vcpu_count, ram_gb,
                               price_per_gpu_usd, price_total_usd, is_reserved
                        FROM ranked_prices 
                        WHERE price_rank <= 5
                    """
                    params = [min_gpu_count]
                    
                    if gpu_type:
                        query += " AND gpu_type = ?"
                        params.append(gpu_type)
                    
                    query += " ORDER BY gpu_type, gpu_count, price"
                    
                    cursor.execute(query, params)
                    
                    best_prices = []
                    for row in cursor.fetchall():
                        best_prices.append({
                            'gpu_type': row['gpu_type'],
                            'gpu_count': row['gpu_count'],
                            'provider': row['provider'],
                            'instance_type': row['instance_type'],
                            'region': row['region'],
                            'price': row['price'],
                            'price_per_gpu_usd': round(row['price_per_gpu_usd'], 4) if row['price_per_gpu_usd'] else None,
                            'price_total_usd': round(row['price_total_usd'], 4) if row['price_total_usd'] else None,
                            'is_reserved': bool(row['is_reserved']),
                            'gpu_memory': row['gpu_memory'],
                            'vcpu_count': row['vcpu_count'],
                            'ram_gb': row['ram_gb']
                        })
                    
                    return jsonify(best_prices)
                    
            except Exception as e:
                self.logger.error(f"Error in best-prices endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/alerts')
        def get_alerts():
            """Get alerts with filtering"""
            try:
                alert_type = request.args.get('type')
                provider = request.args.get('provider')
                limit = request.args.get('limit', 50, type=int)
                days = request.args.get('days', 7, type=int)
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT instance_type, region, provider, alert_type,
                               current_value, previous_value, change_percentage,
                               alert_message, triggered_at, status
                        FROM price_alerts 
                        WHERE triggered_at > datetime('now', '-{} days')
                    """.format(int(days))
                    params = []
                    
                    if alert_type:
                        query += " AND alert_type = ?"
                        params.append(alert_type)
                    
                    if provider:
                        query += " AND provider = ?"
                        params.append(provider)
                    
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
                self.logger.error(f"Error in alerts endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/trends/<provider>/<instance_type>')
        def get_price_trends(provider, instance_type):
            """Get price trends for specific instance"""
            try:
                days = request.args.get('days', 30, type=int)
                region = request.args.get('region')
                
                with self.get_db_connection() as conn:
                    cursor = conn.cursor()
                    
                    query = """
                        SELECT DATE(snapshot_date) as date,
                               region,
                               AVG(price) as avg_price,
                               MIN(price) as min_price,
                               MAX(price) as max_price,
                               COUNT(*) as samples
                        FROM pricing_history 
                        WHERE provider = ? AND instance_type = ?
                          AND snapshot_date > datetime('now', '-{} days')
                    """.format(int(days))
                    params = [provider, instance_type]
                    
                    if region:
                        query += " AND region = ?"
                        params.append(region)
                    
                    query += """
                        GROUP BY DATE(snapshot_date), region
                        ORDER BY date, region
                    """
                    
                    cursor.execute(query, params)
                    
                    trends = []
                    for row in cursor.fetchall():
                        trends.append({
                            'date': row['date'],
                            'region': row['region'],
                            'avg_price': round(row['avg_price'], 4),
                            'min_price': round(row['min_price'], 4),
                            'max_price': round(row['max_price'], 4),
                            'samples': row['samples']
                        })
                    
                    return jsonify(trends)
                    
            except Exception as e:
                self.logger.error(f"Error in trends endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.route('/api/v1/analyze', methods=['POST'])
        def run_analysis():
            """Manually trigger price analysis and alerts"""
            try:
                results = self.alert_manager.process_all_alerts()
                return jsonify(results)
            except Exception as e:
                self.logger.error(f"Error in analysis endpoint: {e}")
                return jsonify({'error': str(e)}), 500
        
        @self.app.errorhandler(404)
        def not_found(error):
            return jsonify({'error': 'Endpoint not found'}), 404
        
        @self.app.errorhandler(500)
        def internal_error(error):
            return jsonify({'error': 'Internal server error'}), 500
    
    def run(self, host=None, debug=False):
        """Run the API server"""
        # Use configured host if not provided
        run_host = host if host is not None else self.host
        self.logger.info(f"Starting GPU Pricing API server on {run_host}:{self.port}")
        self.app.run(host=run_host, port=self.port, debug=debug)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    api_server = APIServer()
    api_server.run(debug=True)