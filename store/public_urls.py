from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("", views.home, name="home"),
    path("recargas/", views.recharge_games, name="recharges"),
    path("recargas/<slug:slug>/", views.recharge_game, name="recharge_game"),
    path("producto/<slug:slug>/", views.product_detail, name="product_detail"),
    path("favoritos/", views.favorite_list, name="favorites"),
    path("comparar/", views.compare_products, name="compare"),
    path("api/busqueda/sugerencias/", views.search_suggestions, name="search_suggestions"),
    path("api/catalogo/componentes/", views.component_catalog, name="component_catalog"),
    path("api/configurador/resumen/", views.configurator_summary, name="configurator_summary"),
    path("terminos/", views.legal_page, {"kind": "terms"}, name="terms"),
    path("garantia/", views.legal_page, {"kind": "warranty"}, name="warranty"),
    path("api/pedido/", views.create_order, name="create_order"),
    path("api/referencia/", views.create_review, name="create_review"),
]
