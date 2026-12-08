from datetime import timedelta
from xml.sax.saxutils import escape

from django.db.models import Exists, OuterRef
from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from ..models import Category, Department, Product, RechargeGame, RechargePackage, StoreSettings


@require_GET
def robots_txt(request):
    sitemap_url = request.build_absolute_uri(reverse("store:sitemap_xml"))
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /administracion/",
        "Disallow: /cuenta/",
        "Disallow: /perfil/",
        "Disallow: /api/",
        "Disallow: /favoritos/",
        "Disallow: /comparar/",
        "Disallow: /*?*ajax=",
        "Disallow: /*?*q=",
        "",
        "User-agent: GPTBot",
        "Disallow: /admin/",
        "Disallow: /administracion/",
        "Disallow: /cuenta/",
        "Disallow: /perfil/",
        "Disallow: /api/",
        "",
        "User-agent: ClaudeBot",
        "Disallow: /admin/",
        "Disallow: /administracion/",
        "Disallow: /cuenta/",
        "Disallow: /perfil/",
        "Disallow: /api/",
        "",
        "User-agent: PerplexityBot",
        "Disallow: /admin/",
        "Disallow: /administracion/",
        "Disallow: /cuenta/",
        "Disallow: /perfil/",
        "Disallow: /api/",
        "",
        "User-agent: Google-Extended",
        "Disallow: /admin/",
        "Disallow: /administracion/",
        "Disallow: /cuenta/",
        "Disallow: /perfil/",
        "Disallow: /api/",
        "",
        "User-agent: CCBot",
        "Disallow: /",
        "",
        f"Sitemap: {sitemap_url}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


@require_GET
def security_txt(request):
    config = StoreSettings.current()
    contact = f"mailto:{config.email}" if config.email else "mailto:seguridad@senkaimon.local"
    expires = (timezone.now() + timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ")
    canonical = request.build_absolute_uri(reverse("store:security_txt"))
    body = (
        f"Contact: {contact}\n"
        f"Expires: {expires}\n"
        f"Preferred-Languages: es, en\n"
        f"Canonical: {canonical}\n"
    )
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


@require_GET
def sitemap_xml(request):
    entries = []

    def add_url(path, changefreq="weekly", priority="0.7", lastmod=None):
        loc = escape(request.build_absolute_uri(path))
        entry = [f"<url><loc>{loc}</loc>"]
        if lastmod is not None:
            entry.append(f"<lastmod>{lastmod.strftime('%Y-%m-%d')}</lastmod>")
        entry.append(f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>")
        entries.append("".join(entry))

    for route_name, freq, priority in (
        ("store:home", "daily", "1.0"),
        ("store:catalog", "daily", "0.9"),
        ("store:offers", "daily", "0.8"),
        ("store:configurator", "weekly", "0.8"),
        ("store:recharges", "weekly", "0.8"),
        ("store:terms", "monthly", "0.3"),
        ("store:warranty", "monthly", "0.3"),
    ):
        add_url(reverse(route_name), changefreq=freq, priority=priority)

    for department in Department.objects.filter(active=True).order_by("position", "name"):
        add_url(
            reverse("store:department", args=[department.code]),
            changefreq="daily",
            priority="0.8",
        )

    for category in Category.objects.filter(
        active=True, department__active=True
    ).order_by("position", "name"):
        add_url(
            reverse("store:category", args=[category.slug]),
            changefreq="daily",
            priority="0.7",
        )

    for product in Product.objects.filter(
        active=True,
        department__active=True,
        category__active=True,
        recharge_package__isnull=True,
    ).order_by("-updated_at")[:2000]:
        add_url(
            reverse("store:product_detail", args=[product.slug]),
            changefreq="weekly",
            priority="0.8",
            lastmod=product.updated_at,
        )

    active_packages = RechargePackage.objects.filter(
        game_id=OuterRef("pk"),
        active=True,
        product__active=True,
        product__department__active=True,
        product__category__active=True,
    )
    for game in RechargeGame.objects.filter(active=True).annotate(
        has_active_package=Exists(active_packages)
    ).filter(has_active_package=True).order_by("-featured", "position", "name"):
        add_url(
            reverse("store:recharge_game", args=[game.slug]),
            changefreq="weekly",
            priority="0.7",
            lastmod=game.updated_at,
        )

    xml_doc = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    )
    return HttpResponse(xml_doc, content_type="application/xml; charset=utf-8")
