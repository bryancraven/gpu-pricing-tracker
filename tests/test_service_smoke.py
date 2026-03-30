import importlib
import shutil
import sys
from pathlib import Path


REPO_PARENT = Path(__file__).resolve().parents[1]
SERVICES_DIR = REPO_PARENT / "services"

for path in (REPO_PARENT, SERVICES_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


def _stage_runtime_home(tmp_path):
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_PARENT / "config" / "database_schema.sql", tmp_path / "config" / "database_schema.sql")


def _reload_service_modules(monkeypatch, tmp_path):
    _stage_runtime_home(tmp_path)
    monkeypatch.setenv("PRICE_TRACKER_HOME", str(tmp_path))
    monkeypatch.setenv("PRICE_TRACKER_ROOT", str(REPO_PARENT))

    if "config.pricing_config" in sys.modules:
        importlib.reload(sys.modules["config.pricing_config"])

    for module_name in ("api_server", "web_dashboard"):
        sys.modules.pop(module_name, None)

    api_server = importlib.import_module("api_server")
    web_dashboard = importlib.import_module("web_dashboard")
    return api_server, web_dashboard


def test_api_server_health_endpoint(monkeypatch, tmp_path):
    api_server, _ = _reload_service_modules(monkeypatch, tmp_path)

    server = api_server.APIServer()
    client = server.app.test_client()

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "healthy"
    assert payload["service"] == "gpu-pricing-tracker-api"


def test_dashboard_summary_endpoint(monkeypatch, tmp_path):
    _, web_dashboard = _reload_service_modules(monkeypatch, tmp_path)

    dashboard = web_dashboard.DashboardService()
    client = dashboard.app.test_client()

    response = client.get("/api/summary")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["total_records"] == 0
    assert payload["active_providers"] == 0
