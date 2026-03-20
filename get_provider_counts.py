#!/usr/bin/env python3
import sqlite3
import sys
import os

# Add parent directories to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    from config.pricing_config import get_database_path
except ImportError:
    # Fallback if config not available
    def get_database_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')

# Connect to database
conn = sqlite3.connect(get_database_path())
cursor = conn.cursor()

# Get record counts by provider
cursor.execute('''
    SELECT provider, COUNT(*) as record_count
    FROM normalized_pricing 
    GROUP BY provider 
    ORDER BY record_count DESC
''')

provider_counts = cursor.fetchall()

print('Pricing Records by Provider:')
print('=' * 40)
total_records = 0
for provider, count in provider_counts:
    print(f'{provider:15s}: {count:,} records')
    total_records += count

print('=' * 40)
print(f'{"TOTAL":15s}: {total_records:,} records')

conn.close()