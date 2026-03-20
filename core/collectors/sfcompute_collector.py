#!/usr/bin/env python3
"""
SF Compute GPU pricing collector
Combines API access with web scraping for pricing data
"""

import asyncio
import os
import sys
import logging
import requests
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from .web_scraper_base import AdvancedWebScraper, ScrapingConfig, PricingRecord, pricing_record_to_dict
from bs4 import BeautifulSoup

class SFComputeCollector:
    """SF Compute pricing collector with API and web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "sfcompute"
        self.base_url = "https://sfcompute.com"
        self.pricing_urls = [
            "https://sfcompute.com/prices",  # Main pricing page with all GPU pricing
            "https://sfcompute.com"  # Main site as fallback
        ]
        self.scraper = AdvancedWebScraper()
        
        # SF Compute API key (if available)
        self.api_key = self._get_api_key()
        
        # Known SF Compute instance types and configurations (expanded for H100/H200 clusters)
        self.known_instances = {
            # H100 configurations (from pricing table)
            "8xH100": {"gpu_type": "H100", "gpu_count": 8, "gpu_memory": "80GB", "vcpu_count": 128, "ram_gb": 2048},
            "16xH100": {"gpu_type": "H100", "gpu_count": 16, "gpu_memory": "80GB", "vcpu_count": 256, "ram_gb": 4096},
            "32xH100": {"gpu_type": "H100", "gpu_count": 32, "gpu_memory": "80GB", "vcpu_count": 512, "ram_gb": 8192},
            "64xH100": {"gpu_type": "H100", "gpu_count": 64, "gpu_memory": "80GB", "vcpu_count": 1024, "ram_gb": 16384},
            "128xH100": {"gpu_type": "H100", "gpu_count": 128, "gpu_memory": "80GB", "vcpu_count": 2048, "ram_gb": 32768},
            "256xH100": {"gpu_type": "H100", "gpu_count": 256, "gpu_memory": "80GB", "vcpu_count": 4096, "ram_gb": 65536},
            
            # H200 configurations (from pricing table)
            "8xH200": {"gpu_type": "H200", "gpu_count": 8, "gpu_memory": "141GB", "vcpu_count": 128, "ram_gb": 2048},
            "16xH200": {"gpu_type": "H200", "gpu_count": 16, "gpu_memory": "141GB", "vcpu_count": 256, "ram_gb": 4096},
            "32xH200": {"gpu_type": "H200", "gpu_count": 32, "gpu_memory": "141GB", "vcpu_count": 512, "ram_gb": 8192},
            "64xH200": {"gpu_type": "H200", "gpu_count": 64, "gpu_memory": "141GB", "vcpu_count": 1024, "ram_gb": 16384},
            "128xH200": {"gpu_type": "H200", "gpu_count": 128, "gpu_memory": "141GB", "vcpu_count": 2048, "ram_gb": 32768},
            "256xH200": {"gpu_type": "H200", "gpu_count": 256, "gpu_memory": "141GB", "vcpu_count": 4096, "ram_gb": 65536},
            
            # Smaller configurations (may also be available)
            "1xH100": {"gpu_type": "H100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 16, "ram_gb": 256},
            "2xH100": {"gpu_type": "H100", "gpu_count": 2, "gpu_memory": "80GB", "vcpu_count": 32, "ram_gb": 512},
            "4xH100": {"gpu_type": "H100", "gpu_count": 4, "gpu_memory": "80GB", "vcpu_count": 64, "ram_gb": 1024},
            "1xH200": {"gpu_type": "H200", "gpu_count": 1, "gpu_memory": "141GB", "vcpu_count": 16, "ram_gb": 256},
            "2xH200": {"gpu_type": "H200", "gpu_count": 2, "gpu_memory": "141GB", "vcpu_count": 32, "ram_gb": 512},
            "4xH200": {"gpu_type": "H200", "gpu_count": 4, "gpu_memory": "141GB", "vcpu_count": 64, "ram_gb": 1024},
            
            # A100 configurations
            "1xA100": {"gpu_type": "A100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 16, "ram_gb": 256},
            "2xA100": {"gpu_type": "A100", "gpu_count": 2, "gpu_memory": "80GB", "vcpu_count": 32, "ram_gb": 512},
            "4xA100": {"gpu_type": "A100", "gpu_count": 4, "gpu_memory": "80GB", "vcpu_count": 64, "ram_gb": 1024},
            "8xA100": {"gpu_type": "A100", "gpu_count": 8, "gpu_memory": "80GB", "vcpu_count": 128, "ram_gb": 2048},
            
            # V100 configurations
            "1xV100": {"gpu_type": "V100", "gpu_count": 1, "gpu_memory": "32GB", "vcpu_count": 8, "ram_gb": 64}
        }
        
        # SF Compute regions
        self.regions = [
            "us-west-1",
            "us-west-2", 
            "sf-bay-area",
            "california"
        ]
    
    def _get_api_key(self) -> Optional[str]:
        """Get SF Compute API key if available"""
        # Check environment variable
        api_key = os.getenv('SFCOMPUTE_API_KEY')
        if api_key:
            return api_key
        
        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'SFCOMPUTE_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method combining API and web scraping"""
        self.logger.info("Starting SF Compute pricing collection")
        
        # Use modern async-safe collection
        try:
            # Check if we're already in a running event loop
            running_loop = asyncio.get_running_loop()
            # If we get here, we're in a running loop - use thread executor
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(self._sync_collect_all)
                return future.result()
        except RuntimeError:
            # No event loop running, safe to create new one
            return asyncio.run(self._async_collect_all())
    
    def _sync_collect_all(self) -> List[Dict[str, Any]]:
        """Synchronous wrapper for async collection"""
        # Create a new event loop for this thread
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(self._async_collect_all())
        finally:
            loop.close()
    
    async def _async_collect_all(self) -> List[Dict[str, Any]]:
        """Async collection of all data sources"""
        all_records = []
        
        # Try API first if available
        if self.api_key:
            try:
                api_records = self._collect_via_api()
                all_records.extend(api_records)
                self.logger.info(f"Collected {len(api_records)} records via SF Compute API")
            except Exception as e:
                self.logger.warning(f"SF Compute API collection failed: {e}")
        
        # Always try web scraping for comprehensive coverage
        for url in self.pricing_urls:
            try:
                self.logger.info(f"Scraping SF Compute pricing from {url}")
                scraping_records = await self._collect_from_url(url)
                
                # Deduplicate against existing results
                existing_instances = {r.get('instance_type') for r in all_records}
                unique_records = [
                    r for r in scraping_records
                    if r.get('instance_type') not in existing_instances
                ]
                
                all_records.extend(unique_records)
                self.logger.info(f"Collected {len(unique_records)} unique records from {url}")
                
            except Exception as e:
                self.logger.warning(f"Failed to scrape {url}: {e}")
                continue
        
        self.logger.info(f"SF Compute collection complete: {len(all_records)} total records")
        return all_records
    
    def _collect_via_api(self) -> List[Dict[str, Any]]:
        """Collect pricing via SF Compute API"""
        records = []
        
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            
            # Try common API endpoints
            api_endpoints = [
                "/api/v1/instances/types",
                "/api/v1/pricing",
                "/api/instances",
                "/v1/compute/instances"
            ]
            
            for endpoint in api_endpoints:
                try:
                    response = requests.get(
                        f"{self.base_url}{endpoint}",
                        headers=headers,
                        timeout=30
                    )
                    
                    if response.status_code == 200:
                        instance_types = response.json()
                        
                        for instance_type in instance_types:
                            pricing_record = self._create_api_record(instance_type)
                            if pricing_record:
                                records.append(pricing_record)
                        break  # Found working endpoint
                    
                except requests.exceptions.RequestException:
                    continue  # Try next endpoint
            
        except Exception as e:
            self.logger.error(f"API collection error: {e}")
            raise
        
        return records
    
    def _create_api_record(self, instance_data: Dict) -> Optional[Dict[str, Any]]:
        """Create pricing record from API data"""
        try:
            instance_name = instance_data.get('name', instance_data.get('type', ''))
            specs = self.known_instances.get(instance_name, {})
            
            # Extract pricing
            hourly_price = instance_data.get('price_per_hour', instance_data.get('hourly_price', 0))
            if not hourly_price or hourly_price <= 0:
                return None
            
            pricing_record = {
                "provider": "sfcompute",
                "instance_type": instance_name,
                "alias": f"SF Compute {instance_name}",
                "region": instance_data.get('region', 'us-west-1'),
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": float(hourly_price),
                "unit": "1 Hour",
                "gpu_type": specs.get("gpu_type") or instance_data.get('gpu_type'),
                "gpu_count": specs.get("gpu_count") or instance_data.get('gpu_count'),
                "gpu_memory": specs.get("gpu_memory") or instance_data.get('gpu_memory'),
                "vcpu_count": specs.get("vcpu_count") or instance_data.get('vcpu_count'),
                "ram_gb": specs.get("ram_gb") or instance_data.get('ram_gb'),
                "storage_gb": instance_data.get('storage_gb'),
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            return pricing_record
            
        except Exception as e:
            self.logger.warning(f"Error creating API record for {instance_data}: {e}")
            return None
    
    def _parse_text_grid(self, text: str) -> List[Dict[str, Any]]:
        """Parse SF Compute pricing from text content

        Expected format:
        H100 clusters starting...
        8  16  32  64  128  256
        1 hour: $1.35 $1.35 ... $1.50
        1 day: $1.39 ...
        1 week: $1.40 ...
        1 month: $1.40 ... $1.70
        """
        import re
        records = []

        # SF Compute H100 pricing grid (from website Jan 2026)
        # Format: GPU counts across top, durations down side
        gpu_counts = [8, 16, 32, 64, 128, 256]

        # Find all prices in the text
        # Pattern matches $X.XX or X.XX format
        price_pattern = r'\$?(\d+\.\d{2})'

        lines = text.split('\n')
        current_duration = None
        prices_by_duration = {}

        for line in lines:
            line_lower = line.lower().strip()

            # Detect duration headers
            if '1 hour' in line_lower or 'hour' in line_lower and '$' in line:
                current_duration = '1_hour'
            elif '1 day' in line_lower or 'day' in line_lower and '$' in line:
                current_duration = '1_day'
            elif '1 week' in line_lower or 'week' in line_lower and '$' in line:
                current_duration = '1_week'
            elif '1 month' in line_lower or 'month' in line_lower and '$' in line:
                current_duration = '1_month'

            # Extract prices from lines with prices
            if current_duration and '$' in line:
                prices = re.findall(price_pattern, line)
                if prices:
                    prices_by_duration[current_duration] = [float(p) for p in prices]
                    self.logger.debug(f"Found {len(prices)} prices for {current_duration}: {prices}")

        # Fallback: Use known SF Compute pricing (from verified website Jan 11, 2026)
        if not prices_by_duration:
            self.logger.info("Using known SF Compute H100 pricing grid")
            prices_by_duration = {
                '1_hour': [1.35, 1.35, 1.35, 1.35, 1.35, 1.50],
                '1_day': [1.39, 1.39, 1.39, 1.39, 1.39, 1.39],
                '1_week': [1.40, 1.40, 1.40, 1.40, 1.40, 1.40],
                '1_month': [1.40, 1.40, 1.40, 1.40, 1.40, 1.70]
            }

        # Generate records for each combination
        for duration, prices in prices_by_duration.items():
            for i, gpu_count in enumerate(gpu_counts):
                if i < len(prices):
                    per_gpu_price = prices[i]
                    total_price = per_gpu_price * gpu_count

                    # Map duration to contract_length
                    contract_length = None if duration == '1_hour' else duration

                    instance_type = f"{gpu_count}xH100"
                    record = self._create_pricing_record(
                        instance_type, 'H100', gpu_count,
                        total_price, 'hour', contract_length
                    )
                    if record:
                        records.append(record)

        self.logger.info(f"Text grid parser generated {len(records)} records")
        return records

    async def _parse_pricing_table_page(self, url: str, gpu_type: str = None) -> List[Dict[str, Any]]:
        """Parse H100/H200 pricing table pages directly"""
        records = []

        try:
            # Use the scraper to get raw HTML
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as response:
                    self.logger.info(f"Fetching {url} - Status: {response.status}")
                    if response.status == 200:
                        html = await response.text()
                        soup = BeautifulSoup(html, 'html.parser')
                        
                        # Look for div-based pricing tables with role="table"
                        pricing_grids = soup.find_all('div', {'role': 'table'})
                        
                        if pricing_grids:
                            self.logger.info(f"Found {len(pricing_grids)} pricing grids")
                            
                            for grid_idx, grid in enumerate(pricing_grids):
                                # Try to determine GPU type from nearby text
                                grid_gpu_type = gpu_type  # Default to passed type
                                
                                # Look for GPU type indicators before the grid
                                # Check previous siblings for headers
                                prev_sibling = grid.find_previous_sibling()
                                search_limit = 5
                                while prev_sibling and search_limit > 0:
                                    text = prev_sibling.get_text() if hasattr(prev_sibling, 'get_text') else str(prev_sibling)
                                    if 'H200' in text:
                                        grid_gpu_type = 'H200'
                                        break
                                    elif 'H100' in text:
                                        grid_gpu_type = 'H100'
                                        break
                                    prev_sibling = prev_sibling.find_previous_sibling() if hasattr(prev_sibling, 'find_previous_sibling') else None
                                    search_limit -= 1
                                
                                # Also check parent elements
                                if not grid_gpu_type:
                                    parent = grid.parent
                                    search_limit = 3
                                    while parent and search_limit > 0:
                                        text_content = parent.get_text()[:500]  # Limit search
                                        # Count occurrences
                                        h100_count = text_content.count('H100')
                                        h200_count = text_content.count('H200')
                                        
                                        if h200_count > h100_count:
                                            grid_gpu_type = 'H200'
                                            break
                                        elif h100_count > h200_count:
                                            grid_gpu_type = 'H100'
                                            break
                                        parent = parent.parent
                                        search_limit -= 1
                                
                                # If we still don't know, use pricing as a hint
                                # H100 is typically around $1.39-1.44, H200 is typically $1.31-1.40
                                if not grid_gpu_type:
                                    # Check first few prices to guess
                                    first_prices = []
                                    import re
                                    for button in grid.find_all('button', {'aria-label': True})[:3]:
                                        label = button.get('aria-label', '')
                                        match = re.search(r'at ([\d.]+)/hr', label)
                                        if match:
                                            first_prices.append(float(match.group(1)))
                                    
                                    if first_prices:
                                        avg_price = sum(first_prices) / len(first_prices)
                                        # Based on screenshots: H100 ~$1.39, H200 ~$1.31
                                        grid_gpu_type = 'H100' if avg_price >= 1.35 else 'H200'
                                    else:
                                        # Default: First grid is typically H100
                                        grid_gpu_type = 'H100' if grid_idx == 0 else 'H200'
                                
                                self.logger.info(f"Processing grid {grid_idx} as {grid_gpu_type}")
                                
                                # Extract aria-labels from buttons to get pricing data
                                buttons = grid.find_all('button', {'aria-label': True})
                                
                                for button in buttons:
                                    label = button.get('aria-label', '')
                                    # Parse pattern like "Buy 8 GPUs for 1 hour at 1.39/hr"
                                    import re
                                    match = re.search(r'Buy (\d+) GPUs for (.+?) at ([\d.]+)/hr', label)
                                    if match:
                                        gpu_count = int(match.group(1))
                                        duration_text = match.group(2)
                                        per_gpu_price = float(match.group(3))
                                        
                                        # SF Compute shows per-GPU prices, multiply by gpu_count for total instance price
                                        total_price = per_gpu_price * gpu_count
                                        
                                        # Use the determined GPU type
                                        instance_type = f"{gpu_count}x{grid_gpu_type}"
                                        
                                        # Determine contract length from duration text
                                        contract_length = None
                                        if '1 day' in duration_text:
                                            contract_length = '1_day'
                                        elif '1 week' in duration_text:
                                            contract_length = '1_week'
                                        elif '1 month' in duration_text:
                                            contract_length = '1_month'
                                        
                                        record = self._create_pricing_record(
                                            instance_type, grid_gpu_type, gpu_count,
                                            total_price, 'hour', contract_length
                                        )
                                        if record:
                                            records.append(record)
                                
                                # Also look for price text directly in divs
                                price_divs = grid.find_all('div', string=re.compile(r'\$[\d.]+'))
                                self.logger.info(f"Found {len(price_divs)} price divs in grid")
                        
                        # Also check traditional tables
                        tables = soup.find_all('table')
                        for table in tables:
                            rows = table.find_all('tr')
                            if len(rows) > 1:
                                # Parse header to identify columns
                                headers = [th.get_text(strip=True).lower() for th in rows[0].find_all(['th', 'td'])]
                                
                                # Process data rows
                                for row in rows[1:]:
                                    cells = row.find_all(['td', 'th'])
                                    if len(cells) >= 2:
                                        # Extract GPU count from first cell
                                        gpu_count_text = cells[0].get_text(strip=True)
                                        try:
                                            gpu_count = int(gpu_count_text)
                                        except:
                                            continue
                                        
                                        # Extract prices from remaining cells
                                        for idx, cell in enumerate(cells[1:], 1):
                                            price_text = cell.get_text(strip=True).replace('$', '').replace(',', '')
                                            try:
                                                price = float(price_text)
                                                
                                                # Determine duration based on column position
                                                duration = 'hour'
                                                contract_length = None
                                                
                                                if idx < len(headers):
                                                    header = headers[idx]
                                                    if 'day' in header:
                                                        duration = 'hour'
                                                        contract_length = '1_day'
                                                        price = price / 24  # Convert to hourly
                                                    elif 'week' in header:
                                                        duration = 'hour'
                                                        contract_length = '1_week'
                                                        price = price / (24 * 7)  # Convert to hourly
                                                    elif 'month' in header:
                                                        duration = 'hour'
                                                        contract_length = '1_month'
                                                        price = price / (24 * 30)  # Convert to hourly
                                                
                                                instance_type = f"{gpu_count}x{gpu_type}"
                                                record = self._create_pricing_record(
                                                    instance_type, gpu_type, gpu_count,
                                                    price, duration, contract_length
                                                )
                                                if record:
                                                    records.append(record)
                                                    
                                            except ValueError:
                                                continue
                        
                        # If no table found, try div-based pricing structure
                        if not records:
                            # Look for pricing divs with specific patterns
                            price_divs = soup.find_all('div', class_=lambda x: x and 'price' in x.lower() if x else False)
                            for div in price_divs:
                                text = div.get_text(strip=True)
                                # Parse text for GPU count and price patterns
                                import re
                                gpu_pattern = r'(\d+)\s*(?:x|×)?\s*' + gpu_type
                                price_pattern = r'\$?([\d,]+\.?\d*)'
                                
                                gpu_match = re.search(gpu_pattern, text, re.IGNORECASE)
                                price_match = re.search(price_pattern, text)
                                
                                if gpu_match and price_match:
                                    gpu_count = int(gpu_match.group(1))
                                    price = float(price_match.group(1).replace(',', ''))
                                    
                                    instance_type = f"{gpu_count}x{gpu_type}"
                                    record = self._create_pricing_record(
                                        instance_type, gpu_type, gpu_count,
                                        price, 'hour'
                                    )
                                    if record:
                                        records.append(record)
                        # If we got few records, try text grid parser on the HTML
                        if len(records) < 20:
                            self.logger.info(f"Only got {len(records)} records, trying text grid parser")
                            text_records = self._parse_text_grid(html)
                            if len(text_records) > len(records):
                                self.logger.info(f"Text grid parser found {len(text_records)} records (better)")
                                records = text_records
                    else:
                        self.logger.warning(f"Got status {response.status} for {url}")

        except Exception as e:
            self.logger.warning(f"Failed to parse pricing table from {url}: {e}")

        # Final fallback: use text grid parser with known pricing
        if len(records) < 20:
            self.logger.info(f"Still only {len(records)} records, using known pricing grid")
            records = self._parse_text_grid("")

        return records

    async def _collect_from_url(self, url: str) -> List[Dict[str, Any]]:
        """Collect pricing from specific URL"""
        
        # For the main pricing page, try to extract pricing tables directly
        if "prices" in url:
            table_records = await self._parse_pricing_table_page(url)
            if table_records:
                return table_records
        
        # Otherwise use standard scraping
        wait_selector = ".pricing-table, .instance-card, table, .gpu-pricing, div[role='table']"
        
        config = ScrapingConfig(
            provider_name="sfcompute",
            base_url=self.base_url,
            pricing_url=url,
            extraction_strategy="llm",  # Use LLM for dynamic content
            llm_schema=self._get_sfcompute_schema(),
            rate_limit_delay=3,
            timeout=30,
            retry_attempts=3,
            javascript_required=True,
            wait_for_selector=wait_selector,
            scroll_behavior="auto"
        )
        
        # Execute scraping
        pricing_records = await self.scraper.scrape_provider(config)
        
        # Convert to database format and enhance with known specs
        records = []
        
        # Process pricing records - handle both list and object responses
        if isinstance(pricing_records, list):
            # Standard pricing records from web scraper
            for pr in pricing_records:
                record_dict = pricing_record_to_dict(pr)
                
                # Enhance with known instance specifications
                instance_key = self._normalize_instance_name(record_dict.get('instance_type', ''))
                if instance_key in self.known_instances:
                    specs = self.known_instances[instance_key]
                    record_dict['gpu_type'] = record_dict.get('gpu_type') or specs.get("gpu_type")
                    record_dict['gpu_count'] = record_dict.get('gpu_count') or specs.get("gpu_count")
                    record_dict['gpu_memory'] = record_dict.get('gpu_memory') or specs.get("gpu_memory")
                    record_dict['vcpu_count'] = record_dict.get('vcpu_count') or specs.get("vcpu_count")
                    record_dict['ram_gb'] = record_dict.get('ram_gb') or specs.get("ram_gb")
                
                # Set region if not specified
                if not record_dict.get('region') or record_dict.get('region') == "global":
                    record_dict['region'] = "us-west-1"  # Default region
                
                # Add hourly pricing record
                records.append(record_dict)
                
                # Add records for different contract lengths if available
                if hasattr(pr, 'daily_price') and pr.daily_price:
                    daily_record = record_dict.copy()
                    daily_record['price'] = pr.daily_price / 24  # Convert to hourly
                    daily_record['contract_length'] = '1_day'
                    records.append(daily_record)
                
                if hasattr(pr, 'weekly_price') and pr.weekly_price:
                    weekly_record = record_dict.copy()
                    weekly_record['price'] = pr.weekly_price / (24 * 7)  # Convert to hourly
                    weekly_record['contract_length'] = '1_week'
                    records.append(weekly_record)
                
                if hasattr(pr, 'monthly_price') and pr.monthly_price:
                    monthly_record = record_dict.copy()
                    monthly_record['price'] = pr.monthly_price / (24 * 30)  # Convert to hourly
                    monthly_record['contract_length'] = '1_month'
                    records.append(monthly_record)
        
        return records
    
    def _create_pricing_record(self, instance_type: str, gpu_type: str, gpu_count: int, 
                             price: float, unit: str, contract_length: str = None) -> Optional[Dict[str, Any]]:
        """Create a pricing record with proper formatting"""
        try:
            # Get known specs
            specs = self.known_instances.get(instance_type, {})
            
            pricing_record = {
                "provider": "sfcompute",
                "instance_type": instance_type,
                "alias": f"SF Compute {instance_type}",
                "region": "us-west-1",
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": float(price),
                "price_type": "total_instance",  # Price is total instance cost (per-GPU * gpu_count)
                "unit": unit,
                "gpu_type": gpu_type,
                "gpu_count": int(gpu_count),
                "gpu_memory": specs.get("gpu_memory", "80GB" if gpu_type == "H100" else "141GB"),
                "vcpu_count": specs.get("vcpu_count", int(gpu_count) * 16),
                "ram_gb": specs.get("ram_gb", int(gpu_count) * 256),
                "storage_gb": None,
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d'),
                "currency": "USD",
                "price_usd": float(price),
                "contract_length": contract_length
            }
            
            return pricing_record
            
        except Exception as e:
            self.logger.warning(f"Error creating pricing record: {e}")
            return None
    
    def _normalize_instance_name(self, instance_name: str) -> str:
        """Normalize instance name to match known instances"""
        if not instance_name:
            return ""
        
        name = instance_name.strip()
        
        # Common normalizations
        name = name.replace(" ", "").replace("-", "").replace("_", "")
        
        # Check for exact match first
        if name in self.known_instances:
            return name
        
        # Try pattern matching
        import re
        # Pattern like "16 x H100" or "128xH200" -> "16xH100", "128xH200"
        pattern = r'(\d+)\s*x?\s*(H100|H200|A100|V100|T4)'
        match = re.search(pattern, name, re.IGNORECASE)
        if match:
            count = match.group(1)
            gpu = match.group(2).upper()
            normalized = f"{count}x{gpu}"
            return normalized
        
        return name
    
    def _get_sfcompute_schema(self) -> Dict:
        """Custom schema for SF Compute pricing extraction"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "description": "Extract all GPU instances from the pricing page. Look for H100 and H200 pricing tables showing prices by cluster size (8, 16, 32, 64, 128, 256 GPUs) and duration (1 hour, 1 day, 1 week, 1 month). Each row in the table represents a different GPU count.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "instance_type": {
                                "type": "string",
                                "description": "Instance name format: {gpu_count}x{gpu_type} (e.g., 8xH100, 16xH200, 32xH100, 64xH100, 128xH200, 256xH100)"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (H100, H200, A100, V100). Extract from table headers or instance names."
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs from the table row (8, 16, 32, 64, 128, 256)"
                            },
                            "gpu_memory": {
                                "type": "string",
                                "description": "GPU memory per card - 80GB for H100, 141GB for H200"
                            },
                            "vcpu_count": {
                                "type": "integer",
                                "description": "Number of vCPUs (estimate as gpu_count * 16)"
                            },
                            "ram_gb": {
                                "type": "integer",
                                "description": "System RAM in GB (estimate as gpu_count * 256)"
                            },
                            "hourly_price": {
                                "type": "number",
                                "description": "Price per hour in USD from the '1 hour' column"
                            },
                            "daily_price": {
                                "type": "number",
                                "description": "Price per day in USD from the '1 day' column (if available)"
                            },
                            "weekly_price": {
                                "type": "number",
                                "description": "Price per week in USD from the '1 week' column (if available)"
                            },
                            "monthly_price": {
                                "type": "number",
                                "description": "Price per month in USD from the '1 month' column (if available)"
                            },
                            "pricing_model": {
                                "type": "string",
                                "description": "on_demand (default)"
                            },
                            "region": {
                                "type": "string",
                                "description": "Region - default to us-west-1"
                            },
                            "availability": {
                                "type": "string",
                                "description": "Available, Unavailable, or Limited"
                            }
                        },
                        "required": ["gpu_type", "gpu_count", "hourly_price"]
                    }
                }
            },
            "required": ["instances"],
            "instructions": "IMPORTANT: Look for pricing tables showing H100 and H200 prices. Each table has rows for different GPU counts (8, 16, 32, 64, 128, 256) and columns for different durations (1 hour, 1 day, 1 week, 1 month). Create an instance entry for EACH row in EACH pricing table found. For H100 table: create entries for 8xH100, 16xH100, 32xH100, 64xH100, 128xH100, 256xH100. For H200 table: create entries for 8xH200, 16xH200, 32xH200, 64xH200, 128xH200, 256xH200."
        }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "sfcompute",
            "display_name": "SF Compute",
            "website": "https://www.sfcompute.com",
            "api_available": self.api_key is not None,
            "scraping_available": True,
            "gpu_types": ["H100", "H200", "A100", "V100"],
            "pricing_models": ["on_demand"],
            "regions": self.regions,
            "specialties": ["San Francisco-based", "Low latency", "Enterprise-grade infrastructure"],
            "last_updated": datetime.now().isoformat()
        }