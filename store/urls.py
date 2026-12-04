from django.urls import path

from . import views

app_name = "store_admin"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("buscar/", views.admin_search, name="search"),
    path("notificaciones/", views.admin_notifications, name="notifications"),
    path(
        "notificaciones/<int:pk>/leida/",
        views.mark_admin_notification_read,
        name="notification_read",
    ),
    path(
        "notificaciones/marcar-todas-leidas/",
        views.mark_all_admin_notifications_read,
        name="notifications_read_all",
    ),
    path("clientes/", views.manage_customers, name="customers"),
    path("clientes/pedido/<int:order_id>/", views.customer_detail, name="customer_detail"),
    path("reportes/", views.manage_reports, name="reports"),
    path("promociones/", views.manage_promotions, name="promotions"),
    path("juegos/", views.manage_recharge_games, name="recharge_games"),
    path("juegos/nuevo/", views.edit_recharge_game, name="recharge_game_create"),
    path("juegos/<int:pk>/editar/", views.edit_recharge_game, name="recharge_game_edit"),
    path("niveles/", views.manage_customer_tiers, name="tiers"),
    path("roles/", views.manage_admin_roles, name="roles"),
    path(
        "api/departamentos/categorias/",
        views.department_categories,
        name="department_categories",
    ),
    path(
        "api/categorias/<int:pk>/especificaciones/",
        views.category_specification_schema,
        name="category_specification_schema",
    ),
    path("productos/", views.manage_products, name="products"),
    path("productos/nuevo/", views.edit_product, name="product_create"),
    path("productos/<int:pk>/editar/", views.edit_product, name="product_edit"),
    path("productos/<int:pk>/duplicar/", views.duplicate_product, name="product_duplicate"),
    path("productos/<int:pk>/eliminar/", views.delete_product, name="product_delete"),
    path("pedidos/", views.manage_orders, name="orders"),
    path("pedidos/<int:pk>/", views.order_detail, name="order_detail"),
    path("pedidos/<int:pk>/estado/", views.update_order_status, name="order_update_status"),
    path("pedidos/<int:pk>/reintentar-recarga/", views.retry_topup_fulfillment, name="order_retry_topup"),
    path("pedidos/<int:pk>/observaciones/", views.add_order_note, name="order_add_note"),
    path("pedidos/<int:pk>/devoluciones/", views.register_order_return, name="order_return"),
    path("inventario/", views.manage_inventory, name="inventory"),
    path("inventario/movimientos/", views.manage_inventory_movements, name="inventory_movements"),
    path("categorias/", views.manage_categories, name="categories"),
    path("categorias/nueva/", views.edit_category, name="category_create"),
    path("categorias/<int:pk>/editar/", views.edit_category, name="category_edit"),
    path("categorias/<int:pk>/eliminar/", views.delete_category, name="category_delete"),
    path("referencias/", views.manage_reviews, name="reviews"),
    path("referencias/<int:pk>/eliminar/", views.delete_review, name="review_delete"),
    path("referencias/<int:pk>/verificar-compra/", views.verify_review, name="review_verify"),
    path("referencias/<int:pk>/<str:status>/", views.moderate_review, name="review_moderate"),
    path("ajustes/", views.manage_settings, name="settings"),
]
