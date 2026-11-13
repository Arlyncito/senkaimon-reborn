from decimal import Decimal, InvalidOperation

from django.db import migrations


STATUS_MAP = {
    "to_confirm": "pending_contact",
    "pending_contact": "pending_contact",
    "confirmed": "confirmed",
    "cancelled": "cancelled",
}


def decimal_value(value, fallback=Decimal("0")):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return fallback
    return result if result.is_finite() and result >= 0 else fallback


def migrate_order_snapshots(apps, schema_editor):
    Order = apps.get_model("store", "Order")
    OrderLineItem = apps.get_model("store", "OrderLineItem")
    OrderStatusHistory = apps.get_model("store", "OrderStatusHistory")
    Product = apps.get_model("store", "Product")
    database = schema_editor.connection.alias

    for order in Order.objects.using(database).all().iterator():
        old_status = order.status
        order.status = STATUS_MAP.get(old_status, "pending_contact")
        order.subtotal = decimal_value(order.total)
        order.discount_total = Decimal("0")
        items = order.items if isinstance(order.items, list) else []
        subtotal = Decimal("0")
        discount_total = Decimal("0")
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                quantity = int(item.get("quantity", 0))
            except (TypeError, ValueError):
                continue
            if quantity <= 0:
                continue
            price = decimal_value(item.get("unit_price", item.get("price")))
            discount = decimal_value(item.get("discount_per_unit", "0"))
            discount = min(discount, price)
            line_total = decimal_value(
                item.get("line_total"),
                fallback=(price - discount) * quantity,
            )
            product_id = None
            sku = str(item.get("sku", ""))[:40]
            if sku:
                product_id = Product.objects.using(database).filter(sku=sku).values_list(
                    "pk", flat=True
                ).first()
            OrderLineItem.objects.using(database).create(
                order_id=order.pk,
                product_id=product_id,
                product_name=str(item.get("name", "Artículo anterior"))[:160],
                sku=sku,
                quantity=quantity,
                unit_price=price,
                discount_per_unit=discount,
                subtotal=line_total,
                customer_data=item.get("data", {})
                if isinstance(item.get("data", {}), dict) else {},
            )
            subtotal += price * quantity
            discount_total += discount * quantity
        order.subtotal = subtotal if items else decimal_value(order.total)
        order.discount_total = discount_total
        order.save(
            using=database,
            update_fields=("status", "subtotal", "discount_total"),
        )
        OrderStatusHistory.objects.using(database).create(
            order_id=order.pk,
            previous_status="",
            new_status=order.status,
            note="Historial inicial preservado durante la actualización del catálogo.",
        )


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0007_alter_order_options_order_client_token_and_more"),
    ]

    operations = [
        migrations.RunPython(migrate_order_snapshots, migrations.RunPython.noop),
    ]
