from datetime import timedelta
from decimal import Decimal
import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, ExpressionWrapper, F, IntegerField, OuterRef, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from ..access import ADMIN_ROLES, ensure_admin_groups, user_admin_roles
from ..forms import (
    AdminRewardCouponForm,
    AdminRoleAssignmentForm,
    CustomerTierAssignmentForm,
    LoyaltyTierForm,
    StoreSettingsForm,
)
from ..models import (
    AdminNotification,
    AdminNotificationRead,
    Category,
    CustomerNotification,
    CustomerProfile,
    InventoryMovement,
    LoyaltyTier,
    Order,
    OrderLineItem,
    OrderStatusHistory,
    Product,
    Review,
    ReviewModerationEvent,
    RewardCoupon,
    StoreSettings,
    TierAuditEvent,
)
from ..services import (
    assign_customer_tier,
    create_customer_notification,
    ensure_default_tiers,
    get_launch_readiness,
)
from .helpers import (
    CONFIRMED_SALES_STATUSES,
    admin_roles_required,
    csv_export_response,
    csv_value,
    customer_groups,
    dashboard_period,
    stock_filter_q,
    superuser_required,
    visible_admin_notifications,
)


@admin_roles_required(*ADMIN_ROLES)
def dashboard(request):
    roles = set(request.admin_role_keys)
    start, end, period, errors = dashboard_period(request)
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

    products = Product.objects.select_related("category", "department", "availability_status")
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
    category_sales = list(
        OrderLineItem.objects.filter(
            order__created_at__date__range=(start, end),
            order__status__in=CONFIRMED_SALES_STATUSES,
        )
        .values("product__category__name")
        .annotate(total=Sum("subtotal"), units=Sum("quantity"))
        .order_by("-total")[:8]
    )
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
    out_count = products.filter(stock_filter_q("out")).count()
    low_stock_count = products.filter(stock_filter_q("low")).count()
    customer_count = customer_groups().count() if "orders" in roles else None
    activity = _recent_admin_activity(roles)
    notification_count = visible_admin_notifications(request).exclude(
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
        "recent_orders": Order.objects.select_related("user").order_by("-created_at")[:6]
        if "orders" in roles else [],
        "recent_products": products.order_by("-created_at")[:5],
        "notification_count": notification_count,
        "customer_account_count": CustomerProfile.objects.count() if request.user.is_superuser else None,
        "whatsapp_configured": bool(StoreSettings.current().whatsapp),
        "launch_readiness": get_launch_readiness() if request.user.is_superuser else None,
        "dashboard_charts": {
            "trend": [
                {
                    "label": row["label"],
                    "sales": float(row["sales"] or 0),
                    "orders": int(row["orders"] or 0),
                    "movements": int(row["movement_count"] or 0),
                }
                for row in series
            ],
            "departments": [
                {
                    "label": row["label"],
                    "total": float(row["total"] or 0),
                }
                for row in department_sales
            ] if "orders" in roles else [],
            "categories": [
                {
                    "label": row["product__category__name"] or "Sin categoría",
                    "total": float(row["total"] or 0),
                    "units": int(row["units"] or 0),
                }
                for row in category_sales
            ] if "orders" in roles else [],
            "statuses": [
                {
                    "label": row["label"],
                    "count": int(row["count"] or 0),
                    "status": row["status"],
                }
                for row in statuses
            ] if "orders" in roles else [],
        },
    }
    return render(request, "store/admin_dashboard.html", context)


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
def manage_settings(request):
    settings_obj = StoreSettings.current()
    form = StoreSettingsForm(
        request.POST or None,
        request.FILES or None,
        instance=settings_obj,
    )
    if request.method == "POST" and form.is_valid():
        whatsapp = re.sub(r"\D", "", form.cleaned_data["whatsapp"])
        if whatsapp and not 8 <= len(whatsapp) <= 15:
            form.add_error("whatsapp", "Incluye el código de país y entre 8 y 15 dígitos.")
        else:
            saved_settings = form.save(commit=False)
            saved_settings.whatsapp = whatsapp
            saved_settings.save()
            messages.success(request, "Configuración guardada.")
            return redirect("store_admin:settings")
    return render(request, "store/form_page.html", {
        "form": form,
        "title": "Ajustes de la tienda",
        "back_url": "store_admin:dashboard",
        "wide_fields": {
            "hero_title",
            "hero_text",
            "hero_image",
            "about",
            "terms",
            "warranty_policy",
        },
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
        managed_groups = list(groups.values())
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
    ).prefetch_related("groups", "user_permissions").order_by("username")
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
@require_GET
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
            customer_matches = customer_groups().filter(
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
                    "detail": review.product.name if review.product_id else "Reseña general",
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


def _notifications_redirect_url(request):
    params = {}
    for key in ("estado", "categoria", "page"):
        value = (request.POST.get(key) or request.GET.get(key) or "").strip()
        if value:
            params[key] = value
    base_url = reverse("store_admin:notifications")
    if params:
        return f"{base_url}?{urlencode(params)}"
    return base_url


def _wants_json_response(request):
    accept = request.headers.get("Accept") or ""
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in accept
    )


@admin_roles_required(*ADMIN_ROLES)
@require_GET
def admin_notifications(request):
    reads = AdminNotificationRead.objects.filter(
        notification_id=OuterRef("pk"), user=request.user
    )
    base_notifications = visible_admin_notifications(request).annotate(
        is_read=Exists(reads)
    )
    unread_count = base_notifications.filter(is_read=False).count()

    status_filter = (request.GET.get("estado") or "all").strip().lower()
    if status_filter not in ("all", "unread"):
        status_filter = "all"
    category_filter = (request.GET.get("categoria") or "").strip().lower()
    if category_filter not in AdminNotification.Category.values:
        category_filter = ""

    notifications = base_notifications
    if status_filter == "unread":
        notifications = notifications.filter(is_read=False)
    if category_filter:
        notifications = notifications.filter(category=category_filter)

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
        "status_filter": status_filter,
        "category_filter": category_filter,
        "category_choices": AdminNotification.Category.choices,
        "filtered_count": page_obj.paginator.count,
    })


@admin_roles_required(*ADMIN_ROLES)
@require_POST
def mark_admin_notification_read(request, pk):
    notification = get_object_or_404(visible_admin_notifications(request), pk=pk)
    AdminNotificationRead.objects.get_or_create(
        notification=notification, user=request.user
    )
    if _wants_json_response(request):
        unread_count = (
            visible_admin_notifications(request)
            .exclude(read_records__user=request.user)
            .count()
        )
        return JsonResponse({"ok": True, "unread_count": unread_count})
    return redirect(_notifications_redirect_url(request))


@admin_roles_required(*ADMIN_ROLES)
@require_POST
def mark_all_admin_notifications_read(request):
    unread = visible_admin_notifications(request).exclude(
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
    if _wants_json_response(request):
        return JsonResponse({"ok": True, "unread_count": 0})
    return redirect(_notifications_redirect_url(request))


@admin_roles_required("orders", "inventory")
@require_GET
def manage_reports(request):
    start, end, period, errors = dashboard_period(request)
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
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        export_rows = [
            [generated_at] + [csv_value(value) if isinstance(value, str) else value for value in row]
            for row in rows
        ]
        return csv_export_response(
            f"senkaimon-reporte-{report_key}.csv",
            ["Generado el"] + headers,
            export_rows,
        )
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


@superuser_required
def manage_customer_tiers(request):
    ensure_default_tiers()
    selected_profile = None
    requested_profile_id = request.GET.get("perfil", "")
    if requested_profile_id.isdigit():
        selected_profile = CustomerProfile.objects.select_related(
            "user", "tier"
        ).filter(pk=int(requested_profile_id)).first()

    assign_initial = {}
    if selected_profile:
        assign_initial = {
            "profile": selected_profile.pk,
            "tier": selected_profile.tier_id,
            "manual_override": True,
        }
    assign_form = CustomerTierAssignmentForm(initial=assign_initial)
    editing_tier_id = None
    editing_tier_form = None

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "update_tier":
            tier = get_object_or_404(LoyaltyTier, pk=request.POST.get("tier_id"))
            tier_form = LoyaltyTierForm(request.POST, instance=tier)
            if tier_form.is_valid():
                tier_form.save()
                messages.success(request, f"Nivel «{tier.name}» actualizado correctamente.")
                return redirect("store_admin:tiers")
            editing_tier_id = tier.pk
            editing_tier_form = tier_form
        elif action == "assign_tier":
            assign_form = CustomerTierAssignmentForm(request.POST)
            if assign_form.is_valid():
                profile = assign_form.cleaned_data["profile"]
                tier = assign_form.cleaned_data["tier"]
                manual_override = assign_form.cleaned_data["manual_override"]
                reason = assign_form.cleaned_data["reason"]
                try:
                    updated = assign_customer_tier(
                        profile_id=profile.pk,
                        tier_id=tier.pk if tier else None,
                        manual_override=manual_override,
                        reason=reason,
                        actor=request.user,
                    )
                    messages.success(
                        request,
                        f"Nivel actualizado para {updated.user.get_username()}: "
                        f"{updated.tier.name if updated.tier_id else 'Sin nivel'}.",
                    )
                    return redirect("store_admin:tiers")
                except ValidationError as exc:
                    for error in exc.messages:
                        assign_form.add_error(None, error)

    tiers = list(LoyaltyTier.objects.annotate(customer_count=Count("customers")).order_by("rank"))
    tier_rows = [
        {
            "tier": tier,
            "form": editing_tier_form if editing_tier_id == tier.pk else LoyaltyTierForm(instance=tier),
        }
        for tier in tiers
    ]

    search = request.GET.get("q", "").strip()[:100]
    profiles_qs = CustomerProfile.objects.select_related("user", "tier").order_by(
        "-lifetime_spent", "-completed_orders_count", "user__username"
    )
    if search:
        profiles_qs = profiles_qs.filter(
            Q(user__username__icontains=search)
            | Q(user__first_name__icontains=search)
            | Q(user__email__icontains=search)
            | Q(phone__icontains=search)
        )
    page_obj = Paginator(profiles_qs, 25).get_page(request.GET.get("page"))
    audit_events = TierAuditEvent.objects.select_related(
        "profile__user", "actor"
    ).order_by("-created_at")[:20]

    return render(request, "store/manage_tiers.html", {
        "tier_rows": tier_rows,
        "assign_form": assign_form,
        "profiles": page_obj.object_list,
        "page_obj": page_obj,
        "profile_count": page_obj.paginator.count,
        "audit_events": audit_events,
        "search": search,
        "selected_profile": selected_profile,
    })


@superuser_required
def manage_coupons(request):
    now = timezone.now()
    create_form = AdminRewardCouponForm(request.POST if request.method == "POST" and request.POST.get("action") == "create" else None)

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        if action == "create":
            if create_form.is_valid():
                coupon = create_form.save(commit=False)
                days = create_form.cleaned_data.get("expires_days") or 60
                coupon.expires_at = now + timedelta(days=days)
                coupon.save()
                create_customer_notification(
                    user=coupon.user,
                    event_key=f"admin-coupon:{coupon.pk}",
                    category=CustomerNotification.Category.REWARDS,
                    level=CustomerNotification.Level.SUCCESS,
                    title=f"Cupón {coupon.code} otorgado",
                    message=f"Recibiste un cupón de ${coupon.discount_amount} OFF válido en compras desde ${coupon.min_order_total}.",
                    target_url="/perfil/recompensas/",
                )
                messages.success(request, f"Cupón {coupon.code} emitido para {coupon.user.get_username()}.")
                return redirect("store_admin:coupons")
            messages.error(request, "Revisa los campos del cupón.")
        elif action == "expire":
            coupon = get_object_or_404(RewardCoupon, pk=request.POST.get("coupon_id"))
            if coupon.is_used:
                messages.warning(request, "Este cupón ya fue utilizado en un pedido.")
            else:
                coupon.expires_at = now - timedelta(seconds=1)
                coupon.save(update_fields=("expires_at",))
                messages.success(request, f"Cupón {coupon.code} marcado como expirado.")
            return redirect("store_admin:coupons")
        elif action == "delete":
            coupon = get_object_or_404(RewardCoupon, pk=request.POST.get("coupon_id"))
            if coupon.is_used:
                messages.error(request, "No se puede eliminar un cupón ya canjeado en un pedido.")
            else:
                code = coupon.code
                coupon.delete()
                messages.success(request, f"Cupón {code} eliminado.")
            return redirect("store_admin:coupons")

    state = (request.GET.get("estado") or "all").strip().lower()
    search = request.GET.get("q", "").strip()[:100]
    base_qs = RewardCoupon.objects.select_related("user", "used_order").order_by("-created_at")
    active_q = Q(is_used=False) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    expired_q = Q(is_used=False, expires_at__lte=now)

    counts = {
        "total": base_qs.count(),
        "active": base_qs.filter(active_q).count(),
        "used": base_qs.filter(is_used=True).count(),
        "expired": base_qs.filter(expired_q).count(),
    }

    qs = base_qs
    if state == "active":
        qs = qs.filter(active_q)
    elif state == "used":
        qs = qs.filter(is_used=True)
    elif state == "expired":
        qs = qs.filter(expired_q)
    else:
        state = "all"

    if search:
        qs = qs.filter(
            Q(code__icontains=search)
            | Q(user__username__icontains=search)
            | Q(user__email__icontains=search)
        )

    page_obj = Paginator(qs, 25).get_page(request.GET.get("page"))
    for item in page_obj.object_list:
        item.is_expired_flag = (not item.is_used) and bool(item.expires_at and item.expires_at <= now)

    filter_params = {}
    if state != "all":
        filter_params["estado"] = state
    if search:
        filter_params["q"] = search

    return render(request, "store/manage_coupons.html", {
        "coupons": page_obj.object_list,
        "page_obj": page_obj,
        "counts": counts,
        "selected_state": state,
        "search": search,
        "create_form": create_form,
        "filter_query": urlencode(filter_params),
    })
