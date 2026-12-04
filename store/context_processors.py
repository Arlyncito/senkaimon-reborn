from django.db.models import Prefetch

from .models import Category, CustomerProfile, Department


def customer_context(request):
    canonical_url = ""
    if hasattr(request, "build_absolute_uri"):
        canonical_url = request.build_absolute_uri(request.path)

    nav_departments = ()
    if hasattr(request, "path") and not request.path.startswith("/admin/"):
        nav_departments = list(
            Department.objects.filter(active=True)
            .order_by("position", "name")
            .prefetch_related(
                Prefetch(
                    "categories",
                    queryset=Category.objects.filter(active=True)
                    .select_related("parent")
                    .order_by("parent_id", "name"),
                )
            )
        )

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "customer_profile": None,
            "canonical_url": canonical_url,
            "nav_departments": nav_departments,
        }
    profile = (
        CustomerProfile.objects.select_related("tier")
        .filter(user=user)
        .first()
    )
    return {
        "customer_profile": profile,
        "canonical_url": canonical_url,
        "nav_departments": nav_departments,
    }
