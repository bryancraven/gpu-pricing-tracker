import logging

import pytest
from bs4 import BeautifulSoup

from core.collectors.sesterce_collector import SesterceCollector


def _soup(fragment: str) -> BeautifulSoup:
    """Utility to build BeautifulSoup instances for collector internals."""
    return BeautifulSoup(fragment, "html.parser")


def test_text_parser_skips_decimal_false_positive(caplog):
    fragment = "<div>B2004.79$/h192GB$0.17</div>"
    collector = SesterceCollector()

    with caplog.at_level(logging.WARNING):
        records = collector._parse_text_content(_soup(fragment))  # noqa: SLF001 (targeting Sesterce internals)

    assert records == []
    # Ensure we do not emit the suspiciously low price warning for the fabricated 17¢ value
    assert "suspiciously low" not in " ".join(caplog.messages)


def test_text_parser_accepts_continue_block():
    fragment = "<div>B2008xContinue$38.28</div>"
    collector = SesterceCollector()

    records = collector._parse_text_content(_soup(fragment))  # noqa: SLF001

    assert len(records) == 1
    record = records[0]
    assert record["instance_type"] == "b200-8x"
    assert record["price"] == 38.28
    assert record["gpu_count"] == 8


@pytest.mark.parametrize("raw_count", [1, 8, 9, 10, 16])
def test_extract_gpu_info_accepts_high_gpu_count(raw_count):
    text = f"Sesterce B200 {raw_count}x cluster"
    collector = SesterceCollector()

    gpu_type, gpu_count = collector._extract_gpu_info(text)

    assert gpu_type == "B200"
    assert gpu_count == raw_count
