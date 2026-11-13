from django.db import migrations


def normalize_legacy_on_order(apps, schema_editor):
    Product = apps.get_model("store", "Product")
    AvailabilityStatus = apps.get_model("store", "AvailabilityStatus")
    database = schema_editor.connection.alias
    on_order, _ = AvailabilityStatus.objects.using(database).get_or_create(
        code="on_order", defaults={"name": "Por encargo", "position": 2}
    )
    Product.objects.using(database).filter(
        condition="on_order"
    ).exclude(
        availability_status_id=on_order.pk
    ).update(availability_status_id=on_order.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0003_seed_initial_categories"),
    ]

    operations = [
        migrations.RunPython(normalize_legacy_on_order, migrations.RunPython.noop),
    ]
