#!/usr/bin/env python3
"""
Mac Client for accessing Raspberry Pi GPU Pricing Database
Copy this file to your Mac and update the PI_IP address
"""

import requests
import pandas as pd
import json
from typing import Optional, Dict, List, Any

class GPUPricingClient:
    def __init__(self, pi_ip: str, port: int = 5000):
        """
        Initialize client for GPU pricing database
        
        Args:
            pi_ip: Tailscale IP of your Raspberry Pi (e.g., "100.65.206.1")
            port: API port (default 5000)
        """
        self.base_url = f"http://{pi_ip}:{port}"
        self.session = requests.Session()
    
    def health_check(self) -> Dict:
        """Check if API is running"""
        try:
            response = self.session.get(f"{self.base_url}/health")
            return response.json()
        except Exception as e:
            return {"error": str(e)}
    
    def query(self, sql: str) -> List[Dict]:
        """
        Execute any SQL query
        
        Args:
            sql: SQL query string
            
        Returns:
            List of dictionaries with query results
        """
        response = self.session.post(
            f"{self.base_url}/query",
            json={"sql": sql}
        )
        if response.status_code != 200:
            raise Exception(f"Query failed: {response.text}")
        return response.json()
    
    def get_latest_prices(self) -> pd.DataFrame:
        """Get latest prices from last 24 hours"""
        response = self.session.get(f"{self.base_url}/latest")
        data = response.json()
        return pd.DataFrame(data)
    
    def get_gpu_prices(self, gpu_type: str) -> pd.DataFrame:
        """
        Get prices for a specific GPU type
        
        Args:
            gpu_type: GPU model (e.g., "H100", "A100", "MI300X")
        """
        response = self.session.get(f"{self.base_url}/gpu/{gpu_type}")
        data = response.json()
        return pd.DataFrame(data)
    
    def get_best_prices(self, limit: int = 10) -> pd.DataFrame:
        """Get best prices for each GPU type"""
        sql = """
        SELECT 
            gpu_type,
            MIN(price_usd / NULLIF(gpu_count, 0)) as best_price_per_gpu,
            provider,
            instance_type,
            region,
            pricing_model
        FROM pricing_history
        WHERE created_at > datetime('now', '-7 days')
            AND gpu_type IS NOT NULL
            AND price_usd > 0
        GROUP BY gpu_type
        ORDER BY best_price_per_gpu ASC
        LIMIT {}
        """.format(limit)
        
        data = self.query(sql)
        return pd.DataFrame(data)
    
    def get_provider_stats(self) -> pd.DataFrame:
        """Get statistics by provider"""
        sql = """
        SELECT 
            provider,
            COUNT(*) as total_records,
            COUNT(DISTINCT gpu_type) as gpu_types,
            COUNT(DISTINCT instance_type) as instance_types,
            MIN(price_usd / NULLIF(gpu_count, 0)) as min_price_per_gpu,
            MAX(created_at) as last_update
        FROM pricing_history
        WHERE created_at > datetime('now', '-7 days')
        GROUP BY provider
        ORDER BY total_records DESC
        """
        
        data = self.query(sql)
        return pd.DataFrame(data)
    
    def search_instances(self, 
                        gpu_type: Optional[str] = None,
                        provider: Optional[str] = None,
                        max_price: Optional[float] = None) -> pd.DataFrame:
        """
        Search for instances based on criteria
        
        Args:
            gpu_type: Filter by GPU type
            provider: Filter by provider
            max_price: Maximum price per GPU per hour
        """
        conditions = ["created_at > datetime('now', '-7 days')"]
        
        if gpu_type:
            conditions.append(f"gpu_type = '{gpu_type}'")
        if provider:
            conditions.append(f"provider = '{provider}'")
        if max_price:
            conditions.append(f"(price_usd / NULLIF(gpu_count, 0)) <= {max_price}")
        
        where_clause = " AND ".join(conditions)
        
        sql = f"""
        SELECT 
            provider,
            instance_type,
            gpu_type,
            gpu_count,
            region,
            pricing_model,
            price_usd,
            price_usd / NULLIF(gpu_count, 0) as price_per_gpu,
            created_at
        FROM pricing_history
        WHERE {where_clause}
        ORDER BY price_per_gpu ASC
        LIMIT 100
        """
        
        data = self.query(sql)
        return pd.DataFrame(data)


# Example usage
if __name__ == "__main__":
    # Initialize client - UPDATE THIS IP!
    client = GPUPricingClient("100.65.206.1")  # Replace with your Pi's Tailscale IP
    
    # Check health
    print("Health Check:")
    print(json.dumps(client.health_check(), indent=2))
    print()
    
    # Get best H100 prices
    print("Best H100 Prices:")
    df = client.get_gpu_prices("H100")
    if not df.empty:
        print(df[['provider', 'instance_type', 'price_usd', 'gpu_count']].head(10))
    print()
    
    # Get overall best prices
    print("Best Prices by GPU Type:")
    df = client.get_best_prices()
    if not df.empty:
        print(df)
    print()
    
    # Search for cheap instances
    print("Instances under $5/GPU/hour:")
    df = client.search_instances(max_price=5.0)
    if not df.empty:
        print(df[['provider', 'gpu_type', 'price_per_gpu']].head(10))
    
    # Custom query example
    print("\nCustom Query - Provider Summary:")
    results = client.query("""
        SELECT provider, COUNT(*) as count, AVG(price_usd) as avg_price
        FROM pricing_history
        WHERE created_at > datetime('now', '-1 day')
        GROUP BY provider
        ORDER BY count DESC
        LIMIT 5
    """)
    print(pd.DataFrame(results))