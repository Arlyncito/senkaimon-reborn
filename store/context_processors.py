from django.db.models import Prefetch, Q

from .models import Category, CustomerProfile, Department, RechargeGame


def customer_context(request):
    canonical_url = ""
    if hasattr(request, "build_absolute_uri"):
        canonical_url = request.build_absolute_uri(request.path)

    nav_departments = ()
    has_active_recharges = False
    if hasattr(request, "path") and not request.path.startswith("/admin/"):
        has_active_recharges = RechargeGame.objects.filter(
            active=True, packages__active=True, packages__product__active=True
        ).exists()
        raw_departments = list(
            Department.objects.filter(active=True)
            .order_by("position", "name")
            .prefetch_related(
                Prefetch(
                    "categories",
                    queryset=Category.objects.filter(active=True)
                    .filter(
                        Q(
                            products__active=True,
                            products__department__active=True,
                            products__category__active=True,
                        )
                        | Q(
                            children__active=True,
                            children__products__active=True,
                        )
                    )
                    .select_related("parent")
                    .distinct()
                    .order_by("parent_id", "position", "name"),
                )
            )
        )
        nav_departments = [
            dept
            for dept in raw_departments
            if dept.categories.all() or (dept.code == Department.DIGITAL and has_active_recharges)
        ]

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "customer_profile": None,
            "account_drawer_stats": None,
            "canonical_url": canonical_url,
            "nav_departments": nav_departments,
            "has_active_recharges": has_active_recharges,
        }
    profile = (
        CustomerProfile.objects.select_related("tier", "linked_creator_code")
        .filter(user=user)
        .first()
    )
    return {
        "customer_profile": profile,
        "account_drawer_stats": {
            "completed_orders": profile.completed_orders_count if profile else 0,
            "senkai_points": profile.senkai_points if profile else 0,
        },
        "canonical_url": canonical_url,
        "nav_departments": nav_departments,
        "has_active_recharges": has_active_recharges,
    }
