from django.contrib.auth.models import Group, Permission


ADMIN_ROLES = {
    "inventory": {
        "name": "Gestor de inventario",
        "label": "Gestor de inventario",
        "permissions": (
            "view_product",
            "view_category",
            "view_inventorymovement",
            "add_inventorymovement",
        ),
    },
    "orders": {
        "name": "Gestor de pedidos",
        "label": "Gestor de pedidos",
        "permissions": (
            "view_product",
            "view_category",
            "view_order",
            "change_order",
            "view_orderlineitem",
            "view_orderstatushistory",
            "add_orderstatushistory",
            "view_orderinternalnote",
            "add_orderinternalnote",
            "view_inventorymovement",
            "add_inventorymovement",
        ),
    },
    "reviews": {
        "name": "Moderador de reseñas",
        "label": "Moderador de reseñas",
        "permissions": (
            "view_product",
            "view_category",
            "view_review",
            "change_review",
            "delete_review",
            "view_reviewmoderationevent",
            "add_reviewmoderationevent",
        ),
    },
}


def ensure_admin_groups():
    for role in ADMIN_ROLES.values():
        group, _ = Group.objects.get_or_create(name=role["name"])
        permissions = Permission.objects.filter(
            content_type__app_label="store",
            codename__in=role["permissions"],
        )
        found = set(permissions.values_list("codename", flat=True))
        missing = set(role["permissions"]) - found
        if missing:
            raise RuntimeError(
                f"Faltan permisos de Django para el rol {role['name']}: "
                f"{', '.join(sorted(missing))}"
            )
        group.permissions.add(*permissions)


def user_admin_roles(user):
    if user.is_superuser:
        return tuple(ADMIN_ROLES)
    names = set(user.groups.values_list("name", flat=True))
    return tuple(
        key for key, role in ADMIN_ROLES.items()
        if role["name"] in names and user.has_perms(
            [f"store.{permission}" for permission in role["permissions"]]
        )
    )
