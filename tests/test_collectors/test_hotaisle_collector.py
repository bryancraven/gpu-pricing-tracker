from core.collectors.hotaisle_collector import HotAisleCollector


def test_extract_per_gpu_prices_handles_forward_and_reverse_matches():
    markdown = """
    ## Pricing
    MI300X clusters start at $1.99 per GPU hour for flexible deployment.
    Premium MI355X configurations available at $2.49/GPU/hr for enterprise workloads.
    """
    collector = HotAisleCollector()
    price_map = collector._extract_per_gpu_prices_from_markdown(markdown)  # noqa: SLF001

    assert price_map["MI300X"] == 1.99
    assert price_map["MI355X"] == 2.49
    assert "GLOBAL" not in price_map


def test_extract_per_gpu_prices_falls_back_to_global_price():
    markdown = """
    Pricing:
    - $1.89 per GPU-hour across all MI300X clusters.
    """
    collector = HotAisleCollector()
    price_map = collector._extract_per_gpu_prices_from_markdown(markdown)  # noqa: SLF001

    assert price_map["GLOBAL"] == 1.89
