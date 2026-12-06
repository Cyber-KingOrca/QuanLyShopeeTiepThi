"""Base Agent contract shared across the multi-agent team."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.config import get_settings
from core.logger import get_logger


class BaseAgent(ABC):
    """Abstract base class enforcing consistent logging and workspace paths."""

    agent_name: str = "BaseAgent"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger(self.agent_name)

    def get_product_workspace(self, product_id: str):
        folder = self.settings.workspace_dir / str(product_id)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @abstractmethod
    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Execute the agent's primary responsibility."""
