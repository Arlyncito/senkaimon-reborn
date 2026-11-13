from django.db import migrations
from django.utils.text import slugify


INITIAL_CATEGORIES = {
    "components": [
        ("Procesadores", ()),
        ("Tarjetas gráficas", ()),
        ("Placas madre", ()),
        ("Memorias RAM", ()),
        ("Almacenamiento", (
            "SSD NVMe", "SSD SATA", "HDD", "M.2", "2.5 pulgadas", "3.5 pulgadas",
        )),
        ("Fuentes de poder", ()),
        ("Refrigeración y coolers", ()),
        ("Gabinetes", ()),
        ("Ventiladores", ()),
        ("Otros componentes", ()),
    ],
    "peripherals": [
        ("Teclados", ()),
        ("Mouses", ()),
        ("Audífonos", ()),
        ("Controles y mandos", ()),
        ("Monitores", ()),
        ("Micrófonos", ()),
        ("Mousepads", ()),
        ("Accesorios", ()),
    ],
    "gaming-digital": [
        ("Recargas de juegos", ()),
        ("Monedas virtuales", ()),
        ("Pases y membresías", ()),
        ("Servicios digitales", ()),
        ("Claves de juegos", ()),
        ("Tarjetas y saldo digital", ()),
    ],
    "computers": [
        ("Computadoras de escritorio", ()),
        ("PC gamer", ()),
        ("Equipos personalizados", ()),
        ("Configuraciones de PC", ()),
    ],
}


def seed_categories(apps, schema_editor):
    Department = apps.get_model("store", "Department")
    Category = apps.get_model("store", "Category")
    database = schema_editor.connection.alias

    for department_code, category_definitions in INITIAL_CATEGORIES.items():
        department = Department.objects.using(database).get(code=department_code)
        position = 0
        for name, child_names in category_definitions:
            category = Category.objects.using(database).filter(
                department_id=department.pk, parent__isnull=True, name=name
            ).first()
            if category is None:
                root_slug = slugify(f"{department_code}-{name}")[:90] or "categoria"
                slug = root_slug
                suffix = 1
                while Category.objects.using(database).filter(slug=slug).exists():
                    tail = f"-{suffix}"
                    slug = f"{root_slug[:90 - len(tail)]}{tail}"
                    suffix += 1
                category = Category.objects.using(database).create(
                    name=name,
                    slug=slug,
                    department_id=department.pk,
                    legacy_department=department_code,
                    position=position,
                    active=True,
                )
            category_position = 0
            for child_name in child_names:
                exists = Category.objects.using(database).filter(
                    department_id=department.pk,
                    parent_id=category.pk,
                    name=child_name,
                ).exists()
                if exists:
                    continue
                child_slug = slugify(f"{department_code}-{name}-{child_name}")[:90] or "subcategoria"
                slug = child_slug
                suffix = 1
                while Category.objects.using(database).filter(slug=slug).exists():
                    tail = f"-{suffix}"
                    slug = f"{child_slug[:90 - len(tail)]}{tail}"
                    suffix += 1
                Category.objects.using(database).create(
                    name=child_name,
                    slug=slug,
                    department_id=department.pk,
                    legacy_department=department_code,
                    parent_id=category.pk,
                    position=category_position,
                    active=True,
                )
                category_position += 1
            position += 1


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0002_departments_and_configurable_product_states"),
    ]

    operations = [
        migrations.RunPython(seed_categories, migrations.RunPython.noop),
    ]
