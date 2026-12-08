import csv
from datetime import timedelta
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Case, CharField, Count, ExpressionWrapper, F, Max, Min, Prefetch, Q, Sum, Value, When
from django.db.models.functions import Concat, Lower, Replace, Trim
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from ..access import ADMIN_ROLES, user_admin_roles
from ..models import (
    AdminNotification,
    CategorySpecification,
    Department,
    Order,
    Product,
    ProductImage,
    ProductOrderField,
)
from ..pc_configurator import product_role


CONFIRMED_SALES_STATUSES = (
    Order.Status.PAID,
    Order.Status.CONFIRMED,
    Order.Status.PREPARING,
    Order.Status.IN_PROCESS,
    Order.Status.COMPLETED,
)


def department_options():
    return [("", "Todo")] + list(
        Department.objects.filter(active=True).values_list("code", "name")
    )


def active_sale_at_filter(now=None):
    now = now or timezone.now()
    return (
        Q(sale_price__lt=F("price"))
        & (Q(sale_starts_at__isnull=True) | Q(sale_starts_at__lte=now))
        & (Q(sale_ends_at__isnull=True) | Q(sale_ends_at__gt=now))
    )


def public_products_queryset():
    return Product.objects.filter(
        active=True, department__active=True, category__active=True
    ).select_related(
        "category", "category__parent", "department",
        "condition_status", "availability_status",
    ).prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
    )


def product_search_q(query):
    return (
        Q(name__icontains=query)
        | Q(brand__icontains=query)
        | Q(model_name__icontains=query)
        | Q(category__name__icontains=query)
        | Q(category__parent__name__icontains=query)
        | Q(department__name__icontains=query)
        | Q(description__icontains=query)
        | Q(specs__icontains=query)
    )


def get_category_specifications(category, *, filterable_only=False):
    if not category:
        return []
    category_ids = [category.pk]
    if category.parent_id:
        category_ids.append(category.parent_id)
    queryset = CategorySpecification.objects.filter(category_id__in=category_ids)
    if filterable_only:
        queryset = queryset.filter(filterable=True)
    return list(queryset.order_by("category__parent_id", "position", "label"))


def extract_order_field_definitions(product, *, game=None):
    if game is not None:
        return [{
            "key": field.key,
            "label": field.label,
            "type": field.field_type,
            "required": field.required,
            "options": field.options if isinstance(field.options, list) else [],
            "help_text": field.help_text,
        } for field in game.order_fields.all()]
    definitions = [{
        "key": field.key,
        "label": field.label,
        "type": field.field_type,
        "required": field.required,
        "options": field.options if isinstance(field.options, list) else [],
    } for field in product.order_fields.all()]
    if definitions:
        return definitions
    return [{
        "key": field,
        "label": field,
        "type": ProductOrderField.FieldType.TEXT,
        "required": True,
        "options": [],
    } for field in (product.required_fields if isinstance(product.required_fields, list) else [])
        if isinstance(field, str)]


def serialize_product(product):
    return {
        "id": product.pk,
        "name": product.name,
        "sku": product.sku,
        "brand": product.brand,
        "model": product.model_name,
        "image": product.gallery_cover,
        "category": product.category.name,
        "category_id": product.category_id,
        "category_parent_id": product.category.parent_id,
        "department": product.department.code,
        "price": str(product.current_price),
        "original_price": str(product.price),
        "stock": product.is_available,
        "availability": product.availability_status.name if product.availability_status_id else "",
        "condition": product.condition_status.name if product.condition_status_id else "",
        "warranty": product.warranty,
        "role": product_role(product) if product.department.code in (Department.COMPONENTS, Department.PERIPHERALS) else None,
        "specs": product.specs if isinstance(product.specs, dict) else {},
        "required_fields": product.required_fields if isinstance(product.required_fields, list) else [],
        "order_fields": extract_order_field_definitions(product),
    }


def set_product_card_specs(products):
    products = list(products)
    category_ids = {
        category_id
        for product in products
        for category_id in (product.category_id, product.category.parent_id)
        if category_id
    }
    specs_by_category = {}
    for specification in CategorySpecification.objects.filter(
        category_id__in=category_ids
    ).order_by(F("category__parent_id").asc(nulls_first=True), "position", "label"):
        specs_by_category.setdefault(specification.category_id, []).append(
            (specification.key, specification.label)
        )
    for product in products:
        specs = product.specs if isinstance(product.specs, dict) else {}
        ordered_labels = {}
        for category_id in (product.category.parent_id, product.category_id):
            if not category_id:
                continue
            for key, label in specs_by_category.get(category_id, ()):
                ordered_labels.setdefault(key, label)
        card_specs = []
        for key, label in ordered_labels.items():
            value = specs.get(key)
            if value is not None and value != "":
                card_specs.append((
                    label,
                    "Sí" if value is True else "No" if value is False else value,
                ))
                if len(card_specs) == 2:
                    break
        product.card_specs = card_specs
    return products


def flatten_form_errors(form, fallback=""):
    return " ".join(
        message for errors in form.errors.values() for message in errors
    ) or fallback


def query_without(request, *keys):
    query = request.GET.copy()
    for key in keys:
        query.pop(key, None)
    return query.urlencode()


def csv_value(value):
    text = str(value if value is not None else "")
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def csv_export_response(filename, headers, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return response


def stock_filter_q(state):
    controlled = Q(
        inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL)
    )
    if state == "low":
        return controlled & Q(
            availability_status__code="available",
            stock_quantity__gt=0,
            stock_quantity__lte=F("stock_minimum"),
        )
    if state == "out":
        return controlled & (
            Q(availability_status__code="out")
            | Q(availability_status__code="available", stock_quantity=0)
        )
    if state == "available":
        return controlled & Q(
            availability_status__code="available",
            stock_quantity__gt=F("stock_minimum"),
        )
    if state == "no_control":
        return Q(inventory_mode=Product.InventoryMode.NONE) & ~Q(availability_status__code="on_order")
    if state == "none":
        return Q(inventory_mode=Product.InventoryMode.NONE)
    if state == "on_order":
        return Q(availability_status__code="on_order")
    return None


def superuser_required(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not request.user.is_staff or not request.user.is_superuser:
            raise PermissionDenied
        request.admin_role_keys = user_admin_roles(request.user)
        return view(request, *args, **kwargs)
    return wrapped


def admin_roles_required(*allowed_roles):
    allowed_names = {
        ADMIN_ROLES[role]["name"]
        for role in allowed_roles if role in ADMIN_ROLES
    }

    def decorate(view):
        @wraps(view)
        @login_required
        def wrapped(request, *args, **kwargs):
            user = request.user
            if user.is_superuser:
                request.admin_role_keys = user_admin_roles(user)
                return view(request, *args, **kwargs)
            if not user.is_staff:
                raise PermissionDenied
            assigned = set(user.groups.filter(
                name__in=allowed_names
            ).values_list("name", flat=True))
            for role_key in allowed_roles:
                role = ADMIN_ROLES.get(role_key)
                if role and role["name"] in assigned and user.has_perms(
                    [f"store.{permission}" for permission in role["permissions"]]
                ):
                    request.admin_role_keys = user_admin_roles(user)
                    return view(request, *args, **kwargs)
            raise PermissionDenied
        return wrapped
    return decorate


def customer_identity_expression():
    compact_phone = F("contact_phone")
    for character in (" ", "+", "-", "(", ")", "."):
        compact_phone = Replace(compact_phone, Value(character), Value(""))
    return Case(
        When(
            contact_email__gt="",
            then=ExpressionWrapper(
                Concat(Value("email:"), Lower(Trim("contact_email"))),
                output_field=CharField(),
            ),
        ),
        When(
            contact_phone__gt="",
            then=ExpressionWrapper(
                Concat(Value("phone:"), compact_phone),
                output_field=CharField(),
            ),
        ),
        default=Value(None),
        output_field=CharField(),
    )


def customer_groups():
    return Order.objects.annotate(
        identity_key=customer_identity_expression()
    ).exclude(identity_key__isnull=True).values("identity_key").annotate(
        name=Max("customer"),
        email=Max("contact_email"),
        phone=Max("contact_phone"),
        order_count=Count("pk"),
        confirmed_total=Sum(
            "total", filter=Q(status__in=CONFIRMED_SALES_STATUSES)
        ),
        latest_order=Max("created_at"),
        first_order_id=Min("pk"),
    )


def dashboard_period(request):
    today = timezone.localdate()
    period = request.GET.get("periodo", "30")
    if period not in {"7", "30", "90", "365", "year", "custom"}:
        period = "30"
    raw_start = request.GET.get("desde", "")
    raw_end = request.GET.get("hasta", "")
    start = parse_date(raw_start)
    end = parse_date(raw_end)
    errors = []
    if raw_start or raw_end or period == "custom":
        if not start or not end:
            errors.append("Selecciona ambas fechas para un período personalizado.")
        elif start > end:
            errors.append("La fecha inicial debe ser anterior a la fecha final.")
        elif (end - start).days > 365:
            errors.append("El período personalizado no puede superar 366 días.")
        else:
            return start, end, "custom", errors
    if period == "year":
        return today.replace(month=1, day=1), today, period, errors
    if period == "custom":
        return today - timedelta(days=29), today, "30", errors
    days = int(period)
    return today - timedelta(days=days - 1), today, period, errors


def visible_admin_notifications(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.is_staff:
        return AdminNotification.objects.none()
    if user.is_superuser:
        return AdminNotification.objects.all()
    categories = []
    roles = set(getattr(request, "admin_role_keys", None) or user_admin_roles(user))
    if "orders" in roles:
        categories.append(AdminNotification.Category.ORDER)
    if roles.intersection(("inventory", "orders")):
        categories.append(AdminNotification.Category.INVENTORY)
    if "reviews" in roles:
        categories.append(AdminNotification.Category.REVIEW)
    return AdminNotification.objects.filter(category__in=categories)


def admin_next_redirect(request, fallback_route, **fallback_kwargs):
    next_url = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if next_url.startswith("/admin/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(reverse(fallback_route, kwargs=fallback_kwargs or None))
