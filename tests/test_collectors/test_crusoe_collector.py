import pytest
from bs4 import BeautifulSoup

from core.collectors.crusoe_collector import CrusoeCollector


def _soup(fragment: str) -> BeautifulSoup:
    return BeautifulSoup(fragment, "html.parser")


def test_flexible_layout_parser_handles_card_markup():
    html = """
    <section class="pricing-card">
        <h3>NVIDIA H100 SXM</h3>
        <p>On-demand $3.90 / GPU / hr</p>
        <p>Reserved 1 year $2.93 / GPU / hr</p>
        <p>Spot $0.95 / GPU / hr</p>
    </section>
    """
    collector = CrusoeCollector()
    records = collector._parse_flexible_layout(_soup(html))  # noqa: SLF001

    assert len(records) == 3
    models = {record["pricing_model"] for record in records}
    assert models == {"on_demand", "reserved", "spot"}

    reserved_record = next(record for record in records if record["pricing_model"] == "reserved")
    assert reserved_record["contract_length"] == "1yr"
    assert reserved_record["price"] == pytest.approx(2.93 * reserved_record["gpu_count"])
