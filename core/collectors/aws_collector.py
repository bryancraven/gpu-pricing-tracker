#!/usr/bin/env python3
"""
AWS GPU/Accelerator pricing collector - Fixed version
Properly filters standard on-demand pricing from capacity reservations
"""

import os
import json
import boto3
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any
import time
import botocore.exceptions
from botocore.config import Config
from core.utils.gpu_normalizer import GPUNormalizer
from core.pricing_models import PricingModel

class AWSPricingCollector:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.setup_credentials()
        self.gpu_normalizer = GPUNormalizer()
        
        # Configure boto3 with retry configuration
        self.boto_config = Config(
            region_name='us-east-1',
            retries={
                'max_attempts': 10,
                'mode': 'adaptive'  # Uses exponential backoff with jitter
            }
        )
        
        self.capacity_blocks_delay = 2.0  # Initial delay between capacity blocks requests
        
        # Modern instance list (including GDDR-based GPU instances)
        self.target_instances = [
            # P6e-GB300 UltraServers - GA Dec 2, 2025 (NVIDIA GB300 NVL72)
            "u-p6e-gb300x72", "u-p6e-gb300x36",  # P6e-GB300 UltraServers
            # P6e-GB200 UltraServers
            "u-p6e-gb200x72", "u-p6e-gb200x36",  # P6e-GB200 UltraServers (capacity block)
            "p6e-gb200.36xlarge",  # P6e-GB200 smaller config (4x GB200, discovered Dec 2, 2025)
            # P6 instances (B200, B300)
            "p6-b200.48xlarge",  # P6-B200 instances with 8x NVIDIA Blackwell GPUs
            "p6-b300.48xlarge",  # P6-B300 instances with 8x NVIDIA Blackwell Ultra B300 GPUs
            # P5 instances - including smaller sizes
            "p5.4xlarge", "p5.48xlarge", "p5e.48xlarge", "p5en.48xlarge",
            "p4d.24xlarge", "p4de.24xlarge",
            "p3dn.24xlarge",  # Keep P3dn as it's newer
            # G7e instances (RTX PRO 6000 Blackwell Server Edition) - GA Jan 26, 2026
            # Note: g7e.xlarge and g7e.16xlarge do NOT exist per AWS Pricing API
            "g7e.2xlarge", "g7e.4xlarge", "g7e.8xlarge",
            "g7e.12xlarge", "g7e.24xlarge", "g7e.48xlarge",
            # G6e instances (L40S)
            "g6e.xlarge", "g6e.2xlarge", "g6e.4xlarge", "g6e.8xlarge",
            "g6e.12xlarge", "g6e.16xlarge", "g6e.24xlarge", "g6e.48xlarge",
            # G6 instances (L4)
            "g6.xlarge", "g6.2xlarge", "g6.4xlarge", "g6.8xlarge",
            "g6.12xlarge", "g6.16xlarge", "g6.24xlarge", "g6.48xlarge",
            # G5 instances (A10G)
            "g5.xlarge", "g5.2xlarge", "g5.4xlarge", "g5.8xlarge",
            "g5.12xlarge", "g5.16xlarge", "g5.24xlarge", "g5.48xlarge",
            # G4dn instances (T4)
            "g4dn.xlarge", "g4dn.2xlarge", "g4dn.4xlarge", "g4dn.8xlarge",
            "g4dn.12xlarge", "g4dn.16xlarge", "g4dn.metal",
            # Trainium instances
            "trn1.2xlarge", "trn1.32xlarge", "trn1n.32xlarge",
            "trn2.48xlarge", "trn2u.48xlarge",
            # Trn3 UltraServers - GA Dec 2, 2025 (AWS Trainium3 3nm chip)
            "trn3.48xlarge", "trn3n.48xlarge", "trn3u.48xlarge",
            # GR6 instances (L4 with high memory ratio)
            "gr6.4xlarge", "gr6.8xlarge",
            # Inferentia instances (inf2 only - inf1 removed per user request)
            "inf2.xlarge", "inf2.8xlarge", "inf2.24xlarge", "inf2.48xlarge",
        ]
        
        self.gpu_mappings = {
            # P6e-GB300 UltraServers - GA Dec 2, 2025 (NVIDIA GB300 NVL72)
            "u-p6e-gb300x72": {"gpu_type": self.gpu_normalizer.normalize("GB300_NVL72"), "gpu_count": 72, "gpu_memory": "17280GB"},  # GB300 NVL72
            "u-p6e-gb300x36": {"gpu_type": self.gpu_normalizer.normalize("GB300_NVL72"), "gpu_count": 36, "gpu_memory": "8640GB"},   # GB300 NVL72 half config
            # P6e-GB200 UltraServers
            "u-p6e-gb200x72": {"gpu_type": self.gpu_normalizer.normalize("GB200_NVL72"), "gpu_count": 72, "gpu_memory": "13400GB"},  # 13.4 TB total HBM3e
            "u-p6e-gb200x36": {"gpu_type": self.gpu_normalizer.normalize("GB200_NVL72"), "gpu_count": 36, "gpu_memory": "6700GB"},   # ~6.7 TB total HBM3e
            "p6e-gb200.36xlarge": {"gpu_type": self.gpu_normalizer.normalize("GB200_NVL72"), "gpu_count": 4, "gpu_memory": "746GB"},  # 4x GB200 (~186GB each)
            # P6 instances (B200, B300)
            "p6-b200.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("B200_Blackwell"), "gpu_count": 8, "gpu_memory": "1440GB"},  # 1440 GB total HBM
            "p6-b300.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("B300"), "gpu_count": 8, "gpu_memory": "2100GB"},  # 2.1 TB total HBM (Blackwell Ultra)
            # P5 instances
            "p5.4xlarge": {"gpu_type": self.gpu_normalizer.normalize("H100_SXM"), "gpu_count": 1, "gpu_memory": "80GB"},  # Fixed: 1 GPU not 2
            "p5.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("H100_SXM"), "gpu_count": 8, "gpu_memory": "80GB"},
            "p5e.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("H200_SXM"), "gpu_count": 8, "gpu_memory": "141GB"},
            "p5en.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("H200_SXM"), "gpu_count": 8, "gpu_memory": "141GB"},
            # P4 instances
            "p4d.24xlarge": {"gpu_type": self.gpu_normalizer.normalize("A100_SXM"), "gpu_count": 8, "gpu_memory": "40GB"},
            "p4de.24xlarge": {"gpu_type": self.gpu_normalizer.normalize("A100_SXM"), "gpu_count": 8, "gpu_memory": "80GB"},
            "p3dn.24xlarge": {"gpu_type": self.gpu_normalizer.normalize("V100_SXM"), "gpu_count": 8, "gpu_memory": "16GB"},
            # Trainium mappings
            "trn1.2xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v1"), "gpu_count": 1, "gpu_memory": "32GB"},
            "trn1.32xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v1"), "gpu_count": 16, "gpu_memory": "32GB"},
            "trn1n.32xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v1"), "gpu_count": 16, "gpu_memory": "32GB"},
            "trn2.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v2"), "gpu_count": 16, "gpu_memory": "96GB"},
            "trn2u.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v2"), "gpu_count": 16, "gpu_memory": "96GB"},
            # Trn3 UltraServers - GA Dec 2, 2025 (AWS Trainium3 3nm chip, 144GB HBM3e per chip, 2.52 PFLOPs FP8)
            "trn3.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v3"), "gpu_count": 16, "gpu_memory": "144GB"},
            "trn3n.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v3"), "gpu_count": 16, "gpu_memory": "144GB"},
            "trn3u.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Trainium_v3"), "gpu_count": 16, "gpu_memory": "144GB"},
            # GR6 instances (L4 with high memory ratio - AMD EPYC 7R32)
            "gr6.4xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "gr6.8xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            # G7e instances (RTX PRO 6000 Blackwell Server Edition) - GA Jan 26, 2026
            # Note: g7e.xlarge and g7e.16xlarge do NOT exist per AWS Pricing API
            "g7e.2xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 1, "gpu_memory": "96GB"},
            "g7e.4xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 1, "gpu_memory": "96GB"},
            "g7e.8xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 1, "gpu_memory": "96GB"},
            "g7e.12xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 4, "gpu_memory": "96GB"},
            "g7e.24xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 4, "gpu_memory": "96GB"},
            "g7e.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("RTX_PRO_6000_Server"), "gpu_count": 8, "gpu_memory": "96GB"},
            # G6e instances (L40S)
            "g6e.xlarge": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB"},
            "g6e.2xlarge": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB"},
            "g6e.4xlarge": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB"},
            "g6e.8xlarge": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB"},
            "g6e.12xlarge": {"gpu_type": "L40S", "gpu_count": 4, "gpu_memory": "48GB"},
            "g6e.16xlarge": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB"},
            "g6e.24xlarge": {"gpu_type": "L40S", "gpu_count": 4, "gpu_memory": "48GB"},
            "g6e.48xlarge": {"gpu_type": "L40S", "gpu_count": 8, "gpu_memory": "48GB"},
            # G6 instances (L4)
            "g6.xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "g6.2xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "g6.4xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "g6.8xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "g6.12xlarge": {"gpu_type": "L4", "gpu_count": 4, "gpu_memory": "24GB"},
            "g6.16xlarge": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB"},
            "g6.24xlarge": {"gpu_type": "L4", "gpu_count": 4, "gpu_memory": "24GB"},
            "g6.48xlarge": {"gpu_type": "L4", "gpu_count": 8, "gpu_memory": "24GB"},
            # G5 instances (A10G)
            "g5.xlarge": {"gpu_type": "A10G", "gpu_count": 1, "gpu_memory": "24GB"},
            "g5.2xlarge": {"gpu_type": "A10G", "gpu_count": 1, "gpu_memory": "24GB"},
            "g5.4xlarge": {"gpu_type": "A10G", "gpu_count": 1, "gpu_memory": "24GB"},
            "g5.8xlarge": {"gpu_type": "A10G", "gpu_count": 1, "gpu_memory": "24GB"},
            "g5.12xlarge": {"gpu_type": "A10G", "gpu_count": 4, "gpu_memory": "24GB"},
            "g5.16xlarge": {"gpu_type": "A10G", "gpu_count": 1, "gpu_memory": "24GB"},
            "g5.24xlarge": {"gpu_type": "A10G", "gpu_count": 4, "gpu_memory": "24GB"},
            "g5.48xlarge": {"gpu_type": "A10G", "gpu_count": 8, "gpu_memory": "24GB"},
            # G4dn instances (T4)
            "g4dn.xlarge": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "g4dn.2xlarge": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "g4dn.4xlarge": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "g4dn.8xlarge": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "g4dn.12xlarge": {"gpu_type": "T4", "gpu_count": 4, "gpu_memory": "16GB"},
            "g4dn.16xlarge": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "g4dn.metal": {"gpu_type": "T4", "gpu_count": 8, "gpu_memory": "16GB"},
            # Inferentia mappings (missing ones causing NULL GPU types)
            "inf2.xlarge": {"gpu_type": self.gpu_normalizer.normalize("Inferentia2"), "gpu_count": 1, "gpu_memory": "32GB"},
            "inf2.8xlarge": {"gpu_type": self.gpu_normalizer.normalize("Inferentia2"), "gpu_count": 1, "gpu_memory": "32GB"},
            "inf2.24xlarge": {"gpu_type": self.gpu_normalizer.normalize("Inferentia2"), "gpu_count": 6, "gpu_memory": "32GB"},
            "inf2.48xlarge": {"gpu_type": self.gpu_normalizer.normalize("Inferentia2"), "gpu_count": 12, "gpu_memory": "32GB"},
        }
    
    def setup_credentials(self):
        """Setup AWS credentials from auth.md"""
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'AWS_ACCESS_KEY' in line and '=' in line:
                        key = line.split('=')[1].strip().strip('"')
                        os.environ['AWS_ACCESS_KEY_ID'] = key
                    elif 'AWS_SECRET_KEY' in line and '=' in line:
                        secret = line.split('=')[1].strip().strip('"')
                        os.environ['AWS_SECRET_ACCESS_KEY'] = secret
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect on-demand, spot, reserved, and capacity blocks pricing data"""
        self.logger.info("Starting AWS pricing collection")
        
        # Track collection attempt for debugging 5PM issue
        try:
            import sys
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from track_collections import track_collection_attempt
            track_collection_attempt("aws", "aws_collector.collect_pricing_data")
        except Exception as e:
            self.logger.info(f"Collection tracker not available: {e}")
        
        pricing_data = []
        
        try:
            # Collect on-demand pricing (excluding capacity reservations)
            on_demand_data = self._collect_on_demand_pricing()
            pricing_data.extend(on_demand_data)
            
            # Collect spot pricing
            spot_data = self._collect_spot_pricing()
            pricing_data.extend(spot_data)
            
            # Collect reserved instance pricing (1-year and 3-year)
            reserved_data = self._collect_reserved_pricing()
            pricing_data.extend(reserved_data)
            
            # Collect capacity blocks pricing (new pricing model for P5 instances)
            capacity_blocks_data = self._collect_capacity_blocks_pricing()
            pricing_data.extend(capacity_blocks_data)
            
            # Log comprehensive summary of all pricing models collected
            model_summary = {}
            for record in pricing_data:
                model = record.get('pricing_model', 'unknown')
                model_summary[model] = model_summary.get(model, 0) + 1
            
            self.logger.info(f"Total AWS pricing records collected: {len(pricing_data)}")
            self.logger.info(f"AWS pricing breakdown by model: {', '.join(f'{m}: {c}' for m, c in sorted(model_summary.items()))}")
            return pricing_data
            
        except Exception as e:
            self.logger.error(f"AWS pricing collection failed: {e}")
            return []
    
    def _collect_on_demand_pricing(self) -> List[Dict[str, Any]]:
        """Collect on-demand pricing for GPU instances"""
        self.logger.info("Collecting AWS on-demand pricing")
        
        pricing_data = []
        
        try:
            pricing_client = boto3.client('pricing', config=self.boto_config)
            
            for instance_type in self.target_instances:
                try:
                    paginator = pricing_client.get_paginator("get_products")
                    
                    # Collect all products for this instance type
                    products = []
                    for page in paginator.paginate(
                        ServiceCode='AmazonEC2',
                        Filters=[
                            {'Type': 'TERM_MATCH', 'Field': 'instanceType', 'Value': instance_type},
                            {'Type': 'TERM_MATCH', 'Field': 'operatingSystem', 'Value': 'Linux'},
                            {'Type': 'TERM_MATCH', 'Field': 'preInstalledSw', 'Value': 'NA'}
                        ],
                        MaxResults=100
                    ):
                        for product_json in page["PriceList"]:
                            product = json.loads(product_json)
                            if "OnDemand" in product.get("terms", {}):
                                products.append(product)
                    
                    # Process products by region to find best on-demand price
                    region_prices = {}
                    
                    for product in products:
                        attributes = product["product"]["attributes"]
                        terms = product.get("terms", {})
                        
                        if "OnDemand" in terms:
                            # Skip if not standard on-demand
                            if not self._is_standard_on_demand_pricing(attributes):
                                continue
                            
                            od_term = next(iter(terms["OnDemand"].values()))
                            price_dimension = next(iter(od_term["priceDimensions"].values()))
                            price_per_unit = price_dimension.get("pricePerUnit", {})
                            price = float(next(iter(price_per_unit.values()))) if price_per_unit else None
                            
                            # Skip invalid prices
                            if price is None or price <= 0:
                                continue
                            
                            region = attributes.get("regionCode") or attributes.get("location")
                            
                            # Store the best (lowest non-zero) price for each region
                            if region not in region_prices or price < region_prices[region]['price']:
                                region_prices[region] = {
                                    'attributes': attributes,
                                    'price': price
                                }
                    
                    # Create pricing records for best price in each region
                    for region, data in region_prices.items():
                        attributes = data['attributes']
                        price = data['price']
                        
                        # Additional validation for realistic on-demand pricing
                        if not self._is_realistic_on_demand_price(instance_type, price):
                            self.logger.debug(f"Skipping {instance_type} in {region}: unrealistic on-demand price ${price}")
                            continue
                        
                        # Get GPU specifications - skip if no mapping
                        gpu_specs = self.gpu_mappings.get(instance_type, {})
                        if not gpu_specs or not gpu_specs.get("gpu_type"):
                            self.logger.debug(f"Skipping {instance_type}: no GPU mapping found")
                            continue
                        
                        pricing_record = {
                            "provider": "aws",
                            "instance_type": instance_type,
                            "alias": instance_type,
                            "region": region,
                            "availability_zone": None,
                            "pricing_model": "on_demand",
                            "price": price,
                            "price_type": "total_instance",
                            "unit": "1 Hour",
                            "gpu_type": gpu_specs.get("gpu_type"),
                            "gpu_count": gpu_specs.get("gpu_count"),
                            "gpu_memory": gpu_specs.get("gpu_memory"),
                            "vcpu_count": attributes.get("vcpu"),
                            "ram_gb": self._parse_memory(attributes.get("memory")),
                            "storage_gb": self._parse_storage(attributes.get("storage")),
                            "network_performance": attributes.get("networkPerformance"),
                            "effective_date": None,
                            "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                        }
                        
                        pricing_data.append(pricing_record)
                        
                except Exception as e:
                    self.logger.warning(f"Failed to get on-demand pricing for {instance_type}: {e}")
                    continue
            
            self.logger.info(f"Collected {len(pricing_data)} on-demand pricing records")
            return pricing_data
            
        except Exception as e:
            self.logger.error(f"On-demand pricing collection failed: {e}")
            return []
    
    def _collect_spot_pricing(self) -> List[Dict[str, Any]]:
        """Collect spot pricing across all regions"""
        self.logger.info("Collecting AWS spot pricing")
        
        pricing_data = []
        now = datetime.utcnow()
        
        try:
            # Get list of all regions
            ec2_global = boto3.client('ec2', config=self.boto_config)
            regions = [r['RegionName'] for r in ec2_global.describe_regions()['Regions']]
            
            for region in regions:
                try:
                    ec2 = boto3.client('ec2', region_name=region, config=self.boto_config)
                    
                    for instance_type in self.target_instances:
                        try:
                            response = ec2.describe_spot_price_history(
                                InstanceTypes=[instance_type],
                                ProductDescriptions=['Linux/UNIX'],
                                StartTime=now,
                                EndTime=now,
                                MaxResults=100
                            )
                            
                            for spot_price in response['SpotPriceHistory']:
                                # Get GPU specifications - skip if no mapping  
                                gpu_specs = self.gpu_mappings.get(instance_type, {})
                                if not gpu_specs or not gpu_specs.get("gpu_type"):
                                    continue
                                    
                                spot_price_val = float(spot_price["SpotPrice"])
                                if spot_price_val <= 0:
                                    continue
                                
                                pricing_record = {
                                    "provider": "aws",
                                    "instance_type": instance_type,
                                    "alias": instance_type,
                                    "region": region,
                                    "availability_zone": spot_price["AvailabilityZone"],
                                    "pricing_model": "spot",
                                    "price": spot_price_val,
                                    "price_type": "total_instance",
                                    "unit": "1 Hour",
                                    "gpu_type": gpu_specs.get("gpu_type"),
                                    "gpu_count": gpu_specs.get("gpu_count"),
                                    "gpu_memory": gpu_specs.get("gpu_memory"),
                                    "vcpu_count": None,  # Not available in spot history
                                    "ram_gb": None,
                                    "storage_gb": None,
                                    "network_performance": None,
                                    "effective_date": spot_price["Timestamp"].isoformat(),
                                    "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                                }
                                
                                pricing_data.append(pricing_record)
                                
                        except botocore.exceptions.ClientError as e:
                            # Instance type not available in this region
                            if "InvalidInstanceType" in str(e):
                                continue
                            else:
                                self.logger.warning(f"Spot pricing error for {instance_type} in {region}: {e}")
                                
                except Exception as e:
                    self.logger.warning(f"Failed to collect spot pricing for region {region}: {e}")
                    continue
            
            self.logger.info(f"Collected {len(pricing_data)} spot pricing records")
            return pricing_data
            
        except Exception as e:
            self.logger.error(f"Spot pricing collection failed: {e}")
            return []
    
    def _parse_memory(self, memory_str: str) -> int:
        """Parse memory string to GB integer"""
        if not memory_str:
            return None
        
        try:
            # Remove non-numeric characters except decimal point
            import re
            numbers = re.findall(r'[\d.]+', memory_str)
            if numbers:
                memory_val = float(numbers[0])
                if 'TiB' in memory_str or 'TB' in memory_str:
                    return int(memory_val * 1024)
                elif 'GiB' in memory_str or 'GB' in memory_str:
                    return int(memory_val)
                else:
                    return int(memory_val)
        except:
            pass
        
        return None
    
    def _parse_storage(self, storage_str: str) -> int:
        """Parse storage string to GB integer"""
        if not storage_str or storage_str == 'EBS only':
            return 0
        
        try:
            # Handle multiple drives (e.g., "2 x 900 NVMe SSD")
            import re
            numbers = re.findall(r'(\d+)\s*x\s*(\d+)', storage_str)
            if numbers:
                count = int(numbers[0][0])
                size = int(numbers[0][1])
                total_gb = count * size
                if 'TB' in storage_str:
                    return total_gb * 1024
                else:
                    return total_gb
            
            # Handle single drive
            numbers = re.findall(r'[\d.]+', storage_str)
            if numbers:
                storage_val = float(numbers[0])
                if 'TB' in storage_str:
                    return int(storage_val * 1024)
                else:
                    return int(storage_val)
        except:
            pass
        
        return 0
    
    def _is_standard_on_demand_pricing(self, attributes: Dict[str, Any]) -> bool:
        """Filter out non-standard pricing models that contaminate on-demand data"""
        capacity_status = attributes.get("capacitystatus", "")
        tenancy = attributes.get("tenancy", "")
        
        # Skip capacity reservations (these can have $0 or different pricing)
        if capacity_status in ["AllocatedCapacityReservation", "UnusedCapacityReservation"]:
            return False
            
        # Skip dedicated hosts (these show $0 pricing)
        if tenancy == "Host":
            return False
            
        # Only include standard Linux instances to avoid OS premium confusion
        pre_installed = attributes.get("preInstalledSw", "NA")
        if pre_installed != "NA":
            return False
            
        # For standard on-demand:
        # - Capacity status should be "Used" or empty (not specified)
        # - Tenancy should be "Shared" or empty (not specified)
        # - Reject "Dedicated" tenancy as it has premium pricing
        
        # If capacity status is specified, it must be "Used"
        if capacity_status and capacity_status != "Used":
            return False
            
        # If tenancy is specified, allow "Shared" and "Dedicated" for standard pricing
        # "Dedicated" instances can have valid on-demand pricing
        # Allow empty tenancy for regions that don't specify
        if tenancy and tenancy not in ["Shared", "Dedicated", ""]:
            return False
            
        return True
    
    def _is_realistic_on_demand_price(self, instance_type: str, price: float) -> bool:
        """Validate that on-demand pricing is within realistic ranges"""
        # Expected minimum on-demand prices per hour for GPU instances
        # Updated based on actual AWS pricing as of December 2025
        min_prices = {
            # P6e-GB300 UltraServers (GB300 NVL72) - GA Dec 2, 2025
            "u-p6e-gb300x72": 1200.0,    # GB300 72x (estimated higher than GB200)
            "u-p6e-gb300x36": 600.0,     # GB300 36x
            # P6e-GB200 UltraServers
            "u-p6e-gb200x72": 1000.0,    # GB200 72x
            "u-p6e-gb200x36": 500.0,     # GB200 36x
            "p6e-gb200.36xlarge": 150.0, # GB200 4x (estimated)
            # P6 instances (B200, B300)
            "p6-b200.48xlarge": 80.0,    # B200 8x
            "p6-b300.48xlarge": 90.0,    # B300 8x (~20% more than B200, lenient threshold)
            # P5 instances (validated against AWS pricing August 2025)
            "p5.4xlarge": 6.50,          # H100 1x actual: $6.88/hr
            "p5.48xlarge": 50.00,        # H100 8x actual: $55.04/hr  
            "p5e.48xlarge": 50.0,        # H200 8x (estimated)
            "p5en.48xlarge": 60.0,       # H200 8x actual: $63.296
            # P4 instances
            "p4d.24xlarge": 21.96,       # A100 8x actual: $21.96
            "p4de.24xlarge": 20.0,       # A100 80GB 8x actual: $27.45
            "p3dn.24xlarge": 20.0,       # V100 8x
            # Trainium instances
            "trn1.2xlarge": 0.5,         # Trainium single chip
            "trn1.32xlarge": 10.0,       # Trainium 16x
            "trn1n.32xlarge": 15.0,      # Trainium 16x with networking
            "trn2.48xlarge": 20.0,       # Trainium v2 16x
            "trn2u.48xlarge": 25.0,      # Trainium v2 16x ultra
            # Trn3 UltraServers - GA Dec 2, 2025 (estimated, TBD when pricing available)
            "trn3.48xlarge": 30.0,       # Trainium v3 16x (estimated)
            "trn3n.48xlarge": 35.0,      # Trainium v3 16x with networking
            "trn3u.48xlarge": 40.0,      # Trainium v3 16x ultra
            # GR6 instances (L4 with high memory ratio)
            "gr6.4xlarge": 0.5,          # L4 1x
            "gr6.8xlarge": 0.8,          # L4 1x larger
            # G7e instances (RTX PRO 6000 Blackwell) - thresholds based on actual pricing
            "g7e.2xlarge": 2.0,
            "g7e.4xlarge": 3.0,
            "g7e.8xlarge": 4.0,
            "g7e.12xlarge": 10.0,
            "g7e.24xlarge": 12.0,
            "g7e.48xlarge": 25.0,
            # Inferentia instances
            "inf2.xlarge": 0.3,          # Inferentia single chip
            "inf2.8xlarge": 1.0,         # Inferentia single chip larger
            "inf2.24xlarge": 3.0,        # Inferentia 6x
            "inf2.48xlarge": 8.0,        # Inferentia 12x
        }
        
        min_price = min_prices.get(instance_type, 0.1)
        return price >= min_price
    
    def _collect_reserved_pricing(self) -> List[Dict[str, Any]]:
        """Collect reserved instance pricing with proper contract length separation"""
        self.logger.info("Collecting AWS reserved instance pricing")
        
        pricing_data = []
        seen_prices = {}  # Track unique combinations to avoid duplicates
        
        try:
            pricing_client = boto3.client('pricing', config=self.boto_config)
            
            for instance_type in self.target_instances:
                try:
                    paginator = pricing_client.get_paginator("get_products")
                    
                    for page in paginator.paginate(
                        ServiceCode='AmazonEC2',
                        Filters=[
                            {'Type': 'TERM_MATCH', 'Field': 'instanceType', 'Value': instance_type},
                            {'Type': 'TERM_MATCH', 'Field': 'operatingSystem', 'Value': 'Linux'},
                            {'Type': 'TERM_MATCH', 'Field': 'preInstalledSw', 'Value': 'NA'}
                        ],
                        MaxResults=100
                    ):
                        for product_json in page["PriceList"]:
                            product = json.loads(product_json)
                            attributes = product["product"]["attributes"]
                            terms = product.get("terms", {})
                            
                            # Process reserved terms
                            if "Reserved" in terms:
                                # Get GPU specifications - skip if no mapping
                                gpu_specs = self.gpu_mappings.get(instance_type, {})
                                if not gpu_specs or not gpu_specs.get("gpu_type"):
                                    continue
                                
                                region = attributes.get("regionCode") or attributes.get("location")
                                
                                for term_code, term_data in terms["Reserved"].items():
                                    term_attributes = term_data.get("termAttributes", {})
                                    
                                    # Extract contract length
                                    lease_term = term_attributes.get("LeaseContractLength", "")
                                    if "1yr" in lease_term:
                                        contract_length = "reserved_1yr"
                                    elif "3yr" in lease_term:
                                        contract_length = "reserved_3yr"
                                    else:
                                        continue  # Skip if contract length is unclear
                                    
                                    # Extract payment option
                                    payment_option = term_attributes.get("PurchaseOption", "")
                                    if "No Upfront" in payment_option:
                                        payment_option = "no_upfront"
                                    elif "Partial Upfront" in payment_option:
                                        payment_option = "partial_upfront"
                                    elif "All Upfront" in payment_option:
                                        payment_option = "all_upfront"
                                    else:
                                        payment_option = "unknown"
                                    
                                    # Create pricing_model that includes payment option (like GCP does)
                                    # This ensures we capture all payment variations
                                    if payment_option == "no_upfront":
                                        full_pricing_model = f"{contract_length}_no_upfront"
                                    elif payment_option == "partial_upfront":
                                        full_pricing_model = f"{contract_length}_partial"
                                    elif payment_option == "all_upfront":
                                        full_pricing_model = f"{contract_length}_all_upfront"
                                    else:
                                        full_pricing_model = contract_length
                                    
                                    # Create unique key including all dimensions
                                    price_key = f"{instance_type}_{region}_{full_pricing_model}"
                                    
                                    # Skip if we've already processed this exact combination
                                    if price_key in seen_prices:
                                        continue
                                    
                                    # Get hourly pricing (skip upfront costs)
                                    hourly_price = None
                                    
                                    for pd_code, pd_data in term_data["priceDimensions"].items():
                                        # Skip upfront fees
                                        description = pd_data.get("description", "").lower()
                                        if "upfront" in description:
                                            continue
                                        
                                        # Look for hourly pricing
                                        if "hrs" in description or "hour" in description or pd_data.get("unit", "") == "Hrs":
                                            price_per_unit = pd_data.get("pricePerUnit", {})
                                            price = float(next(iter(price_per_unit.values()))) if price_per_unit else None
                                            if price and price > 0:
                                                hourly_price = price
                                                break  # Take first valid hourly price
                                    
                                    # Only create record if we found an hourly price
                                    if hourly_price:
                                        seen_prices[price_key] = hourly_price  # Mark as seen
                                        
                                        # Log reserved pricing collection
                                        self.logger.debug(f"Found AWS {full_pricing_model} pricing for {instance_type} "
                                                        f"in {region}: ${hourly_price:.3f}/hr")
                                        
                                        pricing_record = {
                                            "provider": "aws",
                                            "instance_type": instance_type,
                                            "alias": instance_type,
                                            "region": region,
                                            "availability_zone": None,
                                            "pricing_model": full_pricing_model,  # Use combined model like GCP
                                            "contract_length": contract_length,
                                            "payment_option": payment_option,
                                            "price": hourly_price,
                                            "price_type": "total_instance",
                                            "unit": "1 Hour",
                                            "gpu_type": gpu_specs.get("gpu_type"),
                                            "gpu_count": gpu_specs.get("gpu_count"),
                                            "gpu_memory": gpu_specs.get("gpu_memory"),
                                            "vcpu_count": attributes.get("vcpu"),
                                            "ram_gb": self._parse_memory(attributes.get("memory")),
                                            "storage_gb": self._parse_storage(attributes.get("storage")),
                                            "network_performance": attributes.get("networkPerformance"),
                                            "effective_date": None,
                                            "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                                        }
                                        
                                        pricing_data.append(pricing_record)
                                
                except Exception as e:
                    self.logger.warning(f"Failed to get reserved pricing for {instance_type}: {e}")
                    continue
            
            # Log detailed breakdown by pricing model
            model_counts = {}
            for record in pricing_data:
                model = record.get('pricing_model', 'unknown')
                model_counts[model] = model_counts.get(model, 0) + 1
            
            self.logger.info(f"Collected {len(pricing_data)} reserved pricing records: "
                           f"{', '.join(f'{m}: {c}' for m, c in sorted(model_counts.items()))}")
            return pricing_data
            
        except Exception as e:
            self.logger.error(f"Reserved pricing collection failed: {e}")
            return []
    
    def _collect_capacity_blocks_pricing(self) -> List[Dict[str, Any]]:
        """Collect AWS Capacity Blocks pricing by scraping the pricing page"""
        self.logger.info("Collecting AWS Capacity Blocks pricing via web scraper")

        try:
            # Use the web scraper to get real pricing data
            from core.collectors.aws_capacity_blocks_scraper import scrape_aws_capacity_blocks

            pricing_data = scrape_aws_capacity_blocks()

            if len(pricing_data) == 0:
                self.logger.warning("Collected 0 capacity blocks records - expected ~58 records. Scraper may have failed.")
            else:
                self.logger.info(f"Collected {len(pricing_data)} capacity blocks pricing records")
            return pricing_data

        except Exception as e:
            self.logger.error(f"Capacity blocks scraping failed: {e}")
            # Fall back to empty list instead of estimated prices
            return []
    
    def _is_standard_on_demand_pricing(self, attributes: Dict[str, Any]) -> bool:
        """Check if this is standard on-demand pricing (not capacity reservation)"""
        # Exclude capacity reservations and other non-standard pricing
        if attributes.get("capacityStatus") == "Used":
            return False
        if attributes.get("marketoption", "").lower() == "capacityblock":
            return False
        if "capacity" in attributes.get("usagetype", "").lower():
            return False
        if "reservation" in attributes.get("operation", "").lower():
            return False
        return True
    
    def _is_realistic_on_demand_price(self, instance_type: str, price: float) -> bool:
        """Check if the price is realistic for on-demand (not too low)"""
        # Minimum realistic prices for GPU instances (to filter out reservations)
        min_prices = {
            # P6e-GB300 UltraServers - GA Dec 2, 2025
            "u-p6e-gb300x72": 100.0,
            "u-p6e-gb300x36": 50.0,
            # P6e-GB200 UltraServers
            "u-p6e-gb200x72": 100.0,
            "u-p6e-gb200x36": 50.0,
            "p6e-gb200.36xlarge": 15.0,
            # P6 instances (B200, B300)
            "p6-b200.48xlarge": 30.0,
            "p6-b300.48xlarge": 35.0,
            # P5 instances
            "p5.4xlarge": 5.0,
            "p5.48xlarge": 40.0,
            "p5e.48xlarge": 45.0,
            "p5en.48xlarge": 50.0,
            # P4 instances
            "p4d.24xlarge": 20.0,
            "p4de.24xlarge": 25.0,
            "p3dn.24xlarge": 15.0,
            # G6e instances (L40S)
            "g6e.xlarge": 0.8,
            "g6e.2xlarge": 1.0,
            "g6e.4xlarge": 1.5,
            "g6e.8xlarge": 2.5,
            "g6e.12xlarge": 5.0,
            "g6e.16xlarge": 3.5,
            "g6e.24xlarge": 7.0,
            "g6e.48xlarge": 14.0,
            # G6 instances (L4)
            "g6.xlarge": 0.5,
            "g6.2xlarge": 0.7,
            "g6.4xlarge": 1.0,
            "g6.8xlarge": 1.5,
            "g6.12xlarge": 3.0,
            "g6.16xlarge": 2.5,
            "g6.24xlarge": 5.0,
            "g6.48xlarge": 10.0,
            # G5 instances (A10G)
            "g5.xlarge": 0.8,
            "g5.2xlarge": 1.0,
            "g5.4xlarge": 1.5,
            "g5.8xlarge": 2.0,
            "g5.12xlarge": 4.0,
            "g5.16xlarge": 3.0,
            "g5.24xlarge": 6.0,
            "g5.48xlarge": 12.0,
            # G4dn instances (T4)
            "g4dn.xlarge": 0.4,
            "g4dn.2xlarge": 0.6,
            "g4dn.4xlarge": 0.8,
            "g4dn.8xlarge": 1.2,
            "g4dn.12xlarge": 2.5,
            "g4dn.16xlarge": 2.0,
            "g4dn.metal": 5.0,
            # Trainium instances
            "trn1.2xlarge": 1.0,
            "trn1.32xlarge": 15.0,
            "trn1n.32xlarge": 18.0,
            "trn2.48xlarge": 25.0,
            "trn2u.48xlarge": 30.0,
            # Trn3 UltraServers - GA Dec 2, 2025
            "trn3.48xlarge": 35.0,
            "trn3n.48xlarge": 40.0,
            "trn3u.48xlarge": 45.0,
            # GR6 instances (L4 with high memory ratio)
            "gr6.4xlarge": 0.5,
            "gr6.8xlarge": 0.8,
            # G7e instances (RTX PRO 6000 Blackwell) - thresholds based on actual pricing
            "g7e.2xlarge": 2.0,
            "g7e.4xlarge": 3.0,
            "g7e.8xlarge": 4.0,
            "g7e.12xlarge": 10.0,
            "g7e.24xlarge": 12.0,
            "g7e.48xlarge": 25.0,
            # Inferentia instances
            "inf2.xlarge": 0.5,
            "inf2.8xlarge": 2.0,
            "inf2.24xlarge": 5.0,
            "inf2.48xlarge": 10.0,
        }
        
        min_price = min_prices.get(instance_type, 0.3)
        return price >= min_price
    
    def _parse_memory(self, memory_str: str) -> float:
        """Parse memory string to GB value"""
        if not memory_str:
            return None
        try:
            # Remove 'GiB' or 'GB' and convert to float
            memory_str = memory_str.replace(' GiB', '').replace(' GB', '').replace(',', '')
            return float(memory_str)
        except:
            return None
    
    def _parse_storage(self, storage_str: str) -> float:
        """Parse storage string to GB value"""
        if not storage_str or storage_str.lower() == 'ebs only':
            return None
        try:
            # Parse various storage formats
            if 'x' in storage_str and 'nvme' in storage_str.lower():
                # Format like "2 x 1900 NVMe SSD"
                parts = storage_str.split('x')
                count = int(parts[0].strip())
                size = int(''.join(filter(str.isdigit, parts[1])))
                return count * size
            else:
                # Simple format like "1900 GB"
                return float(''.join(filter(str.isdigit, storage_str)))
        except:
            return None

def collect_aws_pricing() -> List[Dict[str, Any]]:
    """Main entry point for AWS pricing collection"""
    collector = AWSPricingCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_aws_pricing()
    print(f"Collected {len(pricing_data)} AWS pricing records")
    
    # Show summary by pricing model
    from collections import Counter
    pricing_models = Counter(record['pricing_model'] for record in pricing_data)
    print("\nPricing by model:")
    for model, count in pricing_models.items():
        print(f"  {model}: {count}")
    
    # Show on-demand GPU instances found
    on_demand_gpus = set()
    for record in pricing_data:
        if record['pricing_model'] == 'on_demand' and record.get('gpu_type'):
            on_demand_gpus.add((record['instance_type'], record['gpu_type']))
    
    print(f"\nOn-demand GPU instances found: {len(on_demand_gpus)}")
    for instance, gpu in sorted(on_demand_gpus):
        print(f"  {instance} ({gpu})")