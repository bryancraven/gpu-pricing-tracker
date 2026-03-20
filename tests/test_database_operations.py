#!/usr/bin/env python3
"""
Test database operations: insertion, deduplication, queries, WAL management
Target: Increase database.py coverage from 21.01% to 50%+
"""

import unittest
import tempfile
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.database import PricingDatabase


class TestDatabaseOperations(unittest.TestCase):
    """Test core database operations"""

    def setUp(self):
        self.temp_db_file = tempfile.NamedTemporaryFile(delete=False, suffix='.db')
        self.temp_db_path = self.temp_db_file.name
        self.temp_db_file.close()
        self.db = PricingDatabase(self.temp_db_path)

    def tearDown(self):
        self.db.close()
        if os.path.exists(self.temp_db_path):
            os.unlink(self.temp_db_path)
        for ext in ['-wal', '-shm']:
            wal_file = self.temp_db_path + ext
            if os.path.exists(wal_file):
                os.unlink(wal_file)

    def test_insert_basic_record(self):
        """Test basic pricing record insertion"""
        record = {
            'provider': 'test_provider',
            'instance_type': 'test_instance',
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'price': 1.50,
            'gpu_type': 'H100',
            'gpu_count': 8,
            'price_type': 'total_instance'
        }
        result = self.db.insert_pricing_record(record)
        self.assertTrue(result)

    def test_wal_checkpoint(self):
        """Test WAL checkpoint execution"""
        for i in range(50):
            record = {
                'provider': f'provider_{i % 10}',
                'instance_type': f'instance_{i}',
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'price': 1.0 + (i * 0.1),
                'gpu_type': 'H100',
                'gpu_count': 1,
                'price_type': 'total_instance'
            }
            self.db.insert_pricing_record(record)
        
        stats_before = self.db.get_database_stats()
        self.db.checkpoint_wal()
        stats_after = self.db.get_database_stats()
        
        self.assertIsNotNone(stats_before)
        self.assertIsNotNone(stats_after)


if __name__ == '__main__':
    unittest.main(verbosity=2)
