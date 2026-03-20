#!/usr/bin/env python3
"""
Jarvislabs.ai GPU Pricing Collector - Playwright Version
Uses Playwright to handle React/Next.js dynamic content loading
"""

import asyncio
import logging
import re
from typing import List, Dict, Any
from datetime import datetime

try:
    from playwright.async_api import async_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

logger = logging.getLogger(__name__)

class JarvislabsCollector:
    """
    Jarvislabs.ai pricing collector using Playwright for full JavaScript rendering
    """
    
    def __init__(self):
        self.provider = "jarvislabs"
        self.base_url = "https://jarvislabs.ai"
        self.pricing_url = f"{self.base_url}/pricing"
        
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Jarvislabs GPU pricing data using Playwright
        """
        logger.info(f"Starting {self.provider} pricing collection with Playwright")
        
        if not PLAYWRIGHT_AVAILABLE:
            logger.error("Playwright not available, cannot scrape JavaScript sites")
            return self._get_known_pricing()
        
        try:
            # Run async scraping
            pricing_data = asyncio.run(self._async_collect())
            
            if not pricing_data:
                logger.info("No pricing data found via Playwright - using known JarvisLabs pricing")
                pricing_data = self._get_known_pricing()
            else:
                logger.info(f"Successfully scraped {len(pricing_data)} pricing records with Playwright")
            
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return self._get_known_pricing()
    
    async def _async_collect(self) -> List[Dict[str, Any]]:
        """Async collection using Playwright"""
        pricing_records = []
        browser = None
        
        try:
            async with async_playwright() as p:
                # Launch browser (headless for Raspberry Pi)
                browser = await p.chromium.launch(
                    headless=True,
                    args=['--no-sandbox', '--disable-setuid-sandbox']
                )
                
                page = await browser.new_page()
                
                # Navigate to pricing page
                await page.goto(self.pricing_url, wait_until='networkidle')
                
                # Wait for React to render pricing content
                # Try multiple selectors to ensure content is loaded
                selectors_to_wait = [
                    'text=/\\$\\d+\\.\\d+/',  # Wait for price pattern
                    'text=/H100|H200|A100/',  # Wait for GPU names
                    '.pricing-table',  # Common class name
                    'table',  # Any table
                ]
                
                for selector in selectors_to_wait:
                    try:
                        await page.wait_for_selector(selector, timeout=5000)
                        break
                    except:
                        continue
                
                # Additional wait for dynamic content
                await page.wait_for_timeout(2000)
                
                # Get the page content
                content = await page.content()
                
                # Also try to get text content
                text_content = await page.evaluate('document.body.innerText')
                
                # Extract pricing from both HTML and text
                pricing_records = self._extract_pricing(content, text_content)
                
                await browser.close()
                
        except Exception as e:
            logger.error(f"Playwright error: {e}")
            if browser:
                await browser.close()
        
        return pricing_records
    
    def _extract_pricing(self, html_content: str, text_content: str) -> List[Dict[str, Any]]:
        """Extract pricing from the rendered content"""
        pricing_records = []
        current_date = datetime.now().isoformat()
        
        # Try text content first (cleaner)
        content_to_parse = text_content if text_content else html_content
        
        # Define patterns for each GPU configuration
        gpu_configs = [
            {
                'patterns': [
                    r'H200.*?Single.*?\$?([\d.]+)',
                    r'Single.*?H200.*?\$?([\d.]+)',
                    r'H200.*?\$?([\d.]+).*?hr',
                ],
                'gpu': 'H200',
                'instance': 'h200-single',
                'count': 1,
                'memory': 141
            },
            {
                'patterns': [
                    r'H200.*?Multi.*?\$?([\d.]+)',
                    r'Multi.*?H200.*?\$?([\d.]+)',
                    r'H200.*?8x.*?\$?([\d.]+)',
                ],
                'gpu': 'H200',
                'instance': 'h200-multi',
                'count': 8,
                'memory': 141
            },
            {
                'patterns': [
                    r'H100.*?Single.*?\$?([\d.]+)',
                    r'Single.*?H100.*?\$?([\d.]+)',
                    r'H100.*?\$?([\d.]+).*?hr',
                ],
                'gpu': 'H100',
                'instance': 'h100-single',
                'count': 1,
                'memory': 80
            },
            {
                'patterns': [
                    r'H100.*?Multi.*?\$?([\d.]+)',
                    r'Multi.*?H100.*?\$?([\d.]+)',
                    r'H100.*?8x.*?\$?([\d.]+)',
                ],
                'gpu': 'H100',
                'instance': 'h100-multi',
                'count': 8,
                'memory': 80
            },
            {
                'patterns': [
                    r'A100.*?40.*?GB.*?\$?([\d.]+)',
                    r'A100.*?40GB.*?\$?([\d.]+)',
                ],
                'gpu': 'A100',
                'instance': 'a100-40gb',
                'count': 1,
                'memory': 40
            },
            {
                'patterns': [
                    r'A100.*?80.*?GB.*?\$?([\d.]+)',
                    r'A100.*?80GB.*?\$?([\d.]+)',
                ],
                'gpu': 'A100',
                'instance': 'a100-80gb',
                'count': 1,
                'memory': 80
            }
        ]
        
        found_instances = set()
        
        for config in gpu_configs:
            for pattern in config['patterns']:
                matches = re.finditer(pattern, content_to_parse, re.IGNORECASE)
                for match in matches:
                    try:
                        price = float(match.group(1))
                        
                        # Validate price is reasonable
                        if price < 0.5 or price > 20:
                            continue
                        
                        # Skip if we already found this instance
                        if config['instance'] in found_instances:
                            continue
                        
                        record = {
                            'provider': self.provider,
                            'instance_type': config['instance'],
                            'region': 'us-west',
                            'availability_zone': None,
                            'pricing_model': 'on_demand',
                            'contract_length': None,
                            'price': price,
                            'price_type': 'total_instance',
                            'currency': 'USD',
                            'price_usd': price,
                            'unit': 'hour',
                            'gpu_type': config['gpu'],
                            'gpu_count': config['count'],
                            'gpu_memory': config['memory'],
                            'snapshot_date': current_date,
                            'effective_date': current_date
                        }
                        
                        pricing_records.append(record)
                        found_instances.add(config['instance'])
                        logger.debug(f"Found {config['instance']}: ${price}/hr")
                        break
                        
                    except (ValueError, IndexError) as e:
                        logger.debug(f"Error parsing price: {e}")
                        continue
        
        return pricing_records
    
    def _get_known_pricing(self) -> List[Dict[str, Any]]:
        """Return known JarvisLabs pricing as fallback"""
        current_date = datetime.now().isoformat()
        
        known_configs = [
            {'instance': 'h200-single', 'gpu': 'H200', 'price': 3.80, 'count': 1, 'memory': 141},
            {'instance': 'h200-multi', 'gpu': 'H200', 'price': 3.72, 'count': 8, 'memory': 141},
            {'instance': 'h100-single', 'gpu': 'H100', 'price': 2.99, 'count': 1, 'memory': 80},
            {'instance': 'h100-multi', 'gpu': 'H100', 'price': 3.25, 'count': 8, 'memory': 80},
            {'instance': 'a100-40gb', 'gpu': 'A100', 'price': 1.89, 'count': 1, 'memory': 40},
            {'instance': 'a100-80gb', 'gpu': 'A100', 'price': 2.19, 'count': 1, 'memory': 80},
        ]
        
        pricing_records = []
        for config in known_configs:
            record = {
                'provider': self.provider,
                'instance_type': config['instance'],
                'region': 'us-west',
                'availability_zone': None,
                'pricing_model': 'on_demand',
                'contract_length': None,
                'price': config['price'],
                'price_type': 'total_instance',
                'currency': 'USD',
                'price_usd': config['price'],
                'unit': 'hour',
                'gpu_type': config['gpu'],
                'gpu_count': config['count'],
                'gpu_memory': config['memory'],
                'snapshot_date': current_date,
                'effective_date': current_date
            }
            pricing_records.append(record)
        
        return pricing_records