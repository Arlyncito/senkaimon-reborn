from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TopUpCheckResult:
    valid: bool
    nickname: str = ""
    region: str = ""
    error: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class TopUpFulfillResult:
    status: str  # DELIVERED | PROCESSING | FAILED | MANUAL
    provider_tx_id: str = ""
    message: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class BaseTopUpProvider(ABC):
    code: str = "base"

    @abstractmethod
    def check_player(
        self,
        game_slug: str,
        user_id: str,
        zone_id: str = "",
        server: str = "",
    ) -> TopUpCheckResult:
        """Validate a player ID (and optional zone/server) and return the player's nickname."""

    @abstractmethod
    def fulfill_order(self, order: Any, line_item: Any, package: Any) -> TopUpFulfillResult:
        """Dispatch a paid top-up package to the player's game account."""
