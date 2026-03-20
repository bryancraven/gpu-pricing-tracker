#!/usr/bin/env python3
"""
Simple Database Query API for Remote Access
Allows SQL queries to the pricing database via HTTP
"""

from flask import Flask, jsonify, request
import sqlite3
import json
from datetime import datetime

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')

def dict_factory(cursor, row):
    """Convert SQLite rows to dictionaries"""
    fields = [column[0] for column in cursor.description]
    return {key: value for key, value in zip(fields, row)}

@app.route('/query', methods=['POST'])
def query():
    """Execute any SQL query and return JSON results"""
    sql = request.json.get('sql')
    if not sql:
        return jsonify({'error': 'No SQL query provided'}), 400
    
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = dict_factory
        cursor = conn.cursor()
        
        # Execute query
        cursor.execute(sql)
        
        # Handle different query types
        if sql.strip().upper().startswith('SELECT'):
            results = cursor.fetchall()
            # Convert datetime objects to strings
            for row in results:
                for key, value in row.items():
                    if isinstance(value, datetime):
                        row[key] = value.isoformat()
        else:
            conn.commit()
            results = {'affected_rows': cursor.rowcount}
        
        conn.close()
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/tables')
def get_tables():
    """List all tables in the database"""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        conn.close()
        return jsonify({'tables': tables})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/schema/<table>')
def get_schema(table):
    """Get schema for a specific table"""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(f"PRAGMA table_info({table})")
        columns = cursor.fetchall()
        schema = [{'name': col[1], 'type': col[2], 'nullable': not col[3]} for col in columns]
        conn.close()
        return jsonify({'table': table, 'schema': schema})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/health')
def health():
    """Health check endpoint"""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM pricing_history")
        count = cursor.fetchone()[0]
        conn.close()
        return jsonify({
            'status': 'ok',
            'database': DB_PATH,
            'records': count,
            'timestamp': datetime.now().isoformat()
        })
    except Exception as e:
        return jsonify({'status': 'error', 'error': str(e)}), 500

@app.route('/latest')
def get_latest():
    """Get latest prices for all GPUs"""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = dict_factory
        cursor = conn.cursor()
        
        query = """
        SELECT 
            provider,
            instance_type,
            gpu_type,
            gpu_count,
            region,
            pricing_model,
            price,
            price_usd,
            price_type,
            created_at
        FROM pricing_history
        WHERE created_at > datetime('now', '-24 hours')
        ORDER BY created_at DESC
        LIMIT 100
        """
        
        cursor.execute(query)
        results = cursor.fetchall()
        conn.close()
        
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/gpu/<gpu_type>')
def get_gpu_prices(gpu_type):
    """Get prices for a specific GPU type"""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = dict_factory
        cursor = conn.cursor()
        
        query = """
        SELECT 
            provider,
            instance_type,
            gpu_count,
            region,
            pricing_model,
            price,
            price_usd,
            price_type,
            created_at
        FROM pricing_history
        WHERE gpu_type = ?
        AND created_at > datetime('now', '-7 days')
        ORDER BY price_usd ASC
        LIMIT 50
        """
        
        cursor.execute(query, (gpu_type,))
        results = cursor.fetchall()
        conn.close()
        
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 400

if __name__ == '__main__':
    print(f"Starting Simple Database API on port 5000...")
    print(f"Database: {DB_PATH}")
    print("\nAvailable endpoints:")
    print("  POST /query         - Execute SQL query")
    print("  GET  /tables        - List all tables")
    print("  GET  /schema/<table> - Get table schema")
    print("  GET  /health        - Health check")
    print("  GET  /latest        - Latest prices (last 24h)")
    print("  GET  /gpu/<gpu_type> - Prices for specific GPU")
    
    app.run(host='0.0.0.0', port=5000, debug=False)