from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from .models import (
    AdminNotification,
    InventoryMovement,
    Order,
    OrderInternalNote,
    OrderLineItem,
    OrderStatusHistory,
    Product,
    Review,
    ReviewModerationEvent,
)


ORDER_TRANSITIONS = {
    Order.Status.PENDING_CONTACT: {
        Order.Status.UNDER_REVIEW,
        Order.Status.WAITING_CONFIRMATION,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.UNDER_REVIEW: {
        Order.Status.PENDING_CONTACT,
        Order.Status.WAITING_CONFIRMATION,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.WAITING_CONFIRMATION: {
        Order.Status.UNDER_REVIEW,
        Order.Status.CONFIRMED,
        Order.Status.CANCELLED,
    },
    Order.Status.CONFIRMED: {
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


def _lock_if_supported(queryset):
    if connection.features.has_select_for_update:
        return queryset.select_for_update()
    return queryset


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
            already_returned = order.inventory_movements.filter(
                order_line=order_line,
                movement_type=InventoryMovement.MovementType.RETURN,
            ).values_list("quantity", flat=True)
            returned_quantity = sum(already_returned)
            if (
                quantity + returned_quantity > order_line.quantity
                or quantity + sum(
                    order.inventory_movements.filter(
                        product=product,
                        movement_type=InventoryMovement.MovementType.RETURN,
                    ).values_list("quantity", flat=True)
                ) > deducted_movement.quantity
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

        if new_status == Order.Status.CONFIRMED and not order.inventory_deducted:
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
            for product_id, quantity in quantities.items():
                product = _lock_if_supported(
                    Product.objects.select_related("availability_status")
                ).get(pk=product_id)
                if product.stock_quantity < quantity:
                    raise ValidationError({
                        "status": f"No hay existencias suficientes de {product.name} para confirmar el pedido."
                    })
                record_inventory_movement(
                    product_id=product.pk,
                    movement_type=InventoryMovement.MovementType.EXIT,
                    quantity=quantity,
                    actor=actor,
                    reason=f"Descuento por confirmación del pedido {order.reference}.",
                    order=order,
                )
            order.inventory_deducted = True

        previous_status = order.status
        order.status = new_status
        order.save(update_fields=("status", "inventory_deducted", "updated_at"))
        OrderStatusHistory.objects.create(
            order=order,
            previous_status=previous_status,
            new_status=new_status,
            actor=actor,
            note=note,
        )
        if new_status == Order.Status.CANCELLED:
            create_admin_notification(
                event_key=f"order-cancelled:{order.pk}:{order.updated_at.isoformat()}",
                category=AdminNotification.Category.ORDER,
                level=AdminNotification.Level.WARNING,
                title="Pedido cancelado",
                message=f"El pedido {order.reference} fue cancelado.",
                target_url=f"/admin/pedidos/{order.pk}/",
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

