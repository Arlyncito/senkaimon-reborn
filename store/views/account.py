import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from ..forms import (
    CustomerLoginForm,
    CustomerProfileForm,
    CustomerRegistrationForm,
)
from ..models import LoyaltyTier, Order, Product, StoreSettings
from ..security import consume_rate_limit
from ..services import get_or_create_customer_profile, sync_customer_tier
from .helpers import department_options, public_products_queryset, serialize_product, set_product_card_specs


def _safe_next_url(request, default_url="store:account"):
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return default_url


@ensure_csrf_cookie
def customer_register(request):
    if request.user.is_authenticated:
        return redirect("store:account")
    if request.method == "POST" and not consume_rate_limit(
        "customer-register", request, limit=8, window_seconds=3600
    ):
        form = CustomerRegistrationForm(request.POST)
        form.add_error(None, "Se alcanzó el límite temporal de registros. Inténtalo más tarde.")
        return render(
            request,
            "store/account_auth.html",
            {
                "mode": "register",
                "form": form,
                "next": request.POST.get("next", ""),
                "config": StoreSettings.current(),
                "departments": department_options(),
            },
            status=429,
        )
    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        profile = get_or_create_customer_profile(user)
        phone = form.cleaned_data.get("phone", "")
        if phone:
            profile.phone = phone
            profile.save(update_fields=("phone", "updated_at"))
        login(request, user)
        messages.success(
            request,
            f"Bienvenido, {user.first_name or user.get_username()}. "
            f"Tu cuenta inició en el nivel {profile.tier.name if profile.tier_id else 'Bronce'}.",
        )
        return redirect(_safe_next_url(request))
    return render(request, "store/account_auth.html", {
        "mode": "register",
        "form": form,
        "next": request.GET.get("next", ""),
        "config": StoreSettings.current(),
        "departments": department_options(),
    })


@ensure_csrf_cookie
def customer_login(request):
    if request.user.is_authenticated:
        return redirect("store_admin:dashboard" if request.user.is_staff else "store:account")
    if request.method == "POST":
        username_probe = str(request.POST.get("username", "")).strip().lower()[:150]
        if not consume_rate_limit(
            "customer-login",
            request,
            limit=12,
            window_seconds=600,
            extra_key=username_probe,
        ):
            form = CustomerLoginForm(request, data=request.POST)
            form.add_error(
                None,
                "Demasiados intentos de acceso seguidos. Espera unos minutos antes de volver a intentarlo.",
            )
            return render(
                request,
                "store/account_auth.html",
                {
                    "mode": "login",
                    "form": form,
                    "next": request.POST.get("next", ""),
                    "config": StoreSettings.current(),
                    "departments": department_options(),
                },
                status=429,
            )
    form = CustomerLoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        get_or_create_customer_profile(user)
        default_target = "store_admin:dashboard" if user.is_staff else "store:account"
        return redirect(_safe_next_url(request, default_target))
    return render(request, "store/account_auth.html", {
        "mode": "login",
        "form": form,
        "next": request.GET.get("next", ""),
        "config": StoreSettings.current(),
        "departments": department_options(),
    })


@require_POST
def customer_logout(request):
    logout(request)
    messages.info(request, "Cerraste sesión correctamente.")
    return redirect("store:home")


@login_required(login_url="store:login")
@ensure_csrf_cookie
def customer_account(request):
    profile = sync_customer_tier(request.user, reason="Consulta de perfil") or get_or_create_customer_profile(request.user)
    if request.method == "POST":
        profile_form = CustomerProfileForm(request.POST, user=request.user)
        if profile_form.is_valid():
            request.user.first_name = profile_form.cleaned_data["first_name"].strip()
            request.user.last_name = profile_form.cleaned_data.get("last_name", "").strip()
            request.user.email = profile_form.cleaned_data["email"]
            request.user.save(update_fields=("first_name", "last_name", "email"))
            profile.phone = profile_form.cleaned_data["phone"]
            profile.national_id = profile_form.cleaned_data.get("national_id", "")
            profile.preferred_carrier = profile_form.cleaned_data.get("preferred_carrier", "")
            profile.preferred_agency = profile_form.cleaned_data.get("preferred_agency", "").strip()
            profile.save(
                update_fields=(
                    "phone",
                    "national_id",
                    "preferred_carrier",
                    "preferred_agency",
                    "updated_at",
                )
            )
            messages.success(request, "Tus datos de perfil se actualizaron.")
            return redirect("store:account")
    else:
        profile_form = CustomerProfileForm(
            user=request.user,
            initial={
                "first_name": request.user.first_name,
                "last_name": request.user.last_name,
                "national_id": profile.national_id,
                "email": request.user.email,
                "phone": profile.phone,
                "preferred_carrier": profile.preferred_carrier,
                "preferred_agency": profile.preferred_agency,
            },
        )

    active_tiers = list(LoyaltyTier.objects.filter(active=True).order_by("rank", "min_orders"))
    current_rank = profile.tier.rank if profile.tier_id else 0
    next_tier = next((t for t in active_tiers if t.rank > current_rank), None)

    progress_percent = 100
    orders_needed = 0
    spent_needed = Decimal("0.00")
    if next_tier:
        orders_needed = max(0, next_tier.min_orders - profile.completed_orders_count)
        spent_needed = max(Decimal("0.00"), next_tier.min_spent - profile.lifetime_spent)
        order_pct = (
            min(100, int(profile.completed_orders_count * 100 / next_tier.min_orders))
            if next_tier.min_orders > 0 else 100
        )
        spent_pct = (
            min(100, int(profile.lifetime_spent * 100 / next_tier.min_spent))
            if next_tier.min_spent > 0 else 100
        )
        progress_percent = max(order_pct, spent_pct)

    orders_qs = Order.objects.filter(user=request.user).prefetch_related("lines").order_by("-created_at")
    orders_page = Paginator(orders_qs, 10).get_page(request.GET.get("page"))

    favorite_ids = [
        int(pk) for pk in (profile.favorite_product_ids or [])
        if isinstance(pk, int) and pk > 0
    ][:100]
    favorite_products = list(public_products_queryset().filter(pk__in=favorite_ids))
    set_product_card_specs(favorite_products)
    favorite_payload = [serialize_product(product) for product in favorite_products]

    return render(request, "store/account_dashboard.html", {
        "profile": profile,
        "profile_form": profile_form,
        "active_tiers": active_tiers,
        "next_tier": next_tier,
        "progress_percent": progress_percent,
        "orders_needed": orders_needed,
        "spent_needed": spent_needed,
        "orders": orders_page.object_list,
        "page_obj": orders_page,
        "favorite_products": favorite_products,
        "product_payload": favorite_payload,
        "config": StoreSettings.current(),
        "departments": department_options(),
    })


def customer_favorites_sync(request):
    if request.method == "GET":
        if not request.user.is_authenticated:
            return JsonResponse({"authenticated": False, "favorites": []})
        profile = get_or_create_customer_profile(request.user)
        ids = [
            int(pk) for pk in (profile.favorite_product_ids or [])
            if isinstance(pk, int) and pk > 0
        ][:100]
        return JsonResponse({"authenticated": True, "favorites": ids})

    if request.method != "POST":
        return JsonResponse({"error": "Método no permitido."}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Inicia sesión para sincronizar favoritos."}, status=401)
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Solicitud inválida."}, status=400)
    raw_ids = payload.get("favorites")
    if not isinstance(raw_ids, list) or len(raw_ids) > 100:
        return JsonResponse({"error": "Lista de favoritos inválida."}, status=400)
    clean_ids = []
    seen = set()
    for val in raw_ids:
        if isinstance(val, bool) or not str(val).isdigit():
            return JsonResponse({"error": "Identificador de producto inválido."}, status=400)
        pk = int(val)
        if pk > 0 and pk not in seen:
            seen.add(pk)
            clean_ids.append(pk)
    valid_ids = list(
        Product.objects.filter(
            pk__in=clean_ids, active=True, department__active=True, category__active=True
        ).values_list("pk", flat=True)
    )
    valid_set = set(valid_ids)
    ordered_valid = [pk for pk in clean_ids if pk in valid_set][:100]
    profile = get_or_create_customer_profile(request.user)
    profile.favorite_product_ids = ordered_valid
    profile.save(update_fields=("favorite_product_ids", "updated_at"))
    return JsonResponse({"authenticated": True, "favorites": ordered_valid})
