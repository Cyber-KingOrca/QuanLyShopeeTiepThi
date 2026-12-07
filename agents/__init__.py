"""Multi-agent package exposing Orchestrator, 4 SOP Acquisition Agents, Content, Media & Publisher Agents."""

from agents.auditor import CommissionQualityAuditorAgent
from agents.link_generator import AffiliateLinkAssetGeneratorAgent
from agents.orchestrator import OrchestratorAgent
from agents.producer import MediaProducerAgent
from agents.publisher import AutoPublisherAgent
from agents.scout import ProductScoutAgent
from agents.shopee_scraper_agent import ShopeeDataScraperAgent
from agents.strategist import ContentStrategistAgent
from agents.trend_scout import TrendMarketScoutAgent

__all__ = [
    "OrchestratorAgent",
    "TrendMarketScoutAgent",
    "ShopeeDataScraperAgent",
    "CommissionQualityAuditorAgent",
    "AffiliateLinkAssetGeneratorAgent",
    "ProductScoutAgent",
    "ContentStrategistAgent",
    "MediaProducerAgent",
    "AutoPublisherAgent",
]
