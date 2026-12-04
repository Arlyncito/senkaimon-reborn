from contextlib import contextmanager
from pathlib import Path
import uuid

from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connections, transaction

from store.models import (
    AdminNotification,
    AdminNotificationRead,
    AvailabilityStatus,
    Category,
    CategorySpecification,
    CustomerProfile,
    Department,
    InventoryMovement,
    LoyaltyTier,
    Order,
    OrderInternalNote,
    OrderLineItem,
    OrderStatusHistory,
    Product,
    ProductCondition,
    ProductImage,
    ProductOrderField,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
    Review,
    ReviewModerationEvent,
    StoreSettings,
    TierAuditEvent,
)


User = get_user_model()

STORE_MODELS_IN_ORDER = (
    Department,
    ProductCondition,
    AvailabilityStatus,
    Category,
    CategorySpecification,
    Product,
    ProductImage,
    ProductOrderField,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
    StoreSettings,
    LoyaltyTier,
    CustomerProfile,
    TierAuditEvent,
    Order,
    OrderLineItem,
    OrderStatusHistory,
    OrderInternalNote,
    InventoryMovement,
    Review,
    ReviewModerationEvent,
    AdminNotification,
    AdminNotificationRead,
)

ALL_TRANSFERRED_MODELS = (Group, User, *STORE_MODELS_IN_ORDER, LogEntry)


@contextmanager
def _preserve_auto_timestamps(models):
    saved_flags = []
    for model in models:
        for field in model._meta.local_concrete_fields:
            auto_now = getattr(field, "auto_now", False)
            auto_now_add = getattr(field, "auto_now_add", False)
            if auto_now or auto_now_add:
                saved_flags.append((field, auto_now, auto_now_add))
                field.auto_now = False
                field.auto_now_add = False
    try:
        yield
    finally:
        for field, auto_now, auto_now_add in saved_flags:
            field.auto_now = auto_now
            field.auto_now_add = auto_now_add


@contextmanager
def _sqlite_source_connection(sqlite_path: Path):
    alias = f"sqlite_migration_src_{uuid.uuid4().hex[:8]}"
    connections.databases[alias] = {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(sqlite_path),
        "ATOMIC_REQUESTS": False,
        "AUTOCOMMIT": True,
        "CONN_MAX_AGE": 0,
        "CONN_HEALTH_CHECKS": False,
        "OPTIONS": {"timeout": 20},
        "TIME_ZONE": None,
        "TEST": {},
    }
    try:
        yield alias
    finally:
        conn = connections[alias]
        conn.close()
        connections.databases.pop(alias, None)


class Command(BaseCommand):
    help = (
        "Migra todos los datos de db.sqlite3 hacia PostgreSQL preservando IDs, "
        "timestamps históricos, relaciones M2M y secuencias."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--sqlite-path",
            default=str(Path(settings.BASE_DIR) / "db.sqlite3"),
            help="Ruta al archivo SQLite origen (por defecto BASE_DIR/db.sqlite3).",
        )
        parser.add_argument(
            "--target-alias",
            default="default",
            help="Alias de base de datos destino configurado en DATABASES.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Inspecciona registros de origen y verifica el destino sin escribir cambios.",
        )
        parser.add_argument(
            "--reset-target",
            action="store_true",
            help=(
                "Limpia los datos semilla o previos del destino antes de importar "
                "(necesario si ya ejecutaste `migrate` en PostgreSQL)."
            ),
        )
        parser.add_argument(
            "--allow-non-postgres",
            action="store_true",
            help="Permite ejecutar el comando sobre destinos no PostgreSQL (uso en pruebas).",
        )

    def handle(self, *args, **options):
        sqlite_path = Path(options["sqlite_path"]).expanduser().resolve()
        if not sqlite_path.is_file():
            raise CommandError(f"No se encontró la base de datos SQLite en {sqlite_path}.")

        target_alias = options["target_alias"]
        if target_alias not in connections.databases:
            raise CommandError(f"El alias '{target_alias}' no existe en DATABASES.")

        target_conn = connections[target_alias]
        if target_conn.vendor != "postgresql" and not options["allow_non_postgres"]:
            raise CommandError(
                f"El alias destino '{target_alias}' usa '{target_conn.vendor}', no PostgreSQL. "
                "Configura DATABASE_URL o DB_ENGINE=postgresql antes de migrar."
            )

        dry_run = options["dry_run"]
        reset_target = options["reset_target"]

        with _sqlite_source_connection(sqlite_path) as source_alias:
            source_counts = self._collect_counts(source_alias)
            self.stdout.write(self.style.NOTICE(f"Origen SQLite: {sqlite_path}"))
            for model, count in source_counts:
                self.stdout.write(f"  - {model._meta.label}: {count}")

            try:
                target_conn.ensure_connection()
            except Exception as exc:
                raise CommandError(
                    f"No se pudo conectar a la base de datos destino '{target_alias}': {exc}"
                ) from exc

            target_counts = self._collect_counts(target_alias)
            if dry_run:
                self.stdout.write(self.style.SUCCESS("Dry-run completado sin modificar el destino."))
                return

            if not reset_target and any(count > 0 for _, count in target_counts):
                non_empty = ", ".join(
                    f"{model._meta.label}={count}"
                    for model, count in target_counts if count > 0
                )
                raise CommandError(
                    "La base de datos destino ya contiene filas "
                    f"({non_empty}). Ejecuta con --reset-target si deseas "
                    "reemplazar los datos semilla y copiar el snapshot completo desde SQLite."
                )

            self._transfer_all(source_alias, target_alias, reset_target=reset_target)
            final_counts = self._collect_counts(target_alias)

        mismatches = [
            (m._meta.label, src_c, dst_c)
            for (m, src_c), (_, dst_c) in zip(source_counts, final_counts)
            if src_c != dst_c
        ]
        if mismatches:
            details = "; ".join(f"{name}: {s} != {d}" for name, s, d in mismatches)
            raise CommandError(f"Discrepancia detectada tras migrar: {details}")

        self.stdout.write(self.style.SUCCESS("Migración SQLite → destino completada con paridad 100%:"))
        for model, count in final_counts:
            self.stdout.write(f"  ✓ {model._meta.label}: {count}")

    def _collect_counts(self, alias):
        return [(model, model.objects.using(alias).count()) for model in ALL_TRANSFERRED_MODELS]

    def _clear_target(self, target_alias):
        delete_order = (
            LogEntry,
            AdminNotificationRead,
            AdminNotification,
            ReviewModerationEvent,
            Review,
            InventoryMovement,
            OrderInternalNote,
            OrderStatusHistory,
            OrderLineItem,
            Order,
            TierAuditEvent,
            CustomerProfile,
            LoyaltyTier,
            StoreSettings,
            RechargePackage,
            RechargeGameField,
            RechargeGame,
            ProductOrderField,
            ProductImage,
            Product,
            CategorySpecification,
        )
        for model in delete_order:
            model.objects.using(target_alias).all().delete()
        # Delete child categories before parent categories due to PROTECT FK
        Category.objects.using(target_alias).filter(parent__isnull=False).delete()
        Category.objects.using(target_alias).all().delete()
        for model in (AvailabilityStatus, ProductCondition, Department):
            model.objects.using(target_alias).all().delete()
        User.groups.through.objects.using(target_alias).all().delete()
        User.user_permissions.through.objects.using(target_alias).all().delete()
        Group.permissions.through.objects.using(target_alias).all().delete()
        User.objects.using(target_alias).all().delete()
        Group.objects.using(target_alias).all().delete()

    def _permission_map(self, source_alias, target_alias):
        src_perms = Permission.objects.using(source_alias).select_related("content_type")
        dst_perms = {
            (p.content_type.app_label, p.content_type.model, p.codename): p.pk
            for p in Permission.objects.using(target_alias).select_related("content_type")
        }
        mapping = {}
        for perm in src_perms:
            key = (perm.content_type.app_label, perm.content_type.model, perm.codename)
            if key in dst_perms:
                mapping[perm.pk] = dst_perms[key]
        return mapping

    def _content_type_map(self, source_alias, target_alias):
        src_cts = ContentType.objects.using(source_alias).all()
        dst_cts = {
            (ct.app_label, ct.model): ct.pk
            for ct in ContentType.objects.using(target_alias).all()
        }
        return {
            ct.pk: dst_cts[(ct.app_label, ct.model)]
            for ct in src_cts
            if (ct.app_label, ct.model) in dst_cts
        }

    def _bulk_copy(self, queryset, model, target_alias, batch_size=500):
        rows = list(queryset.order_by("pk"))
        if rows:
            for obj in rows:
                obj._state.adding = True
                obj._state.db = target_alias
            model.objects.using(target_alias).bulk_create(rows, batch_size=batch_size)

    def _transfer_all(self, source_alias, target_alias, *, reset_target):
        with transaction.atomic(using=target_alias), _preserve_auto_timestamps(ALL_TRANSFERRED_MODELS):
            if reset_target:
                self._clear_target(target_alias)

            self._bulk_copy(Group.objects.using(source_alias).all(), Group, target_alias)
            self._bulk_copy(User.objects.using(source_alias).all(), User, target_alias)

            perm_map = self._permission_map(source_alias, target_alias)
            GroupPermThrough = Group.permissions.through
            group_perm_rows = [
                GroupPermThrough(group_id=row.group_id, permission_id=perm_map[row.permission_id])
                for row in GroupPermThrough.objects.using(source_alias).all()
                if row.permission_id in perm_map
            ]
            if group_perm_rows:
                GroupPermThrough.objects.using(target_alias).bulk_create(group_perm_rows, batch_size=500)

            UserGroupThrough = User.groups.through
            user_group_rows = [
                UserGroupThrough(user_id=row.user_id, group_id=row.group_id)
                for row in UserGroupThrough.objects.using(source_alias).all()
            ]
            if user_group_rows:
                UserGroupThrough.objects.using(target_alias).bulk_create(user_group_rows, batch_size=500)

            UserPermThrough = User.user_permissions.through
            user_perm_rows = [
                UserPermThrough(user_id=row.user_id, permission_id=perm_map[row.permission_id])
                for row in UserPermThrough.objects.using(source_alias).all()
                if row.permission_id in perm_map
            ]
            if user_perm_rows:
                UserPermThrough.objects.using(target_alias).bulk_create(user_perm_rows, batch_size=500)

            for model in STORE_MODELS_IN_ORDER:
                if model is Category:
                    # Insert parent categories before child categories
                    self._bulk_copy(
                        Category.objects.using(source_alias).filter(parent__isnull=True),
                        Category,
                        target_alias,
                    )
                    self._bulk_copy(
                        Category.objects.using(source_alias).filter(parent__isnull=False),
                        Category,
                        target_alias,
                    )
                else:
                    self._bulk_copy(model.objects.using(source_alias).all(), model, target_alias)

            ct_map = self._content_type_map(source_alias, target_alias)
            log_entries = []
            for entry in LogEntry.objects.using(source_alias).order_by("pk"):
                if entry.content_type_id and entry.content_type_id in ct_map:
                    entry.content_type_id = ct_map[entry.content_type_id]
                elif entry.content_type_id:
                    entry.content_type_id = None
                entry._state.adding = True
                entry._state.db = target_alias
                log_entries.append(entry)
            if log_entries:
                LogEntry.objects.using(target_alias).bulk_create(log_entries, batch_size=500)

            target_conn = connections[target_alias]
            if target_conn.vendor == "postgresql":
                sequence_sql = target_conn.ops.sequence_reset_sql(no_style(), list(ALL_TRANSFERRED_MODELS))
                if sequence_sql:
                    with target_conn.cursor() as cursor:
                        for sql in sequence_sql:
                            cursor.execute(sql)
