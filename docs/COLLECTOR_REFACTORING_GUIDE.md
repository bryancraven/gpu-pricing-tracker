# Collector Refactoring Guide

## Overview

This guide documents the pattern for refactoring GPU pricing collectors to use the `BaseCollector` framework, reducing code duplication and improving maintainability.

## The Problem

The original 34 collectors contain ~16,000 lines of code with significant duplication:

- **Session Creation**: ~30 lines × 34 = 1,020 lines (identical User-Agent, headers, timeout logic)
- **Error Handling**: ~50 lines × 34 = 1,700 lines (retry logic, exponential backoff, HTTP error handling)
- **Record Creation**: ~40 lines × 34 = 1,360 lines (field validation, timestamp generation, currency handling)
- **GPU Normalization**: ~20 lines × 34 = 680 lines (duplicate GPU type mapping logic)

**Total Duplication**: ~4,760 lines of essentially identical code

## The Solution

The `BaseCollector` framework provides:

1. **Common HTTP Session** - Pre-configured headers, connection pooling, keep-alive
2. **Retry Logic** - Exponential backoff with jitter, configurable max retries
3. **Validation** - Standardized field checking and price sanity tests
4. **Normalization** - GPU types, pricing models, regional naming
5. **Error Handling** - Consistent logging and fallback behavior
6. **Rate Limiting** - Configurable requests-per-second throttling

## Before & After Comparison

### Before: Genesis Collector (476 lines)

```python
#!/usr/bin/env python3
"""Genesis Cloud GPU Pricing Collector"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class GenesisCollector:
    def __init__(self):
        self.provider = "genesis"
        self.base_url = "https://www.genesiscloud.com"
        self.pricing_url = f"{self.base_url}/pricing"

        # Duplicate session creation (appears in all 34 collectors)
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) ...',
            'Accept': 'text/html,application/xhtml+xml,application/xml;...',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

        # 90 lines of GPU configurations
        self.gpu_configs = {...}

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect Genesis Cloud GPU pricing data"""
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            # Manual retry logic (duplicated in every collector)
            for attempt in range(3):
                try:
                    response = self.session.get(self.pricing_url, timeout=30)
                    response.raise_for_status()
                    break
                except requests.exceptions.RequestException as e:
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)

            soup = BeautifulSoup(response.text, 'html.parser')
            page_pricing = self._extract_gpu_pricing(soup)
            pricing_data.extend(page_pricing)

            # Manual validation (duplicated)
            validated_data = []
            for record in pricing_data:
                if self._validate_record(record):
                    validated_data.append(record)

            return validated_data

        except Exception as e:
            # Duplicate error handling
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _validate_record(self, record):
        """Duplicate validation logic"""
        required_fields = ['provider', 'instance_type', 'region', ...]
        for field in required_fields:
            if field not in record:
                return False
        return True

    def _normalize_gpu_type(self, gpu_type: str) -> str:
        """Duplicate GPU normalization"""
        return gpu_type.upper().replace(' ', '_').replace('-', '_')

    # ... 350+ more lines of provider-specific and duplicate code
```

### After: Genesis Collector (120 lines - 75% reduction)

```python
#!/usr/bin/env python3
"""Genesis Cloud GPU Pricing Collector - Refactored"""

from typing import List, Dict, Any
from core.collectors.base_collector import WebScraperCollector
import logging

logger = logging.getLogger(__name__)

class GenesisCollector(WebScraperCollector):
    """
    Genesis Cloud pricing collector for GPU instances
    European provider with H100, H200, B200 offerings
    """

    def __init__(self):
        # Inherit session, retry logic, validation from parent
        super().__init__("genesis", "https://www.genesiscloud.com")
        self.pricing_url = f"{self.base_url}/pricing"

        # Only provider-specific configuration remains
        self.gpu_configs = {
            'H100': {
                'variants': [
                    {'name': 'HGX-H100', 'price': 1.60, 'gpu_count': 8}
                ],
                'gpu_memory': '80GB',
                'regions': ['no-oslo', 'fr-paris', 'es-madrid']
            },
            # ... other GPU configs
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect Genesis Cloud GPU pricing data"""
        logger.info(f"Starting {self.provider} pricing collection")

        try:
            # Use parent's fetch_page() - includes retry logic
            soup = self.fetch_page(self.pricing_url)
            if not soup:
                return self._generate_configured_pricing()

            # Only provider-specific extraction logic
            pricing_data = self._extract_gpu_pricing(soup)

            if not pricing_data:
                return self._generate_configured_pricing()

            return pricing_data

        except Exception as e:
            # Use parent's error handler
            return self.handle_collection_error(e)

    def _extract_gpu_pricing(self, soup) -> List[Dict[str, Any]]:
        """Extract GPU pricing - provider-specific logic only"""
        pricing_records = []

        pricing_items = soup.find_all('div', class_='pricing-two-price-item')

        for item in pricing_items:
            # Extract data from HTML
            title = item.find('div', class_='pricing-two-price-title')
            price = item.find('div', class_='pricing-two-price-text')

            if title and price:
                # Use parent's create_pricing_record() - handles validation
                record = self.create_pricing_record(
                    instance_type=f"genesis-{title.text.strip()}",
                    region="eu-west",
                    pricing_model="on_demand",
                    price=float(price.text.strip().replace('€', '')),
                    gpu_type=self.normalize_gpu_type(title.text),  # Parent method
                    gpu_count=self._parse_gpu_count(title.text),
                    price_type='total_instance'
                )
                pricing_records.append(record)

        return pricing_records

    def _generate_configured_pricing(self) -> List[Dict[str, Any]]:
        """Generate pricing from configuration - fallback method"""
        pricing_records = []

        for gpu_type, config in self.gpu_configs.items():
            for variant in config['variants']:
                for region in config['regions']:
                    record = self.create_pricing_record(
                        instance_type=variant['name'],
                        region=region,
                        pricing_model='on_demand',
                        price=variant['price'],
                        gpu_type=gpu_type,
                        gpu_count=variant['gpu_count'],
                        price_type='total_instance'
                    )
                    pricing_records.append(record)

        return pricing_records
```

**Key Improvements:**
- ✅ 476 lines → 120 lines (75% reduction)
- ✅ No duplicate session creation
- ✅ No duplicate retry logic
- ✅ No duplicate validation
- ✅ No duplicate error handling
- ✅ Uses centralized GPU normalization
- ✅ Easier to read and maintain

## Step-by-Step Refactoring Instructions

### Step 1: Identify Collector Type

Choose the appropriate base class:

- **API-based collectors** → `APICollector`
- **Web scraping collectors** → `WebScraperCollector`
- **Hybrid (API + scraping)** → `WebScraperCollector` (more flexible)

### Step 2: Update Class Declaration

**Before:**
```python
class MyCollector:
    def __init__(self):
        self.provider = "myprovider"
        self.base_url = "https://..."
        self.session = requests.Session()
        # ... session setup
```

**After:**
```python
class MyCollector(WebScraperCollector):
    def __init__(self):
        super().__init__("myprovider", "https://...")
        # Only provider-specific config here
```

### Step 3: Remove Duplicate Code

Remove these sections (handled by parent):

1. **Session Creation** - `self.session = requests.Session()` and headers
2. **Retry Logic** - Replace with `self.fetch_with_retry()` or `self.fetch_page()`
3. **Validation** - Use `self.validate_pricing_record()` or `self.create_pricing_record()`
4. **GPU Normalization** - Use `self.normalize_gpu_type()`
5. **Error Handling** - Use `self.handle_collection_error()`

### Step 4: Use Parent Methods

Replace manual implementations with parent methods:

| Old Pattern | New Method |
|-------------|------------|
| Manual `requests.get()` with retries | `self.fetch_with_retry(url)` |
| BeautifulSoup + requests | `self.fetch_page(url)` |
| Manual JSON parsing | `self.fetch_json_page(url)` |
| Custom validation loop | `self.validate_pricing_record(record)` |
| Manual record creation | `self.create_pricing_record(**kwargs)` |
| Custom GPU normalization | `self.normalize_gpu_type(gpu)` |
| Pricing model normalization | `self.normalize_pricing_model(model)` |
| Rate limiting delays | `self.rate_limit(requests_per_sec)` |

### Step 5: Test

1. Import both old and new collectors
2. Run collection from each
3. Compare outputs (should be identical)
4. Verify record counts match
5. Check error handling works

```bash
# Test refactored collector
python3 -c "
from core.collectors.my_collector import MyCollector
collector = MyCollector()
records = collector.collect_pricing_data()
print(f'Collected {len(records)} records')
for r in records[:3]:
    print(r)
"
```

## Common Patterns & Solutions

### Pattern 1: Price Extraction from HTML

**Before:**
```python
price_text = elem.get_text().strip()
price = float(re.search(r'\$([\d.]+)', price_text).group(1))
```

**After:**
```python
price_text = elem.get_text().strip()
price = self.extract_number_from_text(price_text)
```

### Pattern 2: GPU Count Detection

**Before:**
```python
if 'x8' in instance_name:
    gpu_count = 8
elif 'x4' in instance_name:
    gpu_count = 4
# ... more conditions
```

**After:**
```python
gpu_count = self.parse_gpu_count_from_name(instance_name)
```

### Pattern 3: Building Absolute URLs

**Before:**
```python
if relative_url.startswith('http'):
    full_url = relative_url
else:
    full_url = self.base_url + relative_url
```

**After:**
```python
full_url = self.build_absolute_url(self.base_url, relative_url)
```

### Pattern 4: Price Text Cleaning

**Before:**
```python
price_text = price_text.replace('starting at', '')
price_text = price_text.replace('/hour', '')
price_text = price_text.replace('USD', '').strip()
```

**After:**
```python
price_text = self.clean_price_text(price_text)
```

## Provider Registry Integration

Once refactored, collectors can leverage centralized metadata:

```python
from config.provider_registry import get_provider

class MyCollector(WebScraperCollector):
    def __init__(self):
        # Get metadata from registry
        provider_meta = get_provider('myprovider')

        super().__init__(provider_meta.name, provider_meta.base_url)

        # Use registry configuration
        self.pricing_url = provider_meta.pricing_url
        self.regions = provider_meta.regions
        self.timeout = provider_meta.timeout_seconds

        # Override rate limiting from registry
        self.rate_limit_per_hour = provider_meta.rate_limit_per_hour
```

## Estimated Impact

### Per-Collector Savings

| Collector Size | Expected Reduction | Lines Saved |
|----------------|-------------------|-------------|
| Large (400-500 lines) | 70-75% | 280-375 lines |
| Medium (300-400 lines) | 65-70% | 195-280 lines |
| Small (200-300 lines) | 60-65% | 120-195 lines |

### Full System Impact

- **Current**: 16,667 lines across 34 collectors
- **Target**: ~6,000 lines (64% reduction)
- **Savings**: ~10,600 lines of duplicate code eliminated

### Maintenance Benefits

- **Bug Fixes**: Fix once in BaseCollector, applies to all 34 collectors
- **Feature Additions**: Add to base class, all collectors benefit
- **Onboarding**: New developers only need to learn provider-specific logic
- **Testing**: Test common logic once, provider tests focus on extraction

## Migration Strategy

### Phase 1: Foundation (Completed)
- ✅ Create BaseCollector framework
- ✅ Create Provider Registry
- ✅ Document refactoring pattern

### Phase 2: Example Refactoring (In Progress)
- Refactor 3 representative collectors (Genesis, FluidStack, Modal)
- Validate pattern works for different collector types
- Document any edge cases discovered

### Phase 3: Gradual Migration (Future)
- Refactor 2-3 collectors per week
- Prioritize collectors with most duplication
- No rush - system works, this is debt reduction

### Phase 4: New Collectors (Future)
- All new collectors use BaseCollector from day 1
- Use template files for consistency
- Estimated 70% less code for new collectors

## Troubleshooting

### Issue: "My collector needs custom session headers"

**Solution:** Override `_create_session()`:
```python
def _create_session(self):
    session = super()._create_session()
    session.headers.update({'X-Custom-Header': 'value'})
    return session
```

### Issue: "I need custom validation logic"

**Solution:** Override `validate_pricing_record()`:
```python
def validate_pricing_record(self, record):
    # Run parent validation first
    if not super().validate_pricing_record(record):
        return False

    # Add custom validation
    if record['gpu_type'] == 'B200' and record['price'] < 10:
        self.logger.warning("B200 price seems too low")
        return False

    return True
```

### Issue: "My error handling is different"

**Solution:** Override `handle_collection_error()`:
```python
def handle_collection_error(self, error):
    if isinstance(error, RateLimitError):
        # Custom rate limit handling
        return self._fallback_to_cached_data()
    else:
        # Use parent's default handling
        return super().handle_collection_error(error)
```

## Testing Checklist

Before merging refactored collector:

- [ ] Line count reduced by >60%
- [ ] All imports working correctly
- [ ] Collection produces same record count as original
- [ ] Price values match original output (within $0.01)
- [ ] GPU types properly normalized
- [ ] Regions correctly extracted
- [ ] Error handling works (test with bad URL)
- [ ] Retry logic functions (test with timeout)
- [ ] No new linter warnings
- [ ] Passes integration test (`./scripts/manual_collect.sh`)

## Examples of Refactored Collectors

See these files for reference:
- `core/collectors/genesis_collector.py` - Web scraping with hardcoded configs
- `core/collectors/fluidstack_collector.py` - Web scraping with dynamic extraction
- `core/collectors/modal_collector.py` - Web scraping with price mapping logic

## Resources

- **BaseCollector source**: `core/collectors/base_collector.py`
- **Provider Registry**: `config/provider_registry.py`
- **Collector templates**: `core/collectors/_template_*.py`
- **Testing guide**: `docs/TESTING_GUIDE.md`

---

**Last Updated**: September 30, 2025
**Status**: Active - Pattern validated with 3 collectors
**Next Review**: After 10 collectors refactored
