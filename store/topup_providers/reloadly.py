import os

from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult


class ReloadlyProvider(BaseTopUpProvider):
    code = "reloadly"

    def __init__(self):
        self.client_id = os.environ.get("RELOADLY_CLIENT_ID", "").strip()
        self.client_secret = os.environ.get("RELOADLY_CLIENT_SECRET", "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def check_player(
        self,
        game_slug: str,
        user_id: str,
        zone_id: str = "",
        server: str = "",
    ) -> TopUpCheckResult:
        return TopUpCheckResult(
            valid=bool((user_id or "").strip()),
            nickname="Verificación Reloadly" if (user_id or "").strip() else "",
            error="" if (user_id or "").strip() else "Ingresa un ID válido.",
            raw={"provider": self.code, "configured": self.is_configured},
        )

    def fulfill_order(self, order, line_item, package) -> TopUpFulfillResult:
        if not self.is_configured:
            return TopUpFulfillResult(
                status="FAILED",
                message="Faltan credenciales RELOADLY_* en .env.",
                raw={"provider": self.code, "configured": False},
            )
        return TopUpFulfillResult(
            status="FAILED",
            message="Despacho en vivo Reloadly pendiente de habilitación.",
            raw={"provider": self.code, "sku": getattr(package, "provider_sku", "")},
        )
