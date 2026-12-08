"""Stock 6-horizon asset research plugin package (IT209-13)."""

from app.services.asset_research.plugins.stock.plugin import StockAssetResearchPlugin
from app.services.asset_research.plugins.stock.quality import check_stock_quality

__all__ = ["StockAssetResearchPlugin", "check_stock_quality"]
