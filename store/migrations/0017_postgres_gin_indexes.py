from django.db import migrations


POSTGRES_GIN_INDEXES = (
    (
        "prod_specs_gin_idx",
        "store_product",
        "specs jsonb_path_ops",
    ),
    (
        "order_items_gin_idx",
        "store_order",
        "items jsonb_path_ops",
    ),
    (
        "custprof_favs_gin_idx",
        "store_customerprofile",
        "favorite_product_ids jsonb_path_ops",
    ),
)


def create_postgres_gin_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    concurrently = "" if schema_editor.connection.in_atomic_block else "CONCURRENTLY "
    for index_name, table_name, expression in POSTGRES_GIN_INDEXES:
        schema_editor.execute(
            f"CREATE INDEX {concurrently}IF NOT EXISTS {index_name} "
            f"ON {schema_editor.quote_name(table_name)} USING gin ({expression});"
        )


def drop_postgres_gin_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    concurrently = "" if schema_editor.connection.in_atomic_block else "CONCURRENTLY "
    for index_name, _, _ in reversed(POSTGRES_GIN_INDEXES):
        schema_editor.execute(
            f"DROP INDEX {concurrently}IF EXISTS {index_name};"
        )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("store", "0016_database_indexes"),
    ]

    operations = [
        migrations.RunPython(
            create_postgres_gin_indexes,
            drop_postgres_gin_indexes,
        ),
    ]
