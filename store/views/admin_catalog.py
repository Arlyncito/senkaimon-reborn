from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.forms import inlineformset_factory
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from ..access import ADMIN_ROLES
from ..forms import (
    CategoryForm,
    ProductForm,
    ProductImageForm,
    ProductImageFormSet,
    PromotionForm,
    RechargeGameFieldFormSet,
    RechargeGameForm,
    RechargePackageFormSet,
)
from ..models import (
    AvailabilityStatus,
    Category,
    Department,
    Order,
    Product,
    ProductImage,
    RechargeGame,
)
from .helpers import (
    admin_roles_required,
    get_category_specifications,
    query_without,
    stock_filter_q,
    superuser_required,
)


ProductImageSet = inlineformset_factory(
    Product, ProductImage, form=ProductImageForm, formset=ProductImageFormSet,
    extra=3, can_delete=True,
)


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
    fields = get_category_specifications(category)
    return JsonResponse({
        "fields": [{
            "key": item.key,
            "label": item.label,
            "type": item.field_type,
            "required": item.required,
            "options": item.options if isinstance(item.options, list) else [],
        } for item in fields],
    })


@superuser_required
@require_GET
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
    ).distinct().prefetch_related("lines").order_by("-created_at")[:10] if game.pk else Order.objects.none()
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
    if stock:
        stock_q = stock_filter_q(stock) if stock in ("low", "out", "available", "none") else None
        if stock_q is not None:
            products = products.filter(stock_q)
        else:
            products = products.none()
            filter_errors.append("El filtro de existencias no es válido.")
    page_obj = Paginator(products.order_by("-featured", "name"), 25).get_page(
        request.GET.get("page")
    )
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
        "filter_query": query_without(request, "page"),
        "filter_errors": filter_errors,
    })


@superuser_required
def edit_product(request, pk=None):
    product = get_object_or_404(
        Product.objects.select_related(
            "department", "category", "condition_status", "availability_status"
        ),
        pk=pk,
    ) if pk else None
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
@require_GET
def manage_categories(request):
    return render(request, "store/manage_categories.html", {
        "categories": Category.objects.select_related("parent", "department").annotate(
            product_count=Count("products")
        ),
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
