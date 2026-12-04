import base64
import hashlib
import hmac
import json
import os
import time

from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult


class MooGoldProvider(BaseTopUpProvider):
    code = "moogold"

    def __init__(self):
        self.partner_id = os.environ.get("MOOGOLD_PARTNER_ID", "").strip()
        self.secret_key = os.environ.get("MOOGOLD_SECRET_KEY", "").strip()
        self.api_url = os.environ.get(
            "MOOGOLD_API_URL", "https://moogold.com/wp-json/v1/api"
        ).rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.partner_id and self.secret_key)

    def _auth_headers(self, path: str, payload: dict) -> dict[str, str]:
        timestamp = str(int(time.time()))
        raw_body = json.dumps(payload, separators=(",", ":"))
        signature = hmac.new(
            self.secret_key.encode(),
            f"{raw_body}{timestamp}{path}".encode(),
            hashlib.sha256,
        ).hexdigest()
        basic = base64.b64encode(f"{self.partner_id}:{self.secret_key}".encode()).decode()
        return {
            "Authorization": f"Basic {basic}",
            "auth": signature,
            "timestamp": timestamp,
            "Content-Type": "application/json",
        }

    def check_player(
        self,
        game_slug: str,
        user_id: str,
        zone_id: str = "",
        server: str = "",
    ) -> TopUpCheckResult:
        if not self.is_configured:
            return TopUpCheckResult(
                valid=False,
                error="MooGold no está configurado en .env (MOOGOLD_PARTNER_ID / MOOGOLD_SECRET_KEY).",
                raw={"provider": self.code, "configured": False},
            )
        return TopUpCheckResult(
            valid=False,
            error="Integración HTTP de MooGold pendiente de activación comercial.",
            raw={"provider": self.code, "endpoint": f"{self.api_url}/product/validate", "game": game_slug},
        )

    def fulfill_order(self, order, line_item, package) -> TopUpFulfillResult:
        if not self.is_configured:
            return TopUpFulfillResult(
                status="FAILED",
                message="Faltan credenciales MOOGOLD_* en .env.",
                raw={"provider": self.code, "configured": False},
            )
        return TopUpFulfillResult(
            status="FAILED",
            message="Despacho en vivo MooGold pendiente de habilitación de cuenta comercial.",
            raw={
                "provider": self.code,
                "sku": getattr(package, "provider_sku", ""),
                "endpoint": f"{self.api_url}/order/create_order",
            },
        )
