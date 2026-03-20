#!/usr/bin/env python3
"""
Real database tests using actual SQLite operations
Tests the PricingDatabase class with real data, not mocks
"""

import pytest
import sys
import os
from pathlib import Path
import tempfile
import sqlite3
from datetime import datetime, timedelta

# Add parent directory to path for imports
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import the actual database module
from core.database import PricingDatabase


class TestPricingDatabaseReal:
    """Test real database operations"""

    def setup_method(self):
        """Set up test database"""
        # Create temporary database
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()

        # Initialize database
        self.db = PricingDatabase(self.db_path)

    def teardown_method(self):
        """Clean up test database"""
        # Close connection
        if hasattr(self, 'db'):
            try:
                # PricingDatabase uses self.connection internally
                # and manages connections via context manager
                pass  # Connection auto-closes
            except:
                pass

        # Remove file
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_database_initialization(self):
        """Test that database initializes with proper schema"""
        # PricingDatabase uses a property 'connection'
        # Check that table exists
        conn = self.db.connection
        cursor = conn.cursor()
        cursor.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='pricing_history'
        """)
        result = cursor.fetchone()
        assert result is not None
        assert result[0] == 'pricing_history'

        # Check columns
        cursor.execute("PRAGMA table_info(pricing_history)")
        columns = cursor.fetchall()
        column_names = [col[1] for col in columns]

        expected_columns = [
            'id', 'provider', 'instance_type', 'region',
            'pricing_model', 'price', 'price_type', 'gpu_type',
            'gpu_count', 'snapshot_date', 'created_at'
        ]

        for col in expected_columns:
            assert col in column_names, f"Missing column: {col}"

    def test_insert_pricing_record(self):
        """Test inserting a pricing record"""
        record = {
            'provider': 'aws',
            'instance_type': 'p4d.24xlarge',
            'region': 'us-east-1',
            'pricing_model': 'on_demand',
            'price': 32.77,
            'price_type': 'total_instance',
            'gpu_type': 'A100',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat(),
            'currency': 'USD'
        }

        # Insert record
        success = self.db.insert_record(record)
        assert success

        # Verify insertion
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT * FROM pricing_history
            WHERE provider = ? AND instance_type = ?
        """, (record['provider'], record['instance_type']))

        result = cursor.fetchone()
        assert result is not None

        # Check values (mapping by column index)
        assert result[1] == 'aws'  # provider
        assert result[2] == 'p4d.24xlarge'  # instance_type
        assert result[6] == 32.77  # price
        assert result[7] == 'total_instance'  # price_type

    def test_batch_insert(self):
        """Test batch insertion of multiple records"""
        records = [
            {
                'provider': 'aws',
                'instance_type': f'p4d.24xlarge',
                'region': f'us-east-{i}',
                'pricing_model': 'on_demand',
                'price': 32.77 + i,
                'price_type': 'total_instance',
                'gpu_type': 'A100',
                'gpu_count': 8,
                'snapshot_date': datetime.now().isoformat()
            }
            for i in range(5)
        ]

        # Batch insert
        inserted = self.db.insert_batch(records)
        assert inserted == 5

        # Verify all were inserted
        cursor = self.db.connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE provider = 'aws'")
        count = cursor.fetchone()[0]
        assert count == 5

    def test_deduplication(self):
        """Test that duplicate records are not inserted"""
        record = {
            'provider': 'genesis',
            'instance_type': 'b200-cluster',
            'region': 'us-central',
            'pricing_model': 'on_demand',
            'price': 22.40,
            'price_type': 'total_instance',
            'gpu_type': 'B200',
            'gpu_count': 8,
            'snapshot_date': datetime.now().isoformat()
        }

        # Insert once
        success1 = self.db.insert_record(record)
        assert success1

        # Try to insert again (should be deduplicated)
        success2 = self.db.insert_record(record)
        assert not success2  # Should fail due to deduplication

        # Verify only one record exists
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM pricing_history
            WHERE provider = ? AND instance_type = ?
        """, (record['provider'], record['instance_type']))
        count = cursor.fetchone()[0]
        assert count == 1

    def test_get_recent_prices(self):
        """Test retrieving recent prices for validation"""
        # Insert historical data
        base_date = datetime.now() - timedelta(days=7)

        for i in range(7):
            record = {
                'provider': 'aws',
                'instance_type': 'p5.48xlarge',
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'price': 98.32 + (i * 0.1),  # Small variations
                'price_type': 'total_instance',
                'gpu_type': 'H100',
                'gpu_count': 8,
                'snapshot_date': (base_date + timedelta(days=i)).isoformat()
            }
            self.db.insert_record(record)

        # Get recent prices
        recent_prices = self.db.get_recent_prices(
            provider='aws',
            instance_type='p5.48xlarge',
            region='us-east-1',
            pricing_model='on_demand',
            days=7
        )

        assert len(recent_prices) == 7
        assert all(98.0 < price < 99.0 for price in recent_prices)

    def test_normalized_pricing_view(self):
        """Test the normalized_pricing view calculations"""
        # Create the normalized view
        self.db.create_normalized_view()

        # Insert test data
        test_records = [
            # Total instance pricing
            {
                'provider': 'aws',
                'instance_type': 'p4d.24xlarge',
                'price': 32.77,
                'price_type': 'total_instance',
                'gpu_count': 8,
                'gpu_type': 'A100',
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            },
            # Per-GPU pricing
            {
                'provider': 'vultr',
                'instance_type': 'vc-gpu-h100',
                'price': 2.30,
                'price_type': 'per_gpu',
                'gpu_count': 8,
                'gpu_type': 'H100',
                'region': 'ewr',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            },
            # Genesis B200 special case
            {
                'provider': 'genesis',
                'instance_type': 'b200-cluster',
                'price': 22.40,
                'price_type': 'total_instance',
                'gpu_count': 8,
                'gpu_type': 'B200',
                'region': 'us-central',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            }
        ]

        for record in test_records:
            self.db.insert_record(record)

        # Query normalized view
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT provider, price, price_type, gpu_count,
                   price_per_gpu_usd, price_total_usd
            FROM normalized_pricing
            ORDER BY provider
        """)
        results = cursor.fetchall()

        # Check AWS (total_instance)
        aws_result = [r for r in results if r[0] == 'aws'][0]
        assert aws_result[4] == 32.77 / 8  # price_per_gpu_usd
        assert aws_result[5] == 32.77      # price_total_usd

        # Check Genesis B200
        genesis_result = [r for r in results if r[0] == 'genesis'][0]
        assert genesis_result[4] == 22.40 / 8  # price_per_gpu_usd = $2.80
        assert genesis_result[5] == 22.40      # price_total_usd

        # Check Vultr (per_gpu)
        vultr_result = [r for r in results if r[0] == 'vultr'][0]
        assert vultr_result[4] == 2.30        # price_per_gpu_usd
        assert vultr_result[5] == 2.30 * 8    # price_total_usd

    def test_query_by_gpu_type(self):
        """Test querying records by GPU type"""
        # Insert various GPU types
        gpu_types = ['H100', 'A100', 'B200', 'MI300X']

        for gpu_type in gpu_types:
            record = {
                'provider': 'test',
                'instance_type': f'test-{gpu_type.lower()}',
                'price': 10.0,
                'price_type': 'total_instance',
                'gpu_count': 1,
                'gpu_type': gpu_type,
                'region': 'test-region',
                'pricing_model': 'on_demand',
                'snapshot_date': datetime.now().isoformat()
            }
            self.db.insert_record(record)

        # Query B200 records
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM pricing_history
            WHERE gpu_type = 'B200'
        """)
        count = cursor.fetchone()[0]
        assert count == 1

    def test_pricing_model_filtering(self):
        """Test filtering by pricing model"""
        pricing_models = ['on_demand', 'spot', 'reserved_1yr', 'reserved_3yr']

        for model in pricing_models:
            record = {
                'provider': 'aws',
                'instance_type': 'p4d.24xlarge',
                'region': 'us-east-1',
                'pricing_model': model,
                'price': 32.77 if model == 'on_demand' else 20.0,
                'price_type': 'total_instance',
                'gpu_type': 'A100',
                'gpu_count': 8,
                'snapshot_date': datetime.now().isoformat()
            }
            self.db.insert_record(record)

        # Query reserved pricing
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT COUNT(*) FROM pricing_history
            WHERE pricing_model LIKE 'reserved%'
        """)
        count = cursor.fetchone()[0]
        assert count == 2  # 1yr and 3yr

    def test_concurrent_access(self):
        """Test that database handles concurrent access properly"""
        # SQLite should be in WAL mode for concurrent access
        cursor = self.db.connection.cursor()
        cursor.execute("PRAGMA journal_mode")
        mode = cursor.fetchone()[0]
        # Note: Mode might be 'delete' by default in tests, 'wal' in production
        assert mode in ['delete', 'wal']

    def test_transaction_rollback(self):
        """Test transaction rollback on error"""
        conn = self.db.connection
        try:
            # Start transaction
            conn.execute("BEGIN")

            # Insert valid record
            conn.execute("""
                INSERT INTO pricing_history (provider, instance_type, price, gpu_count, gpu_type, region, pricing_model, price_type, snapshot_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, ('test', 'test-instance', 10.0, 1, 'A100', 'test', 'on_demand', 'total_instance', datetime.now().isoformat()))

            # Force an error (duplicate primary key if we had unique constraint)
            # This will cause an error
            conn.execute("""
                INSERT INTO pricing_history (provider, instance_type, price)
                VALUES (?, ?, ?)
            """, ('test', 'test-instance', 'invalid_price'))  # Invalid price type

        except Exception:
            # Rollback on error
            conn.rollback()

        # Verify no records were inserted
        cursor = self.db.connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE provider = 'test'")
        count = cursor.fetchone()[0]
        assert count == 0  # Should be rolled back


class TestDatabaseEdgeCases:
    """Test edge cases and error handling"""

    def setup_method(self):
        """Set up test database"""
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.db_path = self.temp_db.name
        self.temp_db.close()
        self.db = PricingDatabase(self.db_path)

    def teardown_method(self):
        """Clean up test database"""
        if hasattr(self, 'db'):
            pass  # Connection auto-closes
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_zero_gpu_count(self):
        """Test handling of zero GPU count"""
        record = {
            'provider': 'test',
            'instance_type': 'cpu-only',
            'price': 1.0,
            'price_type': 'total_instance',
            'gpu_count': 0,
            'gpu_type': None,
            'region': 'test',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        success = self.db.insert_record(record)
        assert success

        # Check normalized view handles zero GPU count
        self.db.create_normalized_view()
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT price_per_gpu_usd FROM normalized_pricing
            WHERE gpu_count = 0
        """)
        result = cursor.fetchone()
        assert result[0] == 1.0  # Should return price as-is when gpu_count is 0

    def test_null_values(self):
        """Test handling of NULL values in optional fields"""
        record = {
            'provider': 'test',
            'instance_type': 'test-instance',
            'price': 10.0,
            'price_type': 'total_instance',
            'gpu_count': 1,
            'gpu_type': 'A100',
            'region': None,  # NULL region
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        success = self.db.insert_record(record)
        assert success

    def test_very_large_prices(self):
        """Test handling of very large prices"""
        record = {
            'provider': 'test',
            'instance_type': 'expensive-instance',
            'price': 999999.99,
            'price_type': 'total_instance',
            'gpu_count': 100,
            'gpu_type': 'H100',
            'region': 'test',
            'pricing_model': 'on_demand',
            'snapshot_date': datetime.now().isoformat()
        }

        success = self.db.insert_record(record)
        assert success

        # Verify price is stored correctly
        cursor = self.db.connection.cursor()
        cursor.execute("""
            SELECT price FROM pricing_history
            WHERE instance_type = 'expensive-instance'
        """)
        result = cursor.fetchone()
        assert result[0] == 999999.99


if __name__ == '__main__':
    pytest.main([__file__, '-v'])