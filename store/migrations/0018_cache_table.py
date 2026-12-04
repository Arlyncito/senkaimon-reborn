from django.core.management import call_command
from django.db import migrations


CACHE_TABLE_NAME = "senkaimon_cache"


def create_cache_table(apps, schema_editor):
    existing_tables = schema_editor.connection.introspection.table_names()
    if CACHE_TABLE_NAME in existing_tables:
        return
    call_command(
        "createcachetable",
        CACHE_TABLE_NAME,
        database=schema_editor.connection.alias,
        verbosity=0,
    )


def drop_cache_table(apps, schema_editor):
    existing_tables = schema_editor.connection.introspection.table_names()
    if CACHE_TABLE_NAME not in existing_tables:
        return
    schema_editor.execute(
        f"DROP TABLE IF EXISTS {schema_editor.quote_name(CACHE_TABLE_NAME)};"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0017_postgres_gin_indexes"),
    ]

    operations = [
        migrations.RunPython(create_cache_table, drop_cache_table),
    ]
