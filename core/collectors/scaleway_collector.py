#!/usr/bin/env python3
"""
Scaleway GPU Pricing Collector
European Tier 1 provider with H100 PCIe and H100 SXM pricing in EUR

FIXED VERSION: Eliminates zero-price contamination and duplicate record generation
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class ScalewayCollector:
    """
    Scaleway pricing collector for GPU instances
    European Tier 1 provider with H100 PCIe and SXM in EUR currency
    """
    
    def __init__(self):
        self.provider = "scaleway"
        self.base_url = "https://www.scaleway.com"
        self.pricing_url = f"{self.base_url}/en/pricing/gpu/"
        self.currency_api_url = "https://api.exchangerate-api.com/v4/latest/EUR"
        
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9,fr;q=0.8',
            'Accept-Encoding': 'gzip, deflate',  # Removed 'br' - brotli requires extra package
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        })
        
        # Official Scaleway GPU instance configurations from pricing page
        self.gpu_configs = {
            # H100 instances
            'H100-1-80G': {
                'gpu_type': 'H100_PCIe',
                'gpu_count': 1,
                'gpu_memory': '80GB',
                'vcpu_count': 24,
                'ram_gb': 240,
                'price_eur': 2.73,
                'available': True
            },
            'H100-2-80G': {
                'gpu_type': 'H100_PCIe',
                'gpu_count': 2,
                'gpu_memory': '80GB',
                'vcpu_count': 48,
                'ram_gb': 480,
                'price_eur': 5.46,
                'available': True
            },
            'H100-SXM-2-80G': {
                'gpu_type': 'H100_SXM',
                'gpu_count': 2,
                'gpu_memory': '80GB',
                'vcpu_count': 32,
                'ram_gb': 240,
                'price_eur': 6.018,
                'available': True,  # Now available
                'status': 'available'
            },
            'H100-SXM-4-80G': {
                'gpu_type': 'H100_SXM',
                'gpu_count': 4,
                'gpu_memory': '80GB',
                'vcpu_count': 64,
                'ram_gb': 480,
                'price_eur': 11.61,
                'available': True,  # Now available
                'status': 'available'
            },
            'H100-SXM-8-80G': {
                'gpu_type': 'H100_SXM',
                'gpu_count': 8,
                'gpu_memory': '80GB',
                'vcpu_count': 128,
                'ram_gb': 960,
                'price_eur': 23.028,
                'available': True,  # Now available
                'status': 'available'
            },
            # L4 instances - Updated Jan 9, 2026 from website
            'L4-1-24G': {
                'gpu_type': 'L4',
                'gpu_count': 1,
                'gpu_memory': '24GB',
                'vcpu_count': 8,
                'ram_gb': 48,
                'price_eur': 0.75,
                'available': True
            },
            'L4-2-24G': {
                'gpu_type': 'L4',
                'gpu_count': 2,
                'gpu_memory': '24GB',
                'vcpu_count': 16,
                'ram_gb': 96,
                'price_eur': 1.5,
                'available': True
            },
            'L4-4-24G': {
                'gpu_type': 'L4',
                'gpu_count': 4,
                'gpu_memory': '24GB',
                'vcpu_count': 32,
                'ram_gb': 192,
                'price_eur': 3.0,
                'available': True
            },
            'L4-8-24G': {
                'gpu_type': 'L4',
                'gpu_count': 8,
                'gpu_memory': '24GB',
                'vcpu_count': 64,
                'ram_gb': 384,
                'price_eur': 6.0,
                'available': True
            },
            # L40S instances - Updated Jan 9, 2026 from website
            'L40S-1-48G': {
                'gpu_type': 'L40S',
                'gpu_count': 1,
                'gpu_memory': '48GB',
                'vcpu_count': 8,
                'ram_gb': 96,
                'price_eur': 1.4,
                'available': True
            },
            'L40S-2-48G': {
                'gpu_type': 'L40S',
                'gpu_count': 2,
                'gpu_memory': '48GB',
                'vcpu_count': 16,
                'ram_gb': 192,
                'price_eur': 2.8,
                'available': True
            },
            'L40S-4-48G': {
                'gpu_type': 'L40S',
                'gpu_count': 4,
                'gpu_memory': '48GB',
                'vcpu_count': 32,
                'ram_gb': 384,
                'price_eur': 5.6,
                'available': True
            },
            'L40S-8-48G': {
                'gpu_type': 'L40S',
                'gpu_count': 8,
                'gpu_memory': '48GB',
                'vcpu_count': 64,
                'ram_gb': 768,
                'price_eur': 11.2,
                'available': True
            },
            # B300 SXM instances - Added Jan 9, 2026
            'B300-SXM-8-288G': {
                'gpu_type': 'B300_SXM',
                'gpu_count': 8,
                'gpu_memory': '288GB',
                'vcpu_count': 224,
                'ram_gb': 3840,
                'price_eur': 60.0,
                'available': True
            }
        }
        
        # Scaleway regions
        self.regions = {
            'fr-par': 'France (Paris)',
            'nl-ams': 'Netherlands (Amsterdam)',
            'pl-waw': 'Poland (Warsaw)'
        }
        
        # Get live EUR to USD conversion rate
        self.eur_to_usd = self._get_live_exchange_rate()

    def _get_live_exchange_rate(self) -> float:
        """Get live EUR to USD exchange rate"""
        try:
            response = self.session.get(self.currency_api_url, timeout=10)
            response.raise_for_status()
            data = response.json()
            rate = data['rates']['USD']
            logger.info(f"Retrieved live EUR/USD exchange rate: {rate}")
            return rate
        except Exception as e:
            logger.warning(f"Failed to get live exchange rate, using fallback: {e}")
            return 1.08  # Fallback rate

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Scaleway GPU pricing data
        Returns list of pricing records with live pricing validation
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # First try to scrape live pricing to validate our known configs
            live_pricing = self._scrape_live_pricing()
            
            # If we successfully scraped, use live data; otherwise use known configs
            if live_pricing:
                logger.info(f"Using live scraped pricing data ({len(live_pricing)} records)")
                pricing_data = live_pricing
            else:
                logger.info("Live scraping failed, using validated configuration data")
                pricing_data = self._generate_validated_pricing()
            
            # Validate all records before returning
            validated_records = []
            for record in pricing_data:
                if self._validate_pricing_record(record):
                    validated_records.append(record)
                else:
                    logger.warning(f"Invalid pricing record filtered out: {record}")
            
            logger.info(f"Collected {len(validated_records)} validated pricing records from {self.provider}")
            return validated_records
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return validated configuration as fallback
            return self._generate_validated_pricing()

    def _scrape_live_pricing(self) -> List[Dict[str, Any]]:
        """Scrape live pricing from Scaleway website"""
        try:
            logger.info("Attempting to scrape live Scaleway pricing")
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            pricing_records = []
            
            # Look for pricing information in various formats
            pricing_records.extend(self._extract_from_pricing_tables(soup))
            pricing_records.extend(self._extract_from_pricing_cards(soup))
            pricing_records.extend(self._extract_from_json_data(response.text))
            
            # Remove duplicates based on instance_type + region
            unique_records = {}
            for record in pricing_records:
                key = f"{record['instance_type']}_{record['region']}"
                if key not in unique_records:
                    unique_records[key] = record
            
            return list(unique_records.values())
            
        except Exception as e:
            logger.error(f"Live pricing scrape failed: {e}")
            return []

    def _extract_from_pricing_tables(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract pricing from HTML tables - Updated Jan 9, 2026"""
        records = []

        try:
            tables = soup.find_all('table')
            logger.info(f"Found {len(tables)} tables on Scaleway pricing page")

            for table in tables:
                rows = table.find_all('tr')

                for row in rows[1:]:  # Skip header row
                    cells = row.find_all(['td', 'th'])
                    if len(cells) < 7:
                        continue

                    # Column 0 = Name (instance type), Column 6 = Price
                    instance_name = cells[0].get_text(strip=True)
                    price_text = cells[6].get_text(strip=True)

                    # Skip if not a known instance
                    if instance_name not in self.gpu_configs:
                        continue

                    # Extract EUR price from formats like "€0.75/HOUR" or "€60/HOUR"
                    price_match = re.search(r'€(\d+\.?\d*)', price_text)
                    if price_match:
                        price_eur = float(price_match.group(1))
                        record = self._create_pricing_record(instance_name, price_eur, 'fr-par')
                        if record:
                            records.append(record)
                            logger.info(f"Scraped {instance_name}: €{price_eur}/hr")

        except Exception as e:
            logger.error(f"Error extracting from pricing tables: {e}")

        return records

    def _extract_from_pricing_cards(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract pricing from pricing cards/sections"""
        records = []
        
        try:
            # Look for pricing cards or sections
            cards = soup.find_all(['div', 'section'], class_=re.compile(r'price|card|gpu', re.I))
            
            for card in cards:
                card_text = card.get_text()
                
                # Check if this card contains H100 info
                if 'H100' not in card_text.upper():
                    continue
                    
                # Extract instance name and price
                for instance_name in self.gpu_configs.keys():
                    config = self.gpu_configs[instance_name]
                    # Only include available instances
                    if not config.get('available', True):
                        continue
                        
                    if instance_name in card_text:
                        price_match = re.search(r'€\s*(\d+\.?\d*)', card_text)
                        if price_match:
                            price_eur = float(price_match.group(1))
                            record = self._create_pricing_record(instance_name, price_eur, 'fr-par')
                            if record:
                                records.append(record)
                                
        except Exception as e:
            logger.error(f"Error extracting from pricing cards: {e}")
            
        return records

    def _extract_from_json_data(self, html_content: str) -> List[Dict[str, Any]]:
        """Extract pricing from embedded JSON data in HTML"""
        records = []
        
        try:
            # Look for JSON data in script tags or data attributes
            json_patterns = [
                r'pricing["\']?\s*:\s*(\{[^}]+\})',
                r'gpu["\']?\s*:\s*(\[.*?\])',
                r'instances["\']?\s*:\s*(\{.*?\})'
            ]
            
            for pattern in json_patterns:
                matches = re.findall(pattern, html_content, re.DOTALL | re.IGNORECASE)
                for match in matches:
                    try:
                        # This would need more sophisticated JSON parsing
                        # For now, skip to avoid parsing errors
                        pass
                    except:
                        continue
                        
        except Exception as e:
            logger.error(f"Error extracting from JSON data: {e}")
            
        return records

    def _generate_validated_pricing(self) -> List[Dict[str, Any]]:
        """Generate pricing records from validated configuration data"""
        pricing_records = []
        
        try:
            for instance_type, config in self.gpu_configs.items():
                # Only include available instances for regular collection
                if not config.get('available', True):
                    logger.info(f"Skipping {instance_type} - marked as {config.get('status', 'unavailable')}")
                    continue
                
                # Create record for primary region (fr-par)
                record = self._create_pricing_record(instance_type, config['price_eur'], 'fr-par')
                if record:
                    pricing_records.append(record)
                    
        except Exception as e:
            logger.error(f"Error generating validated pricing: {e}")
            
        return pricing_records

    def _create_pricing_record(self, instance_type: str, price_eur: float, region: str) -> Optional[Dict[str, Any]]:
        """Create a standardized pricing record"""
        try:
            if instance_type not in self.gpu_configs:
                logger.warning(f"Unknown instance type: {instance_type}")
                return None
                
            config = self.gpu_configs[instance_type]
            price_usd = price_eur * self.eur_to_usd

            record = {
                'provider': self.provider,
                'instance_type': instance_type,
                'region': region,
                'availability_zone': None,
                'pricing_model': 'on_demand',
                'contract_length': None,
                'price': price_usd,  # Store USD price (converted from EUR)
                'price_type': 'total_instance',
                'currency': 'USD',  # Database expects USD
                'price_usd': price_usd,  # Also store in price_usd for clarity
                'price_eur': price_eur,  # Preserve original EUR price for reference
                'eur_to_usd_rate': self.eur_to_usd,  # Store exchange rate used
                'unit': 'hour',
                'gpu_type': config['gpu_type'],
                'gpu_count': config['gpu_count'],
                'gpu_memory': config['gpu_memory'],
                'vcpu_count': config.get('vcpu_count'),
                'ram_gb': config.get('ram_gb'),
                'storage_gb': None,
                'network_performance': None,
                'snapshot_date': datetime.now().isoformat(),
                'effective_date': datetime.now().isoformat()
            }
            
            return record
            
        except Exception as e:
            logger.error(f"Error creating pricing record for {instance_type}: {e}")
            return None

    def _validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        try:
            # Check required fields
            required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
            for field in required_fields:
                if field not in record or record[field] is None:
                    logger.warning(f"Missing required field: {field}")
                    return False
            
            # Validate price is positive
            price = record.get('price', 0)
            if not isinstance(price, (int, float)) or price <= 0:
                logger.warning(f"Invalid price: {price}")
                return False

            # Validate USD price is in reasonable range based on GPU type
            # (prices are now stored in USD after conversion from EUR)
            gpu_type = record.get('gpu_type', '')
            gpu_count = record.get('gpu_count', 1)
            price_per_gpu = price / gpu_count

            # GPU-specific USD price ranges (EUR ranges × ~1.08-1.15)
            if 'H100' in gpu_type:
                min_price, max_price = 1.0, 35.0  # ~€0.87-30 × 1.15
            elif 'L4' in gpu_type or 'L40S' in gpu_type:
                min_price, max_price = 0.3, 3.5   # ~€0.26-3 × 1.15
            else:
                min_price, max_price = 0.5, 35.0  # Generic range

            if price_per_gpu < min_price or price_per_gpu > max_price:
                logger.warning(f"Price per GPU out of range for {gpu_type}: ${price_per_gpu}/hr")
                return False
            
            # Validate instance type is known
            if record['instance_type'] not in self.gpu_configs:
                logger.warning(f"Unknown instance type: {record['instance_type']}")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"Error validating record: {e}")
            return False

def collect_scaleway_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Scaleway pricing collection"""
    collector = ScalewayCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    # Test the collector
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    
    print("Testing Scaleway Pricing Collector")
    print("=" * 50)
    
    pricing_data = collect_scaleway_pricing()
    print(f"\nCollected {len(pricing_data)} Scaleway pricing records:")
    print()
    
    for record in sorted(pricing_data, key=lambda x: x['instance_type']):
        gpu_type = record.get('gpu_type', 'Unknown')
        gpu_count = record.get('gpu_count', 1)
        price_eur = record.get('price', 0)
        price_usd = record.get('price_usd', 0)
        region = record.get('region', 'Unknown')
        
        print(f"  {record['instance_type']}")
        print(f"    GPU: {gpu_count}x {gpu_type}")
        print(f"    Price: €{price_eur:.3f}/hr (${price_usd:.3f}/hr)")
        print(f"    Region: {region}")
        print()