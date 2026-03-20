#!/usr/bin/env python3
"""Initialize the pricing database from schema."""
import os
import sys
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SCHEMA_FILE = os.path.join(ROOT, "config", "database_schema.sql")
DB_FILE = os.path.join(ROOT, "data", "gpu_pricing.db")

def init_db():
    os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    with open(SCHEMA_FILE) as f:
        schema = f.read()
    conn = sqlite3.connect(DB_FILE)
    conn.executescript(schema)
    conn.close()
    print(f"Database initialized at {DB_FILE}")

if __name__ == "__main__":
    init_db()
