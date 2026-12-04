from django.core.management.base import BaseCommand
from django.db import transaction

from store.models import AvailabilityStatus, Product


class Command(BaseCommand):
    help = (
        "Activa stock de prueba o archiva los productos de muestra (SKU DEMO-*) "
        "cuando vayas a operar con inventario real."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--mode",
            choices=("test-stock", "archive"),
            required=True,
            help=(
                "test-stock: habilita existencias de prueba (10 u.) en los productos DEMO-*; "
                "archive: oculta los productos DEMO-* para usar catálogo real."
            ),
        )

    def handle(self, *args, **options):
        mode = options["mode"]
        demo_products = Product.objects.filter(sku__startswith="DEMO-")
        count = demo_products.count()
        if not count:
            self.stdout.write("No se encontraron productos DEMO-* en la base de datos.")
            return

        with transaction.atomic():
            if mode == "archive":
                demo_products.update(active=False, featured=False)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Se archivaron {count} producto(s) DEMO-* (ocultos en tienda)."
                    )
                )
                return

            available = AvailabilityStatus.objects.get(code="available")
            for product in demo_products:
                product.active = True
                product.availability_status = available
                if product.inventory_mode == Product.InventoryMode.NONE:
                    product.inventory_mode = Product.InventoryMode.PHYSICAL
                product.stock_quantity = max(product.stock_quantity, 10)
                product.save(
                    update_fields=(
                        "active",
                        "availability_status",
                        "inventory_mode",
                        "stock_quantity",
                        "availability",
                        "updated_at",
                    )
                )
            self.stdout.write(
                self.style.SUCCESS(
                    f"Se habilitaron {count} producto(s) DEMO-* con stock de prueba."
                )
            )
