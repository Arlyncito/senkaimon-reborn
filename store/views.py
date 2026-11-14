import csv
import hashlib
import json
import re
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib import messages
from django.contrib.auth.models import Group
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.core.validators import EmailValidator
from django.db import IntegrityError, transaction
from django.db.models import Avg, Case, CharField, Count, DecimalField, Exists, ExpressionWrapper, F, IntegerField, Max, Min, OuterRef, Prefetch, Q, Sum, Value, When
from django.db.models.functions import Concat, Lower, Replace, Trim, TruncDate, TruncMonth, TruncWeek
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.forms import inlineformset_factory
from functools import wraps

from .forms import (
    AdminRoleAssignmentForm,
    CategoryForm,
    InventoryMovementForm,
    OrderInternalNoteForm,
    OrderReturnForm,
    OrderStatusUpdateForm,
    ProductForm,
    ProductImageForm,
    ProductImageFormSet,
    PromotionForm,
    RechargeGameForm,
    RechargeGameFieldFormSet,
    RechargePackageFormSet,
    ReviewForm,
    ReviewVerificationForm,
    StoreSettingsForm,
)
from .models import (
    AdminNotification,
    AdminNotificationRead,
    AvailabilityStatus,
    Category,
    CategorySpecification,
    Department,
    InventoryMovement,
    Order,
    OrderInternalNote,
    OrderLineItem,
    OrderStatusHistory,
    Product,
    ProductOrderField,
    ProductImage,
    ProductCondition,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
    Review,
    ReviewModerationEvent,
    StoreSettings,
)
from .access import ADMIN_ROLES, ensure_admin_groups, user_admin_roles
from .services import (
    ORDER_TRANSITIONS,
    add_order_internal_note,
    change_order_status,
    record_inventory_movement,
    record_order_return,
    change_review_status,
    create_admin_notification,
    delete_review as delete_review_record,
    verify_review_purchase,
)
from .pc_configurator import (
    MULTIPLE_ROLES,
    ROLE_LABELS,
    ROLE_ORDER,
    assess_configuration,
    product_role,
)

ProductImageSet = inlineformset_factory(
    Product, ProductImage, form=ProductImageForm, formset=ProductImageFormSet,
    extra=3, can_delete=True,
)


def department_options():
    return [("", "Todo")] + list(
        Department.objects.filter(active=True).values_list("code", "name")
    )


def _active_sale_at_filter(now=None):
    now = now or timezone.now()
    return (
        Q(sale_price__lt=F("price"))
        & (Q(sale_starts_at__isnull=True) | Q(sale_starts_at__lte=now))
        & (Q(sale_ends_at__isnull=True) | Q(sale_ends_at__gt=now))
    )


def _serialize_product(product):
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
        "role": product_role(product) if product.department.code == Department.COMPONENTS else None,
        "specs": product.specs if isinstance(product.specs, dict) else {},
        "required_fields": product.required_fields if isinstance(product.required_fields, list) else [],
        "order_fields": [{
            "key": field.key,
            "label": field.label,
            "type": field.field_type,
            "required": field.required,
            "options": field.options if isinstance(field.options, list) else [],
        } for field in product.order_fields.all()] or [{
            "key": field,
            "label": field,
            "type": ProductOrderField.FieldType.TEXT,
            "required": True,
            "options": [],
        } for field in (product.required_fields if isinstance(product.required_fields, list) else [])],
    }


def _set_product_card_specs(products):
    products = list(products)
    category_ids = {
        category_id
        for product in products
        for category_id in (product.category_id, product.category.parent_id)
        if category_id
    }
    labels = {}
    for specification in CategorySpecification.objects.filter(
        category_id__in=category_ids
    ).order_by("category__parent_id", "position", "label"):
        labels.setdefault(specification.key, specification.label)
    for product in products:
        specs = product.specs if isinstance(product.specs, dict) else {}
        product.card_specs = [
            (
                labels[key],
                "Sí" if value is True else "No" if value is False else value,
            )
            for key, value in specs.items()
            if key in labels and value is not None and value != ""
        ][:2]
    return products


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


def home(request):
    sale_check_time = timezone.now()
    filter_errors = []
    products = Product.objects.filter(
        active=True, department__active=True, category__active=True
    ).filter(
        recharge_package__isnull=True
    ).select_related(
        "category", "category__parent", "department", "condition_status",
        "availability_status",
    ).annotate(
        current_price_value=Case(
            When(_active_sale_at_filter(sale_check_time), then=F("sale_price")),
            default=F("price"),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        )
    )
    department = request.GET.get("departamento", "")[:60]
    category_slug = request.GET.get("categoria", "")[:90]
    search = request.GET.get("q", "").strip()[:100]
    brand = request.GET.get("marca", "").strip()[:80]
    condition = request.GET.get("condicion", "")[:60]
    availability = request.GET.get("disponibilidad", "")[:60]
    discounted = request.GET.get("ofertas") == "1"
    minimum, maximum = request.GET.get("min", "")[:24], request.GET.get("max", "")[:24]
    ordering = request.GET.get("orden", "")[:20]

    selected_department_object = Department.objects.filter(
        code=department, active=True
    ).first() if department else None
    if selected_department_object:
        products = products.filter(department=selected_department_object)
    elif department:
        products = products.none()
        filter_errors.append("El departamento seleccionado no está disponible.")
    selected_category = None
    if category_slug:
        selected_category = Category.objects.filter(
            slug=category_slug, active=True, department__active=True
        ).select_related("parent", "department").first()
        if selected_category:
            if (
                selected_department_object
                and selected_category.department_id != selected_department_object.pk
            ):
                products = products.none()
                filter_errors.append(
                    "La categoría seleccionada no pertenece al departamento elegido."
                )
            else:
                selected_category_ids = [selected_category.pk]
                if not selected_category.parent_id:
                    selected_category_ids.extend(
                        selected_category.children.filter(active=True).values_list(
                            "pk", flat=True
                        )
                    )
                products = products.filter(category_id__in=selected_category_ids)
        else:
            products = products.none()
            filter_errors.append("La categoría seleccionada no está disponible.")
    if search:
        search_match = (
            Q(name__icontains=search) | Q(brand__icontains=search)
            | Q(model_name__icontains=search) | Q(category__name__icontains=search)
            | Q(category__parent__name__icontains=search)
            | Q(department__name__icontains=search) | Q(description__icontains=search)
            | Q(specs__icontains=search)
        )
        products = products.filter(search_match)
    if brand:
        products = products.filter(brand__iexact=brand)
    if condition:
        if ProductCondition.objects.filter(
            code=condition, active=True, products__active=True,
            products__department__active=True, products__category__active=True,
        ).exists():
            products = products.filter(condition_status__code=condition)
        else:
            filter_errors.append("La condición seleccionada no está disponible.")
    if availability:
        if AvailabilityStatus.objects.filter(
            code=availability, active=True, products__active=True,
            products__department__active=True, products__category__active=True,
        ).exists():
            products = products.filter(availability_status__code=availability)
        else:
            filter_errors.append("La disponibilidad seleccionada no está disponible.")
    if discounted:
        products = products.filter(_active_sale_at_filter(sale_check_time))

    for raw, comparison in ((minimum, "gte"), (maximum, "lte")):
        if raw:
            try:
                amount = Decimal(raw)
                if amount.is_finite() and amount >= 0:
                    products = products.filter(**{f"current_price_value__{comparison}": amount})
                else:
                    filter_errors.append("Los límites de precio deben ser números positivos.")
            except InvalidOperation:
                filter_errors.append("Se ignoró un límite de precio inválido.")

    category_specifications = []
    if selected_category:
        category_ids = [selected_category.pk]
        if selected_category.parent_id:
            category_ids.append(selected_category.parent_id)
        category_specifications = list(
            CategorySpecification.objects.filter(
                category_id__in=category_ids, filterable=True
            ).order_by("category__parent_id", "position", "label")
        )
    facet_values = {}
    filter_values = {
        f"spec_{specification.key}": request.GET.get(
            f"spec_{specification.key}", ""
        )[:100]
        for specification in category_specifications
    }
    for specification in category_specifications:
        key = specification.key
        values = list(
            products.order_by().values_list(f"specs__{key}", flat=True).distinct()
        )
        values = [value for value in values if value is not None and value != ""]
        if specification.field_type == CategorySpecification.FieldType.CHOICE:
            available_values = [value for value in specification.options if value in values]
            selected = filter_values[f"spec_{key}"]
            if selected in specification.options and selected not in available_values:
                available_values.append(selected)
            values = available_values
        elif specification.field_type == CategorySpecification.FieldType.BOOLEAN:
            values = [
                (value, "Sí" if value else "No")
                for value in (True, False) if value in values
            ]
            selected = filter_values[f"spec_{key}"]
            if selected in ("true", "false") and not any(
                str(value).lower() == selected for value, _ in values
            ):
                values.append((selected == "true", "Sí" if selected == "true" else "No"))
        elif specification.field_type == CategorySpecification.FieldType.NUMBER:
            numeric_values = set()
            for value in values:
                try:
                    number = Decimal(str(value))
                    if number.is_finite() and number >= 0:
                        numeric_values.add(format(number.normalize(), "f"))
                except InvalidOperation:
                    continue
            values = sorted(numeric_values, key=Decimal)[:30]
            selected = filter_values[f"spec_{key}"]
            if selected and selected not in values:
                values.append(selected)
        else:
            values = sorted({str(value) for value in values}, key=str.casefold)[:30]
            selected = filter_values[f"spec_{key}"]
            if selected and selected not in values:
                values.append(selected)
        facet_values[key] = values

    for specification in category_specifications:
        key = specification.key
        value = filter_values[f"spec_{key}"]
        if value is None or value == "":
            continue
        if specification.field_type == CategorySpecification.FieldType.NUMBER:
            try:
                parsed_value = Decimal(value)
                if not parsed_value.is_finite() or parsed_value < 0:
                    filter_errors.append(
                        f"El filtro «{specification.label}» requiere un número válido."
                    )
                    continue
                value = format(parsed_value.normalize(), "f")
            except InvalidOperation:
                filter_errors.append(
                    f"El filtro «{specification.label}» requiere un número válido."
                )
                continue
        elif specification.field_type == CategorySpecification.FieldType.BOOLEAN:
            if value not in ("true", "false"):
                filter_errors.append(f"El valor del filtro «{specification.label}» no es válido.")
                continue
            value = value == "true"
        elif specification.field_type == CategorySpecification.FieldType.CHOICE:
            if value not in specification.options:
                filter_errors.append(f"El valor del filtro «{specification.label}» no es válido.")
                continue
        elif value not in facet_values[key]:
            filter_errors.append(f"El valor del filtro «{specification.label}» no está disponible.")
            continue
        products = products.filter(**{f"specs__{key}": value})

    if ordering and ordering not in (
        "precio-asc", "precio-desc", "nombre", "descuento", "recientes"
    ):
        filter_errors.append("El orden seleccionado no es válido; se mostrarán los recomendados.")
    if ordering == "precio-asc":
        products = products.order_by("current_price_value", "name")
    elif ordering == "precio-desc":
        products = products.order_by("-current_price_value", "name")
    elif ordering == "nombre":
        products = products.order_by("name")
    elif ordering == "descuento":
        products = products.annotate(
            discount_percent_value=Case(
                When(
                    _active_sale_at_filter(sale_check_time), price__gt=0,
                    then=ExpressionWrapper(
                        (F("price") - F("sale_price")) * Decimal("100") / F("price"),
                        output_field=DecimalField(max_digits=5, decimal_places=2),
                    ),
                ),
                default=Value(0, output_field=DecimalField(max_digits=5, decimal_places=2)),
            )
        ).order_by("-discount_percent_value", "name")
    elif ordering == "recientes":
        products = products.order_by("-created_at")
    else:
        products = products.order_by("-featured", "name")

    products = products.prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
    )
    page_obj = Paginator(products, 16).get_page(request.GET.get("page"))
    config = StoreSettings.current()
    categories = Category.objects.filter(
        active=True, department__active=True,
        products__active=True, products__recharge_package__isnull=True,
    ).select_related("parent", "department").distinct()
    category_options = Q(
        active=True,
        department__active=True,
        products__active=True,
        products__recharge_package__isnull=True,
    )
    if selected_department_object:
        category_options &= Q(department=selected_department_object)
    if selected_category:
        category_options |= Q(pk=selected_category.pk)
    filter_categories = Category.objects.filter(category_options).select_related(
        "parent", "department"
    ).distinct()
    show_home_sections = bool(
        not department and not selected_category and not search
        and not discounted and not request.GET.get("favoritos")
    )
    home_offers = []
    featured_brands = []
    if show_home_sections:
        home_offers = list(Product.objects.filter(
            active=True,
            department__active=True,
            category__active=True,
            recharge_package__isnull=True,
        ).filter(
            _active_sale_at_filter(sale_check_time)
        ).annotate(
            discount_percent_value=ExpressionWrapper(
                (F("price") - F("sale_price")) * Value(100.0) / F("price"),
                output_field=DecimalField(max_digits=5, decimal_places=2),
            )
        ).select_related(
            "category", "category__parent", "department", "condition_status",
            "availability_status",
        ).prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
            Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
        ).order_by("-discount_percent_value", "name")[:4])
        featured_brands = list(Product.objects.filter(
            active=True,
            department__active=True,
            category__active=True,
            recharge_package__isnull=True,
        ).exclude(
            brand=""
        ).values("brand").annotate(
            product_count=Count("pk")
        ).order_by("-product_count", "brand")[:6])

    featured_products = Product.objects.filter(
        active=True, featured=True, department__active=True, category__active=True
    ).filter(
        recharge_package__isnull=True
    ).select_related(
        "category", "category__parent", "department", "condition_status",
        "availability_status",
    ).prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
    )
    home_offer_ids = [product.pk for product in home_offers]
    if home_offer_ids:
        featured_products = featured_products.exclude(pk__in=home_offer_ids)
    featured = list(featured_products[:4])
    latest_products = []
    best_sellers = []
    if show_home_sections:
        best_sellers = list(Product.objects.filter(
            active=True, department__active=True, category__active=True,
            recharge_package__isnull=True,
            order_lines__order__status__in=(
                Order.Status.CONFIRMED,
                Order.Status.PREPARING,
                Order.Status.IN_PROCESS,
                Order.Status.COMPLETED,
            ),
        ).exclude(
            pk__in=[product.pk for product in featured] + home_offer_ids
        ).annotate(
            units_sold=Sum("order_lines__quantity"),
            latest_sale=Max("order_lines__order__created_at"),
        ).select_related(
            "category", "category__parent", "department", "condition_status",
            "availability_status",
        ).prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
            Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
        ).order_by("-units_sold", "-latest_sale", "name")[:4])
        latest_products = list(Product.objects.filter(
            active=True, department__active=True, category__active=True,
            recharge_package__isnull=True,
        ).exclude(
            pk__in=[
                product.pk for product in featured + best_sellers + home_offers
            ]
        ).select_related(
            "category", "category__parent", "department", "condition_status",
            "availability_status",
        ).prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
            Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
        ).order_by("-created_at", "name")[:4])
    all_card_products = (
        list(page_obj.object_list) + featured + home_offers
        + latest_products + best_sellers
    )
    _set_product_card_specs(all_card_products)
    card_product_by_id = {}
    for product in all_card_products:
        card_product_by_id.setdefault(product.pk, product)
    payload_products = list(card_product_by_id.values())
    product_payload = [_serialize_product(product) for product in payload_products]
    pagination_parameters = request.GET.copy()
    pagination_parameters.pop("page", None)
    pagination_parameters.pop("ajax", None)
    category_filters = [{
        "specification": specification,
        "values": facet_values[specification.key],
        "selected": filter_values[f"spec_{specification.key}"],
    } for specification in category_specifications if facet_values[specification.key]]
    catalog_products = Product.objects.filter(
        active=True, department__active=True, category__active=True
    ).filter(
        recharge_package__isnull=True
    )
    if department:
        catalog_products = catalog_products.filter(department__code=department)
    if selected_category:
        catalog_products = catalog_products.filter(category_id=selected_category.pk)
    available_brands = catalog_products.exclude(
        brand=""
    ).values_list("brand", flat=True).distinct().order_by("brand")
    filter_departments = [("", "Todos")] + list(
        Department.objects.filter(
            active=True, products__active=True, products__category__active=True,
            products__recharge_package__isnull=True,
        ).distinct().values_list("code", "name")
    )
    if department and Department.objects.filter(code=department, active=True).exists() and not any(
        code == department for code, _ in filter_departments
    ):
        filter_departments.append((
            department,
            Department.objects.get(code=department).name,
        ))
    availability_codes = catalog_products.values_list(
        "availability_status__code", flat=True
    ).distinct()
    condition_codes = catalog_products.exclude(
        condition_status__isnull=True
    ).values_list("condition_status__code", flat=True).distinct()
    availability_statuses = AvailabilityStatus.objects.filter(
        active=True, code__in=availability_codes
    )
    condition_statuses = ProductCondition.objects.filter(
        active=True, code__in=condition_codes
    )
    has_discounts = catalog_products.filter(
        _active_sale_at_filter(sale_check_time)
    ).exists() if department or selected_category else Product.objects.filter(
        active=True, department__active=True, category__active=True,
    ).filter(
        _active_sale_at_filter(sale_check_time)
    ).filter(
        recharge_package__isnull=True
    ).exists()
    context = {
        "config": config,
        "departments": department_options(),
        "department_cards": Department.objects.filter(active=True).order_by(
            "position", "name"
        ),
        "categories": categories,
        "filter_categories": filter_categories,
        "products": page_obj.object_list,
        "page_obj": page_obj,
        "featured": featured,
        "home_offers": home_offers,
        "featured_brands": featured_brands,
        "latest_products": latest_products,
        "best_sellers": best_sellers,
        "recharge_games": RechargeGame.objects.filter(
            active=True,
            packages__active=True,
            packages__product__active=True,
            packages__product__department__active=True,
            packages__product__category__active=True,
        ).distinct().order_by("-featured", "position", "name").prefetch_related(
            Prefetch(
                "packages",
                queryset=RechargePackage.objects.filter(
                    active=True,
                    product__active=True,
                    product__department__active=True,
                    product__category__active=True,
                ).select_related("product", "product__availability_status"),
            )
        )[:4],
        "brands": available_brands,
        "filter_departments": filter_departments,
        "availability_statuses": availability_statuses,
        "condition_statuses": condition_statuses,
        "selected_department": department,
        "selected_department_object": selected_department_object,
        "selected_category": category_slug,
        "selected_category_object": selected_category,
        "selected_brand": brand,
        "selected_condition": condition,
        "search": search,
        "discounted": discounted,
        "results_count": page_obj.paginator.count,
        "approved_reviews": Review.objects.filter(
            status=Review.Status.APPROVED
        ).select_related("product")[:6],
        "product_payload": product_payload,
        "category_specifications": category_specifications,
        "filter_values": filter_values,
        "facet_values": facet_values,
        "category_filters": category_filters,
        "has_discounts": has_discounts,
        "filter_errors": filter_errors,
        "pagination_query": pagination_parameters.urlencode(),
    }
    if request.GET.get("ajax") == "1":
        return JsonResponse({
            "html": render_to_string(
                "store/_catalog_results.html", context, request=request
            ),
            "count": page_obj.paginator.count,
            "products": product_payload,
            "errors": filter_errors,
        })
    return render(request, "store/home.html", context)


def product_detail(request, slug):
    product = get_object_or_404(
        Product.objects.select_related(
            "category", "category__parent", "department", "condition_status",
            "availability_status",
        ).prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
            Prefetch("order_fields", queryset=ProductOrderField.objects.order_by("position", "pk")),
        ),
        slug=slug, active=True, category__active=True, department__active=True,
    )
    try:
        recharge_package = product.recharge_package
    except RechargePackage.DoesNotExist:
        recharge_package = None
    if recharge_package:
        if recharge_package.active and recharge_package.game.active:
            return redirect("store:recharge_game", slug=recharge_package.game.slug)
        raise Http404
    uploaded_images = list(product.images.all())
    primary_image = next(
        (image for image in uploaded_images if image.is_primary), None
    )
    if primary_image is None:
        primary_image = uploaded_images[0] if uploaded_images else None
    gallery = []
    if primary_image:
        gallery.append({"url": primary_image.image.url, "alt": primary_image.alt_text or product.name})
    elif product.image:
        gallery.append({"url": product.image.url, "alt": product.name})
    for image in uploaded_images:
        if image != primary_image:
            gallery.append({"url": image.image.url, "alt": image.alt_text or product.name})
    if product.image and (not gallery or gallery[0]["url"] != product.image.url):
        gallery.append({"url": product.image.url, "alt": product.name})
    if isinstance(product.gallery, list):
        gallery.extend(
            {"url": url, "alt": product.name}
            for url in product.gallery if isinstance(url, str) and url.startswith(("https://", "/"))
        )
    category_ids = [product.category_id]
    if product.category.parent_id:
        category_ids.append(product.category.parent_id)
    labels = {
        item.key: item.label
        for item in CategorySpecification.objects.filter(category_id__in=category_ids)
    }
    specs = product.specs if isinstance(product.specs, dict) else {}
    display_specs = [
        (
            labels.get(key, key.replace("_", " ").capitalize()),
            "Sí" if value is True else "No" if value is False else value,
        )
        for key, value in specs.items()
    ]
    config = StoreSettings.current()
    general_warranty = config.warranty_policy.strip()
    if "BORRADOR" in general_warranty.upper():
        general_warranty = ""
    product_reviews = Review.objects.filter(
        product=product, status=Review.Status.APPROVED
    )
    review_stats = product_reviews.aggregate(
        count=Count("pk"), average=Avg("rating")
    )
    review_distribution = {
        row["rating"]: row["count"]
        for row in product_reviews.values("rating").annotate(count=Count("pk"))
    }
    product_reviews = product_reviews.select_related("product")[:100]
    return render(request, "store/product.html", {
        "product": product, "config": config,
        "departments": department_options(), "gallery": gallery,
        "display_specs": display_specs, "general_warranty": general_warranty,
        "product_payload": [_serialize_product(product)],
        "reviews": product_reviews,
        "review_count": review_stats["count"],
        "review_average": review_stats["average"],
        "review_distribution": review_distribution,
        "review_distribution_rows": [
            {
                "rating": rating,
                "count": review_distribution.get(rating, 0),
                "percent": (
                    review_distribution.get(rating, 0) * 100 // review_stats["count"]
                    if review_stats["count"] else 0
                ),
            }
            for rating in range(5, 0, -1)
        ],
        "review_form": ReviewForm(initial={"product": product.pk}),
    })


@require_GET
def recharge_games(request):
    games = RechargeGame.objects.filter(
        active=True,
        packages__active=True,
        packages__product__active=True,
        packages__product__department__active=True,
        packages__product__category__active=True,
    ).distinct().order_by("-featured", "position", "name").prefetch_related(
        Prefetch(
            "packages",
            queryset=RechargePackage.objects.filter(
                active=True,
                product__active=True,
                product__department__active=True,
                product__category__active=True,
            ).select_related("product", "product__availability_status"),
        )
    )
    query = request.GET.get("q", "").strip()[:100]
    if query:
        games = games.filter(Q(name__icontains=query) | Q(description__icontains=query))
    return render(request, "store/recharge_games.html", {
        "config": StoreSettings.current(),
        "departments": department_options(),
        "games": games,
        "search": query,
    })


@require_GET
def recharge_game(request, slug):
    game = get_object_or_404(
        RechargeGame.objects.filter(
            active=True,
            packages__active=True,
            packages__product__active=True,
            packages__product__department__active=True,
            packages__product__category__active=True,
        ).prefetch_related(
            Prefetch(
                "order_fields",
                queryset=RechargeGameField.objects.order_by("position", "pk"),
            ),
            Prefetch(
                "packages",
                queryset=RechargePackage.objects.filter(
                    active=True,
                    product__active=True,
                    product__department__active=True,
                    product__category__active=True,
                ).select_related(
                    "product", "product__department", "product__category",
                    "product__availability_status",
                ).prefetch_related(
                    "product__order_fields",
                    Prefetch(
                        "product__images",
                        queryset=ProductImage.objects.order_by("position", "pk"),
                    )
                ),
            ),
        ),
        slug=slug,
    )
    packages = list(game.packages.all())
    product_payload = []
    for package in packages:
        serialized = _serialize_product(package.product)
        serialized["order_fields"] = [{
            "key": field.key,
            "label": field.label,
            "type": field.field_type,
            "required": field.required,
            "options": field.options if isinstance(field.options, list) else [],
            "help_text": field.help_text,
        } for field in game.order_fields.all()]
        product_payload.append(serialized)
    return render(request, "store/recharge_game.html", {
        "config": StoreSettings.current(),
        "departments": department_options(),
        "game": game,
        "packages": packages,
        "product_payload": product_payload,
    })


@require_GET
def search_suggestions(request):
    query = request.GET.get("q", "").strip()[:80]
    if len(query) < 2:
        return JsonResponse({"results": []})
    search_match = Q(
        name__icontains=query
    ) | Q(
        brand__icontains=query
    ) | Q(
        model_name__icontains=query
    ) | Q(
        category__name__icontains=query
    ) | Q(
        category__parent__name__icontains=query
    ) | Q(
        department__name__icontains=query
    ) | Q(
        description__icontains=query
    ) | Q(
        specs__icontains=query
    )
    products = Product.objects.filter(
        active=True, department__active=True, category__active=True,
    ).filter(search_match).select_related(
        "category", "department"
    ).order_by("-featured", "name")[:8]
    return JsonResponse({
        "results": [{
            "name": product.name,
            "category": product.category.name,
            "department": product.department.name,
            "url": f"/producto/{product.slug}/",
        } for product in products],
    })


@require_GET
def component_catalog(request):
    products = Product.objects.filter(
        active=True, department__code=Department.COMPONENTS,
        department__active=True, category__active=True,
        availability_status__code="available",
    ).select_related(
        "category", "category__parent", "department", "condition_status",
        "availability_status",
    ).prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        "order_fields",
    ).order_by(
        "category__position", "name"
    )
    page_obj = Paginator(products, 100).get_page(request.GET.get("page"))
    catalog_products = [
        _serialize_product(product)
        for product in page_obj.object_list
        if product.is_available and product_role(product)
    ]
    return JsonResponse({
        "next": page_obj.next_page_number() if page_obj.has_next() else None,
        "products": catalog_products,
    })


def _requested_product_ids(raw_value, maximum):
    if not raw_value:
        return [], None
    raw_ids = str(raw_value).split(",")
    if len(raw_ids) > maximum or any(
        not value.isdigit() or int(value) <= 0 for value in raw_ids
    ):
        return [], f"Selecciona como máximo {maximum} productos válidos."
    return list(dict.fromkeys(int(value) for value in raw_ids)), None


def _public_products_by_ids(product_ids):
    products = Product.objects.filter(
        pk__in=product_ids, active=True, department__active=True, category__active=True
    ).select_related(
        "category", "category__parent", "department",
        "condition_status", "availability_status",
    ).prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        "order_fields",
    )
    by_id = {product.pk: product for product in products}
    return [by_id[pk] for pk in product_ids if pk in by_id]


def favorite_list(request):
    product_ids, error = _requested_product_ids(request.GET.get("ids", ""), 100)
    products = _set_product_card_specs(_public_products_by_ids(product_ids))
    found_ids = {product.pk for product in products}
    missing_count = len(set(product_ids) - found_ids)
    config = StoreSettings.current()
    return render(request, "store/favorites.html", {
        "products": products,
        "product_payload": [_serialize_product(product) for product in products],
        "favorite_ids": product_ids,
        "missing_count": missing_count,
        "request_error": error,
        "config": config,
        "departments": department_options(),
    })


def _comparison_best_index(key, values):
    normalized_key = key.casefold().replace("-", "_")
    higher_is_better = {
        "cores", "threads", "vram_gb", "capacity_gb", "frequency_mhz",
        "max_frequency", "base_frequency", "read_speed_mbps", "write_speed_mbps",
        "dpi", "refresh_rate_hz", "module_count",
    }
    lower_is_better = {"latency", "response_ms", "noise_db"}
    if normalized_key not in higher_is_better | lower_is_better or not values:
        return None
    parsed = []
    unit = None
    for value in values:
        if value in ("No disponible", "Sí", "No"):
            return None
        match = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*([a-zA-Z%]*)\s*", str(value))
        if not match:
            return None
        try:
            number = Decimal(match.group(1).replace(",", "."))
        except InvalidOperation:
            return None
        current_unit = match.group(2).casefold()
        if not number.is_finite() or (unit is not None and current_unit != unit):
            return None
        unit = current_unit
        parsed.append(number)
    best = min(parsed) if normalized_key in lower_is_better else max(parsed)
    return parsed.index(best)


def compare_products(request):
    product_ids, error = _requested_product_ids(request.GET.get("ids", ""), 4)
    products = _public_products_by_ids(product_ids)
    if len(products) != len(product_ids):
        error = "Uno o más productos ya no están publicados."
    if len({product.category_id for product in products}) > 1:
        error = "Solo se pueden comparar productos de la misma categoría."

    labels = {
        specification.key: specification.label
        for specification in CategorySpecification.objects.filter(
            category_id__in={
                category_id
                for product in products
                for category_id in (
                    product.category_id, product.category.parent_id
                )
                if category_id
            }
        )
    }
    rows = []

    def add_row(label, values, key=""):
        normalized_values = [
            "No disponible" if value is None or value == "" else
            "Sí" if value is True else "No" if value is False else str(value)
            for value in values
        ]
        best_index = _comparison_best_index(key, normalized_values) if key else None
        rows.append({
            "label": label,
            "values": normalized_values,
            "differs": len(set(normalized_values)) > 1,
            "best_index": best_index,
        })

    for key, label, getter in (
        ("brand", "Marca", lambda product: product.brand),
        ("model", "Modelo", lambda product: product.model_name),
        ("price", "Precio actual", lambda product: f"${product.current_price:.2f}"),
        ("original_price", "Precio de lista", lambda product: f"${product.price:.2f}"),
        ("availability", "Disponibilidad", lambda product: (
            product.availability_status.name if product.availability_status_id else None
        )),
        ("condition", "Condición", lambda product: (
            product.condition_status.name if product.condition_status_id else None
        )),
        ("warranty", "Garantía", lambda product: (
            product.warranty or None
        )),
    ):
        add_row(label, [getter(product) for product in products], key)

    spec_keys = list(dict.fromkeys(
        key
        for product in products
        for key in (product.specs.keys() if isinstance(product.specs, dict) else [])
    ))
    for key in spec_keys:
        add_row(
            labels.get(key, key.replace("_", " ").capitalize()),
            [
                (product.specs or {}).get(key)
                if isinstance(product.specs, dict) else None
                for product in products
            ],
            key,
        )
    return render(request, "store/compare.html", {
        "products": products,
        "product_ids": product_ids,
        "rows": rows,
        "request_error": error,
        "departments": department_options(),
        "config": StoreSettings.current(),
    })


@require_POST
def configurator_summary(request):
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "La solicitud no tiene un formato válido."}, status=400)
    if not isinstance(payload, dict) or not isinstance(payload.get("selections"), list):
        return JsonResponse({"error": "Envía una lista de componentes válida."}, status=400)
    selections = payload["selections"]
    if len(selections) > len(ROLE_ORDER) + 10:
        return JsonResponse({"error": "La configuración supera el límite de componentes."}, status=400)

    by_role = {}
    product_ids = []
    seen_roles = set()
    seen_product_ids = set()
    for item in selections:
        if not isinstance(item, dict):
            return JsonResponse({"error": "Hay una selección inválida."}, status=400)
        role = item.get("role")
        raw_id = item.get("id")
        if role not in ROLE_ORDER or isinstance(raw_id, bool) or not str(raw_id).isdigit():
            return JsonResponse({"error": "La categoría o producto seleccionado no es válido."}, status=400)
        if role in seen_roles and role not in MULTIPLE_ROLES:
            return JsonResponse({"error": f"Solo se admite un componente en «{ROLE_LABELS[role]}»."}, status=400)
        product_id = int(raw_id)
        if product_id in seen_product_ids:
            return JsonResponse({"error": "No repitas un producto en la configuración."}, status=400)
        seen_roles.add(role)
        seen_product_ids.add(product_id)
        product_ids.append(product_id)
        by_role.setdefault(role, [])

    products = Product.objects.filter(
        pk__in=product_ids,
        active=True,
        department__active=True,
        category__active=True,
        availability_status__code="available",
        department__code=Department.COMPONENTS,
    ).select_related(
        "category", "category__parent", "department", "condition_status",
        "availability_status",
    ).prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
        "order_fields",
    )
    products_by_id = {product.pk: product for product in products}
    if len(products_by_id) != len(set(product_ids)):
        return JsonResponse({
            "error": "Uno o más componentes ya no están publicados o disponibles. Actualiza la selección."
        }, status=409)

    serialized_by_id = {}
    for item in selections:
        product = products_by_id[int(item["id"])]
        if not product.is_available:
            return JsonResponse({
                "error": f"{product.name} ya no tiene existencias disponibles. Actualiza la selección."
            }, status=409)
        if product_role(product) != item["role"]:
            return JsonResponse({
                "error": f"{product.name} no corresponde a la sección seleccionada."
            }, status=400)
        by_role[item["role"]].append(product)
        serialized_by_id[product.pk] = _serialize_product(product)

    total = sum(
        (product.current_price for product in products_by_id.values()),
        Decimal("0"),
    )
    compatibility = assess_configuration(by_role)
    return JsonResponse({
        "items": [
            {
                **serialized_by_id[int(item["id"])],
                "role": item["role"],
                "role_label": ROLE_LABELS[item["role"]],
            }
            for item in selections
        ],
        "total": f"{total:.2f}",
        "compatibility": compatibility,
    })


@superuser_required
@require_GET
def department_categories(request):
    department_id = request.GET.get("department", "")
    if not department_id.isdigit():
        return JsonResponse({"error": "Selecciona un departamento válido."}, status=400)
    if not Department.objects.filter(pk=department_id).exists():
        return JsonResponse({"error": "El departamento seleccionado no existe."}, status=404)
    categories = Category.objects.filter(
        department_id=department_id
    ).select_related("parent").order_by("position", "name")
    return JsonResponse({
        "categories": [{
            "id": category.pk,
            "label": (
                f"{category.parent.name} / {category.name}"
                if category.parent_id else category.name
            ),
        } for category in categories],
    })


@superuser_required
@require_GET
def category_specification_schema(request, pk):
    category = get_object_or_404(Category.objects.select_related("parent"), pk=pk)
    category_ids = [category.pk]
    if category.parent_id:
        category_ids.append(category.parent_id)
    fields = CategorySpecification.objects.filter(
        category_id__in=category_ids
    ).order_by("category__parent_id", "position", "label")
    return JsonResponse({
        "fields": [{
            "key": item.key,
            "label": item.label,
            "type": item.field_type,
            "required": item.required,
            "options": item.options if isinstance(item.options, list) else [],
        } for item in fields],
    })


def legal_page(request, kind):
    config = StoreSettings.current()
    title, content = (
        ("Términos y condiciones", config.terms)
        if kind == "terms" else ("Política de garantía", config.warranty_policy)
    )
    return render(request, "store/legal.html", {
        "config": config, "departments": department_options(),
        "title": title, "content": content,
    })


@require_POST
def create_order(request):
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "La solicitud no tiene un formato válido."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "La solicitud debe ser un objeto JSON."}, status=400)
    if not StoreSettings.current().whatsapp:
        return JsonResponse({"error": "La tienda todavía no ha configurado su WhatsApp."}, status=503)
    items = payload.get("items")
    if not isinstance(items, list) or not items or len(items) > 40:
        return JsonResponse({"error": "El carrito está vacío o supera el límite permitido."}, status=400)

    client_token = None
    raw_token = payload.get("client_token")
    if raw_token:
        try:
            client_token = uuid.UUID(str(raw_token))
        except (ValueError, TypeError, AttributeError):
            return JsonResponse({"error": "La clave del pedido no tiene un formato válido."}, status=400)
        existing_order = Order.objects.filter(client_token=client_token).first()
        if existing_order:
            return _order_creation_response(existing_order, created=False)

    customer = str(payload.get("customer", "")).strip()
    contact_phone = str(payload.get("contact_phone", "")).strip()
    contact_email = str(payload.get("contact_email", "")).strip()
    notes = str(payload.get("notes", "")).strip()
    if not customer or len(customer) > 100:
        return JsonResponse({"error": "Indica tu nombre (máximo 100 caracteres)."}, status=400)
    if (
        len(contact_phone) < 6
        or len(contact_phone) > 24
        or not re.fullmatch(r"[0-9+()\-\s]+", contact_phone)
        or len(re.sub(r"\D", "", contact_phone)) < 6
    ):
        return JsonResponse({"error": "Indica un teléfono de contacto válido."}, status=400)
    if len(contact_email) > 254:
        return JsonResponse({"error": "El correo supera el máximo permitido."}, status=400)
    if contact_email:
        try:
            EmailValidator()(contact_email)
        except ValidationError:
            return JsonResponse({"error": "El correo de contacto no es válido."}, status=400)
    if len(notes) > 400:
        return JsonResponse({"error": "Las observaciones no pueden superar 400 caracteres."}, status=400)

    try:
        product_ids = set()
        for item in items:
            if not isinstance(item, dict):
                return JsonResponse({"error": "Hay un artículo inválido en el carrito."}, status=400)
            raw_id = item.get("id")
            if isinstance(raw_id, bool) or not str(raw_id).isdigit():
                return JsonResponse({"error": "Un producto del carrito no es válido."}, status=400)
            product_ids.add(int(raw_id))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Un producto del carrito no es válido."}, status=400)
    products = Product.objects.filter(
        pk__in=product_ids, active=True, department__active=True, category__active=True
    ).select_related(
        "availability_status"
    ).prefetch_related("order_fields").in_bulk()
    recharge_packages = RechargePackage.objects.filter(
        product_id__in=product_ids
    ).select_related("game").prefetch_related("game__order_fields").in_bulk(
        field_name="product_id"
    )
    quantities_by_product = {}
    clean_items = []
    for item in items:
        product = products.get(int(item["id"]))
        try:
            quantity = int(item.get("quantity", 0))
        except (ValueError, TypeError):
            quantity = 0
        package = recharge_packages.get(product.pk) if product else None
        if (
            product is None or not product.is_available or not 1 <= quantity <= 99
            or (
                package is not None
                and (not package.active or not package.game.active)
            )
        ):
            return JsonResponse({"error": "Revisa la disponibilidad y cantidad de tus productos."}, status=400)
        if isinstance(item.get("quantity"), bool) or str(item.get("quantity", "")).strip() != str(quantity):
            return JsonResponse({"error": "La cantidad debe ser un entero positivo."}, status=400)
        quantities_by_product[product.pk] = quantities_by_product.get(product.pk, 0) + quantity
        customer_data = item.get("data", {})
        if not isinstance(customer_data, dict):
            return JsonResponse({"error": "Los datos del servicio no tienen un formato válido."}, status=400)

        definitions = [{
            "key": field.key, "label": field.label, "type": field.field_type,
            "required": field.required, "options": field.options,
        } for field in package.game.order_fields.all()] if package else [{
            "key": field.key, "label": field.label, "type": field.field_type,
            "required": field.required, "options": field.options,
        } for field in product.order_fields.all()]
        if not definitions:
            definitions = [{
                "key": field, "label": field, "type": ProductOrderField.FieldType.TEXT,
                "required": True, "options": [],
            } for field in (product.required_fields if isinstance(product.required_fields, list) else [])
            if isinstance(field, str)]
        details = {}
        for definition in definitions:
            raw_value = customer_data.get(
                definition["key"], customer_data.get(definition["label"], "")
            )
            if isinstance(raw_value, str):
                value = raw_value.strip()
            elif isinstance(raw_value, bool):
                value = raw_value
            elif raw_value is None:
                value = ""
            else:
                value = str(raw_value).strip()
            if value == "":
                if definition["required"]:
                    return JsonResponse({
                        "error": f"Completa el campo «{definition['label']}» para {product.name}."
                    }, status=400)
                continue
            if definition["type"] == ProductOrderField.FieldType.TEXT:
                if not isinstance(value, str) or len(value) > 160:
                    return JsonResponse({"error": f"El campo «{definition['label']}» no es válido."}, status=400)
            elif definition["type"] == ProductOrderField.FieldType.NUMBER:
                try:
                    number = Decimal(str(value))
                except InvalidOperation:
                    return JsonResponse({"error": f"El campo «{definition['label']}» debe ser numérico."}, status=400)
                if not number.is_finite() or number < 0:
                    return JsonResponse({"error": f"El campo «{definition['label']}» debe ser un número no negativo."}, status=400)
                value = format(number.normalize(), "f")
            elif definition["type"] == ProductOrderField.FieldType.CHOICE:
                options = definition["options"]
                if (
                    not isinstance(value, str)
                    or not isinstance(options, list)
                    or value not in options
                ):
                    return JsonResponse({"error": f"Selecciona una opción válida para «{definition['label']}»."}, status=400)
            elif definition["type"] == ProductOrderField.FieldType.BOOLEAN:
                if value not in (True, False, "true", "false", "yes", "no", "sí", "si"):
                    return JsonResponse({"error": f"El campo «{definition['label']}» requiere Sí o No."}, status=400)
                value = value if isinstance(value, bool) else value.lower() in ("true", "yes", "sí", "si")
            details[definition["label"]] = value
        clean_items.append((product, quantity, details))

    for product_id, requested_quantity in quantities_by_product.items():
        product = products[product_id]
        if (
            product.inventory_mode != Product.InventoryMode.NONE
            and product.availability_status.code == "available"
            and requested_quantity > product.stock_quantity
        ):
            return JsonResponse({
                "error": f"Solo hay {product.stock_quantity} unidades disponibles de {product.name}."
            }, status=409)

    saved_items = []
    total = Decimal("0")
    subtotal = Decimal("0")
    discount_total = Decimal("0")
    for product, quantity, details in clean_items:
        price = product.price
        discount_per_unit = price - product.current_price
        line_subtotal = price * quantity
        line_discount = discount_per_unit * quantity
        line_total = line_subtotal - line_discount
        subtotal += line_subtotal
        discount_total += line_discount
        total += line_total
        saved_items.append({
            "product_id": product.pk,
            "sku": product.sku, "name": product.name, "quantity": quantity,
            "price": str(product.current_price),
            "unit_price": str(price),
            "discount_per_unit": str(discount_per_unit),
            "discount": str(line_discount),
            "line_total": str(line_total), "data": details,
        })

    try:
        with transaction.atomic():
            order = Order.objects.create(
                reference=f"SR-{uuid.uuid4().hex[:10].upper()}",
                client_token=client_token,
                customer=customer,
                contact_phone=contact_phone,
                contact_email=contact_email,
                notes=notes,
                items=saved_items,
                subtotal=subtotal,
                discount_total=discount_total,
                total=total,
                status=Order.Status.PENDING_CONTACT,
            )
            for item, (product, quantity, details) in zip(saved_items, clean_items):
                OrderLineItem.objects.create(
                    order=order,
                    product=product,
                    product_name=product.name,
                    sku=product.sku,
                    quantity=quantity,
                    unit_price=product.price,
                    discount_per_unit=product.price - product.current_price,
                    subtotal=Decimal(item["line_total"]),
                    customer_data=details,
                )
            OrderStatusHistory.objects.create(
                order=order,
                previous_status="",
                new_status=order.status,
                note="Pedido recibido; pendiente de contacto y confirmación.",
            )
            create_admin_notification(
                event_key=f"order-new:{order.pk}",
                category=AdminNotification.Category.ORDER,
                level=AdminNotification.Level.INFO,
                title="Nuevo pedido recibido",
                message=f"El pedido {order.reference} espera revisión.",
                target_url=f"/admin/pedidos/{order.pk}/",
            )
    except IntegrityError:
        if client_token:
            existing_order = Order.objects.filter(client_token=client_token).first()
            if existing_order:
                return _order_creation_response(existing_order, created=False)
        raise
    return _order_creation_response(order, created=True)


def _order_creation_response(order, *, created):
    settings_obj = StoreSettings.current()
    items = order.items if isinstance(order.items, list) else []
    message_lines = [
        f"Hola, SENKAIMON REBORN. Quiero consultar el pedido {order.reference}.",
        f"Cliente: {order.customer}",
    ]
    if order.contact_phone:
        message_lines.append(f"Contacto: {order.contact_phone}")
    if order.contact_email:
        message_lines.append(f"Correo: {order.contact_email}")
    message_lines.append("")
    for item in items:
        quantity = int(item.get("quantity", 0))
        unit_price = Decimal(str(item.get("price", "0")))
        subtotal = Decimal(str(item.get("line_total", unit_price * quantity)))
        line = f"- {item.get('name', 'Producto')}"
        if item.get("sku"):
            line += f" · SKU {item['sku']}"
        line += (
            f" × {quantity} · {unit_price:.2f} c/u"
            f" · Subtotal {subtotal:.2f}"
        )
        discount = Decimal(str(item.get("discount", "0")))
        if discount:
            line += f" · Descuento {discount:.2f}"
        message_lines.append(line)
        data = item.get("data", {})
        if isinstance(data, dict):
            message_lines.extend(
                f"   {label}: {value}" for label, value in data.items()
            )
    message_lines.extend([
        "",
        f"Subtotal: {order.subtotal:.2f}",
        f"Descuentos: {order.discount_total:.2f}",
        f"Total estimado: {order.total:.2f}",
    ])
    if order.notes:
        message_lines.extend(["", f"Observaciones: {order.notes}"])
    message_lines.extend([
        "",
        "Solicitud pendiente de confirmación. Enviar este mensaje no confirma existencias, pago ni compra.",
    ])
    message = "\n".join(message_lines)
    return JsonResponse({
        "reference": order.reference,
        "total": str(order.total),
        "subtotal": str(order.subtotal),
        "discount_total": str(order.discount_total),
        "items": items,
        "status": order.status,
        "message": "Pedido registrado; queda pendiente de contacto y confirmación.",
        "whatsapp_url": f"https://wa.me/{settings_obj.whatsapp}?text={quote(message, safe='')}",
    }, status=201 if created else 200)


@require_POST
def create_review(request):
    photo = request.FILES.get("photo")
    if photo and photo.size > 4 * 1024 * 1024:
        return JsonResponse({"error": "La fotografía debe pesar menos de 4 MB."}, status=400)
    if request.POST.get("website", "").strip():
        return JsonResponse({"error": "No se pudo validar la opinión."}, status=400)
    address = request.META.get("REMOTE_ADDR", "")
    rate_key = "review-submit:" + hashlib.sha256(address.encode("utf-8")).hexdigest()
    submissions = cache.get(rate_key, 0)
    if submissions >= 5:
        return JsonResponse({
            "error": "Se alcanzó el límite de opiniones. Inténtalo más tarde."
        }, status=429)
    cache.set(rate_key, submissions + 1, timeout=3600)
    form = ReviewForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({
            "error": " ".join(
                message
                for field_errors in form.errors.values()
                for message in field_errors
            ) or "Revisa los datos de la opinión."
        }, status=400)
    review = form.save(commit=False)
    review.status = Review.Status.PENDING
    review.purchase_verified = False
    review.verified_order = None
    review.save()
    create_admin_notification(
        event_key=f"review-new:{review.pk}",
        category=AdminNotification.Category.REVIEW,
        level=AdminNotification.Level.INFO,
        title="Nueva reseña pendiente",
        message="Hay una nueva opinión esperando moderación.",
        target_url="/admin/referencias/?status=pending",
    )
    return JsonResponse({
        "ok": True, "message": "Gracias. Tu opinión será revisada antes de publicarse.",
    }, status=201)


CONFIRMED_SALES_STATUSES = (
    Order.Status.CONFIRMED,
    Order.Status.PREPARING,
    Order.Status.IN_PROCESS,
    Order.Status.COMPLETED,
)


def _customer_identity_expression():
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


def _customer_groups():
    return Order.objects.annotate(
        identity_key=_customer_identity_expression()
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


def _dashboard_period(request):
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


@admin_roles_required(*ADMIN_ROLES)
def dashboard(request):
    roles = set(request.admin_role_keys)
    start, end, period, errors = _dashboard_period(request)
    days = (end - start).days + 1
    previous_start = start - timedelta(days=days)
    previous_end = start - timedelta(days=1)
    period_orders = Order.objects.filter(created_at__date__range=(start, end))
    confirmed_orders = period_orders.filter(status__in=CONFIRMED_SALES_STATUSES)
    sales_total = confirmed_orders.aggregate(total=Sum("total"))["total"] or Decimal("0")
    previous_total = Order.objects.filter(
        created_at__date__range=(previous_start, previous_end),
        status__in=CONFIRMED_SALES_STATUSES,
    ).aggregate(total=Sum("total"))["total"] or Decimal("0")
    if previous_total:
        delta_percent = round((sales_total - previous_total) * 100 / previous_total, 1)
        delta_label = f"{delta_percent:+}% frente al período anterior"
    elif sales_total:
        delta_label = "Sin ventas confirmadas en el período anterior"
    else:
        delta_label = "Sin ventas confirmadas en ambos períodos"

    products = Product.objects.select_related("category", "department")
    published_products = products.filter(
        active=True, department__active=True, category__active=True
    )
    if days <= 7:
        truncation = TruncDate("created_at")
    elif days <= 90:
        truncation = TruncWeek("created_at")
    else:
        truncation = TruncMonth("created_at")

    sales_by_bucket = {
        row["bucket"].date() if hasattr(row["bucket"], "date") else row["bucket"]:
        row
        for row in confirmed_orders.annotate(bucket=truncation).values("bucket").annotate(
            sales=Sum("total"), orders=Count("pk")
        )
    }

    if days <= 7:
        bucket_starts = [
            start + timedelta(days=offset) for offset in range(days)
        ]
    elif days <= 90:
        first_week = start - timedelta(days=start.weekday())
        bucket_starts = []
        cursor = first_week
        while cursor <= end:
            bucket_starts.append(cursor)
            cursor += timedelta(days=7)
    else:
        bucket_starts = []
        cursor = start.replace(day=1)
        while cursor <= end:
            bucket_starts.append(cursor)
            cursor = (
                cursor.replace(year=cursor.year + 1, month=1)
                if cursor.month == 12 else cursor.replace(month=cursor.month + 1)
            )

    series = []
    for bucket_start in bucket_starts:
        row = sales_by_bucket.get(bucket_start, {})
        sales = row.get("sales") or Decimal("0")
        label = (
            bucket_start.strftime("%d %b") if days <= 7
            else bucket_start.strftime("%d %b") if days <= 90
            else bucket_start.strftime("%b %Y")
        )
        series.append({
            "label": label,
            "sales": sales,
            "orders": row.get("orders", 0),
        })
    max_sales = max((row["sales"] for row in series), default=Decimal("0"))
    max_orders = max((row["orders"] for row in series), default=0)
    for row in series:
        row["sales_width"] = (
            round(row["sales"] * 100 / max_sales) if max_sales else 0
        )
        row["orders_width"] = (
            round(row["orders"] * 100 / max_orders) if max_orders else 0
        )

    movement_rows = InventoryMovement.objects.filter(
        created_at__date__range=(start, end)
    ).annotate(bucket=truncation).values("bucket").annotate(
        movement_count=Count("pk"),
        net_change=Sum(ExpressionWrapper(
            F("new_quantity") - F("previous_quantity"),
            output_field=IntegerField(),
        )),
    )
    movement_counts = {
        row["bucket"].date() if hasattr(row["bucket"], "date") else row["bucket"]:
        row
        for row in movement_rows
    }
    for index, row in enumerate(series):
        if days <= 7:
            key = start + timedelta(days=index)
        elif days <= 90:
            key = start - timedelta(days=start.weekday()) + timedelta(
                days=index * 7
            )
        else:
            key = bucket_starts[index]
        movement = movement_counts.get(key, {})
        row["movement_count"] = movement.get("movement_count", 0)
        row["inventory_delta"] = movement.get("net_change", 0) or 0
    max_movements = max((row["movement_count"] for row in series), default=0)
    for row in series:
        row["movement_width"] = (
            round(row["movement_count"] * 100 / max_movements)
            if max_movements else 0
        )

    department_sales = OrderLineItem.objects.filter(
        order__created_at__date__range=(start, end),
        order__status__in=CONFIRMED_SALES_STATUSES,
    ).values(
        "product__department__name"
    ).annotate(total=Sum("subtotal")).order_by("-total")[:8]
    max_department_sales = max(
        (row["total"] or Decimal("0") for row in department_sales),
        default=Decimal("0"),
    )
    department_sales = [{
        **row,
        "label": row["product__department__name"] or "Departamento no disponible",
        "width": (
            round(row["total"] * 100 / max_department_sales)
            if max_department_sales else 0
        ),
    } for row in department_sales]
    top_products = OrderLineItem.objects.filter(
        order__created_at__date__range=(start, end),
        order__status__in=CONFIRMED_SALES_STATUSES,
    ).values("product_name", "sku").annotate(
        units=Sum("quantity"), sales=Sum("subtotal")
    ).order_by("-units", "product_name")[:8]
    status_labels = dict(Order.Status.choices)
    statuses = list(
        period_orders.values("status").annotate(count=Count("pk")).order_by("-count")
    )
    max_status_count = max((row["count"] for row in statuses), default=0)
    for row in statuses:
        row["label"] = status_labels.get(row["status"], row["status"])
        row["width"] = round(row["count"] * 100 / max_status_count) if max_status_count else 0

    products_count = published_products.count()
    available_count = published_products.filter(
        availability_status__code="available"
    ).filter(
        Q(inventory_mode=Product.InventoryMode.NONE) | Q(stock_quantity__gt=0)
    ).count()
    out_count = products.filter(
        inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL)
    ).filter(
        Q(availability_status__code="out")
        | Q(availability_status__code="available", stock_quantity=0)
    ).count()
    low_stock_count = products.filter(
        inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
        availability_status__code="available",
        stock_quantity__gt=0,
        stock_quantity__lte=F("stock_minimum"),
    ).count()
    customer_count = _customer_groups().count() if "orders" in roles else None
    activity = _recent_admin_activity(roles)
    notification_count = _visible_admin_notifications(request).exclude(
        read_records__user=request.user
    ).count()
    context = {
        "start": start,
        "end": end,
        "period": period,
        "period_errors": errors,
        "sales_total": sales_total if "orders" in roles else None,
        "sales_delta_label": delta_label if "orders" in roles else "",
        "period_order_count": period_orders.count() if "orders" in roles else None,
        "confirmed_order_count": confirmed_orders.count() if "orders" in roles else None,
        "completed_order_count": period_orders.filter(status=Order.Status.COMPLETED).count()
        if "orders" in roles else None,
        "pending_order_count": Order.objects.filter(status__in=(
            Order.Status.PENDING_CONTACT, Order.Status.UNDER_REVIEW,
            Order.Status.WAITING_CONFIRMATION,
        )).count() if "orders" in roles else None,
        "product_count": products_count,
        "available_count": available_count,
        "out_count": out_count,
        "low_stock_count": low_stock_count,
        "customer_count": customer_count,
        "pending_reviews": Review.objects.filter(status=Review.Status.PENDING).count()
        if "reviews" in roles else None,
        "category_count": Category.objects.filter(active=True).count(),
        "series": series,
        "department_sales": department_sales if "orders" in roles else [],
        "top_products": top_products if "orders" in roles else [],
        "status_distribution": statuses if "orders" in roles else [],
        "activity": activity,
        "recent_orders": Order.objects.order_by("-created_at")[:6]
        if "orders" in roles else [],
        "recent_products": products.order_by("-created_at")[:5],
        "notification_count": notification_count,
    }
    return render(request, "admin.html", context)


def _recent_admin_activity(roles):
    since = timezone.now() - timedelta(days=14)
    entries = []
    if "orders" in roles:
        for order in Order.objects.filter(created_at__gte=since).only(
            "pk", "reference", "created_at"
        )[:10]:
            entries.append({
                "at": order.created_at,
                "kind": "Pedido",
                "text": f"Nuevo pedido {order.reference}.",
                "url": reverse("store_admin:order_detail", args=(order.pk,)),
            })
        for change in OrderStatusHistory.objects.filter(
            created_at__gte=since
        ).select_related("order")[:10]:
            entries.append({
                "at": change.created_at,
                "kind": "Estado de pedido",
                "text": f"{change.order.reference}: {change.get_new_status_display()}.",
                "url": reverse("store_admin:order_detail", args=(change.order_id,)),
            })
    if roles.intersection(("inventory", "orders")):
        for movement in InventoryMovement.objects.filter(
            created_at__gte=since
        ).select_related("product")[:10]:
            entries.append({
                "at": movement.created_at,
                "kind": "Inventario",
                "text": f"{movement.get_movement_type_display()}: {movement.product.name} (×{movement.quantity}).",
                "url": reverse("store_admin:inventory_movements"),
            })
    for product in Product.objects.filter(created_at__gte=since).only(
        "pk", "name", "created_at"
    )[:10]:
        entries.append({
            "at": product.created_at,
            "kind": "Producto",
            "text": f"Producto añadido: {product.name}.",
            "url": reverse("store_admin:products"),
        })
    if "reviews" in roles:
        for review in Review.objects.filter(created_at__gte=since).only(
            "pk", "name", "created_at"
        )[:10]:
            entries.append({
                "at": review.created_at,
                "kind": "Reseña",
                "text": f"Nueva opinión de {review.name}, pendiente de revisión.",
                "url": reverse("store_admin:reviews"),
            })
        for event in ReviewModerationEvent.objects.filter(
            created_at__gte=since
        ).only("pk", "reviewer_name", "new_status", "created_at")[:10]:
            entries.append({
                "at": event.created_at,
                "kind": "Moderación",
                "text": f"Opinión de {event.reviewer_name}: {event.new_status}.",
                "url": reverse("store_admin:reviews"),
            })
    return sorted(entries, key=lambda item: item["at"], reverse=True)[:12]


@superuser_required
def manage_recharge_games(request):
    query = request.GET.get("q", "").strip()[:100]
    games = RechargeGame.objects.annotate(
        package_count=Count("packages", distinct=True),
        field_count=Count("order_fields", distinct=True),
    )
    if query:
        games = games.filter(Q(name__icontains=query) | Q(description__icontains=query))
    return render(request, "store/manage_recharge_games.html", {
        "games": games,
        "query": query,
    })


@superuser_required
def edit_recharge_game(request, pk=None):
    game = get_object_or_404(RechargeGame, pk=pk) if pk else RechargeGame()
    form = RechargeGameForm(
        request.POST or None, request.FILES or None, instance=game
    )
    fields_formset = RechargeGameFieldFormSet(
        request.POST or None, instance=game, prefix="fields"
    )
    packages_formset = RechargePackageFormSet(
        request.POST or None, instance=game, prefix="packages"
    )
    if request.method == "POST" and form.is_valid() and (
        fields_formset.is_valid() and packages_formset.is_valid()
    ):
        with transaction.atomic():
            game = form.save()
            fields_formset.instance = game
            packages_formset.instance = game
            fields_formset.save()
            packages_formset.save()
        messages.success(request, "Juego, campos y paquetes guardados.")
        return redirect("store_admin:recharge_game_edit", pk=game.pk)
    related_orders = Order.objects.filter(
        lines__product_id__in=game.packages.values("product_id")
    ).distinct().order_by("-created_at")[:10] if game.pk else Order.objects.none()
    return render(request, "store/manage_recharge_game_form.html", {
        "form": form,
        "fields_formset": fields_formset,
        "packages_formset": packages_formset,
        "game": game,
        "related_orders": related_orders,
        "title": "Editar juego y recargas" if game.pk else "Nuevo juego y recargas",
    })


@admin_roles_required(*ADMIN_ROLES)
def manage_products(request):
    if request.method == "POST":
        if not request.user.is_superuser:
            raise PermissionDenied
        action = request.POST.get("action", "")
        raw_ids = request.POST.getlist("product_ids")
        if not raw_ids or len(raw_ids) > 100 or any(
            not value.isdigit() or int(value) <= 0 for value in raw_ids
        ):
            messages.error(request, "Selecciona entre 1 y 100 productos válidos.")
            return redirect("store_admin:products")
        product_ids = list(dict.fromkeys(int(value) for value in raw_ids))
        products = Product.objects.filter(pk__in=product_ids)
        if products.count() != len(product_ids):
            messages.error(request, "Alguno de los productos seleccionados ya no existe.")
            return redirect("store_admin:products")
        update_fields = {"updated_at": timezone.now()}
        if action == "publish":
            update_fields["active"] = True
        elif action == "unpublish":
            update_fields["active"] = False
        elif action == "archive":
            update_fields.update(active=False, featured=False)
        else:
            messages.error(request, "La acción masiva seleccionada no es válida.")
            return redirect("store_admin:products")
        updated_count = products.update(**update_fields)
        messages.success(
            request,
            f"Acción aplicada a {updated_count} producto(s). "
            "Los precios y el inventario no fueron modificados.",
        )
        return redirect("store_admin:products")

    products = Product.objects.select_related(
        "category", "department", "condition_status", "availability_status"
    ).all()
    search = request.GET.get("q", "").strip()
    if search:
        products = products.filter(
            Q(name__icontains=search) | Q(sku__icontains=search)
            | Q(brand__icontains=search)
        )
    filter_errors = []
    department = request.GET.get("departamento", "")[:60]
    category_id = request.GET.get("categoria", "")[:12]
    brand = request.GET.get("marca", "").strip()[:80]
    availability = request.GET.get("disponibilidad", "")[:60]
    visibility = request.GET.get("visibilidad", "")
    stock = request.GET.get("stock", "")
    if department:
        if Department.objects.filter(code=department, active=True).exists():
            products = products.filter(department__code=department)
        else:
            products = products.none()
            filter_errors.append("El departamento seleccionado no está disponible.")
    if category_id:
        if category_id.isdigit():
            products = products.filter(category_id=int(category_id))
        else:
            products = products.none()
            filter_errors.append("La categoría seleccionada no es válida.")
    if brand:
        products = products.filter(brand__iexact=brand)
    if availability:
        if AvailabilityStatus.objects.filter(code=availability, active=True).exists():
            products = products.filter(availability_status__code=availability)
        else:
            products = products.none()
            filter_errors.append("La disponibilidad seleccionada no está disponible.")
    if visibility in ("published", "draft"):
        products = products.filter(active=(visibility == "published"))
    elif visibility:
        products = products.none()
        filter_errors.append("El filtro de visibilidad no es válido.")
    if stock == "low":
        products = products.filter(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
            availability_status__code="available",
            stock_quantity__gt=0,
            stock_quantity__lte=F("stock_minimum"),
        )
    elif stock == "out":
        products = products.filter(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
        ).filter(
            Q(availability_status__code="out")
            | Q(availability_status__code="available", stock_quantity=0)
        )
    elif stock == "available":
        products = products.filter(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
            availability_status__code="available",
            stock_quantity__gt=F("stock_minimum"),
        )
    elif stock == "none":
        products = products.filter(inventory_mode=Product.InventoryMode.NONE)
    elif stock:
        products = products.none()
        filter_errors.append("El filtro de existencias no es válido.")
    page_obj = Paginator(products.order_by("-featured", "name"), 25).get_page(
        request.GET.get("page")
    )
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "store/manage_products.html", {
        "products": page_obj.object_list,
        "page_obj": page_obj,
        "search": search,
        "departments": Department.objects.filter(active=True),
        "categories": Category.objects.select_related("department", "parent").order_by(
            "department__position", "position", "name"
        ),
        "availability_statuses": AvailabilityStatus.objects.filter(active=True),
        "selected_department": department,
        "selected_category": category_id,
        "selected_brand": brand,
        "selected_availability": availability,
        "selected_visibility": visibility,
        "selected_stock": stock,
        "filter_query": query.urlencode(),
        "filter_errors": filter_errors,
    })


@superuser_required
def edit_product(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    image_formset_submitted = (
        ProductImageSet.get_default_prefix() + "-TOTAL_FORMS" in request.POST
    )
    images_formset = ProductImageSet(
        request.POST if image_formset_submitted else None,
        request.FILES if image_formset_submitted else None,
        instance=product,
    )
    if request.method == "POST" and form.is_valid() and (
        not image_formset_submitted or images_formset.is_valid()
    ):
        with transaction.atomic():
            product = form.save()
            if image_formset_submitted:
                images_formset.instance = product
                images_formset.save()
            if product.images.exists() and not product.images.filter(is_primary=True).exists():
                first_image = product.images.order_by("position", "pk").first()
                first_image.is_primary = True
                first_image.save(update_fields=("is_primary",))
        messages.success(request, "Producto guardado. Puedes previsualizarlo desde la tienda.")
        return redirect("store_admin:product_edit", pk=product.pk)
    return render(request, "store/form_page.html", {
        "form": form, "title": "Editar producto" if product else "Nuevo producto",
        "back_url": "store_admin:products",
        "images_formset": images_formset,
        "specification_schema_url": reverse(
            "store_admin:category_specification_schema", kwargs={"pk": 0}
        ),
        "category_options_url": reverse("store_admin:department_categories"),
        "preview_url": (
            f"/producto/{product.slug}/" if product and product.active else ""
        ),
    })


@superuser_required
@require_POST
def duplicate_product(request, pk):
    product = get_object_or_404(Product, pk=pk)
    original_images = list(product.images.all())
    product.pk = None
    product.id = None
    product.sku = ""
    product.slug = ""
    product.name = f"{product.name} (copia)"
    product.active = False
    product.featured = False
    product.save()
    for image in original_images:
        ProductImage.objects.create(
            product=product,
            image=image.image.name,
            alt_text=image.alt_text,
            position=image.position,
            is_primary=image.is_primary,
        )
    messages.success(request, "Se creó un borrador duplicado. Revísalo antes de publicarlo.")
    return redirect("store_admin:product_edit", pk=product.pk)


@superuser_required
@require_POST
def delete_product(request, pk):
    product = get_object_or_404(Product, pk=pk)
    product.active = False
    product.featured = False
    product.save(update_fields=("active", "featured", "updated_at"))
    messages.success(
        request,
        "El producto quedó archivado; sus pedidos, opiniones e historial de inventario se conservaron.",
    )
    return redirect("store_admin:products")


@superuser_required
def manage_categories(request):
    return render(request, "store/manage_categories.html", {
        "categories": Category.objects.select_related("parent", "department").prefetch_related("products").all(),
    })


@superuser_required
def edit_category(request, pk=None):
    category = get_object_or_404(Category, pk=pk) if pk else None
    form = CategoryForm(request.POST or None, request.FILES or None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoría guardada.")
        return redirect("store_admin:categories")
    return render(request, "store/form_page.html", {
        "form": form, "title": "Editar categoría" if category else "Nueva categoría",
        "back_url": "store_admin:categories",
    })


@superuser_required
@require_POST
def delete_category(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if category.products.exists() or category.children.exists():
        messages.error(request, "No se puede eliminar una categoría que todavía tiene productos o subcategorías.")
    else:
        category.delete()
        messages.success(request, "Categoría eliminada.")
    return redirect("store_admin:categories")


@admin_roles_required("orders")
def manage_orders(request):
    filter_errors = []
    orders = _filtered_orders(request.GET, errors=filter_errors)
    if request.GET.get("export") == "csv":
        if filter_errors:
            for error in filter_errors:
                messages.error(request, error)
            query = request.GET.copy()
            query.pop("export", None)
            return redirect(f"{reverse('store_admin:orders')}?{query.urlencode()}")
        return _export_orders_csv(orders)
    counts = orders.aggregate(
        total=Count("pk"),
        pending=Count("pk", filter=Q(status__in=(
            Order.Status.PENDING_CONTACT,
            Order.Status.UNDER_REVIEW,
            Order.Status.WAITING_CONFIRMATION,
        ))),
        confirmed=Count("pk", filter=Q(status__in=(
            Order.Status.CONFIRMED,
            Order.Status.PREPARING,
            Order.Status.IN_PROCESS,
        ))),
        completed=Count("pk", filter=Q(status=Order.Status.COMPLETED)),
        cancelled=Count("pk", filter=Q(status=Order.Status.CANCELLED)),
    )
    popular_products = OrderLineItem.objects.filter(order__in=orders).values(
        "product_name", "sku"
    ).annotate(
        units=Sum("quantity"), requests=Count("order_id", distinct=True)
    ).order_by("-units", "product_name")[:8]
    page_obj = Paginator(
        orders.prefetch_related("lines", "status_history", "staff_notes"), 25
    ).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("export", None)
    return render(request, "store/manage_orders.html", {
        "orders": page_obj.object_list,
        "page_obj": page_obj,
        "counts": counts,
        "popular_products": popular_products,
        "status_choices": Order.Status.choices,
        "selected_status": request.GET.get("status", ""),
        "search": request.GET.get("q", "")[:100],
        "date_from": request.GET.get("desde", "")[:10],
        "date_to": request.GET.get("hasta", "")[:10],
        "export_query": query.urlencode(),
        "departments": Department.objects.filter(active=True),
        "selected_department": request.GET.get("departamento", "")[:60],
        "minimum_total": request.GET.get("min_total", "")[:20],
        "maximum_total": request.GET.get("max_total", "")[:20],
        "filter_errors": filter_errors,
    })


def _filtered_orders(params, errors=None):
    errors = errors if errors is not None else []
    orders = Order.objects.all()
    query = params.get("q", "").strip()[:100]
    if query:
        orders = orders.filter(
            Q(reference__icontains=query) | Q(customer__icontains=query)
            | Q(contact_phone__icontains=query) | Q(contact_email__icontains=query)
        )
    status = params.get("status", "")
    if status:
        if status in Order.Status.values:
            orders = orders.filter(status=status)
        else:
            orders = orders.none()
            errors.append("El estado seleccionado no es válido.")
    department = params.get("departamento", "")[:60]
    if department:
        if Department.objects.filter(code=department, active=True).exists():
            orders = orders.filter(
                lines__product__department__code=department
            ).distinct()
        else:
            orders = orders.none()
            errors.append("El departamento seleccionado no está disponible.")
    minimum_total = None
    maximum_total = None
    for parameter, lookup in (("min_total", "total__gte"), ("max_total", "total__lte")):
        raw_amount = params.get(parameter, "").strip()
        if raw_amount:
            try:
                amount = Decimal(raw_amount)
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation
                if parameter == "min_total":
                    minimum_total = amount
                else:
                    maximum_total = amount
                orders = orders.filter(**{lookup: amount})
            except InvalidOperation:
                orders = orders.none()
                errors.append("Los límites del importe deben ser números no negativos.")
    if (
        minimum_total is not None and maximum_total is not None
        and minimum_total > maximum_total
    ):
        orders = orders.none()
        errors.append("El importe mínimo no puede superar al importe máximo.")
    for parameter, lookup in (("desde", "created_at__date__gte"), ("hasta", "created_at__date__lte")):
        raw_date = params.get(parameter, "")
        if raw_date:
            parsed = parse_date(raw_date)
            if parsed:
                orders = orders.filter(**{lookup: parsed})
            else:
                orders = orders.none()
                errors.append("Una de las fechas seleccionadas no es válida.")
    start = parse_date(params.get("desde", ""))
    end = parse_date(params.get("hasta", ""))
    if start and end and start > end:
        orders = orders.none()
        errors.append("La fecha inicial debe ser anterior a la fecha final.")
    return orders.order_by("-created_at")


def _csv_value(value):
    text = str(value if value is not None else "")
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _export_orders_csv(orders):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="senkaimon-pedidos.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow((
        "Generado el", "Pedido", "Fecha", "Estado", "Cliente", "Teléfono", "Correo",
        "Producto", "SKU", "Cantidad", "Precio original unitario",
        "Descuento unitario", "Subtotal línea", "Total pedido", "Observaciones cliente",
    ))
    generated_at = timezone.localtime().isoformat(timespec="seconds")
    for order in orders.prefetch_related("lines"):
        for line in order.lines.all():
            writer.writerow([
                generated_at, _csv_value(order.reference), order.created_at.isoformat(),
                order.get_status_display(), _csv_value(order.customer),
                _csv_value(order.contact_phone), _csv_value(order.contact_email),
                _csv_value(line.product_name), _csv_value(line.sku), line.quantity,
                line.unit_price, line.discount_per_unit, line.subtotal,
                order.total, _csv_value(order.notes),
            ])
    return response


@admin_roles_required("orders")
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.prefetch_related(
            "lines__product", "status_history__actor", "staff_notes__author",
            "inventory_movements__product",
        ),
        pk=pk,
    )
    allowed_statuses = ORDER_TRANSITIONS.get(order.status, set())
    status_form = OrderStatusUpdateForm()
    status_form.fields["status"].choices = [
        choice for choice in Order.Status.choices if choice[0] in allowed_statuses
    ]
    return_form = OrderReturnForm(order=order)
    status_labels = dict(Order.Status.choices)
    status_history = list(order.status_history.all())
    for entry in status_history:
        entry.previous_status_display = status_labels.get(
            entry.previous_status, entry.previous_status
        )
    return render(request, "store/order_detail.html", {
        "order": order,
        "status_form": status_form,
        "note_form": OrderInternalNoteForm(),
        "return_form": return_form,
        "status_history": status_history,
    })


@admin_roles_required("orders")
@require_POST
def update_order_status(request, pk):
    order = get_object_or_404(Order, pk=pk)
    form = OrderStatusUpdateForm(request.POST)
    if form.is_valid():
        try:
            change_order_status(
                order_id=order.pk,
                new_status=form.cleaned_data["status"],
                actor=request.user,
                note=form.cleaned_data["note"],
            )
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
        else:
            messages.success(request, "Estado actualizado; el cambio quedó registrado en el historial.")
    else:
        messages.error(request, " ".join(
            message for errors in form.errors.values() for message in errors
        ))
    return redirect("store_admin:order_detail", pk=order.pk)


@admin_roles_required("orders")
@require_POST
def add_order_note(request, pk):
    order = get_object_or_404(Order, pk=pk)
    form = OrderInternalNoteForm(request.POST)
    if form.is_valid():
        add_order_internal_note(
            order=order, author=request.user, body=form.cleaned_data["body"]
        )
        messages.success(request, "Observación interna guardada; no se enviará al cliente.")
    else:
        messages.error(request, " ".join(
            message for errors in form.errors.values() for message in errors
        ))
    return redirect("store_admin:order_detail", pk=order.pk)


@admin_roles_required("orders")
@require_POST
def register_order_return(request, pk):
    order = get_object_or_404(Order, pk=pk)
    form = OrderReturnForm(request.POST, order=order)
    if form.is_valid():
        try:
            movement = record_order_return(
                order_id=order.pk,
                line_id=form.cleaned_data["line"].pk,
                quantity=form.cleaned_data["quantity"],
                actor=request.user,
                reason=form.cleaned_data["reason"],
                restocked=form.cleaned_data["restocked"],
            )
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
        else:
            status = "reincorporado al stock" if movement.restocked else "recibido y excluido del stock"
            messages.success(request, f"Devolución registrada: {status}.")
    else:
        messages.error(request, " ".join(
            message for errors in form.errors.values() for message in errors
        ))
    return redirect("store_admin:order_detail", pk=order.pk)


@admin_roles_required("inventory")
def manage_inventory(request):
    if request.method == "POST":
        movement_form = InventoryMovementForm(request.POST)
        if movement_form.is_valid():
            try:
                record_inventory_movement(
                    product_id=movement_form.cleaned_data["product"].pk,
                    movement_type=movement_form.cleaned_data["movement_type"],
                    quantity=movement_form.cleaned_data["quantity"],
                    direction=movement_form.cleaned_data["direction"],
                    reason=movement_form.cleaned_data["reason"],
                    actor=request.user,
                )
            except ValidationError as error:
                messages.error(request, "; ".join(error.messages))
            else:
                messages.success(request, "Movimiento registrado y existencias actualizadas.")
                return redirect("store_admin:inventory")
        else:
            messages.error(request, "Revisa los campos del movimiento.")
    else:
        movement_form = InventoryMovementForm()

    products = Product.objects.select_related(
        "department", "category", "availability_status"
    )
    department = request.GET.get("departamento", "")[:60]
    category_id = request.GET.get("categoria", "")[:12]
    state = request.GET.get("estado", "")[:20]
    search = request.GET.get("q", "").strip()[:100]
    if department:
        products = products.filter(department__code=department)
    if category_id.isdigit():
        products = products.filter(category_id=int(category_id))
    if search:
        products = products.filter(Q(name__icontains=search) | Q(sku__icontains=search))
    if state == "no_control":
        products = products.filter(
            inventory_mode=Product.InventoryMode.NONE
        ).exclude(availability_status__code="on_order")
    elif state == "out":
        products = products.exclude(inventory_mode=Product.InventoryMode.NONE)
        products = products.filter(
            Q(availability_status__code="out")
            | Q(availability_status__code="available", stock_quantity=0)
        )
    elif state == "low":
        products = products.exclude(inventory_mode=Product.InventoryMode.NONE)
        products = products.filter(
            availability_status__code="available",
            stock_quantity__gt=0,
            stock_quantity__lte=F("stock_minimum"),
        )
    elif state == "available":
        products = products.exclude(inventory_mode=Product.InventoryMode.NONE)
        products = products.filter(
            availability_status__code="available",
            stock_quantity__gt=F("stock_minimum"),
        )
    elif state == "on_order":
        products = products.filter(availability_status__code="on_order")
    page_obj = Paginator(products.order_by("department__position", "category__name", "name"), 25).get_page(
        request.GET.get("page")
    )
    counts = Product.objects.aggregate(
        out=Count("pk", filter=Q(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
        ) & (
            Q(availability_status__code="out")
            | Q(availability_status__code="available", stock_quantity=0)
        )),
        low=Count("pk", filter=Q(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
            availability_status__code="available",
            stock_quantity__gt=0,
            stock_quantity__lte=F("stock_minimum"),
        )),
        available=Count("pk", filter=Q(
            inventory_mode__in=(Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL),
            availability_status__code="available",
            stock_quantity__gt=F("stock_minimum"),
        )),
        on_order=Count("pk", filter=Q(availability_status__code="on_order")),
        no_control=Count("pk", filter=Q(
            inventory_mode=Product.InventoryMode.NONE
        ) & ~Q(availability_status__code="on_order")),
    )
    categories = Category.objects.filter(
        products__isnull=False
    ).distinct().select_related("department")
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("export", None)
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="senkaimon-inventario.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow((
            "Generado el", "SKU", "Producto", "Departamento", "Categoría", "Tipo",
            "Existencias", "Stock mínimo", "Stock máximo", "Estado",
        ))
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        for product in products.order_by("department__position", "category__name", "name"):
            writer.writerow([
                generated_at, _csv_value(product.sku), _csv_value(product.name),
                _csv_value(product.department.name), _csv_value(product.category.name),
                product.get_inventory_mode_display(), product.stock_quantity,
                product.stock_minimum, product.stock_maximum or "",
                _csv_value(product.inventory_state),
            ])
        return response
    return render(request, "store/manage_inventory.html", {
        "products": page_obj.object_list,
        "page_obj": page_obj,
        "movement_form": movement_form,
        "counts": counts,
        "departments": Department.objects.filter(active=True),
        "categories": categories,
        "selected_department": department,
        "selected_category": category_id,
        "selected_state": state,
        "search": search,
        "export_query": query.urlencode(),
    })


@admin_roles_required("inventory")
def manage_inventory_movements(request):
    movements = InventoryMovement.objects.select_related(
        "product", "product__department", "product__category", "actor", "order"
    )
    movement_type = request.GET.get("tipo", "")[:16]
    department = request.GET.get("departamento", "")[:60]
    search = request.GET.get("q", "").strip()[:100]
    if movement_type in InventoryMovement.MovementType.values:
        movements = movements.filter(movement_type=movement_type)
    if department:
        movements = movements.filter(product__department__code=department)
    if search:
        movements = movements.filter(
            Q(product__name__icontains=search) | Q(product__sku__icontains=search)
            | Q(order__reference__icontains=search)
        )
    for parameter, lookup in (("desde", "created_at__date__gte"), ("hasta", "created_at__date__lte")):
        date_value = parse_date(request.GET.get(parameter, ""))
        if date_value:
            movements = movements.filter(**{lookup: date_value})
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="senkaimon-movimientos.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow((
            "Generado el", "Fecha", "SKU", "Producto", "Tipo", "Cantidad",
            "Existencias anteriores", "Existencias posteriores",
            "Reincorporado", "Pedido", "Responsable", "Motivo",
        ))
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        for movement in movements:
            writer.writerow([
                generated_at, movement.created_at.isoformat(), _csv_value(movement.product.sku),
                _csv_value(movement.product.name), movement.get_movement_type_display(),
                movement.quantity, movement.previous_quantity, movement.new_quantity,
                "Sí" if movement.restocked else "No",
                _csv_value(movement.order.reference if movement.order_id else ""),
                _csv_value(movement.actor.get_username() if movement.actor_id else ""),
                _csv_value(movement.reason),
            ])
        return response
    page_obj = Paginator(movements, 50).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("export", None)
    return render(request, "store/manage_inventory_movements.html", {
        "movements": page_obj.object_list,
        "page_obj": page_obj,
        "movement_types": InventoryMovement.MovementType.choices,
        "selected_type": movement_type,
        "departments": Department.objects.filter(active=True),
        "selected_department": department,
        "search": search,
        "date_from": request.GET.get("desde", "")[:10],
        "date_to": request.GET.get("hasta", "")[:10],
        "export_query": query.urlencode(),
    })


@admin_roles_required("reviews")
def manage_reviews(request):
    reviews = Review.objects.select_related(
        "product", "moderated_by", "verified_order"
    )
    status = request.GET.get("status", "")
    rating = request.GET.get("rating", "")
    product_id = request.GET.get("producto", "")
    search = request.GET.get("q", "").strip()[:100]
    if status:
        if status in Review.Status.values:
            reviews = reviews.filter(status=status)
        else:
            reviews = reviews.none()
    if rating:
        if rating in {"1", "2", "3", "4", "5"}:
            reviews = reviews.filter(rating=int(rating))
        else:
            reviews = reviews.none()
    if product_id:
        if product_id.isdigit():
            reviews = reviews.filter(product_id=int(product_id))
        else:
            reviews = reviews.none()
    if search:
        reviews = reviews.filter(
            Q(name__icontains=search) | Q(title__icontains=search)
            | Q(body__icontains=search) | Q(product__name__icontains=search)
        )
    page_obj = Paginator(reviews, 25).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "store/manage_reviews.html", {
        "reviews": page_obj.object_list,
        "page_obj": page_obj,
        "products": Product.objects.filter(reviews__isnull=False).distinct().order_by("name"),
        "selected_status": status,
        "selected_rating": rating,
        "selected_product": int(product_id) if product_id.isdigit() else "",
        "search": search,
        "filter_query": query.urlencode(),
    })


@admin_roles_required("reviews")
def verify_review(request, pk):
    review = get_object_or_404(
        Review.objects.select_related("product"), pk=pk
    )
    form = ReviewVerificationForm(
        request.POST or None,
        review=review,
    )
    if request.method == "POST" and form.is_valid():
        try:
            verify_review_purchase(
                review_id=review.pk,
                order_id=form.cleaned_data["verified_order"].pk,
                moderator=request.user,
            )
        except Review.DoesNotExist:
            raise Http404("El pedido ya no está disponible.")
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(
                "verified_order",
                "Ese pedido ya tiene una reseña verificada para este producto.",
            )
        else:
            messages.success(request, "Compra verificada y acción registrada en el historial.")
            return redirect("store_admin:reviews")
    return render(request, "store/verify_review.html", {
        "review": review,
        "form": form,
    })


@admin_roles_required("reviews")
@require_POST
def moderate_review(request, pk, status):
    try:
        change_review_status(
            review_id=pk,
            new_status=status,
            moderator=request.user,
            note=request.POST.get("note", ""),
        )
    except Review.DoesNotExist:
        raise Http404("La opinión ya no existe.")
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
    else:
        messages.success(request, "Estado actualizado y acción de moderación registrada.")
    return redirect("store_admin:reviews")


@admin_roles_required("reviews")
@require_POST
def delete_review(request, pk):
    try:
        delete_review_record(
            review_id=pk,
            moderator=request.user,
            note=request.POST.get("note", ""),
        )
    except Review.DoesNotExist:
        raise Http404("La opinión ya no existe.")
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
    else:
        messages.success(request, "Opinión eliminada; la acción quedó en el historial.")
    return redirect("store_admin:reviews")


@superuser_required
def manage_settings(request):
    settings_obj = StoreSettings.current()
    form = StoreSettingsForm(request.POST or None, instance=settings_obj)
    if request.method == "POST" and form.is_valid():
        whatsapp = re.sub(r"\D", "", form.cleaned_data["whatsapp"])
        if whatsapp and not 8 <= len(whatsapp) <= 15:
            form.add_error("whatsapp", "Incluye el código de país y entre 8 y 15 dígitos.")
        else:
            form.save()
            settings_obj.whatsapp = whatsapp
            settings_obj.save(update_fields=("whatsapp",))
            messages.success(request, "Configuración guardada.")
            return redirect("store_admin:settings")
    return render(request, "store/form_page.html", {
        "form": form, "title": "Ajustes de la tienda",
        "back_url": "store_admin:dashboard",
    })


@admin_roles_required("orders")
def manage_customers(request):
    customers = _customer_groups()
    search = request.GET.get("q", "").strip()[:100]
    if search:
        customers = customers.filter(
            Q(name__icontains=search) | Q(email__icontains=search)
            | Q(phone__icontains=search)
        )
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            'attachment; filename="senkaimon-clientes.csv"'
        )
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow((
            "Generado el", "Cliente", "Correo", "Teléfono", "Pedidos",
            "Ventas confirmadas", "Último pedido",
        ))
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        for customer in customers.order_by("-latest_order", "name"):
            writer.writerow([
                generated_at,
                _csv_value(customer["name"]),
                _csv_value(customer["email"]),
                _csv_value(customer["phone"]),
                customer["order_count"],
                customer["confirmed_total"] or Decimal("0"),
                customer["latest_order"].isoformat(),
            ])
        return response
    page_obj = Paginator(
        customers.order_by("-latest_order", "name"), 25
    ).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "store/manage_customers.html", {
        "customers": page_obj.object_list,
        "page_obj": page_obj,
        "search": search,
        "filter_query": query.urlencode(),
        "customer_count": customers.count(),
    })


@admin_roles_required("orders")
def customer_detail(request, order_id):
    anchor = get_object_or_404(Order, pk=order_id)
    identity = Order.objects.annotate(
        identity_key=_customer_identity_expression()
    ).filter(pk=anchor.pk).values_list("identity_key", flat=True).first()
    if not identity:
        raise Http404("Este pedido no tiene un dato de contacto para identificar al cliente.")
    customers = list(
        _customer_groups().filter(identity_key=identity).order_by()[:1]
    )
    if not customers:
        raise Http404("No se encontró el cliente asociado a este pedido.")
    customer = customers[0]
    orders = Order.objects.annotate(
        identity_key=_customer_identity_expression()
    ).filter(identity_key=identity).order_by("-created_at")
    page_obj = Paginator(orders, 25).get_page(request.GET.get("page"))
    return render(request, "store/customer_detail.html", {
        "customer": customer,
        "orders": page_obj.object_list,
        "page_obj": page_obj,
        "filter_query": "",
    })


@superuser_required
def manage_promotions(request):
    initial = {}
    selected_product = None
    product_id = request.GET.get("producto", "")
    if product_id.isdigit():
        selected_product = Product.objects.filter(pk=int(product_id)).first()
        if selected_product:
            initial = {
                "product": selected_product.pk,
                "active": selected_product.sale_price is not None,
                "sale_price": selected_product.sale_price,
                "sale_starts_at": (
                    timezone.localtime(selected_product.sale_starts_at).strftime("%Y-%m-%dT%H:%M")
                    if selected_product.sale_starts_at else ""
                ),
                "sale_ends_at": (
                    timezone.localtime(selected_product.sale_ends_at).strftime("%Y-%m-%dT%H:%M")
                    if selected_product.sale_ends_at else ""
                ),
            }
    form = PromotionForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        product = form.cleaned_data["product"]
        if form.cleaned_data["active"]:
            product.sale_price = form.cleaned_data["sale_price"]
            product.sale_starts_at = form.cleaned_data["sale_starts_at"]
            product.sale_ends_at = form.cleaned_data["sale_ends_at"]
        else:
            product.sale_price = None
            product.sale_starts_at = None
            product.sale_ends_at = None
        try:
            product.full_clean()
        except ValidationError as error:
            form.add_error(None, error)
        else:
            product.save(update_fields=(
                "sale_price", "sale_starts_at", "sale_ends_at", "updated_at",
            ))
            messages.success(
                request,
                "Promoción guardada. Los pedidos existentes conservan sus precios históricos.",
            )
            return redirect("store_admin:promotions")

    products = Product.objects.filter(sale_price__isnull=False).select_related(
        "department", "category"
    )
    search = request.GET.get("q", "").strip()[:100]
    if search:
        products = products.filter(
            Q(name__icontains=search) | Q(sku__icontains=search)
        )
    now = timezone.now()
    page_obj = Paginator(products.order_by("sale_ends_at", "name"), 30).get_page(
        request.GET.get("page")
    )
    promotions = list(page_obj.object_list)
    for product in promotions:
        product.configured_discount_percent = (
            round((product.price - product.sale_price) * 100 / product.price)
            if product.price > 0 else 0
        )
        if product.sale_starts_at and product.sale_starts_at > now:
            product.sale_state_label = "Programada"
        elif product.sale_ends_at and product.sale_ends_at <= now:
            product.sale_state_label = "Finalizada"
        else:
            product.sale_state_label = "Activa"
    return render(request, "store/manage_promotions.html", {
        "form": form,
        "promotions": promotions,
        "page_obj": page_obj,
        "search": search,
        "selected_product": selected_product,
    })


@superuser_required
def manage_admin_roles(request):
    ensure_admin_groups()
    selected_user = None
    requested_user_id = request.GET.get("usuario", "")
    if requested_user_id.isdigit():
        selected_user = get_user_model().objects.filter(
            pk=int(requested_user_id), is_staff=True, is_superuser=False
        ).first()
    initial = {}
    if selected_user:
        initial = {
            "user": selected_user.pk,
            "roles": user_admin_roles(selected_user),
        }
    form = AdminRoleAssignmentForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        user = form.cleaned_data["user"]
        requested_roles = form.cleaned_data["roles"]
        groups = {
            key: Group.objects.get(name=ADMIN_ROLES[key]["name"])
            for key in ADMIN_ROLES
        }
        managed_groups = [group for group in groups.values()]
        user.groups.remove(*managed_groups)
        user.groups.add(*(groups[key] for key in requested_roles))
        messages.success(
            request,
            f"Roles actualizados para {user.get_username()}. "
            "La cuenta conserva sus demás grupos.",
        )
        return redirect("store_admin:roles")

    staff_users = get_user_model().objects.filter(
        is_staff=True, is_superuser=False
    ).prefetch_related("groups").order_by("username")
    for user in staff_users:
        user.assigned_role_labels = [
            ADMIN_ROLES[key]["label"] for key in user_admin_roles(user)
        ]
    return render(request, "store/manage_admin_roles.html", {
        "form": form,
        "staff_users": staff_users,
        "selected_user": selected_user,
    })


@admin_roles_required(*ADMIN_ROLES)
def admin_search(request):
    query = request.GET.get("q", "").strip()[:100]
    roles = set(request.admin_role_keys)
    results = []
    if len(query) >= 2:
        for product in Product.objects.filter(
            Q(name__icontains=query) | Q(sku__icontains=query)
            | Q(brand__icontains=query)
        ).select_related("department")[:8]:
            results.append({
                "kind": "Producto",
                "title": product.name,
                "detail": f"{product.sku} · {product.department.name}",
                "url": reverse("store_admin:product_edit", args=(product.pk,))
                if request.user.is_superuser else reverse("store_admin:products"),
            })
        if "orders" in roles:
            for order in Order.objects.filter(
                Q(reference__icontains=query) | Q(customer__icontains=query)
                | Q(contact_email__icontains=query)
                | Q(contact_phone__icontains=query)
            ).order_by("-created_at")[:8]:
                results.append({
                    "kind": "Pedido",
                    "title": order.reference,
                    "detail": f"{order.customer} · {order.get_status_display()}",
                    "url": reverse("store_admin:order_detail", args=(order.pk,)),
                })
            customer_matches = _customer_groups().filter(
                Q(name__icontains=query) | Q(email__icontains=query)
                | Q(phone__icontains=query)
            ).order_by("-latest_order")[:8]
            for customer in customer_matches:
                results.append({
                    "kind": "Cliente",
                    "title": customer["name"] or "Cliente sin nombre",
                    "detail": customer["email"] or customer["phone"],
                    "url": reverse(
                        "store_admin:customer_detail",
                        args=(customer["first_order_id"],),
                    ),
                })
        if "reviews" in roles:
            for review in Review.objects.filter(
                Q(name__icontains=query) | Q(title__icontains=query)
                | Q(product__name__icontains=query)
            ).select_related("product")[:8]:
                results.append({
                    "kind": "Reseña",
                    "title": review.title or review.name,
                    "detail": review.product.name,
                    "url": reverse("store_admin:reviews"),
                })
        if "inventory" in roles:
            for movement in InventoryMovement.objects.filter(
                Q(product__name__icontains=query) | Q(product__sku__icontains=query)
            ).select_related("product").order_by("-created_at")[:8]:
                results.append({
                    "kind": "Inventario",
                    "title": movement.product.name,
                    "detail": f"{movement.get_movement_type_display()} · {movement.quantity} u.",
                    "url": reverse("store_admin:inventory_movements"),
                })
    return render(request, "store/admin_search.html", {
        "query": query,
        "results": results[:40],
        "has_searched": len(query) >= 2,
    })


def _visible_admin_notifications(request):
    if request.user.is_superuser:
        return AdminNotification.objects.all()
    categories = []
    roles = set(request.admin_role_keys)
    if "orders" in roles:
        categories.append(AdminNotification.Category.ORDER)
    if roles.intersection(("inventory", "orders")):
        categories.append(AdminNotification.Category.INVENTORY)
    if "reviews" in roles:
        categories.append(AdminNotification.Category.REVIEW)
    return AdminNotification.objects.filter(category__in=categories)


@admin_roles_required(*ADMIN_ROLES)
def admin_notifications(request):
    reads = AdminNotificationRead.objects.filter(
        notification_id=OuterRef("pk"), user=request.user
    )
    notifications = _visible_admin_notifications(request).annotate(
        is_read=Exists(reads)
    )
    unread_count = notifications.filter(is_read=False).count()
    page_obj = Paginator(notifications, 30).get_page(request.GET.get("page"))
    for notification in page_obj.object_list:
        target_url = notification.target_url
        notification.admin_target_url = (
            target_url if target_url.startswith("/admin/")
            and not target_url.startswith("//") else ""
        )
    return render(request, "store/admin_notifications.html", {
        "notifications": page_obj.object_list,
        "page_obj": page_obj,
        "unread_count": unread_count,
    })


@admin_roles_required(*ADMIN_ROLES)
@require_POST
def mark_admin_notification_read(request, pk):
    notification = get_object_or_404(_visible_admin_notifications(request), pk=pk)
    AdminNotificationRead.objects.get_or_create(
        notification=notification, user=request.user
    )
    return redirect("store_admin:notifications")


@admin_roles_required(*ADMIN_ROLES)
@require_POST
def mark_all_admin_notifications_read(request):
    unread = _visible_admin_notifications(request).exclude(
        read_records__user=request.user
    )
    with transaction.atomic():
        while True:
            notification_ids = list(
                unread.values_list("pk", flat=True)[:500]
            )
            if not notification_ids:
                break
            AdminNotificationRead.objects.bulk_create(
                [
                    AdminNotificationRead(
                        notification_id=notification_id,
                        user=request.user,
                    )
                    for notification_id in notification_ids
                ],
                ignore_conflicts=True,
                batch_size=500,
            )
    return redirect("store_admin:notifications")


@admin_roles_required("orders", "inventory")
def manage_reports(request):
    start, end, period, errors = _dashboard_period(request)
    allowed_reports = {"sales", "orders", "popular"} if "orders" in request.admin_role_keys else set()
    if "inventory" in request.admin_role_keys:
        allowed_reports.update(("products", "inventory", "movements"))
    report_key = request.GET.get("reporte", "sales")
    if report_key not in allowed_reports:
        report_key = next(iter(sorted(allowed_reports)), "sales")
    if request.GET.get("export") == "csv" and errors:
        for error in errors:
            messages.error(request, error)
        query = request.GET.copy()
        query.pop("export", None)
        return redirect(f"{reverse('store_admin:reports')}?{query.urlencode()}")
    headers = []
    rows = []
    title = ""
    if report_key == "sales":
        title = "Ventas confirmadas"
        headers = ["Fecha", "Pedido", "Estado", "Cliente", "Total"]
        for order in Order.objects.filter(
            created_at__date__range=(start, end),
            status__in=CONFIRMED_SALES_STATUSES,
        ).order_by("-created_at"):
            rows.append([
                order.created_at, order.reference, order.get_status_display(),
                order.customer, order.total,
            ])
    elif report_key == "orders":
        title = "Solicitudes de compra"
        headers = ["Fecha", "Pedido", "Estado", "Cliente", "Correo", "Teléfono", "Total"]
        for order in Order.objects.filter(
            created_at__date__range=(start, end)
        ).order_by("-created_at"):
            rows.append([
                order.created_at, order.reference, order.get_status_display(),
                order.customer, order.contact_email, order.contact_phone, order.total,
            ])
    elif report_key == "popular":
        title = "Productos más vendidos"
        headers = ["Producto", "SKU histórico", "Unidades", "Importe"]
        for item in OrderLineItem.objects.filter(
            order__created_at__date__range=(start, end),
            order__status__in=CONFIRMED_SALES_STATUSES,
        ).values("product_name", "sku").annotate(
            units=Sum("quantity"), sales=Sum("subtotal")
        ).order_by("-units", "product_name"):
            rows.append([
                item["product_name"], item["sku"], item["units"], item["sales"],
            ])
    elif report_key == "products":
        title = "Catálogo actual"
        headers = ["SKU", "Producto", "Departamento", "Categoría", "Precio", "Visibilidad"]
        for product in Product.objects.select_related(
            "department", "category"
        ).order_by("name"):
            rows.append([
                product.sku, product.name, product.department.name,
                product.category.name, product.current_price,
                "Publicado" if product.active else "Borrador",
            ])
    elif report_key == "inventory":
        title = "Existencias actuales"
        headers = ["SKU", "Producto", "Departamento", "Tipo", "Existencias", "Mínimo", "Máximo", "Estado"]
        for product in Product.objects.select_related(
            "department", "availability_status"
        ).order_by("department__position", "name"):
            rows.append([
                product.sku, product.name, product.department.name,
                product.get_inventory_mode_display(), product.stock_quantity,
                product.stock_minimum, product.stock_maximum or "",
                product.inventory_state,
            ])
    elif report_key == "movements":
        title = "Movimientos de inventario"
        headers = ["Fecha", "SKU", "Producto", "Movimiento", "Cantidad", "Anterior", "Nuevo", "Responsable", "Motivo"]
        for movement in InventoryMovement.objects.filter(
            created_at__date__range=(start, end)
        ).select_related("product", "actor").order_by("-created_at"):
            rows.append([
                movement.created_at, movement.product.sku,
                movement.product.name, movement.get_movement_type_display(),
                movement.quantity, movement.previous_quantity,
                movement.new_quantity,
                movement.actor.get_username() if movement.actor_id else "",
                movement.reason,
            ])
    if request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="senkaimon-reporte-{report_key}.csv"'
        )
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(["Generado el"] + headers)
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        for row in rows:
            safe_row = [
                _csv_value(value) if isinstance(value, str) else value
                for value in row
            ]
            writer.writerow([generated_at] + safe_row)
        return response
    return render(request, "store/manage_reports.html", {
        "start": start,
        "end": end,
        "period": period,
        "period_errors": errors,
        "report_key": report_key,
        "report_choices": [
            (key, label) for key, label in (
                ("sales", "Ventas confirmadas"),
                ("orders", "Pedidos"),
                ("popular", "Productos más vendidos"),
                ("products", "Catálogo actual"),
                ("inventory", "Existencias actuales"),
                ("movements", "Movimientos de inventario"),
            ) if key in allowed_reports
        ],
        "title": title,
        "headers": headers,
        "rows": rows[:500],
        "total_rows": len(rows),
    })
