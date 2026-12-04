from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult


class ManualTopUpProvider(BaseTopUpProvider):
    code = "manual"

    def check_player(
        self,
        game_slug: str,
        user_id: str,
        zone_id: str = "",
        server: str = "",
    ) -> TopUpCheckResult:
        clean_id = (user_id or "").strip()
        if len(clean_id) < 3:
            return TopUpCheckResult(valid=False, error="Ingresa un ID válido (mínimo 3 caracteres).")
        return TopUpCheckResult(
            valid=True,
            nickname=f"ID {clean_id} (Verificación manual)",
            region=server or zone_id or "Global",
            raw={"provider": self.code, "user_id": clean_id},
        )

    def fulfill_order(self, order, line_item, package) -> TopUpFulfillResult:
        return TopUpFulfillResult(
            status="MANUAL",
            message="Pedido marcado para recarga manual por el equipo de la tienda.",
            raw={"provider": self.code, "sku": getattr(package, "provider_sku", "")},
        )
