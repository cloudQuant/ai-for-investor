"""Contract tests for the 7-asset multi-asset research plugin registry."""

from app.services.asset_research.registry import DEFAULT_ASSET_RESEARCH_REGISTRY


def test_default_registry_exposes_all_seven_asset_plugins() -> None:
    """All 7 Iteration 209 asset classes have concrete, independently addressable plugins."""
    expected = (
        "stock",
        "bond",
        "fund",
        "futures",
        "option",
        "fx",
        "crypto",
    )
    assert DEFAULT_ASSET_RESEARCH_REGISTRY.asset_types == expected
    assert (
        tuple(plugin.asset_type for plugin in DEFAULT_ASSET_RESEARCH_REGISTRY.plugins()) == expected
    )
