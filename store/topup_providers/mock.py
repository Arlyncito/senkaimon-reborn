import hashlib
import uuid

from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult

_NICK_PREFIXES = (
    "SENK", "Kuro", "Vortex", "Nova", "Shadow", "Hyper", "Aether", "Zenith", "Volt", "Apex"
)
_NICK_SUFFIXES = (
    "94", "X", "77", "Pro", "Ace", "Zero", "88", "GG", "Prime", "Kai"
)


class MockTopUpProvider(BaseTopUpProvider):
    code = "mock"

    def check_player(
        self,
        game_slug: str,
        user_id: str,
        zone_id: str = "",
        server: str = "",
    ) -> TopUpCheckResult:
        clean_id = (user_id or "").strip()
        clean_zone = (zone_id or "").strip()
        clean_server = (server or "").strip()
        lowered = clean_id.lower()

        if lowered.startswith(("err", "500")):
            return TopUpCheckResult(
                valid=False,
                error="Error temporal al consultar el servidor del juego. Intenta nuevamente.",
                raw={"provider": self.code, "simulated": "error", "user_id": clean_id},
            )

        if len(clean_id) < 3 or lowered in {"0", "000", "0000", "invalid", "invalido"}:
            return TopUpCheckResult(
                valid=False,
                error="ID de jugador no encontrado. Verifica los dígitos ingresados.",
                raw={"provider": self.code, "simulated": "invalid", "user_id": clean_id},
            )

        if "valorant" in (game_slug or "").lower() and "#" not in clean_id:
            return TopUpCheckResult(
                valid=False,
                error="Ingresa tu Riot ID completo incluyendo el #Tag (ej. Player#LAS).",
                raw={"provider": self.code, "simulated": "missing_tag", "user_id": clean_id},
            )

        digest = hashlib.sha256(f"{game_slug}:{clean_id}:{clean_zone}:{clean_server}".encode()).digest()
        prefix = _NICK_PREFIXES[digest[0] % len(_NICK_PREFIXES)]
        suffix = _NICK_SUFFIXES[digest[1] % len(_NICK_SUFFIXES)]
        nickname = f"{prefix}_{clean_id[:4].upper()}{suffix}"
        region = clean_server or (f"Zona {clean_zone}" if clean_zone else "Global")
        return TopUpCheckResult(
            valid=True,
            nickname=nickname,
            region=region,
            raw={
                "provider": self.code,
                "game": game_slug,
                "user_id": clean_id,
                "zone_id": clean_zone,
                "server": clean_server,
                "nickname": nickname,
            },
        )

    def fulfill_order(self, order, line_item, package) -> TopUpFulfillResult:
        clean_id = (order.player_user_id or "").strip().lower()
        if clean_id.startswith(("fail", "err")):
            return TopUpFulfillResult(
                status="FAILED",
                message="El proveedor simulado rechazó la recarga para pruebas de reintento.",
                raw={
                    "provider": self.code,
                    "sku": getattr(package, "provider_sku", ""),
                    "user_id": order.player_user_id,
                    "error": "simulated_provider_failure",
                },
            )
        tx_id = f"MOCK-{uuid.uuid4().hex[:10].upper()}"
        return TopUpFulfillResult(
            status="DELIVERED",
            provider_tx_id=tx_id,
            message=f"Recarga {package.amount} acreditada a {order.player_nickname or order.player_user_id}.",
            raw={
                "provider": self.code,
                "tx_id": tx_id,
                "sku": getattr(package, "provider_sku", ""),
                "quantity": getattr(line_item, "quantity", 1),
                "user_id": order.player_user_id,
                "zone_id": order.player_zone_id,
            },
        )
