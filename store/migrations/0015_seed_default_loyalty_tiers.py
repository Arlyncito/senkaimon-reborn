from decimal import Decimal

from django.db import migrations


DEFAULT_TIERS = (
    {
        "code": "bronze",
        "name": "Bronce",
        "rank": 1,
        "min_orders": 0,
        "min_spent": Decimal("0.00"),
        "discount_percent": Decimal("0.00"),
        "badge_theme": "bronze",
        "perks": "Historial centralizado de pedidos\nFavoritos sincronizados entre sesiones\nAtención directa por WhatsApp",
    },
    {
        "code": "silver",
        "name": "Plata",
        "rank": 2,
        "min_orders": 2,
        "min_spent": Decimal("250.00"),
        "discount_percent": Decimal("3.00"),
        "badge_theme": "silver",
        "perks": "3% de beneficio adicional en pedidos desde la tienda\nPrioridad en revisión de solicitudes\nSincronización completa de builds y favoritos",
    },
    {
        "code": "gold",
        "name": "Oro",
        "rank": 3,
        "min_orders": 5,
        "min_spent": Decimal("750.00"),
        "discount_percent": Decimal("6.00"),
        "badge_theme": "gold",
        "perks": "6% de beneficio adicional automático en servidor\nAsesoría dedicada de compatibilidad PC\nAcceso anticipado a lotes limitados",
    },
    {
        "code": "elite",
        "name": "Élite VIP",
        "rank": 4,
        "min_orders": 10,
        "min_spent": Decimal("1800.00"),
        "discount_percent": Decimal("10.00"),
        "badge_theme": "volt",
        "perks": "10% de beneficio adicional automático en servidor\nCanal preferencial en stock y recargas\nRevisión prioritaria de garantías y armado",
    },
)


def seed_tiers(apps, schema_editor):
    LoyaltyTier = apps.get_model("store", "LoyaltyTier")
    for spec in DEFAULT_TIERS:
        LoyaltyTier.objects.get_or_create(code=spec["code"], defaults=spec)


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0014_loyalty_tiers_and_customer_profiles"),
    ]

    operations = [
        migrations.RunPython(seed_tiers, migrations.RunPython.noop),
    ]
