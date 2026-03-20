# GPU Pricing Tracker

Automated cloud GPU pricing tracker that collects pricing data from 36+ cloud providers daily, stores it in SQLite, generates market reports, and emails daily/weekly summaries.

## Features

- **36+ cloud providers** monitored daily with automated collection
- **SQLite storage** with normalized pricing views for consistent per-GPU comparisons
- **Market reports**: daily summaries, weekly reports, month-over-month comparisons
- **REST API** for querying pricing data programmatically
- **Web dashboard** for real-time visualization
- **Alert system** for price changes, new instances, and arbitrage opportunities
- **Data validation** with 3-tier trust model (T1 CSPs, T2 Established, T3 New/Volatile)

## Supported Providers

### Tier 1 - Major Cloud Providers (API-based)
AWS, Azure, GCP, Oracle Cloud (OCI)

### Tier 2 - GPU Cloud Providers
Lambda Labs, CoreWeave, RunPod, Paperspace, Vast.ai, Verda, SF Compute, Nebius, Prime Intellect

### Tier 3 - Specialized & Emerging Providers
Vultr, DigitalOcean, Crusoe Cloud, Scaleway, OVH Cloud, Cirrascale, HotAisle, Baseten, Seeweb, ionstream.ai, Fluidstack, Modal, Hyperbolic, Genesis Cloud, VoltagePark, JarvisLabs, Oblivus, CUDO Compute, IBM Cloud, Hyperstack, TensorWave, Global Scale, SharonAI, Sesterce, Together AI, Enverge, Arkane Cloud

## Quick Start

### 1. Clone and install

```bash
git clone https://github.com/your-org/gpu-pricing-tracker.git
cd gpu-pricing-tracker
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env with your credentials
```

### 3. Initialize database

```bash
python scripts/init_db.py
```

### 4. Run a collection

```bash
python services/price_monitor.py collect
```

### 5. Start the API server

```bash
python services/api_server.py
# API available at http://localhost:8081
```

### 6. Start the dashboard

```bash
python dashboard.py
# Dashboard available at http://localhost:8080
```

## Docker

```bash
cp .env.example .env
# Edit .env with your credentials

docker-compose up -d
```

This starts three services:
- **collector**: runs daily price collection at 6:00 AM
- **api**: REST API on port 8081
- **dashboard**: web dashboard on port 8080

## Architecture

```
gpu-pricing-tracker/
├── services/
│   ├── price_monitor.py      # Main collection service (daily at 6 AM)
│   ├── api_server.py         # REST API (port 8081)
│   ├── web_dashboard.py      # Web dashboard (port 8080)
│   └── email_processor.py    # Email alert processing
├── core/
│   ├── collectors/           # 36+ provider collectors
│   │   ├── base_collector.py # Base class for all collectors
│   │   ├── aws_collector.py
│   │   ├── azure_collector.py
│   │   └── ...
│   ├── processors/
│   │   ├── alert_manager.py      # Price change & new instance alerts
│   │   ├── daily_summary_v3.py   # Daily email reports
│   │   └── proactive_alerts.py   # Health monitoring alerts
│   ├── utils/
│   │   ├── gpu_normalizer.py     # GPU type normalization
│   │   └── normalization.py      # Data normalization
│   └── database.py              # SQLite database interface
├── config/
│   ├── pricing_config.py    # Centralized configuration
│   ├── database_schema.sql  # Database schema
│   ├── collector_status.py  # Collector enable/disable registry
│   ├── provider_registry.py # Provider metadata
│   └── provider_tiers.py    # 3-tier validation config
├── scripts/                 # Operational scripts
├── weekly_market_report/    # Weekly report generation
├── templates/               # HTML templates
├── static/                  # CSS, images, JS
├── tests/                   # Test suite
├── docs/                    # Documentation
└── systemd/                 # Systemd service files
```

## Configuration

All configuration is managed through environment variables (`.env` file):

| Variable | Description | Required |
|----------|-------------|----------|
| `GMAIL_ADDRESS` | Gmail address for SMTP | For email features |
| `GMAIL_APP_PASSWORD` | Gmail app password | For email features |
| `EMAIL_RECIPIENTS` | Comma-separated recipient list | For email features |
| `OPENAI_API_KEY` | OpenAI API key | For AI-powered analysis |
| `TEST_MODE` | Enable test mode (0/1) | No |
| `TEST_EMAIL` | Test mode recipient | No |
| `LOG_DIR` | Log directory path | No (default: ./logs) |
| `DASHBOARD_PORT` | Dashboard port | No (default: 8080) |
| `API_PORT` | API server port | No (default: 8081) |

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/health` | GET | Health check |
| `/api/v1/summary` | GET | System statistics |
| `/api/v1/providers` | GET | Provider statistics |
| `/api/v1/pricing` | GET | Query pricing data (with filters) |
| `/api/v1/best-prices` | GET | Best prices by GPU type |
| `/api/v1/alerts` | GET | Recent alerts |
| `/api/v1/trends/<provider>/<instance>` | GET | Price trends |
| `/api/v1/analyze` | POST | Trigger price analysis |

### Query Parameters for `/api/v1/pricing`

- `provider` - Filter by provider name
- `gpu_type` - Filter by GPU type (e.g., H100, A100, MI300X)
- `region` - Filter by region
- `pricing_model` - Filter by pricing model (on_demand, spot, etc.)
- `min_price` / `max_price` - Price range filter
- `sort_by` - Sort field (default: price_per_gpu_usd)
- `sort_order` - asc or desc
- `limit` / `offset` - Pagination

## Adding a New Collector

1. Create a new file in `core/collectors/` following the naming convention `{provider}_collector.py`
2. Extend `BaseCollector` from `core/collectors/base_collector.py`
3. Implement the `collect_pricing_data()` method
4. Register the collector in `services/price_monitor.py`
5. Add the provider to `config/collector_status.py`

Example:

```python
from core.collectors.base_collector import BaseCollector

class MyProviderCollector(BaseCollector):
    def __init__(self):
        super().__init__(provider_name='myprovider')

    def collect_pricing_data(self):
        # Fetch and return pricing records
        return [
            {
                'provider': 'myprovider',
                'instance_type': 'gpu-large',
                'region': 'us-east-1',
                'pricing_model': 'on_demand',
                'price': 3.50,
                'currency': 'USD',
                'gpu_type': 'H100',
                'gpu_count': 8,
                'price_type': 'total_instance',
                'snapshot_date': '2026-01-15',
            }
        ]
```

## Testing

```bash
# Run all tests
make test

# Run unit tests only
make test-unit

# Run with coverage report
make coverage

# Run fast tests (skip slow)
make test-fast
```

## Reports

```bash
# Send daily comprehensive report
python scripts/send_comprehensive_daily_report.py

# Send weekly market report
python weekly_market_report/send_weekly_market_report.py

# Generate month-over-month comparison
python scripts/send_gpu_market_mom_report.py

# Run health check
python scripts/health_check_simple.py
```

## Database

The pricing database uses SQLite with WAL mode for concurrent access. Key tables:

- `pricing_history` - All price data points
- `price_alerts` - Triggered alerts
- `providers` - Provider registry
- `instance_catalog` - Discovered instance types
- `system_metadata` - Service state tracking
- `market_opportunities` - Arbitrage and optimization opportunities

A `normalized_pricing` view provides standardized USD pricing with per-GPU/total calculations.

## License

MIT License - see [LICENSE](LICENSE) for details.
