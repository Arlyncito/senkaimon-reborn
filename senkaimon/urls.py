import os

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "SENKAIMON · Administración"
admin.site.site_title = "SENKAIMON Admin"
admin.site.index_title = "Gestión de la tienda"

urlpatterns = [
    path("admin/", include("store.urls")),
    path("administracion/", admin.site.urls),
    path("", include("store.public_urls")),
]

if settings.DEBUG or os.environ.get("DJANGO_SERVE_MEDIA") == "1":
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
