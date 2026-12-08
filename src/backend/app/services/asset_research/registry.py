"""Default registry for all 7 independently governed 6-horizon asset research plugins."""

from app.services.asset_research.plugins.bond.plugin import BondAssetResearchPlugin
from app.services.asset_research.plugins.crypto.plugin import CryptoAssetResearchPlugin
from app.services.asset_research.plugins.fund.plugin import FundAssetResearchPlugin
from app.services.asset_research.plugins.futures.plugin import FuturesAssetResearchPlugin
from app.services.asset_research.plugins.fx.plugin import FxAssetResearchPlugin
from app.services.asset_research.plugins.option.plugin import OptionAssetResearchPlugin
from app.services.asset_research.plugins.stock.plugin import StockAssetResearchPlugin
from app.services.asset_research.types import AssetResearchPluginRegistry

DEFAULT_ASSET_RESEARCH_REGISTRY = AssetResearchPluginRegistry(
    (
        StockAssetResearchPlugin(),
        BondAssetResearchPlugin(),
        FundAssetResearchPlugin(),
        FuturesAssetResearchPlugin(),
        OptionAssetResearchPlugin(),
        FxAssetResearchPlugin(),
        CryptoAssetResearchPlugin(),
    )
)
