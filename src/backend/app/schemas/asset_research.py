"""Strict public contracts for the Iteration 191 multi-asset research API.

The contracts intentionally keep research opinions separate from execution: a
``ResearchDecision`` may explain a view, but it always carries
``execution_disabled=true`` and never represents an order.
"""

from __future__ import annotations

from app.schemas.asset_research_parts import *  # noqa: F403
from app.schemas.asset_research_parts import __all__ as __all__
