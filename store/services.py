import uuid
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from .models import (
    AdminNotification,
    CustomerNotification,
    CustomerProfile,
    InventoryMovement,
    LoyaltyTier,
    Order,
    OrderInternalNote,
    OrderLineItem,
    OrderStatusHistory,
    PointsTransaction,
    Product,
    RechargePackage,
    Review,
    ReviewModerationEvent,
    RewardCoupon,
    StoreSettings,
    TierAuditEvent,
)
from .topup_providers import get_provider


ORDER_TRANSITIONS = {
    Order.Status.PENDING_CONTACT: {
        Order.Status.UNDER_REVIEW,
        Order.Status.WAITING_CONFIRMATION,
        Order.Status.PAID,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.UNDER_REVIEW: {
        Order.Status.PENDING_CONTACT,
        Order.Status.WAITING_CONFIRMATION,
        Order.Status.PAID,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.WAITING_CONFIRMATION: {
        Order.Status.UNDER_REVIEW,
        Order.Status.PAID,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.PAID: {
        Order.Status.CONFIRMED,
        Order.Status.PREPARING,
        Order.Status.IN_PROCESS,
        Order.Status.COMPLETED,
        Order.Status.CANCELLED,
    },
    Order.Status.CONFIRMED: {
        Order.Status.PAID,
        Order.Status.PREPARING,
        Order.Status.IN_PROCESS,
        Order.Status.COMPLETED,
        Order.Status.CANCELLED,
    },
    Order.Status.PREPARING: {
        Order.Status.IN_PROCESS,
        Order.Status.COMPLETED,
        Order.Status.CANCELLED,
    },
    Order.Status.IN_PROCESS: {
        Order.Status.COMPLETED,
        Order.Status.CANCELLED,
    },
    Order.Status.COMPLETED: set(),
    Order.Status.CANCELLED: set(),
}

QUALIFIED_TIER_STATUSES = (
    Order.Status.PAID,
    Order.Status.CONFIRMED,
    Order.Status.PREPARING,
    Order.Status.IN_PROCESS,
    Order.Status.COMPLETED,
)


def _lock_if_supported(queryset):
    if connection.features.has_select_for_update:
        if connection.features.has_select_for_update_of:
            return queryset.select_for_update(of=("self",))
        return queryset.select_for_update()
    return queryset


def lock_queryset_if_supported(queryset):
    return _lock_if_supported(queryset)


def create_admin_notification(*, event_key, category, level, title, message, target_url):
    notification, _ = AdminNotification.objects.get_or_create(
        event_key=event_key,
        defaults={
            "category": category,
            "level": level,
            "title": title,
            "message": message,
            "target_url": target_url,
        },
    )
    return notification


def create_customer_notification(
    *,
    user,
    event_key="",
    category=CustomerNotification.Category.ORDER,
    level=CustomerNotification.Level.INFO,
    title,
    message,
    target_url="",
):
    if user is None or not getattr(user, "is_authenticated", True):
        return None
    payload = {
        "category": category,
        "level": level,
        "title": str(title or "")[:120],
        "message": str(message or "")[:240],
        "target_url": str(target_url or "")[:240],
    }
    clean_key = str(event_key or "").strip()[:140]
    if clean_key:
        notification, _ = CustomerNotification.objects.get_or_create(
            user=user,
            event_key=clean_key,
            defaults=payload,
        )
        return notification
    return CustomerNotification.objects.create(user=user, event_key="", **payload)


def record_inventory_movement(
    *,
    product_id,
    movement_type,
    quantity,
    actor,
    reason,
    order=None,
    order_line=None,
    direction="",
    restocked=True,
):
    if isinstance(quantity, bool):
        raise ValidationError({"quantity": "La cantidad debe ser un entero positivo."})
    try:
        numeric_quantity = Decimal(str(quantity))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"quantity": "La cantidad debe ser un entero positivo."}) from None
    if (
        not numeric_quantity.is_finite()
        or numeric_quantity <= 0
        or numeric_quantity != numeric_quantity.to_integral_value()
    ):
        raise ValidationError({"quantity": "La cantidad debe ser un entero positivo."})
    quantity = int(numeric_quantity)
    if not isinstance(restocked, bool):
        raise ValidationError({"restocked": "Indica si el artículo vuelve al inventario."})
    reason = str(reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Indica el motivo del movimiento."})
    if len(reason) > 400:
        raise ValidationError({"reason": "El motivo no puede superar 400 caracteres."})

    with transaction.atomic():
        queryset = Product.objects.select_related("availability_status")
        product = _lock_if_supported(queryset).get(pk=product_id)
        if product.inventory_mode == Product.InventoryMode.NONE:
            raise ValidationError({"product": "Este producto no tiene control de inventario activado."})
        if movement_type not in InventoryMovement.MovementType.values:
            raise ValidationError({"movement_type": "El tipo de movimiento no es válido."})
        if movement_type != InventoryMovement.MovementType.RETURN and not restocked:
            raise ValidationError({"restocked": "Esta opción solo aplica a devoluciones."})

        if movement_type in (
            InventoryMovement.MovementType.ENTRY,
            InventoryMovement.MovementType.ADJUSTMENT_IN,
        ):
            delta = quantity
        elif movement_type in (
            InventoryMovement.MovementType.EXIT,
            InventoryMovement.MovementType.ADJUSTMENT_OUT,
        ):
            delta = -quantity
        elif movement_type == InventoryMovement.MovementType.RETURN:
            delta = quantity if restocked else 0
        elif movement_type == InventoryMovement.MovementType.CORRECTION:
            if direction not in InventoryMovement.Direction.values:
                raise ValidationError({"direction": "Indica si la corrección es entrada o salida."})
            delta = quantity if direction == InventoryMovement.Direction.IN else -quantity
        else:
            raise ValidationError({"movement_type": "El tipo de movimiento no es válido."})

        if movement_type != InventoryMovement.MovementType.CORRECTION and direction:
            raise ValidationError({"direction": "La dirección solo se configura para correcciones."})
        if movement_type in (
            InventoryMovement.MovementType.EXIT,
            InventoryMovement.MovementType.ADJUSTMENT_OUT,
            InventoryMovement.MovementType.CORRECTION,
        ) and product.stock_quantity + delta < 0:
            raise ValidationError({"quantity": "No hay existencias suficientes para esta salida."})
        if (
            movement_type == InventoryMovement.MovementType.RETURN
            and (order is None or order.status != Order.Status.CANCELLED or not order.inventory_deducted)
        ):
            raise ValidationError({
                "order": "Solo se aceptan devoluciones de pedidos cancelados que descontaron inventario."
            })
        if movement_type == InventoryMovement.MovementType.RETURN:
            if (
                order is None or order_line is None
                or order_line.order_id != order.pk
                or order_line.product_id != product.pk
            ):
                raise ValidationError({"order": "El producto no pertenece a este pedido."})
            deducted_movement = order.inventory_movements.filter(
                product=product,
                movement_type=InventoryMovement.MovementType.EXIT,
            ).first()
            if deducted_movement is None:
                raise ValidationError({
                    "order": "No hay una salida de inventario de este producto que pueda devolverse."
                })
            returned_line_qty = (
                order.inventory_movements.filter(
                    order_line=order_line,
                    movement_type=InventoryMovement.MovementType.RETURN,
                ).aggregate(total=Sum("quantity"))["total"]
                or 0
            )
            returned_product_qty = (
                order.inventory_movements.filter(
                    product=product,
                    movement_type=InventoryMovement.MovementType.RETURN,
                ).aggregate(total=Sum("quantity"))["total"]
                or 0
            )
            if (
                quantity + returned_line_qty > order_line.quantity
                or quantity + returned_product_qty > deducted_movement.quantity
            ):
                raise ValidationError({"quantity": "La devolución supera la cantidad registrada en el pedido."})
        elif order is not None and movement_type != InventoryMovement.MovementType.EXIT:
            raise ValidationError({"order": "Solo las salidas de pedido y las devoluciones se relacionan con pedidos."})
        if movement_type == InventoryMovement.MovementType.EXIT and order is not None:
            if order.inventory_movements.filter(
                product=product, movement_type=InventoryMovement.MovementType.EXIT
            ).exists():
                raise ValidationError({"order": "Este pedido ya descontó el inventario de ese producto."})

        previous_quantity = product.stock_quantity
        new_quantity = previous_quantity + delta
        if (
            product.stock_maximum is not None
            and new_quantity > product.stock_maximum
        ):
            raise ValidationError({"quantity": "El movimiento supera el stock máximo configurado."})

        if delta:
            product.stock_quantity = new_quantity
            product.stock_updated_at = timezone.now()
            product.save(update_fields=("stock_quantity", "stock_updated_at"))
        movement = InventoryMovement(
            product=product,
            order=order,
            order_line=order_line,
            movement_type=movement_type,
            direction=direction,
            quantity=quantity,
            previous_quantity=previous_quantity,
            new_quantity=new_quantity,
            restocked=restocked,
            reason=reason,
            actor=actor,
        )
        movement.save()
        if new_quantity == 0 and previous_quantity > 0:
            create_admin_notification(
                event_key=f"inventory-out:{movement.pk}",
                category=AdminNotification.Category.INVENTORY,
                level=AdminNotification.Level.WARNING,
                title="Producto agotado",
                message=f"{product.name} quedó sin existencias.",
                target_url="/admin/inventario/",
            )
        elif (
            previous_quantity > product.stock_minimum
            and 0 < new_quantity <= product.stock_minimum
        ):
            create_admin_notification(
                event_key=f"inventory-low:{movement.pk}",
                category=AdminNotification.Category.INVENTORY,
                level=AdminNotification.Level.WARNING,
                title="Stock bajo",
                message=f"{product.name} alcanzó su mínimo de existencias.",
                target_url="/admin/inventario/?estado=low",
            )
        return movement


def change_order_status(*, order_id, new_status, actor, note=""):
    if new_status not in Order.Status.values:
        raise ValidationError({"status": "El estado seleccionado no es válido."})
    note = str(note or "").strip()
    if len(note) > 400:
        raise ValidationError({"note": "La observación no puede superar 400 caracteres."})
    with transaction.atomic():
        queryset = Order.objects.all()
        order = _lock_if_supported(queryset).get(pk=order_id)
        if new_status == order.status:
            return order
        if new_status not in ORDER_TRANSITIONS.get(order.status, set()):
            raise ValidationError({"status": "Ese cambio de estado no está permitido."})

        if new_status in QUALIFIED_TIER_STATUSES and not order.inventory_deducted:
            quantities = defaultdict(int)
            products = {}
            for line in order.lines.select_related(
                "product", "product__availability_status"
            ).order_by("product_id", "pk"):
                product = line.product
                if (
                    product is None
                    or product.inventory_mode == Product.InventoryMode.NONE
                    or product.availability_status.code == "on_order"
                ):
                    continue
                quantities[product.pk] += line.quantity
                products[product.pk] = product
            for product_id, quantity in sorted(quantities.items()):
                product = _lock_if_supported(
                    Product.objects.select_related("availability_status")
                ).get(pk=product_id)
                if product.stock_quantity < quantity:
                    raise ValidationError({
                        "status": f"No hay existencias suficientes de {product.name} para procesar el pedido."
                    })
                record_inventory_movement(
                    product_id=product.pk,
                    movement_type=InventoryMovement.MovementType.EXIT,
                    quantity=quantity,
                    actor=actor,
                    reason=f"Descuento automático por pedido {order.reference} ({new_status}).",
                    order=order,
                )
            order.inventory_deducted = True

        previous_status = order.status
        order.status = new_status
        order.save(update_fields=("status", "inventory_deducted", "updated_at"))
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=previous_status,
            new_status=new_status,
            actor=actor,
            note=note,
        )
        if new_status == Order.Status.CANCELLED:
            now = timezone.now()
            restored_coupon = False
            for coupon in _lock_if_supported(
                RewardCoupon.objects.filter(used_order=order, is_used=True)
            ):
                if coupon.expires_at is None or coupon.expires_at > now:
                    coupon.is_used = False
                    coupon.used_at = None
                    coupon.used_order = None
                    coupon.save(update_fields=("is_used", "used_at", "used_order"))
                    restored_coupon = True
            if order.user_id and order.points_awarded:
                reverse_order_senkai_points(order_id=order.pk)
                order.points_awarded = False
            create_admin_notification(
                event_key=f"order-cancelled:{order.pk}:{order.updated_at.isoformat()}",
                category=AdminNotification.Category.ORDER,
                level=AdminNotification.Level.WARNING,
                title="Pedido cancelado",
                message=f"El pedido {order.reference} fue cancelado.",
                target_url=f"/admin/pedidos/{order.pk}/",
            )
            if order.user_id:
                cancel_msg = (
                    f"Tu pedido {order.reference} fue cancelado y tu cupón vigente fue restaurado."
                    if restored_coupon
                    else f"Tu pedido {order.reference} fue cancelado."
                )
                create_customer_notification(
                    user=order.user,
                    event_key=f"order-status:{order.pk}:{new_status}:{history.pk}",
                    category=CustomerNotification.Category.ORDER,
                    level=CustomerNotification.Level.WARNING,
                    title=f"Pedido {order.reference} cancelado",
                    message=cancel_msg,
                    target_url="/perfil/ordenes/",
                )
        elif order.user_id:
            status_level = (
                CustomerNotification.Level.SUCCESS
                if new_status in (Order.Status.PAID, Order.Status.COMPLETED)
                else CustomerNotification.Level.INFO
            )
            create_customer_notification(
                user=order.user,
                event_key=f"order-status:{order.pk}:{new_status}:{history.pk}",
                category=CustomerNotification.Category.ORDER,
                level=status_level,
                title=f"Pedido {order.reference}: {order.get_status_display()}",
                message=f"Tu pedido {order.reference} pasó a estado {order.get_status_display()}.",
                target_url="/perfil/ordenes/",
            )
        if order.user_id and (
            new_status in QUALIFIED_TIER_STATUSES or previous_status in QUALIFIED_TIER_STATUSES
        ):
            sync_customer_tier(
                order.user,
                actor=actor,
                reason=f"Actualización tras pedido {order.reference} ({order.get_status_display()}).",
            )
    if new_status == Order.Status.PAID:
        fulfill_topup_order(order_id=order.pk, actor=actor)
    if new_status in QUALIFIED_TIER_STATUSES:
        award_order_senkai_points(order_id=order.pk)
    return Order.objects.get(pk=order.pk)


def fulfill_topup_order(*, order_id, actor=None, force_retry=False):
    """Idempotent automated Direct Top-Up dispatch protected by transaction.atomic + select_for_update."""
    with transaction.atomic():
        order = _lock_if_supported(Order.objects.all()).get(pk=order_id)
        if order.status != Order.Status.PAID:
            return order
        if order.fulfillment_status == Order.FulfillmentStatus.DELIVERED or order.provider_tx_id:
            return order
        if order.fulfillment_status == Order.FulfillmentStatus.PROCESSING and not force_retry:
            return order

        recharge_lines = list(
            order.lines.select_related("product", "product__recharge_package", "product__recharge_package__game")
            .filter(product__recharge_package__isnull=False)
            .order_by("pk")
        )
        if not recharge_lines:
            return order

        order.fulfillment_status = Order.FulfillmentStatus.PROCESSING
        order.save(update_fields=("fulfillment_status", "updated_at"))

        logs = list(order.fulfillment_response.get("attempts", [])) if isinstance(order.fulfillment_response, dict) else []
        all_delivered = True
        any_failed = False
        any_manual = False
        tx_ids = []

        for line in recharge_lines:
            package: RechargePackage = line.product.recharge_package
            provider = get_provider(package.provider_code or None)
            try:
                res = provider.fulfill_order(order, line, package)
            except Exception as exc:
                any_failed = True
                all_delivered = False
                logs.append({
                    "at": timezone.now().isoformat(),
                    "provider": provider.code,
                    "sku": package.provider_sku,
                    "status": "FAILED",
                    "message": str(exc),
                })
                continue

            logs.append({
                "at": timezone.now().isoformat(),
                "provider": provider.code,
                "sku": package.provider_sku,
                "status": res.status,
                "provider_tx_id": res.provider_tx_id,
                "message": res.message,
                "raw": res.raw,
            })
            if res.provider_tx_id:
                tx_ids.append(res.provider_tx_id)
            if res.status == Order.FulfillmentStatus.DELIVERED:
                continue
            if res.status == Order.FulfillmentStatus.MANUAL:
                all_delivered = False
                any_manual = True
            else:
                all_delivered = False
                any_failed = True

        if all_delivered and tx_ids:
            order.fulfillment_status = Order.FulfillmentStatus.DELIVERED
            order.provider_tx_id = ", ".join(tx_ids)[:120]
        elif any_failed:
            order.fulfillment_status = Order.FulfillmentStatus.FAILED
        elif any_manual:
            order.fulfillment_status = Order.FulfillmentStatus.MANUAL
        else:
            order.fulfillment_status = Order.FulfillmentStatus.FAILED

        order.fulfillment_response = {"attempts": logs}
        order.save(
            update_fields=(
                "fulfillment_status",
                "provider_tx_id",
                "fulfillment_response",
                "updated_at",
            )
        )
        OrderStatusHistory.objects.create(
            order=order,
            previous_status=order.status,
            new_status=order.status,
            actor=actor,
            note=f"Despacho automático de recarga: {order.get_fulfillment_status_display()}"
            + (f" (TX: {order.provider_tx_id})" if order.provider_tx_id else ""),
        )
        if order.fulfillment_status == Order.FulfillmentStatus.DELIVERED and order.user_id:
            create_customer_notification(
                user=order.user,
                event_key=f"topup-delivered:{order.pk}:{len(logs)}",
                category=CustomerNotification.Category.TOPUP,
                level=CustomerNotification.Level.SUCCESS,
                title=f"Recarga entregada ({order.reference})",
                message=f"Tu recarga del pedido {order.reference} se acreditó correctamente.",
                target_url="/perfil/ordenes/",
            )
        elif order.fulfillment_status == Order.FulfillmentStatus.FAILED:
            create_admin_notification(
                event_key=f"topup-failed:{order.pk}:{len(logs)}",
                category=AdminNotification.Category.ORDER,
                level=AdminNotification.Level.WARNING,
                title="Fallo en despacho de recarga",
                message=f"La recarga del pedido {order.reference} quedó en FAILED y requiere reintento.",
                target_url=f"/admin/pedidos/{order.pk}/",
            )
            if order.user_id:
                create_customer_notification(
                    user=order.user,
                    event_key=f"topup-failed:{order.pk}:{len(logs)}",
                    category=CustomerNotification.Category.TOPUP,
                    level=CustomerNotification.Level.WARNING,
                    title=f"Recarga en verificación ({order.reference})",
                    message=f"El despacho de tu recarga {order.reference} requiere revisión manual; te avisaremos pronto.",
                    target_url="/perfil/ordenes/",
                )
        return order


def add_order_internal_note(*, order, author, body):
    body = str(body or "").strip()
    if not body:
        raise ValidationError({"body": "Escribe una observación interna."})
    if len(body) > 1000:
        raise ValidationError({"body": "La observación no puede superar 1.000 caracteres."})
    return OrderInternalNote.objects.create(order=order, author=author, body=body)


def record_order_return(*, order_id, line_id, quantity, actor, reason, restocked):
    with transaction.atomic():
        queryset = Order.objects.all()
        order = _lock_if_supported(queryset).get(pk=order_id)
        if order.status != Order.Status.CANCELLED or not order.inventory_deducted:
            raise ValidationError(
                "Solo se registran devoluciones de pedidos cancelados con inventario descontado."
            )
        line = order.lines.select_related("product").filter(pk=line_id).first()
        if line is None or line.product_id is None:
            raise ValidationError("El artículo no está vinculado a un producto inventariable.")
        return record_inventory_movement(
            product_id=line.product_id,
            movement_type=InventoryMovement.MovementType.RETURN,
            quantity=quantity,
            actor=actor,
            reason=reason,
            order=order,
            order_line=line,
            restocked=restocked,
        )


def change_review_status(*, review_id, new_status, moderator, note=""):
    if new_status not in Review.Status.values:
        raise ValidationError({"status": "El estado de moderación no es válido."})
    note = str(note or "").strip()
    if len(note) > 250:
        raise ValidationError({"note": "La nota no puede superar 250 caracteres."})
    with transaction.atomic():
        review = _lock_if_supported(Review.objects.all()).get(pk=review_id)
        if review.status == new_status:
            return review
        previous_status = review.status
        review.status = new_status
        review.moderated_by = moderator
        review.moderated_at = timezone.now()
        review.save(update_fields=("status", "moderated_by", "moderated_at"))
        ReviewModerationEvent.objects.create(
            review=review,
            reviewer_name=review.name,
            product_name=review.product.name if review.product_id else "",
            previous_status=previous_status,
            new_status=new_status,
            moderator=moderator,
            note=note,
        )
        return review


def delete_review(*, review_id, moderator, note=""):
    note = str(note or "").strip()
    if len(note) > 250:
        raise ValidationError({"note": "La nota no puede superar 250 caracteres."})
    with transaction.atomic():
        review = _lock_if_supported(Review.objects.select_related("product")).get(
            pk=review_id
        )
        ReviewModerationEvent.objects.create(
            review=review,
            reviewer_name=review.name,
            product_name=review.product.name if review.product_id else "",
            previous_status=review.status,
            new_status="deleted",
            moderator=moderator,
            note=note,
        )
        review.delete()


def verify_review_purchase(*, review_id, order_id, moderator):
    with transaction.atomic():
        review = _lock_if_supported(
            Review.objects.select_related("product")
        ).get(pk=review_id)
        if review.purchase_verified:
            raise ValidationError("La compra de esta opinión ya está verificada.")
        if not review.product_id:
            raise ValidationError("La reseña debe estar vinculada a un producto.")
        order = Order.objects.get(
            pk=order_id,
            status=Order.Status.COMPLETED,
            lines__product_id=review.product_id,
        )
        review.verified_order = order
        review.purchase_verified = True
        review.full_clean()
        review.save(update_fields=("verified_order", "purchase_verified"))
        ReviewModerationEvent.objects.create(
            review=review,
            reviewer_name=review.name,
            product_name=review.product.name if review.product_id else "",
            previous_status=review.status,
            new_status=review.status,
            moderator=moderator,
            note=f"Compra verificada con el pedido {order.reference}.",
        )
        return review


DEFAULT_LOYALTY_TIERS = (
    {
        "code": "bronze",
        "name": "Bronce",
        "rank": 1,
        "min_orders": 0,
        "min_spent": Decimal("0.00"),
        "discount_percent": Decimal("0.00"),
        "badge_theme": LoyaltyTier.BadgeTheme.BRONZE,
        "perks": "Historial centralizado de pedidos\nFavoritos sincronizados entre sesiones\nAtención directa por WhatsApp",
    },
    {
        "code": "silver",
        "name": "Plata",
        "rank": 2,
        "min_orders": 2,
        "min_spent": Decimal("250.00"),
        "discount_percent": Decimal("3.00"),
        "badge_theme": LoyaltyTier.BadgeTheme.SILVER,
        "perks": "3% de beneficio adicional en pedidos desde la tienda\nPrioridad en revisión de solicitudes\nSincronización completa de builds y favoritos",
    },
    {
        "code": "gold",
        "name": "Oro",
        "rank": 3,
        "min_orders": 5,
        "min_spent": Decimal("750.00"),
        "discount_percent": Decimal("6.00"),
        "badge_theme": LoyaltyTier.BadgeTheme.GOLD,
        "perks": "6% de beneficio adicional automático en servidor\nAsesoría dedicada de compatibilidad PC\nAcceso anticipado a lotes limitados",
    },
    {
        "code": "elite",
        "name": "Élite VIP",
        "rank": 4,
        "min_orders": 10,
        "min_spent": Decimal("1800.00"),
        "discount_percent": Decimal("10.00"),
        "badge_theme": LoyaltyTier.BadgeTheme.VOLT,
        "perks": "10% de beneficio adicional automático en servidor\nCanal preferencial en stock y recargas\nRevisión prioritaria de garantías y armado",
    },
)


def ensure_default_tiers():
    for spec in DEFAULT_LOYALTY_TIERS:
        LoyaltyTier.objects.get_or_create(code=spec["code"], defaults=spec)
    return LoyaltyTier.objects.filter(active=True).order_by("rank", "min_orders")


def get_or_create_customer_profile(user):
    ensure_default_tiers()
    default_tier = LoyaltyTier.objects.filter(active=True).order_by("rank", "min_orders").first()
    profile, created = CustomerProfile.objects.select_related("tier").get_or_create(
        user=user,
        defaults={"tier": default_tier},
    )
    if not created and profile.tier_id is None and default_tier is not None and not profile.manual_tier:
        profile.tier = default_tier
        profile.save(update_fields=("tier", "updated_at"))
    return profile


def sync_customer_tier(user, *, actor=None, reason="Actualización automática por historial"):
    if user is None or not getattr(user, "pk", None):
        return None
    ensure_default_tiers()
    with transaction.atomic():
        get_or_create_customer_profile(user)
        profile = _lock_if_supported(
            CustomerProfile.objects.select_related("tier")
        ).get(user=user)
        stats = Order.objects.filter(
            user=user, status__in=QUALIFIED_TIER_STATUSES
        ).aggregate(order_count=Count("pk"), spent=Sum("total"))
        orders_count = int(stats["order_count"] or 0)
        spent = stats["spent"] or Decimal("0.00")

        profile.completed_orders_count = orders_count
        profile.lifetime_spent = spent
        update_fields = ["completed_orders_count", "lifetime_spent", "updated_at"]

        if not profile.manual_tier:
            active_tiers = list(LoyaltyTier.objects.filter(active=True).order_by("-rank", "-discount_percent"))
            target_tier = None
            for tier in active_tiers:
                if orders_count >= tier.min_orders or spent >= tier.min_spent:
                    target_tier = tier
                    break
            if target_tier is None and active_tiers:
                target_tier = active_tiers[-1]

            if (profile.tier_id or None) != (target_tier.pk if target_tier else None):
                previous_name = profile.tier.name if profile.tier_id else ""
                profile.tier = target_tier
                update_fields.append("tier")
                TierAuditEvent.objects.create(
                    profile=profile,
                    previous_tier_name=previous_name,
                    new_tier_name=target_tier.name if target_tier else "",
                    manual_override=False,
                    reason=str(reason or "")[:240],
                    actor=actor,
                )

        profile.save(update_fields=update_fields)
        return profile


def assign_customer_tier(*, profile_id, tier_id=None, manual_override=True, reason="", actor=None):
    reason = str(reason or "").strip()
    if len(reason) > 240:
        raise ValidationError({"reason": "El motivo no puede superar 240 caracteres."})
    with transaction.atomic():
        profile = _lock_if_supported(
            CustomerProfile.objects.select_related("tier", "user")
        ).get(pk=profile_id)
        previous_name = profile.tier.name if profile.tier_id else ""

        if not manual_override:
            profile.manual_tier = False
            profile.save(update_fields=("manual_tier", "updated_at"))
            updated = sync_customer_tier(
                profile.user,
                actor=actor,
                reason=reason or "Reactivado cálculo automático de nivel.",
            )
            if previous_name != (updated.tier.name if updated and updated.tier_id else ""):
                return updated
            TierAuditEvent.objects.create(
                profile=profile,
                previous_tier_name=previous_name,
                new_tier_name=updated.tier.name if updated and updated.tier_id else "",
                manual_override=False,
                reason=reason or "Reactivado cálculo automático de nivel.",
                actor=actor,
            )
            return updated

        new_tier = LoyaltyTier.objects.filter(pk=tier_id).first() if tier_id else None
        if new_tier is None:
            raise ValidationError({"tier": "Selecciona un nivel válido."})
        profile.tier = new_tier
        profile.manual_tier = True
        profile.save(update_fields=("tier", "manual_tier", "updated_at"))
        TierAuditEvent.objects.create(
            profile=profile,
            previous_tier_name=previous_name,
            new_tier_name=new_tier.name,
            manual_override=True,
            reason=reason or f"Nivel ajustado manualmente a {new_tier.name}.",
            actor=actor,
        )
        return profile


def calculate_tier_discount(user, post_promo_total, *, lock_profile=False):
    if not getattr(user, "is_authenticated", False) or post_promo_total <= 0:
        return Decimal("0.00"), "", ""
    queryset = CustomerProfile.objects.select_related("tier").filter(user=user)
    if lock_profile:
        queryset = _lock_if_supported(queryset)
    profile = queryset.first()
    if not profile or not profile.tier_id or not profile.tier.active:
        return Decimal("0.00"), "", ""
    percent = profile.tier.discount_percent or Decimal("0.00")
    if percent <= 0:
        return Decimal("0.00"), profile.tier.code, profile.tier.name
    discount = (post_promo_total * percent / Decimal("100")).quantize(Decimal("0.01"))
    discount = min(post_promo_total, max(Decimal("0.00"), discount))
    return discount, profile.tier.code, profile.tier.name


def get_launch_readiness():
    """Return live technical and business readiness checks for store launch."""
    store_cfg = StoreSettings.current()
    cache_backend = django_settings.CACHES.get("default", {}).get("BACKEND", "")
    shared_cache = any(name in cache_backend for name in ("DatabaseCache", "RedisCache"))
    buyable_products = Product.objects.filter(
        active=True,
        department__active=True,
        category__active=True,
        availability_status__code="available",
    ).filter(
        Q(inventory_mode=Product.InventoryMode.NONE) | Q(stock_quantity__gt=0)
    ).count()

    has_whatsapp = bool((store_cfg.whatsapp or "").strip())
    has_contact_info = bool((store_cfg.email or "").strip() and (store_cfg.hours or "").strip())
    legal_finalized = bool(
        (store_cfg.terms or "").strip()
        and (store_cfg.warranty_policy or "").strip()
        and "BORRADOR" not in (store_cfg.terms or "").upper()
        and "BORRADOR" not in (store_cfg.warranty_policy or "").upper()
    )

    checks = [
        {
            "key": "postgres",
            "label": "Motor PostgreSQL conectado",
            "ok": connection.vendor == "postgresql",
            "detail": (
                f"PostgreSQL activo ({connection.settings_dict.get('NAME')})"
                if connection.vendor == "postgresql"
                else "Actualmente usando respaldo local SQLite."
            ),
            "action_url": "",
            "action_label": "",
        },
        {
            "key": "cache",
            "label": "Caché compartida multi-worker",
            "ok": shared_cache,
            "detail": (
                "Caché compartida activa para múltiples workers."
                if shared_cache
                else "LocMemCache activo; configura DatabaseCache o REDIS_URL para producción."
            ),
            "action_url": "",
            "action_label": "",
        },
        {
            "key": "whatsapp",
            "label": "WhatsApp comercial configurado",
            "ok": has_whatsapp,
            "detail": (
                f"Número configurado (+{store_cfg.whatsapp})."
                if has_whatsapp
                else "Falta configurar el WhatsApp para recibir pedidos."
            ),
            "action_url": reverse("store_admin:settings"),
            "action_label": "Configurar",
        },
        {
            "key": "contact",
            "label": "Correo y horario de atención",
            "ok": has_contact_info,
            "detail": (
                f"{store_cfg.email} · {store_cfg.hours}"
                if has_contact_info
                else "Completa correo y horario comercial en Ajustes."
            ),
            "action_url": reverse("store_admin:settings"),
            "action_label": "Completar",
        },
        {
            "key": "legal",
            "label": "Términos y garantía definitivos",
            "ok": legal_finalized,
            "detail": (
                "Políticas publicadas sin marcas de borrador."
                if legal_finalized
                else "Las políticas todavía contienen texto de BORRADOR."
            ),
            "action_url": reverse("store_admin:settings"),
            "action_label": "Revisar textos",
        },
        {
            "key": "catalog",
            "label": "Productos disponibles en tienda",
            "ok": buyable_products > 0,
            "detail": (
                f"{buyable_products} producto(s) disponibles con existencias activas."
                if buyable_products > 0
                else "Todos los productos están agotados o sin stock disponible."
            ),
            "action_url": reverse("store_admin:products"),
            "action_label": "Gestionar catálogo",
        },
    ]
    passed = sum(1 for item in checks if item["ok"])
    return {
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "percent": round(passed * 100 / len(checks)),
        "ready": passed == len(checks),
    }


REWARD_COUPON_CATALOG = {
    "pack-100": {
        "key": "pack-100",
        "points": 100,
        "discount": Decimal("1.00"),
        "min_total": Decimal("5.00"),
        "label": "Cupón de $1.00 OFF",
        "description": "Aplicable en pedidos desde $5.00 USD.",
    },
    "pack-250": {
        "key": "pack-250",
        "points": 250,
        "discount": Decimal("3.00"),
        "min_total": Decimal("12.00"),
        "label": "Cupón de $3.00 OFF",
        "description": "Aplicable en pedidos desde $12.00 USD.",
    },
    "pack-500": {
        "key": "pack-500",
        "points": 500,
        "discount": Decimal("6.50"),
        "min_total": Decimal("20.00"),
        "label": "Cupón de $6.50 OFF",
        "description": "Aplicable en pedidos desde $20.00 USD.",
    },
}


def award_order_senkai_points(*, order_id):
    """Idempotently credit Senkai Points once an order reaches a qualified paid/confirmed state."""
    with transaction.atomic():
        order = _lock_if_supported(Order.objects.all()).get(pk=order_id)
        if not order.user_id or order.points_awarded or order.status not in QUALIFIED_TIER_STATUSES:
            return 0
        get_or_create_customer_profile(order.user)
        profile = _lock_if_supported(CustomerProfile.objects.all()).get(user=order.user)

        base_points = max(1, int((order.total or Decimal("0.00")) * 2))
        profile.senkai_points += base_points
        PointsTransaction.objects.create(
            user=order.user,
            order=order,
            kind=PointsTransaction.Kind.EARN_ORDER,
            points=base_points,
            balance_after=profile.senkai_points,
            description=f"Compra {order.reference}",
        )

        profile.save(update_fields=("senkai_points", "updated_at"))
        order.points_awarded = True
        order.save(update_fields=("points_awarded", "updated_at"))
        create_customer_notification(
            user=order.user,
            event_key=f"points-award:{order.pk}",
            category=CustomerNotification.Category.REWARDS,
            level=CustomerNotification.Level.SUCCESS,
            title=f"+{base_points} Senkai Points acreditados",
            message=f"Sumaste {base_points} PTS por tu pedido {order.reference}. Saldo: {profile.senkai_points} PTS.",
            target_url="/perfil/recompensas/",
        )
        return base_points


def reverse_order_senkai_points(*, order_id):
    """Idempotently claw back Senkai Points awarded for an order upon cancellation."""
    with transaction.atomic():
        order = _lock_if_supported(Order.objects.all()).get(pk=order_id)
        if not order.user_id or not order.points_awarded:
            return 0
        earned_total = (
            PointsTransaction.objects.filter(
                user=order.user,
                order=order,
                kind__in=(PointsTransaction.Kind.EARN_ORDER, PointsTransaction.Kind.EARN_BONUS),
                points__gt=0,
            ).aggregate(total=Sum("points")).get("total")
            or 0
        )
        profile = _lock_if_supported(CustomerProfile.objects.all()).get(user=order.user)
        deducted = min(int(profile.senkai_points), int(earned_total))
        if deducted > 0:
            profile.senkai_points -= deducted
            profile.save(update_fields=("senkai_points", "updated_at"))
            tx = PointsTransaction.objects.create(
                user=order.user,
                order=order,
                kind=PointsTransaction.Kind.ADJUSTMENT,
                points=-deducted,
                balance_after=profile.senkai_points,
                description=f"Reverso por cancelación de {order.reference}",
            )
            create_customer_notification(
                user=order.user,
                event_key=f"points-reverse:{order.pk}:{tx.pk}",
                category=CustomerNotification.Category.REWARDS,
                level=CustomerNotification.Level.WARNING,
                title=f"-{deducted} Senkai Points revertidos",
                message=f"Se revirtieron {deducted} PTS tras cancelar {order.reference}.",
                target_url="/perfil/recompensas/",
            )
        order.points_awarded = False
        order.save(update_fields=("points_awarded", "updated_at"))
        return deducted


def redeem_points_for_coupon(*, user, pack_key: str) -> RewardCoupon:
    spec = REWARD_COUPON_CATALOG.get(pack_key)
    if not spec:
        raise ValidationError("La recompensa seleccionada no existe.")
    with transaction.atomic():
        get_or_create_customer_profile(user)
        profile = _lock_if_supported(CustomerProfile.objects.all()).get(user=user)
        cost = int(spec["points"])
        if profile.senkai_points < cost:
            raise ValidationError(
                f"Necesitas {cost} Senkai Points para este cupón (tienes {profile.senkai_points} PTS)."
            )
        profile.senkai_points -= cost
        profile.save(update_fields=("senkai_points", "updated_at"))
        coupon = RewardCoupon.objects.create(
            user=user,
            code=f"SK-{uuid.uuid4().hex[:8].upper()}",
            discount_amount=spec["discount"],
            min_order_total=spec["min_total"],
            points_cost=cost,
            expires_at=timezone.now() + timedelta(days=90),
        )
        PointsTransaction.objects.create(
            user=user,
            kind=PointsTransaction.Kind.REDEEM_COUPON,
            points=-cost,
            balance_after=profile.senkai_points,
            description=f"Canje de cupón {coupon.code} (-${coupon.discount_amount})",
        )
        create_customer_notification(
            user=user,
            event_key=f"coupon-redeem:{coupon.pk}",
            category=CustomerNotification.Category.REWARDS,
            level=CustomerNotification.Level.SUCCESS,
            title=f"Cupón {coupon.code} generado",
            message=f"Canjeaste {cost} PTS por un cupón de ${coupon.discount_amount} OFF.",
            target_url="/perfil/recompensas/",
        )
        return coupon


def validate_customer_coupon(*, user, raw_code: str, subtotal: Decimal, lock: bool = False):
    code_value = str(raw_code or "").strip().upper()
    if not code_value:
        return None, Decimal("0.00"), ""
    if user is None or not getattr(user, "is_authenticated", False):
        return None, Decimal("0.00"), "Inicia sesión para aplicar cupones de tu cuenta."
    qs = RewardCoupon.objects.filter(user=user, code__iexact=code_value)
    if lock:
        qs = _lock_if_supported(qs)
    coupon = qs.first()
    if coupon is None:
        return None, Decimal("0.00"), "Ese cupón no existe o no pertenece a tu cuenta."
    if coupon.is_used:
        return None, Decimal("0.00"), "Ese cupón ya fue utilizado."
    if coupon.expires_at and timezone.now() > coupon.expires_at:
        return None, Decimal("0.00"), "Ese cupón expiró."
    subtotal_dec = Decimal(subtotal or "0.00")
    if subtotal_dec < Decimal(coupon.min_order_total or "0.00"):
        return (
            None,
            Decimal("0.00"),
            f"Este cupón requiere una compra mínima de ${coupon.min_order_total} USD.",
        )
    discount = min(Decimal(coupon.discount_amount), subtotal_dec).quantize(Decimal("0.01"))
    return coupon, discount, ""


