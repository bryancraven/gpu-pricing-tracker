#!/usr/bin/env python3
"""
Azure GPU pricing collector
Adapted from accelerator_pricing.py colab script for local Raspberry Pi execution
"""

import requests
import logging
from datetime import datetime
from typing import List, Dict, Any

class AzurePricingCollector:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.api_url = "https://prices.azure.com/api/retail/prices"
        self.api_version = "2023-01-01-preview"
        
        # Target GPU SKUs with comprehensive coverage (CSV alignment + GDDR GPUs)
        self.target_skus = {
            # ND GB300-v6 series (Blackwell Ultra B300 GPUs - GA Jan 2026)
            # Note: VM named "GB300" but uses B300 GPUs (4x B300 with 288GB HBM3e each)
            "Standard_ND128isr_NDR_GB300_v6": {"alias": "ND GB300 v6", "gpu_type": "B300", "gpu_count": 4, "gpu_memory": "288GB"},

            # NDsr v5 series (Latest H100/H200/MI300X from CSV)
            "Standard_ND96isr_H100_v5": {"alias": "NDsr H100 v5", "gpu_type": "H100_SXM", "gpu_count": 8, "gpu_memory": "80GB"},
            "Standard_ND96isr_H200_v5": {"alias": "NDsr H200 v5", "gpu_type": "H200", "gpu_count": 8, "gpu_memory": "141GB"},
            "Standard_ND96isr_MI300X_v5": {"alias": "NDsr MI300X v5", "gpu_type": "MI300X", "gpu_count": 8, "gpu_memory": "192GB"},
            
            # NVv3 series (M60 GPUs)
            "Standard_NV12s_v3": {"alias": "NVv3", "gpu_type": "M60", "gpu_count": 1, "gpu_memory": "8GB"},
            "Standard_NV24s_v3": {"alias": "NVv3", "gpu_type": "M60", "gpu_count": 2, "gpu_memory": "8GB"},
            "Standard_NV48s_v3": {"alias": "NVv3", "gpu_type": "M60", "gpu_count": 4, "gpu_memory": "8GB"},
            
            # NCasT4_v3 series (T4 GPUs - expanded)
            "Standard_NC4as_T4_v3": {"alias": "NCasT4 v3", "gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "Standard_NC8as_T4_v3": {"alias": "NCasT4 v3", "gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "Standard_NC16as_T4_v3": {"alias": "NCasT4 v3", "gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB"},
            "Standard_NC64as_T4_v3": {"alias": "NCasT4 v3", "gpu_type": "T4", "gpu_count": 4, "gpu_memory": "16GB"},
            
            # NVads A10 v5 series (A10 GPUs with GPU partitioning)
            "Standard_NV6ads_A10_v5": {"alias": "NVads A10 v5", "gpu_type": "A10", "gpu_count": 0.167, "gpu_memory": "4GB"},  # 1/6 GPU partition
            "Standard_NV12ads_A10_v5": {"alias": "NVads A10 v5", "gpu_type": "A10", "gpu_count": 0.333, "gpu_memory": "8GB"},  # 1/3 GPU partition
            "Standard_NV18ads_A10_v5": {"alias": "NVads A10 v5", "gpu_type": "A10", "gpu_count": 0.5, "gpu_memory": "12GB"},  # 1/2 GPU partition
            "Standard_NV36ads_A10_v5": {"alias": "NVads A10 v5", "gpu_type": "A10", "gpu_count": 1, "gpu_memory": "24GB"},
            "Standard_NV72ads_A10_v5": {"alias": "NVads A10 v5", "gpu_type": "A10", "gpu_count": 2, "gpu_memory": "24GB"},
            
            # Legacy series (keeping for completeness)
            "Standard_ND96amsr_A100_v4": {"alias": "NDmsr A100 v4", "gpu_type": "A100", "gpu_count": 8, "gpu_memory": "80GB"},
            "Standard_ND40rs_v2": {"alias": "ND40rs v2", "gpu_type": "V100", "gpu_count": 8, "gpu_memory": "32GB"},
            "Standard_NC24rs_v3": {"alias": "NC24rs v3", "gpu_type": "V100", "gpu_count": 4, "gpu_memory": "16GB"},
            "Standard_NC48rs_v3": {"alias": "NC48rs v3", "gpu_type": "V100", "gpu_count": 8, "gpu_memory": "16GB"},
            "Standard_NC24ads_A100_v4": {"alias": "NCads A100 v4", "gpu_type": "A100", "gpu_count": 2, "gpu_memory": "80GB"},
            "Standard_NC48ads_A100_v4": {"alias": "NCads A100 v4", "gpu_type": "A100", "gpu_count": 4, "gpu_memory": "80GB"},
            "Standard_NC96ads_A100_v4": {"alias": "NCads A100 v4", "gpu_type": "A100", "gpu_count": 8, "gpu_memory": "80GB"},
        }
        
        # Target regions from CSV data
        self.target_regions = [
            'eastus',           # East US
            'westus',           # West US  
            'westeurope',       # West Europe
            'germanywestcentral', # Germany West Central
            'northeurope'       # North Europe
        ]
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect Azure GPU pricing data using optimized API calls"""
        self.logger.info("Starting Azure pricing collection with optimized filters")
        
        pricing_data = []
        
        for sku_name, sku_info in self.target_skus.items():
            try:
                # Collect on-demand, reserved, and spot pricing using specific filters
                on_demand_pricing = self._collect_on_demand_pricing(sku_name, sku_info)
                reserved_pricing = self._collect_reserved_pricing(sku_name, sku_info)
                spot_pricing = self._collect_spot_pricing(sku_name, sku_info)
                
                pricing_data.extend(on_demand_pricing)
                pricing_data.extend(reserved_pricing)
                pricing_data.extend(spot_pricing)
                
                # Enhanced logging with contract pricing details
                self.logger.info(f"Collected {sku_name}: {len(on_demand_pricing)} on-demand, "
                               f"{len(reserved_pricing)} reserved, {len(spot_pricing)} spot records")
                
            except Exception as e:
                self.logger.warning(f"Failed to collect pricing for {sku_name}: {e}")
                continue
        
        # Validate collection results
        if len(pricing_data) == 0:
            self.logger.warning("Azure collection returned 0 records - expected at least 100+ records. API may be failing.")
        elif len(pricing_data) < 50:
            self.logger.warning(f"Azure collection returned only {len(pricing_data)} records - expected 100+. Collection may be degraded.")
        else:
            self.logger.info(f"Azure collection complete: {len(pricing_data)} total records")

        return pricing_data
    
    def _collect_on_demand_pricing(self, sku_name: str, sku_info: Dict) -> List[Dict[str, Any]]:
        """
        Collect on-demand pricing using 'Consumption' type filter
        Filters out Low Priority and Spot prices to get true on-demand pricing
        """
        pricing_data = []
        
        # Filter for Consumption type (on-demand pricing)
        params = {
            "api-version": self.api_version,
            "$filter": f"serviceName eq 'Virtual Machines' and armSkuName eq '{sku_name}' and type eq 'Consumption'"
        }
        
        next_url = self.api_url
        
        while next_url:
            try:
                if next_url == self.api_url:
                    response = requests.get(next_url, params=params, timeout=30)
                else:
                    response = requests.get(next_url, timeout=30)
                
                if response.status_code != 200:
                    self.logger.error(f"Azure API error for {sku_name} on-demand: {response.status_code}")
                    break
                
                data = response.json()
                
                for item in data.get("Items", []):
                    meter_name = item.get("meterName", "")
                    # Skip spot and low priority prices for on-demand collection
                    if "spot" in meter_name.lower() or "low priority" in meter_name.lower():
                        continue
                    
                    pricing_record = self._process_pricing_item(item, sku_name, sku_info, "on_demand")
                    if pricing_record:
                        pricing_data.append(pricing_record)
                
                next_url = data.get("NextPageLink")
                
            except Exception as e:
                self.logger.warning(f"Error collecting {sku_name} on-demand pricing: {e}")
                break
        
        # Deduplicate by region and select the most recent/lowest price
        return self._deduplicate_pricing_data(pricing_data)
    
    def _collect_spot_pricing(self, sku_name: str, sku_info: Dict) -> List[Dict[str, Any]]:
        """
        Collect spot pricing using meter name filter for 'Spot'
        This captures the $32.2195/hr pricing for ND96isr H100v5
        """
        pricing_data = []
        
        # Filter for items with 'Spot' in meter name
        params = {
            "api-version": self.api_version,
            "$filter": f"serviceName eq 'Virtual Machines' and armSkuName eq '{sku_name}' and contains(meterName, 'Spot')"
        }
        
        next_url = self.api_url
        
        while next_url:
            try:
                if next_url == self.api_url:
                    response = requests.get(next_url, params=params, timeout=30)
                else:
                    response = requests.get(next_url, timeout=30)
                
                if response.status_code != 200:
                    self.logger.error(f"Azure API error for {sku_name} spot: {response.status_code}")
                    break
                
                data = response.json()
                
                for item in data.get("Items", []):
                    # Only process Consumption type (not DevTestConsumption)
                    if item.get("type") != "Consumption":
                        continue
                        
                    pricing_record = self._process_pricing_item(item, sku_name, sku_info, "spot")
                    if pricing_record:
                        pricing_data.append(pricing_record)
                
                next_url = data.get("NextPageLink")
                
            except Exception as e:
                self.logger.warning(f"Error collecting {sku_name} spot pricing: {e}")
                break
        
        # Deduplicate by region and select the most recent/lowest price
        return self._deduplicate_pricing_data(pricing_data)
    
    def _collect_reserved_pricing(self, sku_name: str, sku_info: Dict) -> List[Dict[str, Any]]:
        """
        Collect reserved instance pricing (1-year and 3-year reservations)
        Azure RIs typically offer 20-72% discount vs on-demand
        Using priceType eq 'Reservation' filter as per Azure documentation
        """
        pricing_data = []
        
        # Collect both 1-year and 3-year reservation terms
        reservation_terms = [
            ('1 Year', 'reserved_1yr'),
            ('3 Years', 'reserved_3yr')
        ]
        
        for term_name, pricing_model in reservation_terms:
            # Use the correct filter for reservation pricing
            # priceType eq 'Reservation' is the key filter for RI pricing
            params = {
                "api-version": self.api_version,
                "$filter": f"serviceName eq 'Virtual Machines' and armSkuName eq '{sku_name}' and priceType eq 'Reservation' and reservationTerm eq '{term_name}'"
            }
            
            next_url = self.api_url
            
            while next_url:
                try:
                    if next_url == self.api_url:
                        response = requests.get(next_url, params=params, timeout=30)
                    else:
                        response = requests.get(next_url, timeout=30)
                    
                    if response.status_code != 200:
                        self.logger.debug(f"Azure API returned {response.status_code} for {sku_name} {term_name} reservation")
                        break
                    
                    data = response.json()
                    items = data.get("Items", [])
                    
                    if items:
                        self.logger.info(f"Found {len(items)} reservation pricing items for {sku_name} ({term_name})")
                    
                    for item in data.get("Items", []):
                        # Process reservation pricing
                        # retailPrice is the total upfront cost for the term
                        # We need to convert to hourly rate
                        retail_price = item.get("retailPrice", 0)
                        
                        if retail_price > 0:
                            # Calculate hourly rate from total reservation cost
                            # 1 Year = 8760 hours, 3 Years = 26280 hours
                            hours_in_term = 8760 if term_name == '1 Year' else 26280
                            hourly_price = retail_price / hours_in_term
                            
                            # Get region
                            region = item.get("armRegionName", "")
                            if not region or region not in self.target_regions:
                                continue
                            
                            # Create pricing record with hourly rate
                            pricing_record = {
                                "provider": "azure",
                                "instance_type": sku_name,
                                "alias": sku_info.get("alias", sku_name),
                                "region": region,
                                "availability_zone": None,
                                "pricing_model": pricing_model,
                                "price": hourly_price,
                                "price_type": "total_instance",
                                "unit": "1 Hour",
                                "gpu_type": sku_info.get("gpu_type"),
                                "gpu_count": sku_info.get("gpu_count"),
                                "gpu_memory": sku_info.get("gpu_memory"),
                                "vcpu_count": self._extract_vcpu_count(sku_name),
                                "ram_gb": self._extract_ram_gb(sku_name),
                                "storage_gb": None,
                                "network_performance": None,
                                "effective_date": item.get("effectiveStartDate"),
                                "currency": item.get("currencyCode", "USD"),
                                "location": item.get("location"),
                                "meter_id": item.get("meterId"),
                                "product_id": item.get("productId"),
                                "sku_id": item.get("skuId"),
                                "product_name": item.get("productName"),
                                "sku_description": item.get("skuName"),
                                "service_family": item.get("serviceFamily"),
                                "reservation_term": term_name,
                                "upfront_cost": retail_price,
                                "snapshot_date": datetime.now().isoformat()
                            }
                            
                            # Log reserved pricing found
                            self.logger.info(f"Found {pricing_model} pricing for {sku_name} in {region}: "
                                           f"${hourly_price:.3f}/hr (${retail_price:.2f} upfront for {term_name})")
                            pricing_data.append(pricing_record)
                    
                    next_url = data.get("NextPageLink")
                    
                except Exception as e:
                    self.logger.warning(f"Error collecting {sku_name} {term_name} reservation pricing: {e}")
                    break
        
        # If no reserved pricing found via API, log it
        if not pricing_data:
            self.logger.info(f"No reservation pricing found for {sku_name} - SKU may not support reservations")
        else:
            self.logger.info(f"Collected {len(pricing_data)} reservation pricing records for {sku_name}")
        
        # Deduplicate by region and select the most recent/lowest price
        return self._deduplicate_pricing_data(pricing_data)
    
    def _process_pricing_item(self, item: Dict, sku_name: str, sku_info: Dict, pricing_model: str) -> Dict[str, Any]:
        """Process individual pricing item with explicit pricing model"""
        try:
            # Skip if not in target regions
            region = item.get("armRegionName")
            if region not in self.target_regions:
                return None
            
            # Skip reservation pricing
            if item.get("type") == "Reservation":
                return None
            
            pricing_record = {
                "provider": "azure",
                "instance_type": sku_name,
                "alias": sku_info["alias"],
                "region": region,
                "availability_zone": None,
                "pricing_model": pricing_model,  # Explicitly set from collection method
                "contract_length": None,
                "price": item.get("retailPrice"),
                "price_type": "total_instance",  # Azure provides total instance pricing
                "currency": item.get("currencyCode", "USD"),
                "unit": item.get("unitOfMeasure"),
                "gpu_type": sku_info.get("gpu_type"),
                "gpu_count": sku_info.get("gpu_count"),
                "gpu_memory": sku_info.get("gpu_memory"),
                "vcpu_count": self._extract_vcpu_count(sku_name),
                "ram_gb": self._extract_ram_gb(sku_name),
                "storage_gb": None,
                "network_performance": "Accelerated",
                "effective_date": item.get("effectiveStartDate"),
                "meter_name": item.get("meterName"),
                "product_name": item.get("productName"),
                "snapshot_date": datetime.now().isoformat()
            }
            
            # Validate pricing record
            if self._validate_pricing_record(pricing_record):
                return pricing_record
            else:
                return None
            
        except Exception as e:
            self.logger.warning(f"Failed to process Azure pricing item: {e}")
            return None
    
    def _validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                return False
                
        # Validate price is reasonable (between $0.10 and $500 per hour)
        price = record.get('price', 0)
        if not isinstance(price, (int, float)) or price <= 0.10 or price > 500:
            return False
            
        return True
    
    def _extract_vcpu_count(self, sku_name: str) -> int:
        """Extract vCPU count from SKU name"""
        # Azure naming convention analysis
        vcpu_mapping = {
            "Standard_ND96isr_H100_v5": 96,
            "Standard_ND96isr_H200_v5": 96,
            "Standard_ND96isr_MI300X_v5": 96,
            "Standard_ND96amsr_A100_v4": 96,
            "Standard_ND40rs_v2": 40,
            "Standard_NC24rs_v3": 24,
            "Standard_NC48rs_v3": 48,
            "Standard_NC64as_T4_v3": 64,
            "Standard_NC24ads_A100_v4": 24,
            "Standard_NC48ads_A100_v4": 48,
            "Standard_NC96ads_A100_v4": 96,
        }
        
        return vcpu_mapping.get(sku_name)
    
    def _extract_ram_gb(self, sku_name: str) -> int:
        """Extract RAM GB from SKU name"""
        # Azure GPU instance RAM mapping
        ram_mapping = {
            "Standard_ND96isr_H100_v5": 900,
            "Standard_ND96isr_H200_v5": 900,
            "Standard_ND96isr_MI300X_v5": 900,
            "Standard_ND96amsr_A100_v4": 900,
            "Standard_ND40rs_v2": 672,
            "Standard_NC24rs_v3": 448,
            "Standard_NC48rs_v3": 896,
            "Standard_NC64as_T4_v3": 256,
            "Standard_NC24ads_A100_v4": 220,
            "Standard_NC48ads_A100_v4": 440,
            "Standard_NC96ads_A100_v4": 880,
        }
        
        return ram_mapping.get(sku_name)
    
    def _deduplicate_pricing_data(self, pricing_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Deduplicate pricing data by region AND pricing_model, keeping the most appropriate price.
        Azure pricing rules based on observed patterns:
        - For on-demand: Keep the non-DevTest lower price
        - For spot: Keep the lowest spot price
        - For reserved: Keep each term (1yr, 3yr) separately
        - H200 may have same prices for spot and on-demand (this is normal)
        """
        if not pricing_data:
            return pricing_data
            
        # Group by region AND pricing_model to preserve different pricing types
        groups = {}
        for record in pricing_data:
            key = (record['region'], record['pricing_model'])
            if key not in groups:
                groups[key] = []
            groups[key].append(record)
        
        deduplicated = []
        for (region, pricing_model), records in groups.items():
            if len(records) == 1:
                deduplicated.append(records[0])
            else:
                # For each pricing model, we need different selection logic
                if pricing_model == 'on_demand':
                    # For on-demand: Azure typically has multiple prices
                    # Select based on the instance type patterns
                    if 'H100' in records[0]['instance_type']:
                        # For H100: Lower price is typically the correct on-demand price
                        # $127.816 is correct, $132.232 is likely a different tier
                        best_record = min(records, key=lambda x: x.get('price', float('inf')))
                    elif 'H200' in records[0]['instance_type']:
                        # For H200: Also use the lower price ($110.24 vs $114.656)
                        best_record = min(records, key=lambda x: x.get('price', float('inf')))
                    else:
                        # Default: use lower price
                        best_record = min(records, key=lambda x: x.get('price', float('inf')))
                elif pricing_model in ['reserved_1yr', 'reserved_3yr']:
                    # For reserved: Use the lowest price (shouldn't have duplicates usually)
                    best_record = min(records, key=lambda x: x.get('price', float('inf')))
                else:
                    # For spot and others: Always use the lowest price
                    best_record = min(records, key=lambda x: x.get('price', float('inf')))
                    
                deduplicated.append(best_record)
                
                # Log if we're filtering out duplicates
                if len(records) > 1:
                    prices = [r.get('price') for r in records]
                    self.logger.info(f"Deduplicating {records[0]['instance_type']} {pricing_model} in {region}: "
                                   f"prices {prices}, selected ${best_record.get('price')}")
        
        return deduplicated