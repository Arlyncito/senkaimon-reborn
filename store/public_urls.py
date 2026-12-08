from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("sitemap.xml", views.sitemap_xml, name="sitemap_xml"),
    path(".well-known/security.txt", views.security_txt, name="security_txt"),
    path("", views.home, name="home"),
    path("catalogo/", views.home, name="catalog"),
    path("ofertas/", views.home, {"offers_only": True}, name="offers"),
    path("departamento/<slug:department_code>/", views.home, name="department"),
    path("categoria/<slug:category_slug>/", views.home, name="category"),
    path("configurador/", views.configurator_page, name="configurator"),
    path("recargas/", views.recharge_games, name="recharges"),
    path("recargas/<slug:slug>/", views.recharge_game, name="recharge_game"),
    path("api/recargas/validar-id/", views.validate_topup_player, name="validate_topup_player"),
    path("api/recargas/pedido/", views.create_digital_order, name="create_digital_order"),
    path("producto/<slug:slug>/", views.product_detail, name="product_detail"),
    path("favoritos/", views.favorite_list, name="favorites"),
    path("comparar/", views.compare_products, name="compare"),
    path("cuenta/", views.customer_account, name="account"),
    path("cuenta/ingresar/", views.customer_login, name="login"),
    path("cuenta/registro/", views.customer_register, name="register"),
    path("cuenta/salir/", views.customer_logout, name="logout"),
    path("perfil/", views.profile_overview, name="profile_overview"),
    path("perfil/ordenes/", views.profile_orders, name="profile_orders"),
    path("perfil/favoritos/", views.profile_favorites, name="profile_favorites"),
    path("perfil/cuentas/", views.profile_game_accounts, name="profile_game_accounts"),
    path("perfil/recompensas/", views.profile_rewards, name="profile_rewards"),
    path("perfil/ajustes/", views.profile_settings, name="profile_settings"),
    path("api/perfil/validar-cupon/", views.validate_coupon_api, name="validate_coupon_api"),
    path("api/cuenta/favoritos/", views.customer_favorites_sync, name="account_favorites_sync"),
    path("api/busqueda/sugerencias/", views.search_suggestions, name="search_suggestions"),
    path("api/catalogo/componentes/", views.component_catalog, name="component_catalog"),
    path("api/configurador/resumen/", views.configurator_summary, name="configurator_summary"),
    path("terminos/", views.legal_page, {"kind": "terms"}, name="terms"),
    path("garantia/", views.legal_page, {"kind": "warranty"}, name="warranty"),
    path("api/pedido/", views.create_order, name="create_order"),
    path("api/referencia/", views.create_review, name="create_review"),
]
