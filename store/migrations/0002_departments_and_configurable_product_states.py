import django.db.models.deletion
import store.models
from django.db import migrations, models
from django.utils.text import slugify


DEPARTMENT_NAMES = {
    "components": "Componentes de PC",
    "peripherals": "Periféricos y accesorios",
    "gaming-digital": "Gaming y mercado digital",
    "computers": "Equipos y soluciones",
}
DEPARTMENT_ALIASES = {
    "components": "components",
    "peripherals": "peripherals",
    "gaming": "gaming-digital",
    "keys": "gaming-digital",
    "gaming-digital": "gaming-digital",
    "computers": "computers",
}
CONDITION_NAMES = {
    "new": "Nuevo",
    "used": "Usado",
    "open_box": "Open Box",
    "refurbished": "Reacondicionado",
}
AVAILABILITY_NAMES = {
    "available": "Disponible",
    "out": "Agotado",
    "on_order": "Por encargo",
}


def _code_for(value, aliases):
    raw = str(value or "").strip().lower()
    return aliases.get(raw) or slugify(raw) or "other"


def _get_or_create_status(model, raw, names, database):
    code = _code_for(raw, {})
    name = names.get(code, str(raw).strip() or "Otro")
    obj, _ = model.objects.using(database).get_or_create(
        code=code, defaults={"name": name}
    )
    return obj


def populate_catalogs(apps, schema_editor):
    Department = apps.get_model("store", "Department")
    ProductCondition = apps.get_model("store", "ProductCondition")
    AvailabilityStatus = apps.get_model("store", "AvailabilityStatus")
    Category = apps.get_model("store", "Category")
    Product = apps.get_model("store", "Product")
    database = schema_editor.connection.alias

    for position, (code, name) in enumerate(DEPARTMENT_NAMES.items()):
        Department.objects.using(database).get_or_create(
            code=code, defaults={"name": name, "position": position}
        )

    for position, (code, name) in enumerate(CONDITION_NAMES.items()):
        ProductCondition.objects.using(database).get_or_create(
            code=code, defaults={"name": name, "position": position}
        )
    for position, (code, name) in enumerate(AVAILABILITY_NAMES.items()):
        AvailabilityStatus.objects.using(database).get_or_create(
            code=code, defaults={"name": name, "position": position}
        )

    departments = {
        department.code: department
        for department in Department.objects.using(database).all()
    }

    def department_for(legacy_value):
        code = _code_for(legacy_value, DEPARTMENT_ALIASES)
        if code not in departments:
            departments[code], _ = Department.objects.using(database).get_or_create(
                code=code,
                defaults={"name": str(legacy_value).strip().replace("-", " ").title() or "Otros"},
            )
        return departments[code]

    for category in Category.objects.using(database).all().iterator():
        target = department_for(category.legacy_department)
        Category.objects.using(database).filter(pk=category.pk).update(department_id=target.pk)

    for product in Product.objects.using(database).all().iterator():
        target = department_for(product.legacy_department)
        category = Category.objects.using(database).get(pk=product.category_id)
        if category.department_id != target.pk:
            suffix = target.code[:24]
            clone, _ = Category.objects.using(database).get_or_create(
                slug=f"{category.slug[:55]}-{suffix}",
                defaults={
                    "name": f"{category.name[:52]} ({target.name[:24]})",
                    "department_id": target.pk,
                    "legacy_department": category.legacy_department,
                    "parent_id": (
                        category.parent_id
                        if category.parent_id
                        and Category.objects.using(database).filter(
                            pk=category.parent_id, department_id=target.pk
                        ).exists()
                        else None
                    ),
                    "image": category.image,
                    "description": category.description,
                    "position": category.position,
                    "active": category.active,
                },
            )
            product.category_id = clone.pk

        Product.objects.using(database).filter(pk=product.pk).update(
            department_id=target.pk,
            category_id=product.category_id,
        )

        condition_value = product.condition
        if condition_value and condition_value != "on_order":
            condition = _get_or_create_status(
                ProductCondition, condition_value, CONDITION_NAMES, database
            )
            product_condition_id = condition.pk
        else:
            product_condition_id = None

        availability_value = product.availability or "available"
        if condition_value == "on_order" and availability_value == "available":
            availability_value = "on_order"
        availability = _get_or_create_status(
            AvailabilityStatus, availability_value, AVAILABILITY_NAMES, database
        )
        Product.objects.using(database).filter(pk=product.pk).update(
            condition_status_id=product_condition_id,
            availability_status_id=availability.pk,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AvailabilityStatus",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(blank=True, max_length=60, unique=True, verbose_name="código")),
                ("name", models.CharField(max_length=80, verbose_name="nombre")),
                ("position", models.PositiveSmallIntegerField(default=0, verbose_name="orden")),
                ("active", models.BooleanField(default=True, verbose_name="activo")),
            ],
            options={
                "verbose_name": "estado de disponibilidad",
                "verbose_name_plural": "estados de disponibilidad",
                "ordering": ("position", "name"),
            },
        ),
        migrations.CreateModel(
            name="Department",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(blank=True, max_length=60, unique=True, verbose_name="código")),
                ("name", models.CharField(max_length=100, verbose_name="nombre")),
                ("description", models.CharField(blank=True, max_length=240, verbose_name="descripción")),
                ("image", models.ImageField(blank=True, upload_to="departments/", verbose_name="imagen")),
                ("position", models.PositiveSmallIntegerField(default=0, verbose_name="orden")),
                ("active", models.BooleanField(default=True, verbose_name="activo")),
            ],
            options={
                "verbose_name": "departamento",
                "verbose_name_plural": "departamentos",
                "ordering": ("position", "name"),
            },
        ),
        migrations.CreateModel(
            name="ProductCondition",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(blank=True, max_length=60, unique=True, verbose_name="código")),
                ("name", models.CharField(max_length=80, verbose_name="nombre")),
                ("position", models.PositiveSmallIntegerField(default=0, verbose_name="orden")),
                ("active", models.BooleanField(default=True, verbose_name="activo")),
            ],
            options={
                "verbose_name": "condición de producto",
                "verbose_name_plural": "condiciones de productos",
                "ordering": ("position", "name"),
            },
        ),
        migrations.RenameField(
            model_name="category", old_name="department", new_name="legacy_department"
        ),
        migrations.RenameField(
            model_name="product", old_name="department", new_name="legacy_department"
        ),
        migrations.AlterField(
            model_name="category",
            name="legacy_department",
            field=models.CharField(blank=True, editable=False, max_length=40, verbose_name="departamento anterior"),
        ),
        migrations.AlterField(
            model_name="product",
            name="legacy_department",
            field=models.CharField(blank=True, editable=False, max_length=40, verbose_name="departamento anterior"),
        ),
        migrations.AlterField(
            model_name="category",
            name="parent",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="children", to="store.category", verbose_name="categoría principal"),
        ),
        migrations.AlterField(
            model_name="product",
            name="availability",
            field=models.CharField(blank=True, editable=False, max_length=20, verbose_name="disponibilidad anterior"),
        ),
        migrations.AlterField(
            model_name="product",
            name="condition",
            field=models.CharField(blank=True, editable=False, max_length=20, verbose_name="condición anterior"),
        ),
        migrations.AddField(
            model_name="category",
            name="department",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="categories", to="store.department", verbose_name="departamento"),
        ),
        migrations.AddField(
            model_name="product",
            name="department",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="store.department", verbose_name="departamento"),
        ),
        migrations.AddField(
            model_name="product",
            name="availability_status",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="store.availabilitystatus", verbose_name="disponibilidad"),
        ),
        migrations.AddField(
            model_name="product",
            name="condition_status",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="store.productcondition", verbose_name="condición"),
        ),
        migrations.RunPython(populate_catalogs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="category",
            name="department",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="categories", to="store.department", verbose_name="departamento"),
        ),
        migrations.AlterField(
            model_name="product",
            name="department",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="products", to="store.department", verbose_name="departamento"),
        ),
        migrations.AlterField(
            model_name="product",
            name="availability_status",
            field=models.ForeignKey(default=store.models.default_availability_status, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="store.availabilitystatus", verbose_name="disponibilidad"),
        ),
    ]
