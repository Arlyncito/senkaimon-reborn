from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from store.models import (
    AvailabilityStatus,
    Category,
    Department,
    Product,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
)

TOPUP_GAMES = [
    {
        "slug": "mobile-legends",
        "name": "Mobile Legends: Bang Bang",
        "description": "Recarga directa de Diamantes y Pase Semanal con acreditación por User ID y Zone ID.",
        "instructions": "Abre tu perfil en Mobile Legends y copia tu User ID junto al número entre paréntesis (Zone ID).",
        "image_rel": "recargas/mobile-legends.jpg",
        "requires_zone_id": True,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "User ID",
        "zone_id_label": "Zone ID",
        "currency_name": "Diamantes",
        "region_label": "Global",
        "featured": True,
        "position": 1,
        "packages": [
            ("78 Diamantes", "+8 Extra", Decimal("1.49"), "MLBB-78-8"),
            ("156 Diamantes", "+16 Extra", Decimal("2.89"), "MLBB-156-16"),
            ("234 Diamantes", "+23 Extra", Decimal("4.29"), "MLBB-234-23"),
            ("625 Diamantes", "+81 Extra", Decimal("10.99"), "MLBB-625-81"),
            ("Pase Semanal", "Diamantes diarios", Decimal("1.99"), "MLBB-WEEKLY-PASS"),
        ],
    },
    {
        "slug": "free-fire",
        "name": "Free Fire",
        "description": "Recarga oficial de Diamantes y Tarjeta Semanal solo con tu Player ID.",
        "instructions": "Toca tu avatar arriba a la izquierda en Free Fire y copia tu UID numérico.",
        "image_rel": "recargas/free-fire.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Player ID",
        "zone_id_label": "",
        "currency_name": "Diamantes",
        "region_label": "Latam / Global",
        "featured": True,
        "position": 2,
        "packages": [
            ("100 Diamantes", "+10 Extra", Decimal("1.09"), "FF-100-10"),
            ("310 Diamantes", "+31 Extra", Decimal("3.19"), "FF-310-31"),
            ("520 Diamantes", "+52 Extra", Decimal("5.29"), "FF-520-52"),
            ("1060 Diamantes", "+106 Extra", Decimal("10.49"), "FF-1060-106"),
            ("Tarjeta Semanal", "Membresía", Decimal("1.99"), "FF-WEEKLY-CARD"),
        ],
    },
    {
        "slug": "blood-strike",
        "name": "Blood Strike",
        "description": "Recarga directa de Gold para pases, aspectos y suministros en Blood Strike.",
        "instructions": "Encuentra tu User ID en la esquina inferior izquierda o en tu perfil de jugador.",
        "image_rel": "recargas/blood-strike.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "User ID",
        "zone_id_label": "",
        "currency_name": "Gold",
        "region_label": "Global",
        "featured": True,
        "position": 3,
        "packages": [
            ("100 Gold", "", Decimal("0.99"), "BS-100"),
            ("300 Gold", "", Decimal("2.99"), "BS-300"),
            ("500 Gold", "", Decimal("4.99"), "BS-500"),
            ("1000 Gold", "", Decimal("9.49"), "BS-1000"),
        ],
    },
    {
        "slug": "pubg-mobile",
        "name": "PUBG Mobile",
        "description": "Recarga directa de Unknown Cash (UC) con envío inmediato por Player ID.",
        "instructions": "Ingresa al menú de perfil en PUBG Mobile y copia tu Player ID numérico.",
        "image_rel": "recargas/pubg-mobile.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Player ID",
        "zone_id_label": "",
        "currency_name": "UC",
        "region_label": "Global",
        "featured": True,
        "position": 4,
        "packages": [
            ("60 UC", "", Decimal("0.99"), "PUBGM-60"),
            ("325 UC", "", Decimal("4.99"), "PUBGM-325"),
            ("660 UC", "", Decimal("9.99"), "PUBGM-660"),
            ("1800 UC", "", Decimal("24.99"), "PUBGM-1800"),
        ],
    },
    {
        "slug": "call-of-duty-mobile",
        "name": "Call of Duty: Mobile",
        "description": "Recarga CP directo a tu cuenta de Call of Duty: Mobile sin contraseñas.",
        "instructions": "Ve a Perfil -> Básico y copia tu UID debajo de tu nombre.",
        "image_rel": "recargas/call-of-duty-mobile.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Player ID",
        "zone_id_label": "",
        "currency_name": "CP",
        "region_label": "Global",
        "featured": False,
        "position": 5,
        "packages": [
            ("80 CP", "", Decimal("0.99"), "CODM-80"),
            ("420 CP", "", Decimal("4.99"), "CODM-420"),
            ("880 CP", "", Decimal("9.99"), "CODM-880"),
            ("2400 CP", "", Decimal("24.99"), "CODM-2400"),
        ],
    },
    {
        "slug": "genshin-impact",
        "name": "Genshin Impact",
        "description": "Cristales Génesis y Bendición Lunar acreditados directamente por UID y Servidor.",
        "instructions": "Copia el UID de la esquina inferior derecha y elige el servidor exacto de tu partida.",
        "image_rel": "recargas/genshin-impact.jpg",
        "requires_zone_id": False,
        "requires_server": True,
        "server_options": ["America", "Europe", "Asia", "TW, HK, MO"],
        "user_id_label": "UID",
        "zone_id_label": "Servidor",
        "currency_name": "Cristales Génesis",
        "region_label": "Multi-Server",
        "featured": True,
        "position": 6,
        "packages": [
            ("60 Cristales Génesis", "", Decimal("0.99"), "GI-60"),
            ("300 Cristales Génesis", "+30 Extra", Decimal("4.99"), "GI-300-30"),
            ("980 Cristales Génesis", "+110 Extra", Decimal("14.99"), "GI-980-110"),
            ("Bendición Lunar", "30 días", Decimal("4.99"), "GI-WELKIN"),
        ],
    },
    {
        "slug": "valorant",
        "name": "Valorant",
        "description": "Recarga directa de Valorant Points (VP) usando tu Riot ID#Tag.",
        "instructions": "Introduce tu Riot ID completo incluyendo el símbolo # y tu Tag (ej. Nombre#LAS).",
        "image_rel": "recargas/valorant.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Riot ID#Tag",
        "zone_id_label": "",
        "currency_name": "VP",
        "region_label": "LAS / LAN / NA",
        "featured": False,
        "position": 7,
        "packages": [
            ("475 VP", "", Decimal("4.99"), "VAL-475"),
            ("1000 VP", "", Decimal("9.99"), "VAL-1000"),
            ("2050 VP", "", Decimal("19.99"), "VAL-2050"),
            ("3650 VP", "", Decimal("34.99"), "VAL-3650"),
        ],
    },
    {
        "slug": "arena-breakout",
        "name": "Arena Breakout",
        "description": "Recarga oficial de Bonds para equipamiento y pases en Arena Breakout.",
        "instructions": "Ingresa a tu perfil táctico en Arena Breakout y copia tu Player ID.",
        "image_rel": "recargas/arena-breakout.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Player ID",
        "zone_id_label": "",
        "currency_name": "Bonds",
        "region_label": "Global",
        "featured": False,
        "position": 8,
        "packages": [
            ("60 Bonds", "", Decimal("0.99"), "AB-60"),
            ("310 Bonds", "", Decimal("4.99"), "AB-310"),
            ("630 Bonds", "", Decimal("9.99"), "AB-630"),
            ("1580 Bonds", "", Decimal("24.99"), "AB-1580"),
        ],
    },
    {
        "slug": "brawl-stars",
        "name": "Brawl Stars",
        "description": "Recarga directa de Gemas en Brawl Stars mediante tu Player Tag.",
        "instructions": "Toca tu perfil en Brawl Stars y copia tu Player Tag (ej. #2PP890LQ).",
        "image_rel": "recargas/brawl-stars.jpg",
        "requires_zone_id": False,
        "requires_server": False,
        "server_options": [],
        "user_id_label": "Player Tag",
        "zone_id_label": "",
        "currency_name": "Gemas",
        "region_label": "Global",
        "featured": False,
        "position": 9,
        "packages": [
            ("30 Gemas", "", Decimal("1.99"), "BRAWL-30"),
            ("80 Gemas", "", Decimal("4.99"), "BRAWL-80"),
            ("170 Gemas", "", Decimal("9.99"), "BRAWL-170"),
            ("360 Gemas", "", Decimal("19.99"), "BRAWL-360"),
        ],
    },
    {
        "slug": "honkai-star-rail",
        "name": "Honkai: Star Rail",
        "description": "Esquirlas Oníricas y Pase de Suministros del Expreso directo a tu UID y Servidor.",
        "instructions": "Copia el UID visible en pantalla y selecciona el servidor correspondiente.",
        "image_rel": "recargas/honkai-star-rail.jpg",
        "requires_zone_id": False,
        "requires_server": True,
        "server_options": ["America", "Europe", "Asia", "TW, HK, MO"],
        "user_id_label": "UID",
        "zone_id_label": "Servidor",
        "currency_name": "Esquirlas Oníricas",
        "region_label": "Multi-Server",
        "featured": False,
        "position": 10,
        "packages": [
            ("60 Esquirlas Oníricas", "", Decimal("0.99"), "HSR-60"),
            ("300 Esquirlas Oníricas", "+30 Extra", Decimal("4.99"), "HSR-300-30"),
            ("980 Esquirlas Oníricas", "+110 Extra", Decimal("14.99"), "HSR-980-110"),
            ("Pase de Suministros", "30 días", Decimal("4.99"), "HSR-EXPRESS-PASS"),
        ],
    },
]


class Command(BaseCommand):
    help = "Puebla los 10 juegos populares de recargas directas por ID con sus paquetes y portadas oficiales."

    @transaction.atomic
    def handle(self, *args, **options):
        digital_dept, _ = Department.objects.get_or_create(
            code=Department.DIGITAL,
            defaults={"name": "Gaming y mercado digital", "position": 3, "active": True},
        )
        recharge_category, _ = Category.objects.get_or_create(
            slug="recargas-directas-id",
            defaults={"name": "Recargas directas por ID", "department": digital_dept, "active": True},
        )
        available_status, _ = AvailabilityStatus.objects.get_or_create(
            code="available",
            defaults={"name": "Disponible", "position": 0, "active": True},
        )

        media_root = Path(settings.MEDIA_ROOT)
        games_count = 0
        packages_count = 0

        for spec in TOPUP_GAMES:
            image_path = media_root / spec["image_rel"]
            image_value = spec["image_rel"] if image_path.is_file() else ""
            game, _ = RechargeGame.objects.update_or_create(
                slug=spec["slug"],
                defaults={
                    "name": spec["name"],
                    "description": spec["description"],
                    "instructions": spec["instructions"],
                    "image": image_value,
                    "requires_zone_id": spec["requires_zone_id"],
                    "requires_server": spec["requires_server"],
                    "server_options": spec["server_options"],
                    "user_id_label": spec["user_id_label"],
                    "zone_id_label": spec["zone_id_label"],
                    "currency_name": spec["currency_name"],
                    "region_label": spec["region_label"],
                    "active": True,
                    "featured": spec["featured"],
                    "position": spec["position"],
                },
            )
            games_count += 1

            RechargeGameField.objects.update_or_create(
                game=game,
                key="player_user_id",
                defaults={
                    "label": spec["user_id_label"],
                    "field_type": RechargeGameField.FieldType.TEXT,
                    "required": True,
                    "position": 1,
                },
            )
            if spec["requires_zone_id"]:
                RechargeGameField.objects.update_or_create(
                    game=game,
                    key="player_zone_id",
                    defaults={
                        "label": spec["zone_id_label"] or "Zone ID",
                        "field_type": RechargeGameField.FieldType.TEXT,
                        "required": True,
                        "position": 2,
                    },
                )
            elif spec["requires_server"]:
                RechargeGameField.objects.update_or_create(
                    game=game,
                    key="player_zone_id",
                    defaults={
                        "label": spec["zone_id_label"] or "Servidor",
                        "field_type": RechargeGameField.FieldType.CHOICE,
                        "options": spec["server_options"],
                        "required": True,
                        "position": 2,
                    },
                )
            else:
                RechargeGameField.objects.filter(game=game, key="player_zone_id").delete()

            for idx, (amount, bonus, price, provider_sku) in enumerate(spec["packages"], start=1):
                product_slug = f"topup-{spec['slug']}-{idx}-{provider_sku.lower()}"
                product, _ = Product.objects.update_or_create(
                    sku=provider_sku,
                    defaults={
                        "name": f"{spec['name']} · {amount}",
                        "slug": product_slug[:110],
                        "department": digital_dept,
                        "category": recharge_category,
                        "price": price,
                        "availability_status": available_status,
                        "inventory_mode": Product.InventoryMode.NONE,
                        "description": f"Recarga directa de {amount} para {spec['name']}.",
                        "active": True,
                    },
                )
                RechargePackage.objects.update_or_create(
                    product=product,
                    defaults={
                        "game": game,
                        "amount": amount,
                        "bonus_amount": bonus,
                        "description": bonus or spec["currency_name"],
                        "provider_code": "mock",
                        "provider_sku": provider_sku,
                        "active": True,
                        "position": idx,
                    },
                )
                packages_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed completado: {games_count} juegos y {packages_count} paquetes de recarga poblados."
            )
        )
