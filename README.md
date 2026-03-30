# GPU Pricing Tracker

Automated cloud GPU pricing tracker that collects pricing data from 36+ cloud providers daily, stores it in SQLite, generates market reports, and emails daily/weekly summaries.

Originally developed to run natively on a Raspberry Pi, this OSS version is being generalized and security-hardened for broader deployment in non-RPi environments.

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

## Architecture

```
core/collectors/            # One Python file per provider
    base_collector.py       # Abstract base: collect_pricing_data() method
    aws_collector.py        # API-based (Tier 1)
    runpod_collector.py     # Web scraping (Tier 3)
    ...

services/
    price_monitor.py        # Orchestrates all collectors; runs on a schedule
    api_server.py           # REST API (Flask, port 8081)
    web_dashboard.py        # Web dashboard (Flask, port 8080)
    email_processor.py      # Alert email processing

config/
    pricing_config.py       # Centralized config; all paths derived from PRICE_TRACKER_HOME
    database_schema.sql     # SQLite DDL
    collector_status.py     # Enable/disable registry per provider
    provider_registry.py    # Provider metadata (display name, tier, URL)
    provider_tiers.py       # 3-tier trust model settings

core/database.py            # SQLite WAL interface; normalized_pricing view
```

All three services share the same SQLite database. Run `price_monitor.py` first to populate data, then start `api_server.py` and `web_dashboard.py`.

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
# Creates data/pricing.db from config/database_schema.sql
```

### 4. Run a collection

```bash
python services/price_monitor.py collect
# Runs all enabled collectors and writes results to data/pricing.db
```

### 5. Start the API server

```bash
python services/api_server.py
# API available at http://localhost:8081
```

### 6. Start the dashboard

```bash
python services/web_dashboard.py
# Dashboard available at http://localhost:8080
```

The root `dashboard.py` file is a legacy Raspberry Pi CLI monitor and is not the web dashboard service.

### 7. Verify setup

```bash
curl http://localhost:8081/api/v1/health
# Should return {"status": "healthy", ...}

curl http://localhost:8081/api/v1/summary
# Should return provider counts and latest collection timestamp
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

The database is initialized automatically in Docker on first run.
The dashboard container uses `services/web_dashboard.py`; the root `dashboard.py` is not part of the web deployment path.

## Configuration

All configuration is managed through environment variables (`.env` file):

| Variable | Required | Default | Description |
|---|---|---|---|
| `GMAIL_ADDRESS` | For email | — | Gmail address for SMTP |
| `GMAIL_APP_PASSWORD` | For email | — | Gmail App Password |
| `EMAIL_RECIPIENTS` | For email | — | Comma-separated recipient list |
| `OPENAI_API_KEY` | No | — | OpenAI API key for AI-powered analysis |
| `TEST_MODE` | No | `0` | Set to `1` for test mode |
| `TEST_EMAIL` | No | — | Test mode email recipient |
| `LOG_DIR` | No | `./logs` | Log directory path |
| `PRICE_TRACKER_HOME` | No | Auto-detected | Absolute path to repo root; set this if running services from outside the repo |
| `API_HOST` | No | `0.0.0.0` | API server bind host |
| `API_PORT` | No | `8081` | API server port |
| `DASHBOARD_HOST` | No | `0.0.0.0` | Dashboard bind host |
| `DASHBOARD_PORT` | No | `8080` | Dashboard port |

### PRICE_TRACKER_HOME

All internal paths (database, logs, config files) are derived from `PRICE_TRACKER_HOME`. By default, it is detected automatically as the repo root (parent of `config/`). Set this explicitly if you:
- Run services from a directory other than the repo root
- Deploy with Docker and need to override the path
- Have the repo mounted at a non-standard location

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

1. Create `core/collectors/{provider}_collector.py` — use `_template_api.py` or `_template_web_scraper.py` as a starting point
2. Extend `BaseCollector` from `core/collectors/base_collector.py` and implement `collect_pricing_data()`
3. Register in `services/price_monitor.py` (import and add to collector list)
4. Add to `config/collector_status.py` (enable/disable toggle)
5. Add metadata to `config/provider_registry.py` (display name, tier, URL)

```python
from core.collectors.base_collector import BaseCollector

class MyProviderCollector(BaseCollector):
    def __init__(self):
        super().__init__(provider_name='myprovider')

    def collect_pricing_data(self):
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

- `pricing_history` — All price data points with timestamps
- `price_alerts` — Triggered alerts
- `providers` — Provider registry
- `instance_catalog` — Discovered instance types
- `system_metadata` — Service state tracking
- `market_opportunities` — Arbitrage and optimization opportunities

The `normalized_pricing` view provides standardized USD pricing with per-GPU and total-instance calculations across all providers for consistent comparisons.

## Deployment (Systemd)

Use the installer script to render the systemd units with your actual repo path, service user, venv, and env-file location:

```bash
chmod +x install_systemd.sh
sudo RUN_AS_USER=gpu-tracker INSTALL_DIR=/path/to/gpu-pricing-tracker ./install_systemd.sh
```

Keep `GPU_PRICING_DEBUG` unset in production and place the API/dashboard behind your internal network controls or reverse proxy rather than exposing Flask dev-mode defaults directly.

## Troubleshooting

**`data/pricing.db` not found when starting services**
Run `python scripts/init_db.py` from the repo root first. The service does not auto-create the database on first run in standalone mode (Docker does auto-init).

**Database creates `gpu_pricing.db` instead of `pricing.db`**
This was a bug fixed in this release. If you have an existing `gpu_pricing.db`, rename it: `mv data/gpu_pricing.db data/pricing.db`.

**`PRICE_TRACKER_HOME` not found / paths resolve to wrong location**
Set `PRICE_TRACKER_HOME=/absolute/path/to/repo` in your `.env` file. This is needed when running services with a working directory different from the repo root.

**A collector fails and stops the entire collection run**
Individual collector failures are caught and logged — they should not abort the full run. If you see a full abort, check logs for import errors. Ensure all collector files in `core/collectors/` follow the naming convention `{provider}_collector.py` and extend `BaseCollector`.

**API and dashboard return no data after first collection**
Verify the collection run completed without errors: `python scripts/health_check_simple.py`. Check that all three services are pointing to the same `pricing.db` file (especially in Docker where volume mounts matter).

**Email reports not sending**
Verify `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, and `EMAIL_RECIPIENTS` are all set. Confirm port 587 is not blocked by a firewall. Use `TEST_MODE=1` and `TEST_EMAIL=your@email.com` to send a test report to a single address.

## License

MIT License - see [LICENSE](LICENSE) for details.
