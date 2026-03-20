"""
TensorWave GPU pricing collector.
Dynamically scrapes pricing data for AMD GPUs from TensorWave bare-metal offerings.
"""

import logging
import re
from typing import Dict, List, Optional
from datetime import datetime
from bs4 import BeautifulSoup

from .base_collector import BaseCollector

logger = logging.getLogger(__name__)


class TensorWaveCollector(BaseCollector):
    """Collector for TensorWave bare-metal GPU pricing."""
    
    def __init__(self):
        """Initialize TensorWave collector."""
        super().__init__("tensorwave")
        self.base_url = "https://tensorwave.com"
        self.pricing_url = f"{self.base_url}/bare-metal"
        
    def collect_pricing_data(self) -> List[Dict]:
        """Dynamically scrape current prices from TensorWave.
        
        Returns:
            List of pricing dictionaries
        """
        prices = []
        
        try:
            # Fetch the bare-metal pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Extract pricing data dynamically
            prices = self._extract_gpu_pricing(soup)
            
            if not prices:
                # Fallback: try regex patterns in the raw HTML
                prices = self._extract_pricing_via_regex(response.text)
            
            self.logger.info(f"Collected {len(prices)} prices from TensorWave")
            
        except Exception as e:
            self.logger.error(f"Error collecting TensorWave prices: {e}")
            
        return prices
    
    def _extract_gpu_pricing(self, soup) -> List[Dict]:
        """Extract GPU pricing from the parsed HTML."""
        prices = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')
        
        # Look for pricing cards or sections containing GPU info
        # Search for divs/sections that contain both GPU names and prices
        gpu_sections = soup.find_all(['div', 'section'], text=re.compile(r'MI\d+X', re.I))
        
        for section in gpu_sections:
            # Navigate to parent to find pricing info
            parent = section.parent
            while parent and len(str(parent)) < 5000:  # Limit search scope
                text = parent.get_text()
                
                # Look for MI355X
                if 'MI355X' in text:
                    price_match = re.search(r'\$?([\d.]+)\s*/\s*GPU\s*hr', text, re.I)
                    if price_match:
                        price = float(price_match.group(1))
                        if price == 2.85 or (2.5 <= price <= 3.5):  # Reasonable range for MI355X
                            prices.append(self._create_pricing_record('MI355X', price, 288, snapshot_date))
                            break
                
                # Look for MI325X
                if 'MI325X' in text:
                    price_match = re.search(r'\$?([\d.]+)\s*/\s*GPU\s*hr', text, re.I)
                    if price_match:
                        price = float(price_match.group(1))
                        if price == 1.95 or (1.5 <= price <= 2.5):  # Reasonable range for MI325X
                            prices.append(self._create_pricing_record('MI325X', price, 256, snapshot_date))
                            break
                
                # Look for MI300X (even if sold out, track the price)
                if 'MI300X' in text and 'sold out' not in text.lower():
                    price_match = re.search(r'\$?([\d.]+)\s*/\s*GPU\s*hr', text, re.I)
                    if price_match:
                        price = float(price_match.group(1))
                        if 1.0 <= price <= 3.0:  # Reasonable range for MI300X
                            prices.append(self._create_pricing_record('MI300X', price, 192, snapshot_date))
                            break
                
                parent = parent.parent
                if not parent:
                    break
        
        return prices
    
    def _extract_pricing_via_regex(self, html_text: str) -> List[Dict]:
        """Fallback method to extract pricing using regex patterns."""
        prices = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')
        
        # Pattern to find GPU pricing like "MI355X ... $2.85 / GPU hr"
        patterns = [
            (r'MI355X.*?\$?([\d.]+)\s*/\s*GPU\s*hr', 'MI355X', 288),
            (r'MI325X.*?\$?([\d.]+)\s*/\s*GPU\s*hr', 'MI325X', 256),
            (r'MI300X.*?\$?([\d.]+)\s*/\s*GPU\s*hr', 'MI300X', 192),
            # Alternative patterns
            (r'\$?([\d.]+)\s*/\s*GPU\s*hr.*?MI355X', 'MI355X', 288),
            (r'\$?([\d.]+)\s*/\s*GPU\s*hr.*?MI325X', 'MI325X', 256),
            (r'\$?([\d.]+)\s*/\s*GPU\s*hr.*?MI300X', 'MI300X', 192),
        ]
        
        for pattern, gpu_type, memory_gb in patterns:
            matches = re.finditer(pattern, html_text, re.IGNORECASE | re.DOTALL)
            for match in matches:
                try:
                    price = float(match.group(1))
                    # Validate price is reasonable
                    if 0.5 <= price <= 10.0:  # Reasonable GPU price range
                        record = self._create_pricing_record(gpu_type, price, memory_gb, snapshot_date)
                        # Avoid duplicates
                        if not any(p['gpu_type'] == gpu_type for p in prices):
                            prices.append(record)
                except (ValueError, IndexError):
                    continue
        
        return prices
    
    def _create_pricing_record(self, gpu_type: str, price: float, memory_gb: int, snapshot_date: str) -> Dict:
        """Create a standardized pricing record."""
        return {
            'provider': 'tensorwave',
            'instance_type': f'{gpu_type.lower()}-bare-metal',
            'region': 'us-central',
            'price': price,
            'currency': 'USD',
            'pricing_model': 'on_demand',
            'gpu_type': gpu_type,
            'gpu_count': 1,
            'gpu_memory_gb': memory_gb,
            'price_type': 'per_gpu',
            'source_url': self.pricing_url,
            'snapshot_date': snapshot_date
        }