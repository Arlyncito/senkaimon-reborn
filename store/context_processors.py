from django.db.models import Exists, OuterRef, Prefetch, Q

from .models import (
    AdminNotificationRead,
    Category,
    CustomerNotification,
    CustomerProfile,
    Department,
    RechargeGame,
)


def customer_context(request):
    canonical_url = ""
    if hasattr(request, "build_absolute_uri"):
        canonical_url = request.build_absolute_uri(request.path)

    is_admin_path = hasattr(request, "path") and request.path.startswith("/admin/")
    nav_departments = ()
    has_active_recharges = False
    if hasattr(request, "path") and not is_admin_path:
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
            "customer_unread_notifications_count": 0,
            "customer_recent_notifications": (),
            "admin_unread_notifications_count": 0,
            "admin_recent_notifications": (),
            "canonical_url": canonical_url,
            "nav_departments": nav_departments,
            "has_active_recharges": has_active_recharges,
        }
    profile = None
    customer_unread_count = 0
    customer_recent_notifications = ()
    if not is_admin_path:
        profile = (
            CustomerProfile.objects.select_related("tier")
            .filter(user=user)
            .first()
        )
        cust_qs = CustomerNotification.objects.filter(user=user)
        customer_unread_count = cust_qs.filter(is_read=False).count()
        customer_recent_notifications = list(cust_qs[:6])

    admin_unread_count = 0
    admin_recent_notifications = ()
    if is_admin_path and user.is_staff:
        from .views.helpers import visible_admin_notifications

        reads = AdminNotificationRead.objects.filter(
            notification_id=OuterRef("pk"), user=user
        )
        admin_qs = visible_admin_notifications(request).annotate(
            is_read=Exists(reads)
        )
        admin_unread_count = admin_qs.filter(is_read=False).count()
        admin_recent_notifications = list(admin_qs[:6])
        for notification in admin_recent_notifications:
            target = notification.target_url or ""
            notification.admin_target_url = (
                target
                if target.startswith("/admin/") and not target.startswith("//")
                else ""
            )

    return {
        "customer_profile": profile,
        "account_drawer_stats": {
            "completed_orders": profile.completed_orders_count if profile else 0,
            "senkai_points": profile.senkai_points if profile else 0,
        },
        "customer_unread_notifications_count": customer_unread_count,
        "customer_recent_notifications": customer_recent_notifications,
        "admin_unread_notifications_count": admin_unread_count,
        "admin_recent_notifications": admin_recent_notifications,
        "canonical_url": canonical_url,
        "nav_departments": nav_departments,
        "has_active_recharges": has_active_recharges,
    }
