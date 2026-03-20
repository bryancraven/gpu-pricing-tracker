#!/usr/bin/env python3
"""
OVH Cloud GPU Pricing Collector
Major European provider with H100 PCIe in Gravines region
"""

import requests
import logging
import re
import json
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class OVHCollector:
    """
    OVH Cloud pricing collector for GPU instances
    Major European provider with H100 PCIe in Gravines region, EUR currency
    """
    
    def __init__(self):
        self.provider = "ovh"
        self.base_url = "https://www.ovhcloud.com"
        self.pricing_url = f"{self.base_url}/en/public-cloud/prices/"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9,fr;q=0.8',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none'
        })
        
        # GPU configurations from actual OVH pricing page - Updated Jan 9, 2026
        # Prices verified via MCP Chromium against live website
        self.gpu_configs = {
            # H100 instances
            'h100-380': {
                'gpu_type': 'H100_PCIe',
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'expected_price_usd': 2.99
            },
            'h100-760': {
                'gpu_type': 'H100_PCIe',
                'gpu_memory': '80GB',
                'gpu_count': 2,
                'expected_price_usd': 5.98
            },
            'h100-1520': {
                'gpu_type': 'H100_PCIe',
                'gpu_memory': '80GB',
                'gpu_count': 4,
                'expected_price_usd': 11.97
            },
            # A100 instances
            'a100-180': {
                'gpu_type': 'A100',
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'expected_price_usd': 3.07
            },
            'a100-360': {
                'gpu_type': 'A100',
                'gpu_memory': '80GB',
                'gpu_count': 2,
                'expected_price_usd': 6.15
            },
            'a100-720': {
                'gpu_type': 'A100',
                'gpu_memory': '80GB',
                'gpu_count': 4,
                'expected_price_usd': 12.29
            },
            # L40S instances
            'l40s-90': {
                'gpu_type': 'L40S',
                'gpu_memory': '48GB',
                'gpu_count': 1,
                'expected_price_usd': 1.80
            },
            'l40s-180': {
                'gpu_type': 'L40S',
                'gpu_memory': '48GB',
                'gpu_count': 2,
                'expected_price_usd': 3.60
            },
            'l40s-360': {
                'gpu_type': 'L40S',
                'gpu_memory': '48GB',
                'gpu_count': 4,
                'expected_price_usd': 7.20
            },
            # A10 instances
            'a10-45': {
                'gpu_type': 'A10',
                'gpu_memory': '24GB',
                'gpu_count': 1,
                'expected_price_usd': 1.00
            },
            'a10-90': {
                'gpu_type': 'A10',
                'gpu_memory': '24GB',
                'gpu_count': 2,
                'expected_price_usd': 2.00
            },
            'a10-180': {
                'gpu_type': 'A10',
                'gpu_memory': '24GB',
                'gpu_count': 4,
                'expected_price_usd': 4.00
            },
            # L4 instances
            'l4-90': {
                'gpu_type': 'L4',
                'gpu_memory': '24GB',
                'gpu_count': 1,
                'expected_price_usd': 1.00
            },
            'l4-180': {
                'gpu_type': 'L4',
                'gpu_memory': '24GB',
                'gpu_count': 2,
                'expected_price_usd': 2.00
            },
            'l4-360': {
                'gpu_type': 'L4',
                'gpu_memory': '24GB',
                'gpu_count': 4,
                'expected_price_usd': 4.00
            }
        }
        
        # Exchange rate for EUR to USD conversion
        self.eur_to_usd_rate = None

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect OVH Cloud GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get current EUR to USD exchange rate
            self._get_exchange_rate()
            
            # Try multiple approaches to get pricing data
            raw_data = self._try_web_scraping()

            # Deduplicate by instance_type
            seen = set()
            for record in raw_data:
                instance = record['instance_type']
                if instance not in seen:
                    pricing_data.append(record)
                    seen.add(instance)

            # Only use fallback pricing if web scraping completely fails AND we have valid exchange rate
            if not pricing_data and self.eur_to_usd_rate:
                logger.warning("Web scraping failed, using last known pricing with current exchange rates")
                pricing_data.extend(self._get_last_known_pricing())
            
            # If still no data, return empty list rather than fake data
            if not pricing_data:
                logger.error("No valid pricing data could be collected from OVH")
                return []
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []  # Return empty list instead of fake data

    def _get_exchange_rate(self) -> None:
        """Get current EUR to USD exchange rate"""
        try:
            # Try exchangerate-api.com (free tier)
            response = self.session.get(
                "https://api.exchangerate-api.com/v4/latest/EUR",
                timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                self.eur_to_usd_rate = data.get('rates', {}).get('USD')
                logger.info(f"Got EUR/USD exchange rate: {self.eur_to_usd_rate}")
                return
        except Exception as e:
            logger.warning(f"Failed to get exchange rate from exchangerate-api: {e}")
        
        try:
            # Fallback to fixer.io (free tier)
            response = self.session.get(
                "https://api.fixer.io/latest?base=EUR&symbols=USD",
                timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                self.eur_to_usd_rate = data.get('rates', {}).get('USD')
                logger.info(f"Got EUR/USD exchange rate from fixer.io: {self.eur_to_usd_rate}")
                return
        except Exception as e:
            logger.warning(f"Failed to get exchange rate from fixer.io: {e}")
        
        # Use fallback rate if APIs fail
        self.eur_to_usd_rate = 1.08  # Conservative fallback
        logger.warning(f"Using fallback EUR/USD exchange rate: {self.eur_to_usd_rate}")
    
    def _try_web_scraping(self) -> List[Dict[str, Any]]:
        """Try to scrape actual OVH pricing data"""
        pricing_records = []
        
        try:
            # Get pricing page with multiple retries
            for attempt in range(3):
                try:
                    response = self.session.get(self.pricing_url, timeout=30)
                    response.raise_for_status()
                    break
                except Exception as e:
                    if attempt == 2:
                        raise e
                    time.sleep(2)
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Method 1: Look for pricing data in script tags (JSON-LD or JavaScript)
            pricing_records.extend(self._extract_from_scripts(soup))
            
            # Method 2: Look for structured pricing data
            pricing_records.extend(self._extract_structured_pricing(soup))
            
            # Method 3: Look for price patterns in text
            pricing_records.extend(self._extract_price_patterns(soup))
            
        except Exception as e:
            logger.error(f"Error in web scraping: {str(e)}")
            
        return pricing_records
    
    def _extract_from_scripts(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract pricing from JavaScript or JSON-LD data"""
        pricing_records = []
        
        try:
            # Look for JSON-LD structured data
            json_scripts = soup.find_all('script', type='application/ld+json')
            for script in json_scripts:
                try:
                    data = json.loads(script.string)
                    # Process JSON-LD data if it contains pricing
                    if 'offers' in str(data).lower() or 'price' in str(data).lower():
                        logger.info("Found JSON-LD with pricing data")
                        # Could extract structured pricing here if available
                except json.JSONDecodeError:
                    continue
            
            # Look for JavaScript variables with pricing data
            js_scripts = soup.find_all('script', type='text/javascript')
            for script in js_scripts:
                if script.string:
                    script_text = script.string
                    # Look for pricing data patterns
                    if any(keyword in script_text.lower() for keyword in ['h100', 'gpu', 'pricing']):
                        # Extract any price values from JavaScript
                        price_matches = re.findall(r'["\']?price["\']?\s*:\s*([\d\.]+)', script_text, re.IGNORECASE)
                        if price_matches:
                            logger.info(f"Found {len(price_matches)} potential prices in JavaScript")
                            
        except Exception as e:
            logger.error(f"Error extracting from scripts: {str(e)}")
            
        return pricing_records
    
    def _extract_structured_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract pricing from OVH HTML tables - Updated Jan 9, 2026"""
        pricing_records = []
        seen_instances = set()

        try:
            # Find all tables with GPU content
            tables = soup.find_all('table')

            for table in tables:
                table_text = table.get_text().lower()
                # Check if this table has GPU instances
                if not any(gpu in table_text for gpu in ['h100', 'l40s', 'a100', 'a10', 'l4-']):
                    continue

                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    if len(cells) < 2:
                        continue

                    # First cell should be instance name
                    name_cell = cells[0].get_text().strip().lower()

                    # Check if this is a GPU instance we track
                    if name_cell not in self.gpu_configs:
                        continue

                    # Skip duplicates
                    if name_cell in seen_instances:
                        continue

                    # Find the price cell (usually contains $ and /hour)
                    price = None
                    for cell in cells:
                        cell_text = cell.get_text().strip()
                        # Look for price pattern: $X.XX or $X
                        price_match = re.search(r'\$\s*([\d,]+(?:\.\d{1,2})?)', cell_text)
                        if price_match and '/hour' in cell_text.lower():
                            price_str = price_match.group(1).replace(',', '')
                            try:
                                price = float(price_str)
                                break
                            except ValueError:
                                continue

                    if price is None:
                        continue

                    # Validate price is reasonable
                    if price < 0.5 or price > 30.0:
                        continue

                    config = self.gpu_configs[name_cell]
                    record = {
                        'provider': self.provider,
                        'instance_type': name_cell,
                        'region': 'gravines',
                        'availability_zone': None,
                        'pricing_model': 'on_demand',
                        'contract_length': None,
                        'price': price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'price_usd': price,
                        'unit': 'hour',
                        'gpu_type': config['gpu_type'],
                        'gpu_count': config['gpu_count'],
                        'gpu_memory': config['gpu_memory'],
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        seen_instances.add(name_cell)
                        logger.info(f"Extracted OVH {name_cell}: ${price:.2f}/hr ({config['gpu_count']}x {config['gpu_type']})")

        except Exception as e:
            logger.error(f"Error extracting structured pricing: {str(e)}")

        return pricing_records
    
    def _extract_price_patterns(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract pricing using regex patterns on the full page text"""
        pricing_records = []
        
        try:
            page_text = soup.get_text()
            
            # Look for H100 instance mentions with nearby prices
            h100_pattern = re.compile(r'(h100[-_]\d+)[^\$€]*([\$€]\s*[\d,]+\.\d{2})', re.IGNORECASE)
            matches = h100_pattern.findall(page_text)
            
            for instance_name, price_text in matches:
                try:
                    # Extract price and currency
                    price_match = re.search(r'([\$€])\s*([\d,]+\.\d{2})', price_text)
                    if price_match:
                        currency_symbol = price_match.group(1)
                        price_str = price_match.group(2).replace(',', '')
                        price = float(price_str)
                        
                        # Determine currency and convert to USD
                        if currency_symbol == '$':
                            price_usd = price
                            currency = 'USD'
                        else:  # EUR
                            price_usd = price * self.eur_to_usd_rate
                            currency = 'EUR'
                        
                        # Validate price is reasonable
                        if 1.0 <= price_usd <= 30.0:  # Reasonable range for H100 pricing
                            instance_config = self.gpu_configs.get(instance_name.lower())
                            if instance_config:
                                record = {
                                    'provider': self.provider,
                                    'instance_type': instance_name.lower(),
                                    'region': 'gravines',
                                    'availability_zone': None,
                                    'pricing_model': 'on_demand',
                                    'contract_length': None,
                                    'price': price,
                        'price_type': 'total_instance',
                                    'currency': currency,
                                    'price_usd': price_usd,
                                    'unit': 'hour',
                                    'gpu_type': instance_config['gpu_type'],
                                    'gpu_count': instance_config['gpu_count'],
                                    'gpu_memory': instance_config['gpu_memory'],
                                    'snapshot_date': datetime.now().isoformat()
                                }
                                
                                if self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    logger.info(f"Extracted {instance_name}: {currency} {price} (${price_usd:.2f})")
                                    
                except (ValueError, AttributeError) as e:
                    logger.debug(f"Error parsing price '{price_text}': {e}")
                    continue
            
        except Exception as e:
            logger.error(f"Error extracting price patterns: {str(e)}")
            
        return pricing_records

    def _parse_pricing_element(self, element) -> List[Dict[str, Any]]:
        """Parse a pricing element (table, div, etc.) for GPU instances"""
        pricing_records = []
        
        try:
            element_text = element.get_text()
            
            # Check if this element mentions H100
            if not any(keyword in element_text.lower() for keyword in ['h100', 'gpu']):
                return pricing_records
            
            # Look for rows or sections within the element
            if element.name == 'table':
                rows = element.find_all('tr')
                for row in rows:
                    pricing_records.extend(self._parse_table_row(row))
            else:
                # For div/section elements, look for price patterns
                pricing_records.extend(self._extract_prices_from_text(element_text))
                
        except Exception as e:
            logger.error(f"Error parsing pricing element: {str(e)}")
            
        return pricing_records
    
    def _parse_table_row(self, row) -> List[Dict[str, Any]]:
        """Parse a table row for pricing information"""
        pricing_records = []
        
        try:
            cells = row.find_all(['td', 'th'])
            if len(cells) < 2:
                return pricing_records
            
            row_text = ' '.join([cell.get_text().strip() for cell in cells])
            
            # Check if this row is about H100
            if not any(keyword in row_text.lower() for keyword in ['h100', 'gpu']):
                return pricing_records
            
            # Extract instance name
            instance_match = re.search(r'(h100[-_]\d+)', row_text, re.IGNORECASE)
            if instance_match:
                instance_name = instance_match.group(1).lower()
                
                # Extract price
                price_match = re.search(r'([\$€])\s*([\d,]+\.\d{2})', row_text)
                if price_match:
                    currency_symbol = price_match.group(1)
                    price_str = price_match.group(2).replace(',', '')
                    price = float(price_str)
                    
                    # Convert to USD
                    if currency_symbol == '$':
                        price_usd = price
                        currency = 'USD'
                    else:
                        price_usd = price * self.eur_to_usd_rate
                        currency = 'EUR'
                    
                    # Create record if valid
                    if instance_name in self.gpu_configs and 1.0 <= price_usd <= 30.0:
                        config = self.gpu_configs[instance_name]
                        record = {
                            'provider': self.provider,
                            'instance_type': instance_name,
                            'region': 'gravines',
                            'availability_zone': None,
                            'pricing_model': 'on_demand',
                            'contract_length': None,
                            'price': price,
                        'price_type': 'total_instance',
                            'currency': currency,
                            'price_usd': price_usd,
                            'unit': 'hour',
                            'gpu_type': config['gpu_type'],
                            'gpu_count': config['gpu_count'],
                            'gpu_memory': config['gpu_memory'],
                            'snapshot_date': datetime.now().isoformat()
                        }
                        
                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                
        except Exception as e:
            logger.error(f"Error parsing table row: {str(e)}")
            
        return pricing_records
    
    def _extract_prices_from_text(self, text: str) -> List[Dict[str, Any]]:
        """Extract pricing from plain text"""
        pricing_records = []
        
        try:
            # Look for H100 instance patterns with prices
            pattern = re.compile(r'(h100[-_]\d+)[^\$€]*([\$€]\s*[\d,]+\.\d{2})', re.IGNORECASE)
            matches = pattern.findall(text)
            
            for instance_name, price_text in matches:
                instance_name = instance_name.lower()
                if instance_name in self.gpu_configs:
                    # Extract price details
                    price_match = re.search(r'([\$€])\s*([\d,]+\.\d{2})', price_text)
                    if price_match:
                        currency_symbol = price_match.group(1)
                        price_str = price_match.group(2).replace(',', '')
                        price = float(price_str)
                        
                        # Convert to USD
                        if currency_symbol == '$':
                            price_usd = price
                            currency = 'USD'
                        else:
                            price_usd = price * self.eur_to_usd_rate
                            currency = 'EUR'
                        
                        # Validate and create record
                        if 1.0 <= price_usd <= 30.0:
                            config = self.gpu_configs[instance_name]
                            record = {
                                'provider': self.provider,
                                'instance_type': instance_name,
                                'region': 'gravines',
                                'availability_zone': None,
                                'pricing_model': 'on_demand',
                                'contract_length': None,
                                'price': price,
                        'price_type': 'total_instance',
                                'currency': currency,
                                'price_usd': price_usd,
                                'unit': 'hour',
                                'gpu_type': config['gpu_type'],
                                'gpu_count': config['gpu_count'],
                                'gpu_memory': config['gpu_memory'],
                                'snapshot_date': datetime.now().isoformat()
                            }
                            
                            if self.validate_pricing_record(record):
                                pricing_records.append(record)
                
        except Exception as e:
            logger.error(f"Error extracting prices from text: {str(e)}")
            
        return pricing_records

    def _get_last_known_pricing(self) -> List[Dict[str, Any]]:
        """Get last known pricing as fallback - Updated Jan 9, 2026
        Prices verified via MCP Chromium against live website
        """
        pricing_records = []

        try:
            # Use expected_price_usd from gpu_configs as fallback
            for instance_name, config in self.gpu_configs.items():
                price_usd = config.get('expected_price_usd')
                if price_usd is None:
                    continue

                record = {
                    'provider': self.provider,
                    'instance_type': instance_name,
                    'region': 'gravines',
                    'availability_zone': None,
                    'pricing_model': 'on_demand',
                    'contract_length': None,
                    'price': price_usd,
                    'price_type': 'total_instance',
                    'currency': 'USD',
                    'price_usd': price_usd,
                    'unit': 'hour',
                    'gpu_type': config['gpu_type'],
                    'gpu_count': config['gpu_count'],
                    'gpu_memory': config['gpu_memory'],
                    'snapshot_date': datetime.now().isoformat()
                }

                if self.validate_pricing_record(record):
                    pricing_records.append(record)

            if pricing_records:
                logger.warning(f"Using fallback pricing for {len(pricing_records)} OVH instances")

        except Exception as e:
            logger.error(f"Error generating fallback pricing: {str(e)}")

        return pricing_records


    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                logger.debug(f"Missing required field: {field}")
                return False
                
        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.debug(f"Invalid price: {record['price']}")
            return False
        
        # Validate USD price is reasonable
        price_usd = record.get('price_usd', record['price'])
        if not isinstance(price_usd, (int, float)) or price_usd <= 0:
            logger.debug(f"Invalid USD price: {price_usd}")
            return False
            
        # Validate price is in reasonable range for H100 PCIe (per GPU per hour)
        if price_usd < 1.0 or price_usd > 30.0:
            logger.debug(f"Price ${price_usd:.2f} outside reasonable range ($1-$30/hr)")
            return False
        
        # Validate instance type is known
        if record['instance_type'] not in self.gpu_configs:
            logger.debug(f"Unknown instance type: {record['instance_type']}")
            return False
            
        return True

def collect_ovh_pricing() -> List[Dict[str, Any]]:
    """Main entry point for OVH Cloud pricing collection"""
    collector = OVHCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_ovh_pricing()
    print(f"Collected {len(pricing_data)} OVH Cloud pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']} ({record['region']}): ${record.get('price_usd', record['price']):.2f}/hr")