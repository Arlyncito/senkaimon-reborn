import json
import re
import uuid
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import EmailValidator
from django.db import IntegrityError, transaction
from django.db.models import Avg, Case, Count, DecimalField, F, Max, Prefetch, Q, Sum, Value, When, ExpressionWrapper
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from ..forms import ReviewForm
from ..models import (
    AdminNotification,
    AvailabilityStatus,
    Category,
    CategorySpecification,
    Department,
    Order,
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
    SavedGameAccount,
    StoreSettings,
)
from ..pc_configurator import (
    MULTIPLE_ROLES,
    ROLE_LABELS,
    ROLE_ORDER,
    assess_configuration,
    product_role,
)
from ..security import consume_rate_limit
from ..services import (
    calculate_tier_discount,
    create_admin_notification,
    lock_queryset_if_supported,
    validate_customer_coupon,
)
from ..topup_providers import get_provider
from .helpers import (
    active_sale_at_filter,
    department_options,
    extract_order_field_definitions,
    flatten_form_errors,
    get_category_specifications,
    product_search_q,
    public_products_queryset,
    query_without,
    serialize_product,
    set_product_card_specs,
)


def _breadcrumb_ld(request, items):
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": index,
                "name": name,
                "item": request.build_absolute_uri(path),
            }
            for index, (name, path) in enumerate(items, start=1)
        ],
    }


@ensure_csrf_cookie
def home(request, department_code=None, category_slug=None, offers_only=False, open_builder=False):
    sale_check_time = timezone.now()
    filter_errors = []
    products = public_products_queryset().filter(
        recharge_package__isnull=True
    ).annotate(
        current_price_value=Case(
            When(active_sale_at_filter(sale_check_time), then=F("sale_price")),
            default=F("price"),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        )
    )
    department = (department_code or request.GET.get("departamento", ""))[:60]
    category_slug = (category_slug or request.GET.get("categoria", ""))[:90]
    search = request.GET.get("q", "").strip()[:100]
    brand = request.GET.get("marca", "").strip()[:80]
    condition = request.GET.get("condicion", "")[:60]
    availability = request.GET.get("disponibilidad", "")[:60]
    discounted = bool(offers_only or request.GET.get("ofertas") == "1")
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
        products = products.filter(product_search_q(search))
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
        products = products.filter(active_sale_at_filter(sale_check_time))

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

    category_specifications = get_category_specifications(selected_category, filterable_only=True)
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
                    active_sale_at_filter(sale_check_time), price__gt=0,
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

    page_obj = Paginator(products, 16).get_page(request.GET.get("page"))
    config = StoreSettings.current()
    categories = Category.objects.filter(
        active=True, department__active=True,
        products__active=True, products__recharge_package__isnull=True,
    ).select_related("parent", "department").distinct()
    if selected_department_object:
        categories = categories.filter(department=selected_department_object)
    elif selected_category:
        categories = categories.filter(department=selected_category.department)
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
        home_offers = list(public_products_queryset().filter(
            recharge_package__isnull=True,
        ).filter(
            active_sale_at_filter(sale_check_time)
        ).annotate(
            discount_percent_value=ExpressionWrapper(
                (F("price") - F("sale_price")) * Value(100.0) / F("price"),
                output_field=DecimalField(max_digits=5, decimal_places=2),
            )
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

    featured_products = public_products_queryset().filter(
        featured=True, recharge_package__isnull=True
    )
    home_offer_ids = [product.pk for product in home_offers]
    if home_offer_ids:
        featured_products = featured_products.exclude(pk__in=home_offer_ids)
    featured = list(featured_products[:4])
    latest_products = []
    best_sellers = []
    if show_home_sections:
        best_sellers = list(public_products_queryset().filter(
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
        ).order_by("-units_sold", "-latest_sale", "name")[:4])
        latest_products = list(public_products_queryset().filter(
            recharge_package__isnull=True,
        ).exclude(
            pk__in=[
                product.pk for product in featured + best_sellers + home_offers
            ]
        ).order_by("-created_at", "name")[:4])
    digital_showcase_products = []
    if show_home_sections:
        digital_showcase_products = set_product_card_specs(list(
            public_products_queryset().filter(
                department__code=Department.DIGITAL,
                recharge_package__isnull=True,
            ).order_by("-featured", "-created_at")[:4]
        ))
    all_card_products = (
        list(page_obj.object_list) + featured + home_offers
        + latest_products + best_sellers + digital_showcase_products
    )
    set_product_card_specs(all_card_products)
    card_product_by_id = {}
    for product in all_card_products:
        card_product_by_id.setdefault(product.pk, product)
    payload_products = list(card_product_by_id.values())
    product_payload = [serialize_product(product) for product in payload_products]
    category_filters = [{
        "specification": specification,
        "values": facet_values[specification.key],
        "selected": filter_values[f"spec_{specification.key}"],
    } for specification in category_specifications if facet_values[specification.key]]
    catalog_products = Product.objects.filter(
        active=True, department__active=True, category__active=True,
        recharge_package__isnull=True,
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
    if selected_department_object and not any(
        code == department for code, _ in filter_departments
    ):
        filter_departments.append((
            department,
            selected_department_object.name,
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
        active_sale_at_filter(sale_check_time)
    ).exists()

    if selected_category and request.path == reverse("store:home"):
        canonical_target = reverse("store:category", args=[selected_category.slug])
    elif selected_department_object and request.path == reverse("store:home") and not selected_category:
        canonical_target = reverse("store:department", args=[selected_department_object.code])
    else:
        canonical_target = request.path

    noindex_page = bool(
        search or brand or condition or availability or minimum or maximum or ordering
        or request.GET.get("favoritos") or request.GET.get("page")
        or any(key.startswith("spec_") and request.GET.get(key) for key in request.GET)
        or (request.GET.get("ofertas") == "1" and not offers_only)
    )

    home_structured_data = [
        {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": config.name or "SENKAIMON REBORN",
            "url": request.build_absolute_uri(reverse("store:home")),
        },
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": config.name or "SENKAIMON REBORN",
            "url": request.build_absolute_uri(reverse("store:home")),
            "potentialAction": {
                "@type": "SearchAction",
                "target": f"{request.build_absolute_uri(reverse('store:catalog'))}?q={{search_term_string}}",
                "query-input": "required name=search_term_string",
            },
        },
    ]
    if selected_department_object or selected_category:
        crumbs = [("Inicio", reverse("store:home"))]
        if selected_department_object:
            crumbs.append((
                selected_department_object.name,
                reverse("store:department", args=[selected_department_object.code]),
            ))
        elif selected_category:
            crumbs.append((
                selected_category.department.name,
                reverse("store:department", args=[selected_category.department.code]),
            ))
        if selected_category:
            if selected_category.parent_id:
                crumbs.append((
                    selected_category.parent.name,
                    reverse("store:category", args=[selected_category.parent.slug]),
                ))
            crumbs.append((
                selected_category.name,
                reverse("store:category", args=[selected_category.slug]),
            ))
        home_structured_data.append(_breadcrumb_ld(request, crumbs))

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
        ).annotate(
            active_package_count=Count(
                "packages",
                filter=Q(
                    packages__active=True,
                    packages__product__active=True,
                    packages__product__department__active=True,
                    packages__product__category__active=True,
                ),
                distinct=True,
            )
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
        "digital_showcase_products": digital_showcase_products,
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
        "pagination_query": query_without(request, "page", "ajax"),
        "open_builder_on_load": open_builder,
        "canonical_url": request.build_absolute_uri(canonical_target),
        "noindex_page": noindex_page,
        "structured_data": home_structured_data,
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


@ensure_csrf_cookie
@require_GET
def product_detail(request, slug):
    product = get_object_or_404(
        public_products_queryset(),
        slug=slug,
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
    labels = {
        item.key: item.label
        for item in get_category_specifications(product.category)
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
    if product.availability_status.code == "out" or not product.is_available:
        schema_availability = "https://schema.org/OutOfStock"
    elif product.availability_status.code == "on_order":
        schema_availability = "https://schema.org/PreOrder"
    else:
        schema_availability = "https://schema.org/InStock"

    product_ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product.name,
        "sku": product.sku,
        "category": product.category.name,
        "url": request.build_absolute_uri(reverse("store:product_detail", args=[product.slug])),
        "offers": {
            "@type": "Offer",
            "priceCurrency": "USD",
            "price": f"{product.current_price:.2f}",
            "availability": schema_availability,
            "url": request.build_absolute_uri(reverse("store:product_detail", args=[product.slug])),
        },
    }
    if product.brand:
        product_ld["brand"] = {"@type": "Brand", "name": product.brand}
    if product.description:
        product_ld["description"] = product.description[:300]
    if gallery:
        product_ld["image"] = [request.build_absolute_uri(item["url"]) for item in gallery[:5]]
    if review_stats["count"] and review_stats["average"]:
        product_ld["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": f"{review_stats['average']:.1f}",
            "reviewCount": review_stats["count"],
        }

    product_crumbs = _breadcrumb_ld(request, [
        ("Inicio", reverse("store:home")),
        (product.department.name, reverse("store:department", args=[product.department.code])),
        (product.category.name, reverse("store:category", args=[product.category.slug])),
        (product.name, reverse("store:product_detail", args=[product.slug])),
    ])

    related_products = list(
        public_products_queryset()
        .filter(category=product.category)
        .exclude(pk=product.pk)
        .order_by("-featured", "-created_at")[:4]
    )
    if len(related_products) < 4:
        existing_ids = {product.pk, *(item.pk for item in related_products)}
        extra_related = list(
            public_products_queryset()
            .filter(department=product.department)
            .exclude(pk__in=existing_ids)
            .order_by("-featured", "-created_at")[: 4 - len(related_products)]
        )
        related_products.extend(extra_related)
    set_product_card_specs(related_products)
    top_specs = display_specs[:4]

    return render(request, "store/product.html", {
        "product": product, "config": config,
        "departments": department_options(), "gallery": gallery,
        "display_specs": display_specs, "top_specs": top_specs,
        "general_warranty": general_warranty,
        "related_products": related_products,
        "product_payload": [serialize_product(product), *(serialize_product(item) for item in related_products)],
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
        "structured_data": [product_crumbs, product_ld],
    })


@ensure_csrf_cookie
@require_GET
def configurator_page(request):
    config = StoreSettings.current()
    crumbs = _breadcrumb_ld(request, [
        ("Inicio", reverse("store:home")),
        ("Configurador PC", reverse("store:configurator")),
    ])
    return render(request, "store/configurator.html", {
        "config": config,
        "departments": department_options(),
        "roles": [(role, ROLE_LABELS[role]) for role in ROLE_ORDER],
        "open_builder_on_load": True,
        "product_payload": [],
        "structured_data": [crumbs],
    })


@ensure_csrf_cookie
@require_GET
def recharge_games(request):
    games = RechargeGame.objects.filter(
        active=True,
        packages__active=True,
        packages__product__active=True,
        packages__product__department__active=True,
        packages__product__category__active=True,
    ).annotate(
        active_package_count=Count(
            "packages",
            filter=Q(
                packages__active=True,
                packages__product__active=True,
                packages__product__department__active=True,
                packages__product__category__active=True,
            ),
            distinct=True,
        )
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
    selected_category_slug = request.GET.get("cat", "").strip()[:90]
    if query:
        games = games.filter(Q(name__icontains=query) | Q(description__icontains=query))

    digital_products_qs = public_products_queryset().filter(
        department__code=Department.DIGITAL,
        recharge_package__isnull=True,
    )
    digital_categories = list(
        Category.objects.filter(
            active=True,
            department__code=Department.DIGITAL,
            products__active=True,
            products__recharge_package__isnull=True,
        )
        .distinct()
        .order_by("name")
    )
    if selected_category_slug:
        digital_products_qs = digital_products_qs.filter(
            Q(category__slug=selected_category_slug) | Q(category__parent__slug=selected_category_slug)
        )
    if query:
        digital_products_qs = digital_products_qs.filter(product_search_q(query))

    digital_products = set_product_card_specs(
        list(digital_products_qs.order_by("-featured", "-created_at")[:24])
    )
    crumbs = _breadcrumb_ld(request, [
        ("Inicio", reverse("store:home")),
        ("Gaming y Recargas", reverse("store:recharges")),
    ])
    return render(request, "store/recharge_games.html", {
        "config": StoreSettings.current(),
        "departments": department_options(),
        "games": games,
        "digital_products": digital_products,
        "digital_categories": digital_categories,
        "selected_category": selected_category_slug,
        "product_payload": [serialize_product(product) for product in digital_products],
        "search": query,
        "structured_data": [crumbs],
    })


@ensure_csrf_cookie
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
                    "product__category__parent", "product__availability_status",
                    "product__condition_status",
                ).prefetch_related(
                    "product__order_fields",
                    Prefetch(
                        "product__images",
                        queryset=ProductImage.objects.order_by("position", "pk"),
                    )
                ),
            ),
        ).distinct(),
        slug=slug,
    )
    packages = list(game.packages.all())
    game_order_fields = extract_order_field_definitions(None, game=game)
    product_payload = []
    for package in packages:
        serialized = serialize_product(package.product)
        serialized["order_fields"] = game_order_fields
        product_payload.append(serialized)
    recharge_crumbs = _breadcrumb_ld(request, [
        ("Inicio", reverse("store:home")),
        ("Gaming y recargas", reverse("store:recharges")),
        (game.name, reverse("store:recharge_game", args=[game.slug])),
    ])
    package_product_ids = [package.product_id for package in packages]
    game_reviews_qs = Review.objects.filter(
        product_id__in=package_product_ids,
        status=Review.Status.APPROVED,
    )
    game_review_stats = game_reviews_qs.aggregate(
        count=Count("pk"),
        average=Avg("rating"),
    )
    game_reviews = game_reviews_qs.select_related("product")[:50]
    review_form = (
        ReviewForm(initial={"product": packages[0].product_id})
        if packages else None
    )
    saved_game_accounts = (
        list(
            SavedGameAccount.objects.filter(user=request.user, game=game).order_by("-updated_at")
        )
        if request.user.is_authenticated
        else []
    )
    return render(request, "store/recharge_game.html", {
        "config": StoreSettings.current(),
        "departments": department_options(),
        "game": game,
        "packages": packages,
        "game_order_fields": game_order_fields,
        "product_payload": product_payload,
        "saved_game_accounts": saved_game_accounts,
        "prefill_uid": (request.GET.get("uid") or "").strip()[:80],
        "prefill_zone": (request.GET.get("zone") or "").strip()[:80],
        "prefill_pkg": (request.GET.get("pkg") or "").strip()[:20],
        "reviews": game_reviews,
        "review_count": game_review_stats["count"],
        "review_average": game_review_stats["average"],
        "review_form": review_form,
        "structured_data": [recharge_crumbs],
    })


@require_GET
def search_suggestions(request):
    query = request.GET.get("q", "").strip()[:80]
    if len(query) < 2:
        return JsonResponse({"results": []})
    products = Product.objects.filter(
        active=True, department__active=True, category__active=True,
    ).filter(product_search_q(query)).select_related(
        "category", "department", "availability_status"
    ).order_by("-featured", "name")[:8]
    return JsonResponse({
        "results": [{
            "name": product.name,
            "category": product.category.name,
            "department": product.department.name,
            "price": f"{product.current_price:.2f}",
            "sku": product.sku,
            "available": product.is_available,
            "url": f"/producto/{product.slug}/",
        } for product in products],
    })


@require_GET
def component_catalog(request):
    products = public_products_queryset().filter(
        department__code__in=(Department.COMPONENTS, Department.PERIPHERALS),
        availability_status__code="available",
    ).order_by("department__position", "category__position", "name")
    page_obj = Paginator(products, 100).get_page(request.GET.get("page"))
    catalog_products = [
        serialize_product(product)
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
    products = public_products_queryset().filter(pk__in=product_ids)
    by_id = {product.pk: product for product in products}
    return [by_id[pk] for pk in product_ids if pk in by_id]


@ensure_csrf_cookie
@require_GET
def favorite_list(request):
    product_ids, error = _requested_product_ids(request.GET.get("ids", ""), 100)
    products = set_product_card_specs(_public_products_by_ids(product_ids))
    found_ids = {product.pk for product in products}
    missing_count = len(set(product_ids) - found_ids)
    config = StoreSettings.current()
    suggested_products = []
    if not products:
        suggested_products = set_product_card_specs(list(
            public_products_queryset().filter(recharge_package__isnull=True).order_by("-featured", "-created_at")[:4]
        ))
    payload_products = products or suggested_products
    return render(request, "store/favorites.html", {
        "products": products,
        "suggested_products": suggested_products,
        "product_payload": [serialize_product(product) for product in payload_products],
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


@ensure_csrf_cookie
@require_GET
def compare_products(request):
    product_ids, error = _requested_product_ids(request.GET.get("ids", ""), 4)
    products = set_product_card_specs(_public_products_by_ids(product_ids))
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

    def add_row(label, values, key="", group="specs"):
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
            "group": group,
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
        add_row(label, [getter(product) for product in products], key, group="general")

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
            group="specs",
        )

    general_rows = [row for row in rows if row["group"] == "general"]
    spec_rows = [row for row in rows if row["group"] == "specs"]
    diff_count = sum(1 for row in rows if row["differs"])
    wins_per_product = [0] * len(products)
    for row in rows:
        idx = row["best_index"]
        if idx is not None and 0 <= idx < len(products):
            wins_per_product[idx] += 1
    top_winner_index = (
        wins_per_product.index(max(wins_per_product))
        if products and max(wins_per_product) > 0
        else None
    )
    lowest_price_index = (
        min(range(len(products)), key=lambda i: products[i].current_price)
        if len(products) >= 2
        else None
    )

    suggested_products = []
    same_category_suggestions = []
    if not products:
        suggested_products = set_product_card_specs(list(
            public_products_queryset()
            .filter(department__code__in=(Department.COMPONENTS, Department.PERIPHERALS))
            .order_by("-featured", "-created_at")[:4]
        ))
    elif len(products) == 1 and not error:
        same_category_suggestions = set_product_card_specs(list(
            public_products_queryset()
            .filter(
                category_id=products[0].category_id,
                recharge_package__isnull=True,
            )
            .exclude(pk=products[0].pk)
            .order_by("-featured", "name")[:4]
        ))
    active_payload_products = (
        products + same_category_suggestions if products else suggested_products
    )
    return render(request, "store/compare.html", {
        "products": products,
        "suggested_products": suggested_products,
        "same_category_suggestions": same_category_suggestions,
        "product_payload": [serialize_product(product) for product in active_payload_products],
        "product_ids": product_ids,
        "rows": rows,
        "general_rows": general_rows,
        "spec_rows": spec_rows,
        "diff_count": diff_count,
        "top_winner_product": products[top_winner_index] if top_winner_index is not None else None,
        "lowest_price_product": products[lowest_price_index] if lowest_price_index is not None else None,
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

    products = public_products_queryset().filter(
        pk__in=product_ids,
        availability_status__code="available",
        department__code__in=(Department.COMPONENTS, Department.PERIPHERALS),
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
        serialized_by_id[product.pk] = serialize_product(product)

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


@ensure_csrf_cookie
@require_GET
def legal_page(request, kind):
    config = StoreSettings.current()
    title, content = (
        ("Términos y condiciones", config.terms)
        if kind == "terms" else ("Política de garantía", config.warranty_policy)
    )
    return render(request, "store/legal.html", {
        "config": config, "departments": department_options(),
        "title": title, "content": content,
        "is_draft_legal": "BORRADOR" in (content or "").upper(),
    })


@require_POST
def validate_topup_player(request):
    if not consume_rate_limit("topup-validate", request, limit=60, window_seconds=300):
        return JsonResponse(
            {"valid": False, "error": "Demasiadas verificaciones seguidas. Espera unos segundos."},
            status=429,
        )
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"valid": False, "error": "Solicitud inválida."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"valid": False, "error": "Formato inválido."}, status=400)

    game_slug = str(payload.get("game_slug", "")).strip()
    user_id = str(payload.get("user_id", "")).strip()
    zone_id = str(payload.get("zone_id", "")).strip()
    server = str(payload.get("server", "")).strip()

    game = RechargeGame.objects.filter(slug=game_slug, active=True).first()
    if not game:
        return JsonResponse({"valid": False, "error": "El juego seleccionado no está disponible."}, status=404)
    if not user_id:
        return JsonResponse(
            {"valid": False, "error": f"Ingresa tu {game.user_id_label} para verificar."},
            status=400,
        )
    if game.requires_zone_id and not zone_id:
        return JsonResponse(
            {"valid": False, "error": f"Ingresa tu {game.zone_id_label or 'Zone ID'}."},
            status=400,
        )
    if game.requires_server:
        chosen_server = server or zone_id
        allowed_servers = game.server_options if isinstance(game.server_options, list) else []
        if not chosen_server or (allowed_servers and chosen_server not in allowed_servers):
            return JsonResponse(
                {"valid": False, "error": f"Selecciona un {game.zone_id_label or 'servidor'} válido."},
                status=400,
            )
        server = chosen_server

    first_pkg = game.packages.filter(active=True).order_by("position", "pk").first()
    provider_code = (first_pkg.provider_code if first_pkg and first_pkg.provider_code else "") or None
    provider = get_provider(provider_code)
    result = provider.check_player(game.slug, user_id, zone_id=zone_id, server=server)
    if not result.valid:
        return JsonResponse(
            {"valid": False, "error": result.error or "No pudimos verificar ese ID.", "provider": provider.code},
            status=400,
        )
    return JsonResponse({
        "valid": True,
        "nickname": result.nickname,
        "region": result.region,
        "provider": provider.code,
    })


@require_POST
def create_order(request):
    return _process_order_creation(request, digital_only=False)


@require_POST
def create_digital_order(request):
    return _process_order_creation(request, digital_only=True)


def _process_order_creation(request, *, digital_only: bool):
    scope = "digital-order-submit" if digital_only else "order-submit"
    if not consume_rate_limit(scope, request, limit=30, window_seconds=600):
        return JsonResponse(
            {"error": "Demasiadas solicitudes seguidas. Espera un momento antes de enviar otro pedido."},
            status=429,
        )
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
        return JsonResponse({"error": "El pedido está vacío o supera el límite permitido."}, status=400)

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

    customer_first_name = str(payload.get("customer_first_name", "")).strip()
    customer_last_name = str(payload.get("customer_last_name", "")).strip()
    national_id = "" if digital_only else str(payload.get("national_id", "")).strip().upper()
    customer = str(payload.get("customer", "")).strip()
    contact_phone = str(payload.get("contact_phone", "")).strip()
    contact_email = str(payload.get("contact_email", "")).strip()
    shipping_carrier = "" if digital_only else str(payload.get("shipping_carrier", "")).strip().lower()
    shipping_agency = "" if digital_only else str(payload.get("shipping_agency", "")).strip()
    notes = str(payload.get("notes", "")).strip()

    if not digital_only and request.user.is_authenticated:
        user_profile = getattr(request.user, "customer_profile", None)
        if user_profile:
            if not shipping_carrier and user_profile.preferred_carrier:
                shipping_carrier = user_profile.preferred_carrier.lower()
            if not shipping_agency and user_profile.preferred_agency:
                shipping_agency = user_profile.preferred_agency.strip()

    if digital_only:
        if not customer and (customer_first_name or customer_last_name):
            customer = f"{customer_first_name} {customer_last_name}".strip()
        if not customer or len(customer) < 2 or len(customer) > 100:
            return JsonResponse({"error": "Indica tu nombre (entre 2 y 100 caracteres)."}, status=400)
    else:
        is_v2_checkout = payload.get("checkout_version") == 2 or any(
            (customer_first_name, customer_last_name, national_id, shipping_carrier, shipping_agency)
        )
        if is_v2_checkout:
            if len(customer_first_name) < 2 or len(customer_first_name) > 60:
                return JsonResponse({"error": "Indica tu nombre (entre 2 y 60 caracteres)."}, status=400)
            if len(customer_last_name) < 2 or len(customer_last_name) > 60:
                return JsonResponse({"error": "Indica tu apellido (entre 2 y 60 caracteres)."}, status=400)
            id_digits = re.sub(r"\D", "", national_id)
            if (
                len(id_digits) < 6
                or len(id_digits) > 12
                or len(national_id) > 24
                or not re.fullmatch(r"[VEJPG]?-?[\d.\s]{5,18}", national_id)
            ):
                return JsonResponse(
                    {"error": "Indica una cédula válida (ejemplo: V-25123456)."},
                    status=400,
                )
            if not contact_email:
                return JsonResponse({"error": "Indica tu correo electrónico."}, status=400)
            if shipping_carrier not in (Order.ShippingCarrier.ZOOM, Order.ShippingCarrier.MRW):
                return JsonResponse(
                    {"error": "Selecciona una empresa de envío válida (ZOOM o MRW)."},
                    status=400,
                )
            if len(shipping_agency) < 5 or len(shipping_agency) > 240:
                return JsonResponse(
                    {"error": "Indica la dirección de tu agencia ZOOM o MRW."},
                    status=400,
                )
            customer = f"{customer_first_name} {customer_last_name}".strip()[:100]
        else:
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
                return JsonResponse({"error": "Hay un artículo inválido en la solicitud."}, status=400)
            raw_id = item.get("id")
            if isinstance(raw_id, bool) or not str(raw_id).isdigit():
                return JsonResponse({"error": "Un producto seleccionado no es válido."}, status=400)
            product_ids.add(int(raw_id))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Un producto seleccionado no es válido."}, status=400)
    sorted_product_ids = sorted(product_ids)

    class _CheckoutValidationAbort(Exception):
        def __init__(self, response):
            super().__init__()
            self.response = response

    try:
        with transaction.atomic():
            if client_token:
                existing_order = Order.objects.filter(client_token=client_token).first()
                if existing_order:
                    return _order_creation_response(existing_order, created=False)

            locked_products = lock_queryset_if_supported(
                Product.objects.filter(
                    pk__in=sorted_product_ids,
                    active=True,
                    department__active=True,
                    category__active=True,
                ).select_related(
                    "availability_status", "department"
                ).prefetch_related("order_fields").order_by("pk")
            )
            products = {product.pk: product for product in locked_products}
            recharge_packages = RechargePackage.objects.filter(
                product_id__in=sorted_product_ids
            ).select_related("game").prefetch_related("game__order_fields").in_bulk(
                field_name="product_id"
            )
            quantities_by_product = {}
            clean_items = []
            player_user_id = str(payload.get("player_user_id", "")).strip()[:80]
            player_zone_id = str(payload.get("player_zone_id", "")).strip()[:80]
            player_nickname = str(payload.get("player_nickname", "")).strip()[:100]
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
                    raise _CheckoutValidationAbort(
                        JsonResponse({"error": "Revisa la disponibilidad y cantidad de tus productos."}, status=400)
                    )
                is_digital_item = (
                    package is not None or product.department.code == Department.DIGITAL
                )
                if digital_only and not is_digital_item:
                    raise _CheckoutValidationAbort(
                        JsonResponse({
                            "error": f"{product.name} es un producto físico y debe tramitarse desde la bolsa."
                        }, status=400)
                    )
                if not digital_only and is_digital_item:
                    raise _CheckoutValidationAbort(
                        JsonResponse({
                            "error": f"{product.name} es un producto/recarga digital con compra directa independiente."
                        }, status=400)
                    )
                if isinstance(item.get("quantity"), bool) or str(item.get("quantity", "")).strip() != str(quantity):
                    raise _CheckoutValidationAbort(
                        JsonResponse({"error": "La cantidad debe ser un entero positivo."}, status=400)
                    )
                quantities_by_product[product.pk] = quantities_by_product.get(product.pk, 0) + quantity
                customer_data = item.get("data", {})
                if not isinstance(customer_data, dict):
                    raise _CheckoutValidationAbort(
                        JsonResponse({"error": "Los datos del servicio no tienen un formato válido."}, status=400)
                    )

                definitions = extract_order_field_definitions(
                    product, game=package.game if package else None
                )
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
                            raise _CheckoutValidationAbort(
                                JsonResponse({
                                    "error": f"Completa el campo «{definition['label']}» para {product.name}."
                                }, status=400)
                            )
                        continue
                    if definition["type"] == ProductOrderField.FieldType.TEXT:
                        if not isinstance(value, str) or len(value) > 160:
                            raise _CheckoutValidationAbort(
                                JsonResponse({"error": f"El campo «{definition['label']}» no es válido."}, status=400)
                            )
                    elif definition["type"] == ProductOrderField.FieldType.NUMBER:
                        try:
                            number = Decimal(str(value))
                        except InvalidOperation:
                            raise _CheckoutValidationAbort(
                                JsonResponse({"error": f"El campo «{definition['label']}» debe ser numérico."}, status=400)
                            )
                        if not number.is_finite() or number < 0:
                            raise _CheckoutValidationAbort(
                                JsonResponse({"error": f"El campo «{definition['label']}» debe ser un número no negativo."}, status=400)
                            )
                        value = format(number.normalize(), "f")
                    elif definition["type"] == ProductOrderField.FieldType.CHOICE:
                        options = definition["options"]
                        if (
                            not isinstance(value, str)
                            or not isinstance(options, list)
                            or value not in options
                        ):
                            raise _CheckoutValidationAbort(
                                JsonResponse({"error": f"Selecciona una opción válida para «{definition['label']}»."}, status=400)
                            )
                    elif definition["type"] == ProductOrderField.FieldType.BOOLEAN:
                        if value not in (True, False, "true", "false", "yes", "no", "sí", "si"):
                            raise _CheckoutValidationAbort(
                                JsonResponse({"error": f"El campo «{definition['label']}» requiere Sí o No."}, status=400)
                            )
                        value = value if isinstance(value, bool) else value.lower() in ("true", "yes", "sí", "si")
                    details[definition["label"]] = value
                if package is not None:
                    if not player_user_id:
                        player_user_id = str(
                            customer_data.get("player_user_id")
                            or customer_data.get(package.game.user_id_label)
                            or ""
                        ).strip()[:80]
                    if not player_zone_id:
                        player_zone_id = str(
                            customer_data.get("player_zone_id")
                            or customer_data.get(package.game.zone_id_label)
                            or ""
                        ).strip()[:80]
                    if not player_nickname:
                        player_nickname = str(
                            customer_data.get("player_nickname")
                            or customer_data.get("Nickname")
                            or ""
                        ).strip()[:100]
                    if player_nickname:
                        details["Jugador"] = player_nickname
                clean_items.append((product, quantity, details))

            for product_id, requested_quantity in quantities_by_product.items():
                product = products[product_id]
                if (
                    product.inventory_mode != Product.InventoryMode.NONE
                    and product.availability_status.code == "available"
                    and requested_quantity > product.stock_quantity
                ):
                    raise _CheckoutValidationAbort(
                        JsonResponse({
                            "error": f"Solo hay {product.stock_quantity} unidades disponibles de {product.name}."
                        }, status=409)
                    )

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

            order_user = request.user if request.user.is_authenticated else None
            tier_discount, tier_code, tier_name = calculate_tier_discount(
                request.user, total, lock_profile=True
            )
            if tier_discount > 0:
                discount_total += tier_discount
                total = max(Decimal("0.00"), total - tier_discount)

            coupon_code_raw = str(payload.get("coupon_code", "")).strip().upper()[:32]
            coupon_obj = None
            coupon_discount = Decimal("0.00")
            applied_coupon_code = ""
            if coupon_code_raw:
                coupon_obj, coupon_discount, coupon_error = validate_customer_coupon(
                    user=order_user,
                    raw_code=coupon_code_raw,
                    subtotal=total,
                    lock=True,
                )
                if coupon_error or coupon_obj is None:
                    raise _CheckoutValidationAbort(
                        JsonResponse({"error": coupon_error or "Cupón no válido."}, status=400)
                    )
                discount_total += coupon_discount
                total = max(Decimal("0.00"), total - coupon_discount)
                applied_coupon_code = coupon_obj.code

            order = Order.objects.create(
                reference=f"SR-{uuid.uuid4().hex[:10].upper()}",
                user=order_user,
                client_token=client_token,
                customer=customer,
                customer_first_name=customer_first_name,
                customer_last_name=customer_last_name,
                national_id=national_id,
                contact_phone=contact_phone,
                contact_email=contact_email,
                shipping_carrier=shipping_carrier,
                shipping_agency=shipping_agency,
                player_user_id=player_user_id,
                player_zone_id=player_zone_id,
                player_nickname=player_nickname,
                coupon_code=applied_coupon_code,
                coupon_discount=coupon_discount,
                notes=notes,
                items=saved_items,
                subtotal=subtotal,
                discount_total=discount_total,
                tier_code=tier_code,
                tier_name=tier_name,
                tier_discount_total=tier_discount,
                total=total,
                status=Order.Status.PENDING_CONTACT,
            )
            if coupon_obj is not None:
                coupon_obj.is_used = True
                coupon_obj.used_at = timezone.now()
                coupon_obj.used_order = order
                coupon_obj.save(update_fields=("is_used", "used_at", "used_order"))
            OrderLineItem.objects.bulk_create([
                OrderLineItem(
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
                for item, (product, quantity, details) in zip(saved_items, clean_items)
            ])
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
    except _CheckoutValidationAbort as aborted:
        return aborted.response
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
    if order.national_id:
        message_lines.append(f"Cédula: {order.national_id}")
    if order.contact_phone:
        message_lines.append(f"Contacto: {order.contact_phone}")
    if order.contact_email:
        message_lines.append(f"Correo: {order.contact_email}")
    if order.shipping_carrier:
        message_lines.append(f"Envío: {order.get_shipping_carrier_display()}")
    if order.shipping_agency:
        message_lines.append(f"Agencia: {order.shipping_agency}")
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
    ])
    if order.tier_discount_total > 0 and order.tier_name:
        message_lines.append(
            f"Incluye beneficio nivel {order.tier_name}: -{order.tier_discount_total:.2f}"
        )
    message_lines.append(f"Total estimado: {order.total:.2f}")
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
        "tier_name": order.tier_name,
        "tier_discount": str(order.tier_discount_total),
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
    if not consume_rate_limit("review-submit", request, limit=5, window_seconds=3600):
        return JsonResponse({
            "error": "Se alcanzó el límite de opiniones. Inténtalo más tarde."
        }, status=429)
    form = ReviewForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({
            "error": flatten_form_errors(form, "Revisa los datos de la opinión.")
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
