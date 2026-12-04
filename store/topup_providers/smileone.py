import hashlib
import os
import time

from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult


class SmileOneProvider(BaseTopUpProvider):
    code = "smileone"

    def __init__(self):
        self.uid = os.environ.get("SMILEONE_UID", "").strip()
        self.email = os.environ.get("SMILEONE_EMAIL", "").strip()
        self.api_key = os.environ.get("SMILEONE_KEY", "").strip()
        self.api_url = os.environ.get(
            "SMILEONE_API_URL", "https://www.smile.one/smilecoin/api"
        ).rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.uid and self.email and self.api_key)

    def _sign(self, params: dict[str, str]) -> str:
        ordered = "&".join(f"{k}={params[k]}" for k in sorted(params))
        step1 = hashlib.md5(f"{ordered}&{self.api_key}".encode()).hexdigest()
        return hashlib.md5(step1.encode()).hexdigest()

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
                error="SmileOne no está configurado en .env (SMILEONE_UID / SMILEONE_EMAIL / SMILEONE_KEY).",
                raw={"provider": self.code, "configured": False},
            )
        payload = {
            "uid": self.uid,
            "email": self.email,
            "userid": user_id.strip(),
            "zoneid": (zone_id or server).strip(),
            "time": str(int(time.time())),
        }
        payload["sign"] = self._sign(payload)
        return TopUpCheckResult(
            valid=False,
            error="Integración HTTP de SmileOne pendiente de activación comercial.",
            raw={"provider": self.code, "endpoint": f"{self.api_url}/getrole", "game": game_slug},
        )

    def fulfill_order(self, order, line_item, package) -> TopUpFulfillResult:
        if not self.is_configured:
            return TopUpFulfillResult(
                status="FAILED",
                message="Faltan credenciales SMILEONE_* en .env.",
                raw={"provider": self.code, "configured": False},
            )
        return TopUpFulfillResult(
            status="FAILED",
            message="Despacho en vivo SmileOne pendiente de habilitación de cuenta comercial.",
            raw={
                "provider": self.code,
                "sku": getattr(package, "provider_sku", ""),
                "endpoint": f"{self.api_url}/createorder",
            },
        )
