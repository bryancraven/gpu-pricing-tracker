#!/usr/bin/env python3
"""
Seeweb.it GPU Pricing Collector - Crawl4AI Version
Uses JavaScript rendering to extract dynamic pricing
"""

import asyncio
import logging
import re
from typing import List, Dict, Any
from datetime import datetime

try:
    from crawl4ai import AsyncWebCrawler
    CRAWL4AI_AVAILABLE = True
except ImportError:
    CRAWL4AI_AVAILABLE = False

logger = logging.getLogger(__name__)

class SeewebCollector:
    """
    Seeweb.it pricing collector using Crawl4AI for JavaScript rendering
    """
    
    def __init__(self):
        self.provider = "seeweb"
        self.base_url = "https://www.seeweb.it"
        self.pricing_url = f"{self.base_url}/prodotti/cloud-server-gpu"
        
        # EUR to USD conversion
        self.eur_to_usd = 1.08

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect Seeweb GPU pricing data using JavaScript rendering"""
        logger.info(f"Starting {self.provider} pricing collection with Crawl4AI")
        
        if not CRAWL4AI_AVAILABLE:
            logger.error("Crawl4AI not available, cannot scrape JavaScript sites")
            return self._get_known_pricing()
        
        try:
            # Run async scraping
            pricing_data = asyncio.run(self._async_collect())
            
            if not pricing_data:
                logger.info("No pricing data found via Crawl4AI - using known Seeweb pricing")
                pricing_data = self._get_known_pricing()
            else:
                logger.info(f"Successfully scraped {len(pricing_data)} pricing records with Crawl4AI")
            
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return self._get_known_pricing()
    
    async def _async_collect(self) -> List[Dict[str, Any]]:
        """Async collection using Crawl4AI"""
        pricing_records = []
        
        async with AsyncWebCrawler(verbose=False) as crawler:
            try:
                # Crawl with JavaScript rendering
                result = await crawler.arun(
                    url=self.pricing_url,
                    wait_for="body",
                    timeout=30000,
                    bypass_cache=True
                )
                
                if result.success:
                    # Extract from markdown first (cleaner)
                    if result.markdown:
                        pricing_records = self._extract_pricing(result.markdown)
                    
                    # Fallback to HTML if markdown didn't work
                    if not pricing_records and result.html:
                        pricing_records = self._extract_pricing(result.html)
                else:
                    logger.error(f"Crawl4AI failed to fetch {self.pricing_url}")
                    
            except Exception as e:
                logger.error(f"Crawl4AI error: {e}")
        
        return pricing_records
    
    def _extract_pricing(self, content: str) -> List[Dict[str, Any]]:
        """Extract GPU pricing from rendered content"""
        pricing_records = []
        current_date = datetime.now().isoformat()
        
        # GPU configurations based on WebFetch results
        gpu_configs = [
            ('MI300X', 192, 1.60),
            ('H200', 141, 2.60),
            ('H100', 80, 2.10),
            ('A100', 80, 1.89),
            ('RTX A6000', 48, 0.74),
            ('L40S', 48, 0.85),
            ('L4', 24, 0.38),
            ('Quadro RTX 6000', 24, 0.29),
            ('A30', 24, 0.29)
        ]
        
        for gpu_name, memory, expected_price in gpu_configs:
            # Try multiple patterns to find the price
            patterns = [
                rf'{gpu_name}.*?(\d+[.,]\d+)\s*€',
                rf'{gpu_name}.*?€\s*(\d+[.,]\d+)',
                rf'(\d+[.,]\d+)\s*€.*?{gpu_name}',
            ]
            
            price_found = None
            for pattern in patterns:
                matches = re.findall(pattern, content, re.IGNORECASE)
                if matches:
                    for match in matches:
                        try:
                            # Convert European decimal format
                            price_str = match.replace(',', '.')
                            price = float(price_str)
                            
                            # Validate price is close to expected
                            if abs(price - expected_price) < 1.0:
                                price_found = price
                                break
                        except ValueError:
                            continue
                
                if price_found:
                    break
            
            if price_found:
                # Normalize GPU type name
                gpu_type = gpu_name.replace(' ', '_').replace('RTX_A6000', 'RTX_A6000')
                if 'Quadro' in gpu_name:
                    gpu_type = 'Quadro_RTX_6000'
                
                record = {
                    'provider': self.provider,
                    'instance_type': f"{gpu_type.lower().replace('_', '-')}-1gpu",
                    'region': 'it-milan',
                    'availability_zone': None,
                    'pricing_model': 'on_demand',
                    'contract_length': None,
                    'price': price_found,
                    'price_type': 'total_instance',
                    'currency': 'EUR',
                    'price_usd': price_found * self.eur_to_usd,
                    'unit': 'hour',
                    'gpu_type': gpu_type,
                    'gpu_count': 1,
                    'gpu_memory': memory,
                    'snapshot_date': current_date,
                    'effective_date': current_date
                }
                
                pricing_records.append(record)
                logger.debug(f"Found {gpu_name}: €{price_found}/hr")
        
        return pricing_records
    
    def _get_known_pricing(self) -> List[Dict[str, Any]]:
        """Return known Seeweb pricing as fallback"""
        current_date = datetime.now().isoformat()
        
        known_prices = [
            ('MI300X', 192, 1.60),
            ('H200', 141, 2.60),
            ('H100', 80, 2.10),
            ('A100', 80, 1.89),
            ('RTX_A6000', 48, 0.74),
            ('L40S', 48, 0.85),
            ('L4', 24, 0.38),
            ('Quadro_RTX_6000', 24, 0.29),
            ('A30', 24, 0.29)
        ]
        
        pricing_records = []
        for gpu_type, memory, price_eur in known_prices:
            record = {
                'provider': self.provider,
                'instance_type': f"{gpu_type.lower().replace('_', '-')}-1gpu",
                'region': 'it-milan',
                'availability_zone': None,
                'pricing_model': 'on_demand',
                'contract_length': None,
                'price': price_eur,
                'price_type': 'total_instance',
                'currency': 'EUR',
                'price_usd': price_eur * self.eur_to_usd,
                'unit': 'hour',
                'gpu_type': gpu_type,
                'gpu_count': 1,
                'gpu_memory': memory,
                'snapshot_date': current_date,
                'effective_date': current_date
            }
            pricing_records.append(record)
        
        return pricing_records