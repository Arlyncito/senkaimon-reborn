import os

from .base import BaseTopUpProvider, TopUpCheckResult, TopUpFulfillResult
from .manual import ManualTopUpProvider
from .mock import MockTopUpProvider
from .moogold import MooGoldProvider
from .reloadly import ReloadlyProvider
from .smileone import SmileOneProvider

PROVIDERS: dict[str, type[BaseTopUpProvider]] = {
    "mock": MockTopUpProvider,
    "smileone": SmileOneProvider,
    "moogold": MooGoldProvider,
    "reloadly": ReloadlyProvider,
    "manual": ManualTopUpProvider,
}

PROVIDER_CHOICES = (
    ("mock", "Mock (Simulación local)"),
    ("smileone", "SmileOne"),
    ("moogold", "MooGold"),
    ("reloadly", "Reloadly"),
    ("manual", "Manual (operador)"),
)


def get_provider(provider_code: str | None = None) -> BaseTopUpProvider:
    code = (provider_code or os.environ.get("TOPUP_DEFAULT_PROVIDER", "mock") or "mock").strip().lower()
    provider_cls = PROVIDERS.get(code)
    if provider_cls is None:
        raise ValueError(f"Proveedor de recargas no soportado: {code}")
    return provider_cls()


__all__ = [
    "BaseTopUpProvider",
    "ManualTopUpProvider",
    "MockTopUpProvider",
    "MooGoldProvider",
    "PROVIDER_CHOICES",
    "PROVIDERS",
    "ReloadlyProvider",
    "SmileOneProvider",
    "TopUpCheckResult",
    "TopUpFulfillResult",
    "get_provider",
]
