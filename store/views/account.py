import json
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from ..forms import (
    CreatorCodeForm,
    CustomerLoginForm,
    CustomerProfileForm,
    CustomerRegistrationForm,
    SavedGameAccountForm,
)
from ..models import (
    LoyaltyTier,
    Order,
    PointsTransaction,
    Product,
    RechargeGame,
    RechargePackage,
    RewardCoupon,
    SavedGameAccount,
    StoreSettings,
)
from ..security import consume_rate_limit
from ..services import (
    REWARD_COUPON_CATALOG,
    bind_creator_code,
    get_or_create_customer_profile,
    redeem_points_for_coupon,
    sync_customer_tier,
    validate_customer_coupon,
)
from ..topup_providers import get_provider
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


def _compute_tier_progress(profile):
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
    return {
        "active_tiers": active_tiers,
        "next_tier": next_tier,
        "progress_percent": progress_percent,
        "orders_needed": orders_needed,
        "spent_needed": spent_needed,
    }


def _apply_profile_form(request, profile, profile_form):
    request.user.first_name = profile_form.cleaned_data["first_name"].strip()
    request.user.last_name = profile_form.cleaned_data.get("last_name", "").strip()
    request.user.email = profile_form.cleaned_data["email"]
    request.user.save(update_fields=("first_name", "last_name", "email"))
    profile.phone = profile_form.cleaned_data["phone"]
    profile.national_id = profile_form.cleaned_data.get("national_id", "")
    profile.preferred_carrier = profile_form.cleaned_data.get("preferred_carrier", "")
    profile.preferred_agency = profile_form.cleaned_data.get("preferred_agency", "").strip()
    update_fields = [
        "phone",
        "national_id",
        "preferred_carrier",
        "preferred_agency",
        "updated_at",
    ]
    uploaded_avatar = profile_form.cleaned_data.get("avatar")
    if uploaded_avatar:
        profile.avatar = uploaded_avatar
        update_fields.append("avatar")
    profile.save(update_fields=update_fields)


def _initial_profile_form_data(user, profile):
    return {
        "first_name": user.first_name,
        "last_name": user.last_name,
        "national_id": profile.national_id,
        "email": user.email,
        "phone": profile.phone,
        "preferred_carrier": profile.preferred_carrier,
        "preferred_agency": profile.preferred_agency,
    }


def _base_perfil_context(request, profile, active_nav):
    tier_info = _compute_tier_progress(profile)
    order_stats = Order.objects.filter(user=request.user).aggregate(
        total=Count("pk"),
        completed=Count("pk", filter=Q(status=Order.Status.COMPLETED)),
    )
    saved_accounts_count = SavedGameAccount.objects.filter(user=request.user).count()
    active_coupons_count = RewardCoupon.objects.filter(user=request.user, is_used=False).count()
    return {
        "profile": profile,
        "active_nav": active_nav,
        "total_orders_count": order_stats["total"] or 0,
        "completed_orders_count": order_stats["completed"] or 0,
        "saved_accounts_count": saved_accounts_count,
        "active_coupons_count": active_coupons_count,
        "config": StoreSettings.current(),
        "departments": department_options(),
        **tier_info,
    }


def _time_greeting():
    hour = timezone.localtime().hour
    if 5 <= hour < 12:
        return "¡Buenos días"
    if 12 <= hour < 19:
        return "¡Buenas tardes"
    return "¡Buenas noches"


def _build_order_repeat_url(order, package_by_product):
    items = order.items or []
    first_product_id = None
    package = None
    for item in items:
        pid = item.get("product_id")
        if pid and pid in package_by_product:
            first_product_id = pid
            package = package_by_product[pid]
            break
    if package is None:
        return reverse("store:recharges")
    params = []
    if first_product_id:
        params.append(f"pkg={first_product_id}")
    if order.player_user_id:
        params.append(f"uid={quote(order.player_user_id)}")
    if order.player_zone_id:
        params.append(f"zone={quote(order.player_zone_id)}")
    query = f"?{'&'.join(params)}" if params else ""
    return f"{reverse('store:recharge_game', args=[package.game.slug])}{query}"


@login_required(login_url="store:login")
@ensure_csrf_cookie
def customer_account(request):
    profile = sync_customer_tier(request.user, reason="Consulta de perfil") or get_or_create_customer_profile(request.user)
    if request.method == "POST":
        profile_form = CustomerProfileForm(request.POST, request.FILES, user=request.user)
        if profile_form.is_valid():
            _apply_profile_form(request, profile, profile_form)
            messages.success(request, "Tus datos de perfil se actualizaron.")
            return redirect("store:account")
    else:
        profile_form = CustomerProfileForm(
            user=request.user,
            initial=_initial_profile_form_data(request.user, profile),
        )

    tier_info = _compute_tier_progress(profile)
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
        **tier_info,
        "orders": orders_page.object_list,
        "page_obj": orders_page,
        "favorite_products": favorite_products,
        "product_payload": favorite_payload,
        "config": StoreSettings.current(),
        "departments": department_options(),
    })


@login_required(login_url="store:login")
@ensure_csrf_cookie
def profile_overview(request):
    profile = sync_customer_tier(request.user, reason="Acceso al centro de control") or get_or_create_customer_profile(request.user)
    context = _base_perfil_context(request, profile, "overview")
    recent_orders = list(
        Order.objects.filter(user=request.user)
        .prefetch_related("lines")
        .order_by("-created_at")[:4]
    )
    product_ids = {
        int(item.get("product_id"))
        for order in recent_orders
        for item in (order.items or [])
        if item.get("product_id") and str(item.get("product_id")).isdigit()
    }
    package_by_product = {}
    if product_ids:
        package_by_product = RechargePackage.objects.filter(
            product_id__in=product_ids, active=True, game__active=True
        ).select_related("game").in_bulk(field_name="product_id")
    for order in recent_orders:
        order.repeat_url = _build_order_repeat_url(order, package_by_product)

    context.update({
        "greeting_prefix": _time_greeting(),
        "recent_orders": recent_orders,
        "creator_form": CreatorCodeForm(
            initial={"code": profile.linked_creator_code.code if profile.linked_creator_code_id else ""}
        ),
        "security_status": {
            "has_password": request.user.has_usable_password(),
            "two_factor_enabled": profile.two_factor_enabled,
            "account_verified": profile.account_verified or bool(profile.phone and profile.national_id),
            "whatsapp_linked": bool(profile.phone),
            "whatsapp_masked": profile.phone,
        },
    })
    return render(request, "store/perfil/overview.html", context)


@login_required(login_url="store:login")
@ensure_csrf_cookie
def profile_orders(request):
    profile = get_or_create_customer_profile(request.user)
    context = _base_perfil_context(request, profile, "orders")

    status_filter = (request.GET.get("estado") or "all").strip().lower()
    search_query = (request.GET.get("q") or "").strip()

    orders_qs = Order.objects.filter(user=request.user).prefetch_related("lines").order_by("-created_at")
    if status_filter == "completed":
        orders_qs = orders_qs.filter(status=Order.Status.COMPLETED)
    elif status_filter == "cancelled":
        orders_qs = orders_qs.filter(status=Order.Status.CANCELLED)
    elif status_filter == "processing":
        orders_qs = orders_qs.exclude(status__in=(Order.Status.COMPLETED, Order.Status.CANCELLED))
    else:
        status_filter = "all"

    if search_query:
        orders_qs = orders_qs.filter(
            Q(reference__icontains=search_query)
            | Q(player_user_id__icontains=search_query)
            | Q(player_nickname__icontains=search_query)
            | Q(notes__icontains=search_query)
            | Q(lines__product_name__icontains=search_query)
        ).distinct()

    page_obj = Paginator(orders_qs, 10).get_page(request.GET.get("page"))
    whatsapp_number = "".join(ch for ch in (context["config"].whatsapp or "") if ch.isdigit())
    for order in page_obj.object_list:
        msg = f"Hola Senkaimon Reborn, necesito ayuda con mi pedido {order.reference}."
        order.support_wa_url = f"https://wa.me/{whatsapp_number}?text={quote(msg)}" if whatsapp_number else ""

    context.update({
        "orders": page_obj.object_list,
        "page_obj": page_obj,
        "status_filter": status_filter,
        "search_query": search_query,
    })
    return render(request, "store/perfil/orders.html", context)


@login_required(login_url="store:login")
@ensure_csrf_cookie
def profile_game_accounts(request):
    profile = get_or_create_customer_profile(request.user)
    context = _base_perfil_context(request, profile, "accounts")

    edit_instance = None
    edit_id = request.GET.get("edit")
    if edit_id and str(edit_id).isdigit():
        edit_instance = get_object_or_404(SavedGameAccount, pk=int(edit_id), user=request.user)

    if request.method == "POST":
        action = (request.POST.get("action") or "create").strip()
        if action == "delete":
            account_id = request.POST.get("account_id")
            target = get_object_or_404(SavedGameAccount, pk=account_id, user=request.user)
            target_label = str(target)
            target.delete()
            messages.success(request, f"Se eliminó la cuenta guardada «{target_label}».")
            return redirect("store:profile_game_accounts")

        instance = None
        if action == "update":
            account_id = request.POST.get("account_id")
            instance = get_object_or_404(SavedGameAccount, pk=account_id, user=request.user)

        form = SavedGameAccountForm(request.POST, instance=instance)
        if form.is_valid():
            game = form.cleaned_data["game"]
            uid = form.cleaned_data["player_user_id"]
            zid = form.cleaned_data["player_zone_id"]
            duplicate_qs = SavedGameAccount.objects.filter(
                user=request.user, game=game, player_user_id=uid, player_zone_id=zid
            )
            if instance:
                duplicate_qs = duplicate_qs.exclude(pk=instance.pk)
            if duplicate_qs.exists():
                messages.error(request, "Ya tienes guardada esa cuenta exacta para este juego.")
            else:
                saved_account = form.save(commit=False)
                saved_account.user = request.user
                try:
                    first_pkg = game.packages.filter(active=True).order_by("position", "pk").first()
                    provider_code = (
                        first_pkg.provider_code if first_pkg and first_pkg.provider_code else ""
                    ) or None
                    provider = get_provider(provider_code)
                    check = provider.check_player(
                        game.slug,
                        uid,
                        zone_id=zid if game.requires_zone_id else "",
                        server=zid if game.requires_server else "",
                    )
                    if check.valid and check.nickname:
                        saved_account.verified_nickname = check.nickname
                except Exception:
                    pass
                saved_account.save()
                messages.success(
                    request,
                    "Cuenta de juego actualizada." if instance else "Cuenta de juego guardada para recargas rápidas.",
                )
                return redirect("store:profile_game_accounts")
        else:
            edit_instance = instance
    else:
        form = SavedGameAccountForm(instance=edit_instance)

    accounts = list(
        SavedGameAccount.objects.filter(user=request.user)
        .select_related("game")
        .order_by("game__position", "-updated_at")
    )
    games_meta = [
        {
            "id": game.pk,
            "name": game.name,
            "user_label": game.user_id_label,
            "zone_label": game.zone_id_label or ("Servidor" if game.requires_server else "Zone ID"),
            "requires_zone": bool(game.requires_zone_id),
            "requires_server": bool(game.requires_server),
            "servers": list(game.server_options or []),
        }
        for game in RechargeGame.objects.filter(active=True).order_by("position", "name")
    ]
    context.update({
        "accounts": accounts,
        "account_form": form,
        "edit_instance": edit_instance,
        "games_meta": games_meta,
    })
    return render(request, "store/perfil/game_accounts.html", context)


@login_required(login_url="store:login")
@ensure_csrf_cookie
def profile_rewards(request):
    profile = sync_customer_tier(request.user, reason="Consulta de recompensas") or get_or_create_customer_profile(request.user)
    if request.method == "POST":
        pack_key = (request.POST.get("pack_key") or "").strip()
        try:
            coupon = redeem_points_for_coupon(user=request.user, pack_key=pack_key)
            messages.success(
                request,
                f"¡Canje exitoso! Tu cupón {coupon.code} por ${coupon.discount_amount} OFF está listo para usar en el checkout.",
            )
            return redirect("store:profile_rewards")
        except ValidationError as exc:
            messages.error(request, exc.message if hasattr(exc, "message") else str(exc))

    context = _base_perfil_context(request, profile, "rewards")
    coupons = list(RewardCoupon.objects.filter(user=request.user).order_by("is_used", "-created_at"))
    transactions = list(PointsTransaction.objects.filter(user=request.user)[:30])
    context.update({
        "reward_packs": list(REWARD_COUPON_CATALOG.values()),
        "coupons": coupons,
        "transactions": transactions,
    })
    return render(request, "store/perfil/rewards.html", context)


@login_required(login_url="store:login")
@ensure_csrf_cookie
def profile_settings(request):
    profile = get_or_create_customer_profile(request.user)
    context = _base_perfil_context(request, profile, "settings")

    if request.method == "POST":
        form_type = (request.POST.get("form_type") or "profile").strip()
        if form_type == "password":
            profile_form = CustomerProfileForm(
                user=request.user,
                initial=_initial_profile_form_data(request.user, profile),
            )
            password_form = PasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Tu contraseña se actualizó correctamente.")
                return redirect("store:profile_settings")
        else:
            profile_form = CustomerProfileForm(request.POST, request.FILES, user=request.user)
            password_form = PasswordChangeForm(user=request.user)
            if profile_form.is_valid():
                _apply_profile_form(request, profile, profile_form)
                messages.success(request, "Tus ajustes personales se guardaron correctamente.")
                return redirect("store:profile_settings")
    else:
        profile_form = CustomerProfileForm(
            user=request.user,
            initial=_initial_profile_form_data(request.user, profile),
        )
        password_form = PasswordChangeForm(user=request.user)

    context.update({
        "profile_form": profile_form,
        "password_form": password_form,
    })
    return render(request, "store/perfil/settings.html", context)


@login_required(login_url="store:login")
@require_POST
def profile_link_creator(request):
    wants_json = (
        "application/json" in (request.headers.get("Accept") or "")
        or request.content_type == "application/json"
    )
    if wants_json:
        try:
            body = json.loads(request.body or "{}")
            raw_code = body.get("code", "")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Solicitud inválida."}, status=400)
    else:
        raw_code = request.POST.get("code", "")

    try:
        creator = bind_creator_code(user=request.user, raw_code=raw_code)
    except ValidationError as exc:
        msg = exc.message if hasattr(exc, "message") else str(exc)
        if wants_json:
            return JsonResponse({"error": msg}, status=400)
        messages.error(request, msg)
        return redirect("store:profile_overview")

    if wants_json:
        return JsonResponse({
            "ok": True,
            "code": creator.code,
            "creator_name": creator.creator_name,
            "bonus_points": creator.bonus_points_per_order,
        })
    messages.success(
        request,
        f"Código {creator.code} ({creator.creator_name}) vinculado. Ganarás +{creator.bonus_points_per_order} PTS extra por compra confirmada.",
    )
    return redirect("store:profile_overview")


@login_required(login_url="store:login")
@require_POST
def validate_coupon_api(request):
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"valid": False, "error": "Solicitud inválida."}, status=400)
    code = str(payload.get("code", "")).strip().upper()
    if not code:
        return JsonResponse({"valid": False, "error": "Ingresa un código de cupón."}, status=400)
    try:
        subtotal = Decimal(str(payload.get("subtotal", "0")))
    except (InvalidOperation, ValueError, TypeError):
        subtotal = Decimal("0.00")

    coupon, discount, error = validate_customer_coupon(
        user=request.user, raw_code=code, subtotal=subtotal
    )
    if error or coupon is None:
        return JsonResponse({"valid": False, "error": error or "Cupón no válido."}, status=400)
    return JsonResponse({
        "valid": True,
        "code": coupon.code,
        "discount": str(discount),
        "min_total": str(coupon.min_order_total),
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
