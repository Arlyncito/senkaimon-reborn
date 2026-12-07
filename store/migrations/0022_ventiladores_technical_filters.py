from django.db import migrations


def upgrade_ventiladores_specs(apps, schema_editor):
    Category = apps.get_model("store", "Category")
    CategorySpecification = apps.get_model("store", "CategorySpecification")
    Product = apps.get_model("store", "Product")

    fans_categories = list(Category.objects.filter(name__iexact="Ventiladores"))
    if not fans_categories:
        return

    specs_definition = [
        ("fan_size_mm", "Tamaño (mm)", "number", True, [], 1),
        ("fan_speed_rpm", "Velocidad (RPM)", "number", True, [], 2),
        ("airflow_cfm", "Flujo de aire (CFM)", "number", True, [], 3),
        ("static_pressure_mmh2o", "Presión estática (mmH₂O)", "number", True, [], 4),
        ("noise_db", "Nivel de ruido (dB)", "number", True, [], 5),
        ("connection", "Conexión", "text", True, [], 6),
        ("lighting", "Iluminación", "choice", True, ["Sin iluminación", "RGB", "ARGB", "Otro"], 7),
        ("pwm_support", "Control PWM", "boolean", True, [], 8),
        ("bearing_type", "Tipo de rodamiento", "text", True, [], 9),
        ("pack_quantity", "Unidades en pack", "number", True, [], 10),
    ]

    for cat in fans_categories:
        for key, label, field_type, filterable, options, position in specs_definition:
            CategorySpecification.objects.update_or_create(
                category=cat,
                key=key,
                defaults={
                    "label": label,
                    "field_type": field_type,
                    "filterable": filterable,
                    "options": options,
                    "position": position,
                },
            )

    fan_product_updates = {
        "Noctua NF-A12x25 PWM 120mm": {
            "fan_size_mm": "120",
            "fan_speed_rpm": "2000",
            "airflow_cfm": "60.09",
            "static_pressure_mmh2o": "2.34",
            "noise_db": "22.6",
            "connection": "4-pin PWM",
            "lighting": "Sin iluminación",
            "pwm_support": True,
            "bearing_type": "SSO2",
            "pack_quantity": "1",
        },
        "Corsair iCUE AF120 RGB Elite 120mm": {
            "fan_size_mm": "120",
            "fan_speed_rpm": "2100",
            "airflow_cfm": "65.57",
            "static_pressure_mmh2o": "2.68",
            "noise_db": "34.1",
            "connection": "4-pin PWM + ARGB",
            "lighting": "ARGB",
            "pwm_support": True,
            "bearing_type": "Fluid Dynamic Bearing (FDB)",
            "pack_quantity": "1",
        },
    }
    for name, extra_specs in fan_product_updates.items():
        for product in Product.objects.filter(name=name):
            merged = dict(product.specs or {})
            merged.update(extra_specs)
            product.specs = merged
            product.save(update_fields=("specs",))


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0021_creatorcode_customerprofile_account_verified_and_more"),
    ]

    operations = [
        migrations.RunPython(upgrade_ventiladores_specs, migrations.RunPython.noop),
    ]
