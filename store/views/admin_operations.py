from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from ..forms import (
    InventoryMovementForm,
    OrderInternalNoteForm,
    OrderReturnForm,
    OrderStatusUpdateForm,
    ReviewVerificationForm,
)
from ..models import (
    Category,
    Department,
    InventoryMovement,
    Order,
    OrderLineItem,
    Product,
    Review,
)
from ..services import (
    ORDER_TRANSITIONS,
    add_order_internal_note,
    change_order_status,
    change_review_status,
    fulfill_topup_order,
    delete_review as delete_review_record,
    record_inventory_movement,
    record_order_return,
    verify_review_purchase,
)
from .helpers import (
    admin_roles_required,
    csv_export_response,
    csv_value,
    customer_groups,
    customer_identity_expression,
    flatten_form_errors,
    query_without,
    stock_filter_q,
)


@admin_roles_required("orders")
@require_GET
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
        orders.prefetch_related("lines"), 25
    ).get_page(request.GET.get("page"))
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
        "export_query": query_without(request, "page", "export"),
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


def _export_orders_csv(orders):
    generated_at = timezone.localtime().isoformat(timespec="seconds")
    rows = []
    for order in orders.prefetch_related("lines"):
        for line in order.lines.all():
            rows.append([
                generated_at, csv_value(order.reference), order.created_at.isoformat(),
                order.get_status_display(), csv_value(order.customer),
                csv_value(order.national_id),
                csv_value(order.contact_phone), csv_value(order.contact_email),
                csv_value(order.get_shipping_carrier_display() if order.shipping_carrier else ""),
                csv_value(order.shipping_agency),
                csv_value(line.product_name), csv_value(line.sku), line.quantity,
                line.unit_price, line.discount_per_unit, line.subtotal,
                order.total, csv_value(order.notes),
            ])
    return csv_export_response(
        "senkaimon-pedidos.csv",
        (
            "Generado el", "Pedido", "Fecha", "Estado", "Cliente", "Cédula", "Teléfono", "Correo",
            "Empresa envío", "Agencia envío",
            "Producto", "SKU", "Cantidad", "Precio original unitario",
            "Descuento unitario", "Subtotal línea", "Total pedido", "Observaciones cliente",
        ),
        rows,
    )


@admin_roles_required("orders")
@require_GET
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related(
            "user", "user__customer_profile__tier",
        ).prefetch_related(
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
        messages.error(request, flatten_form_errors(form))
    return redirect("store_admin:order_detail", pk=order.pk)


@admin_roles_required("orders")
@require_POST
def retry_topup_fulfillment(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.status != Order.Status.PAID:
        messages.error(request, "Solo se pueden despachar recargas de pedidos en estado Pagado.")
        return redirect("store_admin:order_detail", pk=order.pk)
    if order.fulfillment_status == Order.FulfillmentStatus.DELIVERED or order.provider_tx_id:
        messages.info(request, "Esta recarga ya fue acreditada anteriormente.")
        return redirect("store_admin:order_detail", pk=order.pk)
    if order.fulfillment_status != Order.FulfillmentStatus.FAILED:
        messages.warning(request, "El pedido no está en estado FAILED para reintentar.")
        return redirect("store_admin:order_detail", pk=order.pk)

    updated = fulfill_topup_order(order_id=order.pk, actor=request.user, force_retry=True)
    if updated.fulfillment_status == Order.FulfillmentStatus.DELIVERED:
        messages.success(request, f"Recarga reintentada y acreditada (TX: {updated.provider_tx_id}).")
    elif updated.fulfillment_status == Order.FulfillmentStatus.MANUAL:
        messages.info(request, "El proveedor indicó despacho manual para este pedido.")
    else:
        messages.error(request, "El reintento volvió a fallar; revisa el log del proveedor.")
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
        messages.error(request, flatten_form_errors(form))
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
        messages.error(request, flatten_form_errors(form))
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
    if state:
        state_q = stock_filter_q(state) if state in ("no_control", "out", "low", "available", "on_order") else None
        if state_q is not None:
            products = products.filter(state_q)
    page_obj = Paginator(products.order_by("department__position", "category__name", "name"), 25).get_page(
        request.GET.get("page")
    )
    counts = Product.objects.aggregate(
        out=Count("pk", filter=stock_filter_q("out")),
        low=Count("pk", filter=stock_filter_q("low")),
        available=Count("pk", filter=stock_filter_q("available")),
        on_order=Count("pk", filter=stock_filter_q("on_order")),
        no_control=Count("pk", filter=stock_filter_q("no_control")),
    )
    categories = Category.objects.filter(
        products__isnull=False
    ).distinct().select_related("department")
    if request.GET.get("export") == "csv":
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        rows = [
            [
                generated_at, csv_value(product.sku), csv_value(product.name),
                csv_value(product.department.name), csv_value(product.category.name),
                product.get_inventory_mode_display(), product.stock_quantity,
                product.stock_minimum, product.stock_maximum or "",
                csv_value(product.inventory_state),
            ]
            for product in products.order_by("department__position", "category__name", "name")
        ]
        return csv_export_response(
            "senkaimon-inventario.csv",
            (
                "Generado el", "SKU", "Producto", "Departamento", "Categoría", "Tipo",
                "Existencias", "Stock mínimo", "Stock máximo", "Estado",
            ),
            rows,
        )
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
        "export_query": query_without(request, "page", "export"),
    })


@admin_roles_required("inventory")
@require_GET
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
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        rows = [
            [
                generated_at, movement.created_at.isoformat(), csv_value(movement.product.sku),
                csv_value(movement.product.name), movement.get_movement_type_display(),
                movement.quantity, movement.previous_quantity, movement.new_quantity,
                "Sí" if movement.restocked else "No",
                csv_value(movement.order.reference if movement.order_id else ""),
                csv_value(movement.actor.get_username() if movement.actor_id else ""),
                csv_value(movement.reason),
            ]
            for movement in movements
        ]
        return csv_export_response(
            "senkaimon-movimientos.csv",
            (
                "Generado el", "Fecha", "SKU", "Producto", "Tipo", "Cantidad",
                "Existencias anteriores", "Existencias posteriores",
                "Reincorporado", "Pedido", "Responsable", "Motivo",
            ),
            rows,
        )
    page_obj = Paginator(movements, 50).get_page(request.GET.get("page"))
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
        "export_query": query_without(request, "page", "export"),
    })


@admin_roles_required("reviews")
@require_GET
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
    return render(request, "store/manage_reviews.html", {
        "reviews": page_obj.object_list,
        "page_obj": page_obj,
        "products": Product.objects.filter(reviews__isnull=False).distinct().order_by("name"),
        "selected_status": status,
        "selected_rating": rating,
        "selected_product": int(product_id) if product_id.isdigit() else "",
        "search": search,
        "filter_query": query_without(request, "page"),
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


@admin_roles_required("orders")
@require_GET
def manage_customers(request):
    customers = customer_groups()
    search = request.GET.get("q", "").strip()[:100]
    if search:
        customers = customers.filter(
            Q(name__icontains=search) | Q(email__icontains=search)
            | Q(phone__icontains=search)
        )
    if request.GET.get("export") == "csv":
        generated_at = timezone.localtime().isoformat(timespec="seconds")
        rows = [
            [
                generated_at,
                csv_value(customer["name"]),
                csv_value(customer["email"]),
                csv_value(customer["phone"]),
                customer["order_count"],
                customer["confirmed_total"] or Decimal("0"),
                customer["latest_order"].isoformat(),
            ]
            for customer in customers.order_by("-latest_order", "name")
        ]
        return csv_export_response(
            "senkaimon-clientes.csv",
            (
                "Generado el", "Cliente", "Correo", "Teléfono", "Pedidos",
                "Ventas confirmadas", "Último pedido",
            ),
            rows,
        )
    page_obj = Paginator(
        customers.order_by("-latest_order", "name"), 25
    ).get_page(request.GET.get("page"))
    return render(request, "store/manage_customers.html", {
        "customers": page_obj.object_list,
        "page_obj": page_obj,
        "search": search,
        "filter_query": query_without(request, "page"),
        "customer_count": page_obj.paginator.count,
    })


@admin_roles_required("orders")
@require_GET
def customer_detail(request, order_id):
    anchor = get_object_or_404(Order, pk=order_id)
    identity = Order.objects.annotate(
        identity_key=customer_identity_expression()
    ).filter(pk=anchor.pk).values_list("identity_key", flat=True).first()
    if not identity:
        raise Http404("Este pedido no tiene un dato de contacto para identificar al cliente.")
    customers = list(
        customer_groups().filter(identity_key=identity).order_by()[:1]
    )
    if not customers:
        raise Http404("No se encontró el cliente asociado a este pedido.")
    customer = customers[0]
    orders = Order.objects.annotate(
        identity_key=customer_identity_expression()
    ).filter(identity_key=identity).order_by("-created_at")
    page_obj = Paginator(orders, 25).get_page(request.GET.get("page"))
    return render(request, "store/customer_detail.html", {
        "customer": customer,
        "orders": page_obj.object_list,
        "page_obj": page_obj,
        "filter_query": "",
    })
