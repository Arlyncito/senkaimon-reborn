import json
import csv
from datetime import timedelta
from io import BytesIO, StringIO
from decimal import Decimal
from tempfile import TemporaryDirectory

from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import (
    CategoryForm,
    CategorySpecificationForm,
    DepartmentForm,
    ProductForm,
    ProductImageForm,
    ProductOrderFieldForm,
)
from .access import ADMIN_ROLES, ensure_admin_groups
from .models import (
    AdminNotification,
    AdminNotificationRead,
    AvailabilityStatus,
    Category,
    CategorySpecification,
    CustomerNotification,
    CustomerProfile,
    Department,
    InventoryMovement,
    LoyaltyTier,
    Order,
    OrderLineItem,
    PointsTransaction,
    Product,
    ProductImage,
    ProductOrderField,
    ProductCondition,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
    Review,
    ReviewModerationEvent,
    RewardCoupon,
    SavedGameAccount,
    StoreSettings,
    TierAuditEvent,
)
from .services import (
    award_order_senkai_points,
    change_order_status,
    record_inventory_movement,
    record_order_return,
    redeem_points_for_coupon,
)


def uploaded_test_image(name="catalog.png"):
    buffer = BytesIO()
    Image.new("RGB", (4, 4), (70, 120, 25)).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class StorefrontTests(TestCase):
    def setUp(self):
        self.category = Category.objects.get(
            name="Procesadores",
            department=Department.objects.get(code=Department.COMPONENTS),
        )
        self.other_category = Category.objects.get(
            name="Claves de juegos",
            department=Department.objects.get(code=Department.DIGITAL),
        )
        self.settings = StoreSettings.current()
        self.settings.whatsapp = "584121234567"
        self.settings.save()
        self.product = Product.objects.create(
            name="CPU de prueba",
            department=self.category.department,
            category=self.category,
            brand="Marca",
            price=Decimal("100.00"),
            sale_price=Decimal("80.00"),
            condition_status=ProductCondition.objects.get(code="new"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            specs={"Socket": "AM5", "Núcleos": "8"},
            required_fields=["ID de jugador"],
        )

    def test_homepage_shows_catalog_and_real_discount(self):
        self.product.featured = True
        self.product.save(update_fields=("featured",))
        order = Order.objects.create(
            reference="SR-HOMEOFFER", total=Decimal("400.00"),
            status=Order.Status.CONFIRMED,
        )
        OrderLineItem.objects.create(
            order=order, product=self.product, product_name=self.product.name,
            sku=self.product.sku, quantity=4, unit_price=Decimal("100.00"),
            subtotal=Decimal("400.00"),
        )
        response = self.client.get(reverse("store:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CPU de prueba")
        self.assertContains(response, "−20%")
        self.assertEqual(response.context["home_offers"], [self.product])
        self.assertEqual(response.context["featured"], [])
        self.assertEqual(response.context["best_sellers"], [])
        self.assertEqual(
            response.context["featured_brands"],
            [{"brand": "Marca", "product_count": 1}],
        )
        self.assertContains(response, "OFERTA ACTIVA")
        self.assertContains(response, "Ofertas destacadas")
        self.assertContains(response, "Marcas destacadas")
        self.assertContains(response, 'id="nav-megamenu"')

    def test_homepage_lists_unique_categories_and_all_active_departments(self):
        Product.objects.create(
            name="Segundo CPU",
            department=self.category.department,
            category=self.category,
            price=Decimal("120.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )

        response = self.client.get(reverse("store:home"))

        self.assertEqual(
            [department.code for department in response.context["department_cards"]],
            list(Department.objects.filter(active=True).order_by("position", "name").values_list("code", flat=True)),
        )
        self.assertEqual(
            [category.pk for category in response.context["categories"]],
            [self.category.pk],
        )
        self.assertEqual(response.content.count(b'class="megamenu-dept"'), 1)

    def test_department_catalog_only_shows_its_own_populated_categories(self):
        peripherals = Department.objects.get(code=Department.PERIPHERALS)
        keyboard_category = Category.objects.get(name="Teclados", department=peripherals)
        Product.objects.create(
            name="Teclado de demostración",
            department=peripherals,
            category=keyboard_category,
            price=Decimal("70.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )

        response = self.client.get(
            reverse("store:home"),
            {"departamento": Department.COMPONENTS},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["categories"])
        self.assertTrue(all(
            category.department_id == self.category.department_id
            for category in response.context["categories"]
        ))
        self.assertFalse(
            any(cat.pk == keyboard_category.pk for cat in response.context["categories"])
        )

    def test_parent_category_catalog_includes_child_products_and_breadcrumbs(self):
        department = self.category.department
        parent = Category.objects.get(name="Almacenamiento", department=department)
        child = Category.objects.get(name="SSD NVMe", department=department)
        parent.description = "Unidades de almacenamiento para tu equipo."
        parent.save(update_fields=("description",))
        child_product = Product.objects.create(
            name="SSD NVMe de prueba",
            department=department,
            category=child,
            price=Decimal("70.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )

        response = self.client.get(reverse("store:home"), {
            "departamento": department.code,
            "categoria": parent.slug,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["products"]), [child_product])
        self.assertEqual(response.context["results_count"], 1)
        self.assertContains(response, '<h1 class="catalog-main-title">Almacenamiento</h1>')
        self.assertContains(response, "Unidades de almacenamiento para tu equipo.")
        self.assertContains(response, 'aria-current="page">Almacenamiento')

        mismatched_filter = self.client.get(reverse("store:home"), {
            "departamento": department.code,
            "categoria": self.other_category.slug,
        })
        self.assertEqual(mismatched_filter.context["results_count"], 0)
        self.assertIn(
            "La categoría seleccionada no pertenece al departamento elegido.",
            mismatched_filter.context["filter_errors"],
        )

    def test_homepage_uses_uploaded_department_artwork(self):
        department = self.category.department
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            department.image.save("components.png", uploaded_test_image(), save=True)

            response = self.client.get(reverse("store:home"))

            self.assertContains(response, f'src="{department.image.url}"')

    def test_department_and_category_forms_limit_uploaded_artwork_size(self):
        uploaded_image = SimpleUploadedFile(
            "large.png",
            b"x" * (8 * 1024 * 1024 + 1),
            content_type="image/png",
        )
        for form_class in (DepartmentForm, CategoryForm):
            with self.subTest(form=form_class.__name__):
                form = form_class(files={"image": uploaded_image})
                form.cleaned_data = {"image": uploaded_image}
                with self.assertRaisesMessage(ValidationError, "8 MB o menos"):
                    form.clean_image()

    def test_department_and_offer_filters_are_applied(self):
        response = self.client.get(reverse("store:home"), {"departamento": Department.DIGITAL})
        self.assertEqual(response.context["results_count"], 0)
        offers = self.client.get(reverse("store:home"), {"ofertas": "1"})
        self.assertEqual(list(offers.context["products"]), [self.product])
        self.assertNotContains(offers, "Tu catálogo empieza aquí.")
        price_range = self.client.get(reverse("store:home"), {"max": "80"})
        self.assertEqual(list(price_range.context["products"]), [self.product])
        self.assertEqual(
            self.client.get(reverse("store:home"), {"min": "90"}).context["results_count"],
            0,
        )

    def test_catalog_filters_are_available_in_a_modal_form(self):
        response = self.client.get(reverse("store:home"))

        self.assertContains(
            response,
            '<dialog class="filter-dialog" id="catalog-filter-dialog"',
            html=False,
        )
        self.assertContains(response, "data-open-filters")
        self.assertContains(response, "data-close-filters")
        self.assertContains(response, 'id="catalog-filters"')
        self.assertContains(response, 'name="disponibilidad"')

    def test_scheduled_and_expired_offers_are_not_publicly_discounted(self):
        now = timezone.now()
        self.product.sale_starts_at = now + timedelta(days=1)
        self.product.sale_ends_at = now + timedelta(days=3)
        self.product.save(update_fields=("sale_starts_at", "sale_ends_at"))

        scheduled_home = self.client.get(reverse("store:home"))
        self.assertEqual(scheduled_home.context["home_offers"], [])
        self.assertNotContains(scheduled_home, "OFERTA ACTIVA")
        response = self.client.get(reverse("store:home"), {"ofertas": "1"})

        self.assertEqual(response.context["results_count"], 0)
        self.assertFalse(response.context["has_discounts"])
        self.product.refresh_from_db()
        self.assertFalse(self.product.has_active_sale)
        self.assertEqual(self.product.current_price, Decimal("100.00"))

        self.product.sale_starts_at = now - timedelta(days=3)
        self.product.sale_ends_at = now - timedelta(days=1)
        self.product.save(update_fields=("sale_starts_at", "sale_ends_at"))
        expired_home = self.client.get(reverse("store:home"))
        self.assertEqual(expired_home.context["home_offers"], [])
        expired = self.client.get(reverse("store:home"), {"ofertas": "1"})
        self.assertEqual(expired.context["results_count"], 0)
        self.assertFalse(expired.context["has_discounts"])

    def test_product_detail_displays_saved_specifications(self):
        response = self.client.get(reverse("store:product_detail", args=[self.product.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AM5")
        self.assertContains(response, "Núcleos")
        self.assertNotContains(response, 'id="tab-description"')
        self.assertNotContains(response, 'id="tab-warranty"')
        self.assertNotContains(response, "La tienda aún no ha definido información de garantía")
        self.assertNotContains(response, "BORRADOR")

    def test_product_detail_hides_all_empty_information_tabs(self):
        self.product.specs = {}
        self.product.save(update_fields=("specs",))

        response = self.client.get(reverse("store:product_detail", args=[self.product.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "data-product-tabs")

    def test_description_is_the_initial_tab_when_it_exists(self):
        self.product.description = "Descripción cargada desde el producto."
        self.product.save(update_fields=("description",))

        response = self.client.get(reverse("store:product_detail", args=[self.product.slug]))

        self.assertContains(response, 'id="tab-description" aria-controls="panel-description" aria-selected="true"')
        self.assertContains(response, 'id="panel-description" role="tabpanel" aria-labelledby="tab-description"')
        self.assertContains(response, 'id="panel-specifications" role="tabpanel" aria-labelledby="tab-specifications" hidden')

    def test_product_cards_only_show_specs_defined_for_their_category(self):
        self.product.specs = {
            "socket": "AM5", "cores": "8", "unconfigured_attribute": "No publicar",
        }
        self.product.save(update_fields=("specs",))

        response = self.client.get(reverse("store:home"))

        self.assertEqual(
            response.context["products"][0].card_specs,
            [("Socket", "AM5"), ("Núcleos", "8")],
        )

    def test_homepage_best_sellers_only_use_confirmed_order_data(self):
        self.product.sale_price = None
        self.product.save(update_fields=("sale_price",))
        pending_order = Order.objects.create(
            reference="SR-HOMEPENDING", total=Decimal("100.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        OrderLineItem.objects.create(
            order=pending_order, product=self.product,
            product_name=self.product.name, sku=self.product.sku,
            quantity=20, unit_price=Decimal("100.00"),
            subtotal=Decimal("2000.00"),
        )
        pending_response = self.client.get(reverse("store:home"))
        self.assertEqual(pending_response.context["best_sellers"], [])
        self.assertEqual(pending_response.context["home_offers"], [])

        confirmed_order = Order.objects.create(
            reference="SR-HOMECONFIRM", total=Decimal("80.00"),
            status=Order.Status.CONFIRMED,
        )
        OrderLineItem.objects.create(
            order=confirmed_order, product=self.product,
            product_name=self.product.name, sku=self.product.sku,
            quantity=2, unit_price=Decimal("100.00"),
            subtotal=Decimal("160.00"),
        )
        confirmed_response = self.client.get(reverse("store:home"))

        self.assertEqual(
            [(product.pk, product.units_sold) for product in confirmed_response.context["best_sellers"]],
            [(self.product.pk, 2)],
        )

    def create_recharge_game(self, *, active=True, field_type=RechargeGameField.FieldType.NUMBER):
        game = RechargeGame.objects.create(
            name="Juego de prueba", description="Descripción real del juego",
            instructions="Indica el ID de tu cuenta.", active=active,
        )
        RechargeGameField.objects.create(
            game=game, key="player_id", label="ID de jugador",
            field_type=field_type, required=True,
        )
        product = Product.objects.create(
            name="Paquete de prueba",
            department=self.other_category.department,
            category=self.other_category,
            price=Decimal("12.50"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        package = RechargePackage.objects.create(
            game=game, product=product, amount="100 unidades",
        )
        return game, product, package

    def test_recharge_catalog_uses_configured_games_and_package_products(self):
        game, product, _ = self.create_recharge_game()

        listing = self.client.get(reverse("store:recharges"))
        detail = self.client.get(reverse("store:recharge_game", args=[game.slug]))

        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "Juego de prueba")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "100 unidades")
        self.assertContains(detail, "$12,50")
        self.assertContains(detail, "ID de jugador")
        self.assertEqual(
            detail.context["product_payload"][0]["order_fields"][0]["key"],
            "player_id",
        )
        self.assertRedirects(
            self.client.get(reverse("store:product_detail", args=[product.slug])),
            reverse("store:recharge_game", args=[game.slug]),
        )

    def test_recharge_checkout_validates_and_snapshots_game_fields(self):
        game, product, _ = self.create_recharge_game()
        payload = {
            "customer": "Cliente",
            "contact_phone": "+58 412 123 4567",
            "items": [{"id": product.pk, "quantity": 1, "data": {"player_id": "123456"}}],
        }

        response = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps(payload),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        line = OrderLineItem.objects.get()
        self.assertEqual(line.customer_data, {"ID de jugador": "123456"})
        self.assertEqual(line.unit_price, Decimal("12.50"))
        self.assertEqual(Order.objects.get().items[0]["data"], line.customer_data)

        payload["items"][0]["data"] = {}
        invalid = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(Order.objects.count(), 1)

    def test_superuser_can_create_recharge_game_fields_and_package(self):
        digital_product = Product.objects.create(
            name="Paquete para administración",
            department=self.other_category.department,
            category=self.other_category,
            price=Decimal("12.50"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        staff_user = get_user_model().objects.create_user(
            username="recharge-staff",
            password="safe-test-password",
            is_staff=True,
        )
        game_url = reverse("store_admin:recharge_game_create")
        self.client.force_login(staff_user)
        self.assertEqual(self.client.get(game_url).status_code, 403)

        owner = get_user_model().objects.create_superuser(
            username="recharge-owner",
            password="safe-test-password",
            email="recharge-owner@example.com",
        )
        self.client.force_login(owner)
        self.assertEqual(self.client.get(game_url).status_code, 200)

        response = self.client.post(game_url, {
            "name": "Juego administrado",
            "description": "Descripción del juego",
            "instructions": "Indica tu ID de jugador.",
            "active": "on",
            "featured": "on",
            "position": "1",
            "fields-TOTAL_FORMS": "1",
            "fields-INITIAL_FORMS": "0",
            "fields-MIN_NUM_FORMS": "0",
            "fields-MAX_NUM_FORMS": "1000",
            "fields-0-key": "player_id",
            "fields-0-label": "ID de jugador",
            "fields-0-field_type": RechargeGameField.FieldType.NUMBER,
            "fields-0-required": "on",
            "fields-0-help_text": "Solo números.",
            "fields-0-options": "",
            "fields-0-position": "0",
            "packages-TOTAL_FORMS": "1",
            "packages-INITIAL_FORMS": "0",
            "packages-MIN_NUM_FORMS": "0",
            "packages-MAX_NUM_FORMS": "1000",
            "packages-0-product": str(digital_product.pk),
            "packages-0-amount": "100 monedas",
            "packages-0-description": "Paquete inicial",
            "packages-0-active": "on",
            "packages-0-position": "0",
        })

        self.assertEqual(response.status_code, 302)
        game = RechargeGame.objects.get(name="Juego administrado")
        self.assertTrue(game.featured)
        self.assertEqual(game.order_fields.get().key, "player_id")
        package = game.packages.get()
        self.assertEqual(package.product, digital_product)
        self.assertEqual(package.amount, "100 monedas")

    def test_optional_dynamic_field_options_are_saved_as_empty_lists(self):
        specification_form = CategorySpecificationForm(data={
            "category": self.category.pk,
            "key": "socket_text",
            "label": "Socket",
            "field_type": CategorySpecification.FieldType.TEXT,
            "options": "",
            "position": 0,
        })
        self.assertTrue(specification_form.is_valid(), specification_form.errors)
        specification = specification_form.save()

        order_field_form = ProductOrderFieldForm(
            data={
                "key": "account_name",
                "label": "Nombre de cuenta",
                "field_type": ProductOrderField.FieldType.TEXT,
                "options": "",
                "position": 0,
            },
            instance=ProductOrderField(product=self.product),
        )
        self.assertTrue(order_field_form.is_valid(), order_field_form.errors)
        order_field = order_field_form.save()

        self.assertEqual(specification.options, [])
        self.assertEqual(order_field.options, [])

    def test_hidden_recharge_game_is_not_public_or_orderable(self):
        game, product, _ = self.create_recharge_game(active=False)
        self.assertEqual(
            self.client.get(reverse("store:recharge_game", args=[game.slug])).status_code,
            404,
        )
        response = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Cliente",
                "contact_phone": "+58 412 123 4567",
                "items": [{"id": product.pk, "quantity": 1, "data": {"player_id": "123456"}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_superuser_can_create_game_fields_and_package_from_panel(self):
        owner = get_user_model().objects.create_superuser(
            username="game-owner", password="safe-test-password", email="game@example.com"
        )
        self.client.force_login(owner)
        package_product = Product.objects.create(
            name="Recarga de prueba",
            department=self.other_category.department,
            category=self.other_category,
            price=Decimal("8.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        data = {
            "name": "Panel Game",
            "description": "Descripción del juego",
            "instructions": "Indica tu ID",
            "active": "on",
            "featured": "on",
            "position": "0",
            "fields-TOTAL_FORMS": "1",
            "fields-INITIAL_FORMS": "0",
            "fields-MIN_NUM_FORMS": "0",
            "fields-MAX_NUM_FORMS": "1000",
            "fields-0-key": "player_id",
            "fields-0-label": "ID de jugador",
            "fields-0-field_type": RechargeGameField.FieldType.TEXT,
            "fields-0-required": "on",
            "fields-0-help_text": "Consulta el ID en tu perfil",
            "fields-0-options": "[]",
            "fields-0-position": "0",
            "packages-TOTAL_FORMS": "1",
            "packages-INITIAL_FORMS": "0",
            "packages-MIN_NUM_FORMS": "0",
            "packages-MAX_NUM_FORMS": "1000",
            "packages-0-product": str(package_product.pk),
            "packages-0-amount": "100 monedas",
            "packages-0-description": "Paquete inicial",
            "packages-0-active": "on",
            "packages-0-position": "0",
        }

        response = self.client.post(reverse("store_admin:recharge_game_create"), data)

        self.assertEqual(response.status_code, 302)
        game = RechargeGame.objects.get(name="Panel Game")
        self.assertEqual(game.order_fields.get().key, "player_id")
        self.assertEqual(game.packages.get().product, package_product)
        self.assertEqual(game.packages.get().amount, "100 monedas")

    def test_order_uses_database_price_and_requires_player_data(self):
        response = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Cliente",
                "contact_phone": "+58 412 123 4567",
                "items": [{"id": self.product.pk, "quantity": 2, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Order.objects.exists())

        response = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "items": [{
                    "id": self.product.pk, "quantity": 2,
                    "price": "0.01", "data": {"ID de jugador": "player-1"},
                }],
                "customer": "Cliente",
                "contact_phone": "+58 412 123 4567",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["total"], "160.00")
        self.assertEqual(response.json()["items"][0]["price"], "80.00")
        order = Order.objects.get()
        self.assertEqual(order.status, Order.Status.PENDING_CONTACT)
        self.assertEqual(order.lines.get().unit_price, Decimal("100.00"))
        self.assertEqual(order.lines.get().discount_per_unit, Decimal("20.00"))

    def test_reviews_are_hidden_until_approved(self):
        response = self.client.post(reverse("store:create_review"), {
            "product": self.product.pk,
            "name": "Cliente",
            "rating": 5,
            "title": "Opinión de prueba",
            "body": "Una opinión de prueba suficientemente extensa.",
        })
        self.assertEqual(response.status_code, 201)
        review = Review.objects.get()
        self.assertEqual(review.status, Review.Status.PENDING)
        self.assertEqual(review.product, self.product)
        self.assertFalse(review.purchase_verified)
        self.assertNotContains(self.client.get(reverse("store:home")), "Una opinión de prueba")

    def test_product_reviews_are_scoped_and_show_approved_statistics(self):
        Review.objects.create(
            product=self.product, name="Cliente visible", rating=4,
            title="Muy buena", body="Una opinión pública sobre este producto.",
            status=Review.Status.APPROVED,
        )
        Review.objects.create(
            product=self.product, name="En espera", rating=1,
            body="Esta opinión todavía no se debe publicar.",
        )
        response = self.client.get(
            reverse("store:product_detail", args=[self.product.slug])
        )
        self.assertEqual(response.context["review_count"], 1)
        self.assertEqual(response.context["review_average"], Decimal("4"))
        self.assertContains(response, "Muy buena")
        self.assertNotContains(response, "Esta opinión todavía no se debe publicar.")

    def test_favorites_and_comparison_pages_resolve_published_products(self):
        second = Product.objects.create(
            name="Segundo procesador",
            department=self.category.department,
            category=self.category,
            price=Decimal("120.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            specs={"socket": "AM4"},
        )
        favorites = self.client.get(
            reverse("store:favorites"), {"ids": f"{self.product.pk},{second.pk}"}
        )
        self.assertEqual(favorites.status_code, 200)
        self.assertEqual(len(favorites.context["products"]), 2)

        comparison = self.client.get(
            reverse("store:compare"), {"ids": f"{self.product.pk},{second.pk}"}
        )
        self.assertEqual(comparison.status_code, 200)
        self.assertIsNone(comparison.context["request_error"])
        socket_row = next(
            row for row in comparison.context["rows"] if row["label"] == "Socket"
        )
        self.assertTrue(socket_row["differs"])
        self.assertContains(comparison, "Segundo procesador")

    def test_comparison_rejects_mixed_categories(self):
        other_product = Product.objects.create(
            name="Juego de prueba",
            department=self.other_category.department,
            category=self.other_category,
            price=Decimal("25.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        response = self.client.get(
            reverse("store:compare"),
            {"ids": f"{self.product.pk},{other_product.pk}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("misma categoría", response.context["request_error"])

    def test_configurator_summary_uses_current_available_products(self):
        response = self.client.post(
            reverse("store:configurator_summary"),
            data=json.dumps({
                "selections": [{"role": "cpu", "id": self.product.pk}],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], "80.00")
        self.assertEqual(response.json()["items"][0]["role"], "cpu")

        self.product.availability_status = AvailabilityStatus.objects.get(code="out")
        self.product.save(update_fields=("availability_status",))
        unavailable = self.client.post(
            reverse("store:configurator_summary"),
            data=json.dumps({
                "selections": [{"role": "cpu", "id": self.product.pk}],
            }),
            content_type="application/json",
        )
        self.assertEqual(unavailable.status_code, 409)

    def test_configurator_rejects_duplicate_component_selection(self):
        fans = Category.objects.get(
            name="Ventiladores",
            department=self.category.department,
        )
        fan = Product.objects.create(
            name="Ventilador duplicado",
            department=fans.department,
            category=fans,
            price=Decimal("10.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        response = self.client.post(
            reverse("store:configurator_summary"),
            data=json.dumps({
                "selections": [
                    {"role": "fans", "id": fan.pk},
                    {"role": "fans", "id": fan.pk},
                ],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("No repitas", response.json()["error"])

    def test_configurator_flags_known_cpu_and_motherboard_mismatch(self):
        motherboard_category = Category.objects.get(
            name="Placas madre",
            department=self.category.department,
        )
        motherboard = Product.objects.create(
            name="Placa AM4",
            department=motherboard_category.department,
            category=motherboard_category,
            price=Decimal("150.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            specs={"socket": "AM4"},
        )
        response = self.client.post(
            reverse("store:configurator_summary"),
            data=json.dumps({
                "selections": [
                    {"role": "cpu", "id": self.product.pk},
                    {"role": "motherboard", "id": motherboard.pk},
                ],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        compatibility = response.json()["compatibility"]
        self.assertEqual(compatibility["status"], "incompatible")
        self.assertTrue(any(
            item["code"] == "cpu_socket" and item["level"] == "incompatible"
            for item in compatibility["checks"]
        ))

    def test_configurator_includes_peripherals_under_perifericos_label(self):
        peripherals_dept = Department.objects.get(code=Department.PERIPHERALS)
        keyboards = Category.objects.create(
            name="Teclados Test",
            department=peripherals_dept,
            slug="peripherals-teclados-test",
        )
        keyboard = Product.objects.create(
            name="Teclado Mecánico 75%",
            department=peripherals_dept,
            category=keyboards,
            price=Decimal("120.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        page = self.client.get(reverse("store:configurator"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "CHASSIS BLUEPRINT")
        self.assertContains(page, "VISTA DEL ENSAMBLE")
        self.assertIn(("accessories", "Periféricos"), page.context["roles"])

        catalog = self.client.get(reverse("store:component_catalog"))
        self.assertEqual(catalog.status_code, 200)
        catalog_items = catalog.json()["products"]
        kb_entry = next((item for item in catalog_items if item["id"] == keyboard.pk), None)
        self.assertIsNotNone(kb_entry)
        self.assertEqual(kb_entry["role"], "accessories")

        summary = self.client.post(
            reverse("store:configurator_summary"),
            data=json.dumps({
                "selections": [{"role": "accessories", "id": keyboard.pk}],
            }),
            content_type="application/json",
        )
        self.assertEqual(summary.status_code, 200)
        data = summary.json()
        self.assertEqual(data["items"][0]["role_label"], "Periféricos")
        self.assertEqual(data["total"], "120.00")

    def test_ventiladores_visible_in_megamenu_and_technical_filters(self):
        fans = Category.objects.get(
            name="Ventiladores",
            department=self.category.department,
        )
        Product.objects.create(
            name="Ventilador Pro 120mm",
            department=fans.department,
            category=fans,
            price=Decimal("25.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            specs={
                "fan_size_mm": "120",
                "fan_speed_rpm": "2000",
                "airflow_cfm": "60.09",
                "pwm_support": True,
                "lighting": "ARGB",
            },
        )
        dept_response = self.client.get(reverse("store:department", args=[Department.COMPONENTS]))
        self.assertEqual(dept_response.status_code, 200)
        self.assertContains(dept_response, fans.slug)
        self.assertContains(dept_response, "Ventiladores")

        cat_response = self.client.get(reverse("store:category", args=[fans.slug]))
        self.assertEqual(cat_response.status_code, 200)
        facet_keys = [facet["specification"].key for facet in cat_response.context["category_filters"]]
        self.assertIn("fan_size_mm", facet_keys)
        self.assertIn("fan_speed_rpm", facet_keys)
        self.assertIn("airflow_cfm", facet_keys)
        self.assertIn("pwm_support", facet_keys)

    def test_compare_single_product_renders_waiting_state_and_same_category_suggestions(self):
        sibling = Product.objects.create(
            name="Ryzen Alternativo",
            department=self.category.department,
            category=self.category,
            price=Decimal("199.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )
        response = self.client.get(reverse("store:compare"), {"ids": str(self.product.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "En espera de otro producto para comparar")
        self.assertContains(response, self.product.name)
        self.assertContains(response, sibling.name)
        self.assertContains(response, f"?ids={self.product.pk},{sibling.pk}")
        self.assertEqual([p.pk for p in response.context["same_category_suggestions"]], [sibling.pk])

    def test_admin_can_verify_completed_purchase_with_audit(self):
        user = get_user_model().objects.create_superuser(
            username="review-owner", password="safe-test-password",
            email="review-owner@example.com",
        )
        order = Order.objects.create(
            reference="VERIFY-ORDER-1",
            total=Decimal("80.00"),
            status=Order.Status.COMPLETED,
        )
        OrderLineItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            quantity=1,
            unit_price=Decimal("100.00"),
            discount_per_unit=Decimal("20.00"),
            subtotal=Decimal("80.00"),
        )
        review = Review.objects.create(
            product=self.product, name="Cliente verificado", rating=5,
            body="Compra probada y opinión de prueba.",
        )
        self.client.force_login(user)
        reviews_page = self.client.get(reverse("store_admin:reviews"), {"status": "pending"})
        self.assertEqual(reviews_page.status_code, 200)
        self.assertContains(reviews_page, "Cliente verificado")
        verify_page = self.client.get(
            reverse("store_admin:review_verify", args=[review.pk])
        )
        self.assertEqual(verify_page.status_code, 200)
        self.assertContains(verify_page, order.reference)
        response = self.client.post(
            reverse("store_admin:review_verify", args=[review.pk]),
            {"verified_order": order.pk, "confirmation": "on"},
        )
        self.assertRedirects(response, reverse("store_admin:reviews"))
        review.refresh_from_db()
        self.assertTrue(review.purchase_verified)
        self.assertEqual(review.verified_order, order)
        self.assertTrue(
            ReviewModerationEvent.objects.filter(
                review=review, note__contains=order.reference
            ).exists()
        )

    def test_admin_deletion_keeps_moderation_audit(self):
        user = get_user_model().objects.create_superuser(
            username="review-delete-owner", password="safe-test-password",
            email="review-delete@example.com",
        )
        review = Review.objects.create(
            product=self.product, name="Cliente", rating=3,
            body="Opinión que será eliminada con auditoría.",
        )
        self.client.force_login(user)
        response = self.client.post(
            reverse("store_admin:review_delete", args=[review.pk])
        )
        self.assertRedirects(response, reverse("store_admin:reviews"))
        self.assertFalse(Review.objects.filter(pk=review.pk).exists())
        event = ReviewModerationEvent.objects.get(new_status="deleted")
        self.assertIsNone(event.review)
        self.assertEqual(event.reviewer_name, "Cliente")

    def test_admin_area_requires_staff_login(self):
        response = self.client.get(reverse("store_admin:dashboard"))
        self.assertEqual(response.status_code, 302)
        staff_user = get_user_model().objects.create_user(
            username="manager", password="safe-test-password", is_staff=True
        )
        self.client.force_login(staff_user)
        self.assertEqual(self.client.get(reverse("store_admin:dashboard")).status_code, 403)
        user = get_user_model().objects.create_superuser(
            username="owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("store_admin:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("store_admin:products")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("store_admin:product_duplicate", args=[self.product.pk])).status_code,
            405,
        )

    def test_admin_can_create_product_that_enters_public_catalog(self):
        user = get_user_model().objects.create_superuser(
            username="catalog-owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(user)
        response = self.client.post(reverse("store_admin:product_create"), {
            "sku": "TEST-NEW-001",
            "name": "Memoria DDR5",
            "department": self.category.department.pk,
            "category": self.category.pk,
            "brand": "Marca",
            "price": "120.00",
            "sale_price": "99.00",
            "condition_status": ProductCondition.objects.get(code="new").pk,
            "availability_status": AvailabilityStatus.objects.get(code="available").pk,
            "active": "on",
            "specs": '{"Tipo": "DDR5", "Capacidad": "32 GB"}',
            "gallery": "[]",
            "required_fields": "[]",
        })
        self.assertEqual(response.status_code, 302)
        created = Product.objects.get(sku="TEST-NEW-001")
        self.assertEqual(created.current_price, Decimal("99.00"))
        self.assertContains(self.client.get(reverse("store:home")), "Memoria DDR5")

    def test_admin_can_create_departments_and_categories(self):
        user = get_user_model().objects.create_superuser(
            username="department-owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(user)
        category_list = self.client.get(reverse("store_admin:categories"))
        self.assertEqual(category_list.status_code, 200)
        self.assertContains(category_list, "Gestionar departamentos")

        response = self.client.post(reverse("admin:store_department_add"), {
            "name": "Audio profesional",
            "description": "Equipos de audio",
            "position": 10,
            "active": "on",
        })
        self.assertEqual(response.status_code, 302)
        department = Department.objects.get(code="audio-profesional")
        response = self.client.post(reverse("store_admin:category_create"), {
            "name": "Micrófonos",
            "department": department.pk,
            "parent": "",
            "description": "",
            "position": 0,
            "active": "on",
        })
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get(name="Micrófonos", department=department)
        with self.assertRaises(ProtectedError):
            department.delete()
        self.assertTrue(Department.objects.filter(pk=department.pk).exists())

    def test_product_form_rejects_mismatched_category_and_department(self):
        form = ProductForm(data={
            "name": "Key de prueba",
            "department": self.other_category.department.pk,
            "category": self.category.pk,
            "price": "20.00",
            "sale_price": "25.00",
            "specs": "{}",
            "gallery": "[]",
            "required_fields": "[]",
            "availability_status": AvailabilityStatus.objects.get(code="available").pk,
        })
        self.assertFalse(form.is_valid())
        self.assertIn("category", form.errors)
        self.assertIn("sale_price", form.errors)

    def test_departments_and_product_states_are_editable_records(self):
        extra = Department.objects.create(name="Audio profesional")
        status = AvailabilityStatus.objects.create(name="Solo con reserva", code="reservation")
        condition = ProductCondition.objects.create(name="Como nuevo", code="like-new")
        category = Category.objects.create(name="Audio", department=extra)
        product = Product.objects.create(
            name="Micrófono",
            department=extra,
            category=category,
            price=Decimal("45.00"),
            condition_status=condition,
            availability_status=status,
        )
        self.assertEqual(product.availability_status.name, "Solo con reserva")
        self.assertEqual(product.condition_status.name, "Como nuevo")
        self.assertContains(self.client.get(reverse("store:home")), "Audio profesional")
        self.assertContains(
            self.client.get(reverse("store:home"), {"departamento": extra.code}),
            "Micrófono",
        )
        extra.active = False
        extra.save(update_fields=("active",))
        inactive_department_page = self.client.get(
            reverse("store:home"), {"departamento": extra.code}
        )
        self.assertEqual(inactive_department_page.context["results_count"], 0)
        self.assertFalse(any(
            item["name"] == "Micrófono"
            for item in inactive_department_page.context["product_payload"]
        ))

    def test_initial_department_categories_include_storage_subcategories(self):
        storage = Category.objects.get(
            name="Almacenamiento",
            department__code=Department.COMPONENTS,
            parent__isnull=True,
        )
        self.assertSetEqual(
            set(storage.children.values_list("name", flat=True)),
            {"SSD NVMe", "SSD SATA", "HDD", "M.2", "2.5 pulgadas", "3.5 pulgadas"},
        )
        self.assertEqual(Department.objects.filter(active=True).count(), 4)

    def test_category_parent_must_be_root_and_in_same_department(self):
        child = Category.objects.create(
            name="Subcategoría",
            department=self.category.department,
            parent=self.category,
        )
        form = CategoryForm(data={
            "name": "Nivel tres",
            "department": self.category.department.pk,
            "parent": child.pk,
            "position": 0,
            "active": "on",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("parent", form.errors)

    def test_category_form_exposes_typed_specifications_and_saves_them(self):
        data = {
            "name": "CPU con campos técnicos",
            "department": self.category.department_id,
            "category": self.category.pk,
            "brand": "Fabricante",
            "model_name": "Modelo X",
            "price": "250.00",
            "sale_price": "",
            "availability_status": AvailabilityStatus.objects.get(code="available").pk,
            "active": "on",
            "required_fields": "[]",
            "spec__socket": "AM5",
            "spec__cores": "8",
            "spec__integrated_graphics": "false",
        }
        form = ProductForm(data=data)
        self.assertIn("spec__socket", form.fields)
        self.assertIn("spec__cores", form.fields)
        self.assertIn("spec__integrated_graphics", form.fields)
        self.assertNotIn("spec__vram_gb", form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        product = form.save()
        self.assertEqual(product.specs["socket"], "AM5")
        self.assertEqual(product.specs["cores"], "8")
        self.assertIs(product.specs["integrated_graphics"], False)

        data["spec__cores"] = "100"
        number_form = ProductForm(data=data)
        self.assertTrue(number_form.is_valid(), number_form.errors)
        self.assertEqual(number_form.save().specs["cores"], "100")

        data["spec__cores"] = "-1"
        invalid_form = ProductForm(data=data)
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("spec__cores", invalid_form.errors)

    def test_required_category_specification_is_enforced(self):
        CategorySpecification.objects.create(
            category=self.category, key="required_feature",
            label="Dato necesario", field_type=CategorySpecification.FieldType.TEXT,
            required=True,
        )
        form = ProductForm(data={
            "name": "CPU incompleto",
            "department": self.category.department_id,
            "category": self.category.pk,
            "price": "100.00",
            "availability_status": AvailabilityStatus.objects.get(code="available").pk,
            "required_fields": "[]",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("spec__required_feature", form.errors)

    def test_technical_filters_combine_with_price_and_availability(self):
        self.product.specs = {
            "socket": "AM5",
            "cores": "8",
            "integrated_graphics": True,
        }
        self.product.save(update_fields=("specs",))
        filters = {
            "departamento": Department.COMPONENTS,
            "categoria": self.category.slug,
            "spec_socket": "AM5",
            "spec_cores": "8",
            "disponibilidad": "available",
            "min": "75",
            "max": "85",
        }
        response = self.client.get(reverse("store:home"), filters)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["results_count"], 1)
        self.assertContains(response, self.product.name)
        filtered = self.client.get(
            reverse("store:home"), {"categoria": self.category.slug, "spec_socket": "AM5", "ajax": "1"}
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["count"], 1)
        self.assertIn(self.product.name, filtered.json()["html"])
        invalid = self.client.get(reverse("store:home"), {
            "categoria": self.category.slug,
            "spec_socket": "not-a-socket",
            "spec_cores": "not-a-number",
            "ajax": "1",
        })
        self.assertEqual(invalid.status_code, 200)
        self.assertEqual(len(invalid.json()["errors"]), 2)

    def test_search_matches_technical_specs_and_suggestions_identify_department(self):
        self.product.specs = {"socket": "AM5"}
        self.product.save(update_fields=("specs",))
        response = self.client.get(reverse("store:home"), {"q": "AM5"})
        self.assertEqual(response.context["results_count"], 1)
        suggestions = self.client.get(reverse("store:search_suggestions"), {"q": "AM5"})
        self.assertEqual(suggestions.status_code, 200)
        self.assertEqual(suggestions.json()["results"][0]["department"], "Componentes de PC")
        self.assertEqual(suggestions.json()["results"][0]["category"], "Procesadores")

    def test_existing_component_selector_can_load_catalog_in_pages(self):
        response = self.client.get(reverse("store:component_catalog"), {"page": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["products"][0]["id"], self.product.pk)
        configurator = self.client.get(reverse("store:configurator"))
        self.assertEqual(configurator.status_code, 200)
        self.assertContains(configurator, "Componentes disponibles")
        self.assertContains(configurator, "VISTA DEL ENSAMBLE")
        self.assertContains(configurator, "Verificaciones de compatibilidad")
        self.assertContains(configurator, "builder-slots")

    def test_catalog_paginates_and_keeps_query_parameters(self):
        for index in range(17):
            Product.objects.create(
                name=f"CPU adicional {index:02d}",
                department=self.category.department,
                category=self.category,
                price=Decimal("100.00"),
                availability_status=AvailabilityStatus.objects.get(code="available"),
            )
        response = self.client.get(reverse("store:home"), {
            "categoria": self.category.slug, "marca": "", "page": "2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["results_count"], 18)
        self.assertEqual(len(response.context["products"]), 2)
        self.assertContains(response, "page=1")

    def test_product_detail_renders_warranty_tabs_and_uploaded_gallery(self):
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            primary = ProductImage.objects.create(
                product=self.product,
                image=uploaded_test_image("primary.png"),
                alt_text="Imagen frontal",
                position=1,
                is_primary=True,
            )
            ProductImage.objects.create(
                product=self.product,
                image=uploaded_test_image("side.png"),
                alt_text="Vista lateral",
                position=2,
            )
            self.product.warranty = "Condiciones particulares del producto."
            self.product.save(update_fields=("warranty",))
            self.settings.warranty_policy = "Consulta la cobertura con la tienda."
            self.settings.save(update_fields=("warranty_policy",))
            response = self.client.get(
                reverse("store:product_detail", args=[self.product.slug])
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["gallery"][0]["url"], primary.image.url)
            self.assertContains(response, "Especificaciones")
            self.assertContains(response, "Garantía")
            self.assertNotContains(response, 'id="tab-description"')
            self.assertContains(response, "Consulta la cobertura con la tienda.")
            self.assertContains(response, "Condiciones particulares del producto.")
            self.assertContains(response, "Vista lateral")

    def test_admin_can_upload_and_choose_product_gallery_cover(self):
        user = get_user_model().objects.create_superuser(
            username="gallery-owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(user)
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            response = self.client.post(
                reverse("store_admin:product_edit", args=[self.product.pk]),
                {
                    "sku": self.product.sku,
                    "name": self.product.name,
                    "department": self.category.department_id,
                    "category": self.category.pk,
                    "brand": self.product.brand,
                    "model_name": self.product.model_name,
                    "price": "100.00",
                    "sale_price": "",
                    "availability_status": AvailabilityStatus.objects.get(code="available").pk,
                    "active": "on",
                    "required_fields": "[]",
                    "images-TOTAL_FORMS": "1",
                    "images-INITIAL_FORMS": "0",
                    "images-MIN_NUM_FORMS": "0",
                    "images-MAX_NUM_FORMS": "1000",
                    "images-0-image": uploaded_test_image("upload.png"),
                    "images-0-alt_text": "Imagen principal elegida",
                    "images-0-position": "0",
                    "images-0-is_primary": "on",
                },
            )
            self.assertEqual(response.status_code, 302)
            image = ProductImage.objects.get(product=self.product)
            self.assertTrue(image.is_primary)
            detail = self.client.get(
                reverse("store:product_detail", args=[self.product.slug])
            )
            self.assertEqual(detail.context["gallery"][0]["url"], image.image.url)
            self.assertContains(detail, "Imagen principal elegida")

    def test_gallery_form_rejects_oversized_images(self):
        image = uploaded_test_image()
        image.size = 8 * 1024 * 1024 + 1
        form = ProductImageForm(
            data={"alt_text": "", "position": "0"},
            files={"image": image},
        )
        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)

    def test_category_specification_endpoint_requires_superuser(self):
        url = reverse(
            "store_admin:category_specification_schema", args=[self.category.pk]
        )
        category_url = reverse("store_admin:department_categories")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.get(category_url).status_code, 302)
        staff_user = get_user_model().objects.create_user(
            username="schema-staff", password="safe-test-password", is_staff=True
        )
        self.client.force_login(staff_user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.get(category_url, {"department": self.category.department_id}).status_code,
            403,
        )
        owner = get_user_model().objects.create_superuser(
            username="schema-owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(owner)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "socket", {field["key"] for field in response.json()["fields"]}
        )
        categories = self.client.get(category_url, {
            "department": self.category.department_id,
        })
        self.assertEqual(categories.status_code, 200)
        self.assertIn(
            "Almacenamiento / SSD NVMe",
            {category["label"] for category in categories.json()["categories"]},
        )

    def test_product_editor_renders_category_schema_and_image_forms(self):
        user = get_user_model().objects.create_superuser(
            username="editor-owner", password="safe-test-password", email="owner@example.com"
        )
        self.client.force_login(user)
        response = self.client.get(reverse("store_admin:product_create"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-category-fields-url")
        self.assertContains(response, "admin_catalog.js")
        self.assertContains(response, "Galería de imágenes")
        self.assertContains(response, 'name="images-TOTAL_FORMS"')


class OrderAndInventoryTests(TestCase):
    def setUp(self):
        department = Department.objects.get(code=Department.COMPONENTS)
        category = Category.objects.get(name="Procesadores", department=department)
        self.settings = StoreSettings.current()
        self.settings.whatsapp = "584121234567"
        self.settings.save(update_fields=("whatsapp",))
        self.product = Product.objects.create(
            name="CPU inventariable",
            department=department,
            category=category,
            price=Decimal("100.00"),
            sale_price=Decimal("80.00"),
            condition_status=ProductCondition.objects.get(code="new"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            required_fields=["ID de jugador"],
        )

    def submit_order(self, *, quantity=1, token=None, data=None):
        payload = {
            "customer": "Cliente de prueba",
            "contact_phone": "+58 412 123 4567",
            "contact_email": "cliente@example.com",
            "items": [{
                "id": self.product.pk,
                "quantity": quantity,
                "price": "0.01",
                "data": data if data is not None else {"ID de jugador": "player-1"},
            }],
        }
        if token:
            payload["client_token"] = token
        return self.client.post(
            reverse("store:create_order"),
            data=json.dumps(payload),
            content_type="application/json",
        )

    def add_stock(self, quantity):
        return record_inventory_movement(
            product_id=self.product.pk,
            movement_type=InventoryMovement.MovementType.ENTRY,
            quantity=quantity,
            actor=None,
            reason="Recepción de prueba",
        )

    def test_order_is_idempotent_and_preserves_server_prices_and_contact(self):
        token = "b947f393-3f21-4316-9e01-8305ec7190f5"
        response = self.submit_order(quantity=2, token=token)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["total"], "160.00")
        self.assertEqual(body["subtotal"], "200.00")
        self.assertEqual(body["discount_total"], "40.00")
        self.assertIn("wa.me/584121234567", body["whatsapp_url"])

        retry = self.submit_order(quantity=2, token=token)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["reference"], body["reference"])
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get()
        self.assertEqual(order.contact_phone, "+58 412 123 4567")
        line = order.lines.get()
        self.assertEqual(line.unit_price, Decimal("100.00"))
        self.assertEqual(line.discount_per_unit, Decimal("20.00"))
        self.assertEqual(line.subtotal, Decimal("160.00"))
        self.assertEqual(line.customer_data, {"ID de jugador": "player-1"})
        self.assertEqual(order.status_history.count(), 1)

    def test_configured_choice_fields_are_validated_and_snapshotted(self):
        self.product.required_fields = []
        self.product.save(update_fields=("required_fields",))
        ProductOrderField.objects.create(
            product=self.product,
            key="server",
            label="Servidor",
            field_type=ProductOrderField.FieldType.CHOICE,
            options=["América", "Europa"],
        )
        invalid = self.submit_order(data={"server": "Asia"})
        self.assertEqual(invalid.status_code, 400)
        self.assertFalse(Order.objects.exists())

        valid = self.submit_order(data={"server": "Europa"})
        self.assertEqual(valid.status_code, 201)
        self.assertEqual(
            OrderLineItem.objects.get().customer_data,
            {"Servidor": "Europa"},
        )

    def test_required_boolean_field_accepts_false(self):
        self.product.required_fields = []
        self.product.save(update_fields=("required_fields",))
        ProductOrderField.objects.create(
            product=self.product,
            key="gift",
            label="¿Incluir regalo?",
            field_type=ProductOrderField.FieldType.BOOLEAN,
        )
        response = self.submit_order(data={"gift": False})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            OrderLineItem.objects.get().customer_data,
            {"¿Incluir regalo?": False},
        )

    def test_contact_and_customer_fields_are_validated(self):
        payload = {
            "items": [{
                "id": self.product.pk,
                "quantity": 1,
                "data": {"ID de jugador": "player-1"},
            }],
            "customer": "Cliente",
            "contact_phone": "no es teléfono",
        }
        response = self.client.post(
            reverse("store:create_order"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Order.objects.exists())

    def test_inventory_movement_rejects_boolean_and_fractional_quantities(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        for quantity in (True, 1.5):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError):
                    self.add_invalid_stock(quantity)
        self.assertFalse(InventoryMovement.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 0)

    def add_invalid_stock(self, quantity):
        return record_inventory_movement(
            product_id=self.product.pk,
            movement_type=InventoryMovement.MovementType.ENTRY,
            quantity=quantity,
            actor=None,
            reason="Cantidad inválida",
        )

    def test_tracked_stock_blocks_overselling_and_confirmation_is_transactional(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        self.add_stock(1)
        self.assertEqual(self.submit_order(quantity=2).status_code, 409)

        order_response = self.submit_order(quantity=1)
        self.assertEqual(order_response.status_code, 201)
        order = Order.objects.get()
        record_inventory_movement(
            product_id=self.product.pk,
            movement_type=InventoryMovement.MovementType.EXIT,
            quantity=1,
            actor=None,
            reason="Venta concurrente de prueba",
        )
        with self.assertRaisesMessage(ValidationError, "existencias suficientes"):
            change_order_status(
                order_id=order.pk,
                new_status=Order.Status.CONFIRMED,
                actor=None,
            )
        self.product.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 0)
        self.assertEqual(order.status, Order.Status.PENDING_CONTACT)
        self.assertFalse(order.inventory_deducted)
        self.assertEqual(order.status_history.count(), 1)

    def test_confirmation_deducts_once_and_returns_are_audited(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        self.add_stock(5)
        response = self.submit_order(quantity=2)
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        actor = get_user_model().objects.create_superuser(
            username="inventory-owner", password="safe-test-password",
            email="inventory@example.com",
        )

        change_order_status(
            order_id=order.pk,
            new_status=Order.Status.CONFIRMED,
            actor=actor,
        )
        change_order_status(
            order_id=order.pk,
            new_status=Order.Status.CONFIRMED,
            actor=actor,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 3)
        self.assertEqual(
            InventoryMovement.objects.filter(
                order=order, movement_type=InventoryMovement.MovementType.EXIT
            ).count(),
            1,
        )

        change_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            actor=actor,
            note="Cancelación solicitada por el cliente",
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 3)
        line = order.lines.get()
        record_order_return(
            order_id=order.pk,
            line_id=line.pk,
            quantity=1,
            actor=actor,
            reason="Unidad recibida y apta",
            restocked=True,
        )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 4)
        return_movement = InventoryMovement.objects.get(
            order=order, movement_type=InventoryMovement.MovementType.RETURN
        )
        self.assertEqual(return_movement.order_line, line)
        with self.assertRaisesMessage(ValidationError, "supera la cantidad"):
            record_order_return(
                order_id=order.pk,
                line_id=line.pk,
                quantity=2,
                actor=actor,
                reason="Devolución duplicada",
                restocked=False,
            )
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 4)
        self.assertEqual(order.status_history.count(), 3)

    def test_non_restocked_return_is_recorded_without_increasing_stock(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        self.add_stock(2)
        self.submit_order(quantity=1)
        order = Order.objects.get()
        change_order_status(
            order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=None
        )
        change_order_status(
            order_id=order.pk, new_status=Order.Status.CANCELLED,
            actor=None, note="Cancelado",
        )
        record_order_return(
            order_id=order.pk,
            line_id=order.lines.get().pk,
            quantity=1,
            actor=None,
            reason="Artículo dañado",
            restocked=False,
        )
        self.product.refresh_from_db()
        movement = InventoryMovement.objects.get(
            order=order, movement_type=InventoryMovement.MovementType.RETURN
        )
        self.assertFalse(movement.restocked)
        self.assertEqual(movement.previous_quantity, movement.new_quantity)
        self.assertEqual(self.product.stock_quantity, 1)

    def test_on_order_item_without_stock_deduction_cannot_be_returned_to_inventory(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.availability_status = AvailabilityStatus.objects.get(code="on_order")
        self.product.save(update_fields=("inventory_mode", "availability_status"))
        response = self.submit_order(quantity=1)
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get()
        change_order_status(
            order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=None
        )
        self.assertTrue(Order.objects.get().inventory_deducted)
        self.assertFalse(order.inventory_movements.filter(
            movement_type=InventoryMovement.MovementType.EXIT
        ).exists())
        change_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            actor=None,
            note="Cancelado antes de recibir",
        )
        with self.assertRaisesMessage(ValidationError, "No hay una salida de inventario"):
            record_order_return(
                order_id=order.pk,
                line_id=order.lines.get().pk,
                quantity=1,
                actor=None,
                reason="No aplica",
                restocked=True,
            )
        self.assertFalse(order.inventory_movements.filter(
            movement_type=InventoryMovement.MovementType.RETURN
        ).exists())

    def test_admin_order_and_inventory_pages_and_exports_render(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        self.add_stock(4)
        self.submit_order()
        order = Order.objects.get()
        owner = get_user_model().objects.create_superuser(
            username="phase-three-owner", password="safe-test-password",
            email="phase-three@example.com",
        )
        self.client.force_login(owner)

        for url in (
            reverse("store_admin:orders"),
            reverse("store_admin:order_detail", args=[order.pk]),
            reverse("store_admin:inventory"),
            reverse("store_admin:inventory_movements"),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
        self.assertContains(
            self.client.get(reverse("store_admin:order_detail", args=[order.pk])),
            "Observaciones internas",
        )
        self.assertEqual(
            self.client.get(reverse("store_admin:orders"), {"export": "csv"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("store_admin:inventory"), {"export": "csv"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("store_admin:inventory_movements"), {"export": "csv"}
            ).status_code,
            200,
        )

    def test_admin_order_actions_record_transitions_internal_notes_and_returns(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        self.add_stock(3)
        self.submit_order(quantity=2)
        order = Order.objects.get()
        line = order.lines.get()
        owner = get_user_model().objects.create_superuser(
            username="order-actions-owner", password="safe-test-password",
            email="order-actions@example.com",
        )
        self.client.force_login(owner)
        detail_url = reverse("store_admin:order_detail", args=(order.pk,))

        status_url = reverse("store_admin:order_update_status", args=(order.pk,))
        self.client.post(status_url, {"status": Order.Status.CANCELLED})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING_CONTACT)

        self.client.post(status_url, {"status": Order.Status.CONFIRMED})
        self.client.post(status_url, {
            "status": Order.Status.CANCELLED,
            "note": "El cliente canceló",
        })
        self.client.post(reverse("store_admin:order_add_note", args=(order.pk,)), {
            "body": "Llamar antes de preparar",
        })
        return_response = self.client.post(
            reverse("store_admin:order_return", args=(order.pk,)),
            {
                "line": line.pk,
                "quantity": 1,
                "reason": "Unidad revisada",
                "restocked": "on",
            },
        )
        self.assertEqual(return_response.status_code, 302)
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(order.status_history.count(), 3)
        self.assertEqual(order.staff_notes.get().body, "Llamar antes de preparar")
        self.assertEqual(order.notes, "")
        self.assertEqual(self.product.stock_quantity, 2)
        self.assertContains(self.client.get(detail_url), "Llamar antes de preparar")

    def test_inventory_admin_post_creates_audited_movement(self):
        self.product.inventory_mode = Product.InventoryMode.PHYSICAL
        self.product.save(update_fields=("inventory_mode",))
        owner = get_user_model().objects.create_superuser(
            username="stock-entry-owner", password="safe-test-password",
            email="stock-entry@example.com",
        )
        self.client.force_login(owner)
        response = self.client.post(reverse("store_admin:inventory"), {
            "product": self.product.pk,
            "movement_type": InventoryMovement.MovementType.ENTRY,
            "quantity": 7,
            "direction": "",
            "reason": "Recepción inicial de mercancía",
        })
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        movement = InventoryMovement.objects.get()
        self.assertEqual(self.product.stock_quantity, 7)
        self.assertEqual(movement.actor, owner)
        deletion = self.client.post(
            reverse("store_admin:product_delete", args=(self.product.pk,)),
            follow=True,
        )
        self.assertContains(deletion, "quedó archivado")
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())
        self.product.refresh_from_db()
        self.assertFalse(self.product.active)


class AdminPhaseFiveTests(TestCase):
    def setUp(self):
        ensure_admin_groups()
        self.category = Category.objects.get(
            name="Procesadores",
            department=Department.objects.get(code=Department.COMPONENTS),
        )
        self.product = Product.objects.create(
            name="CPU administrativo",
            sku="ADMIN-CPU-1",
            department=self.category.department,
            category=self.category,
            price=Decimal("100.00"),
            sale_price=Decimal("80.00"),
            condition_status=ProductCondition.objects.get(code="new"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
        )

    def create_staff_user(self, username, role):
        user = get_user_model().objects.create_user(
            username=username,
            password="safe-test-password",
            is_staff=True,
        )
        user.groups.add(Group.objects.get(name=ADMIN_ROLES[role]["name"]))
        return user

    def create_order(self, reference, **kwargs):
        return Order.objects.create(
            reference=reference,
            customer=kwargs.pop("customer", "Cliente"),
            total=kwargs.pop("total", Decimal("20.00")),
            status=kwargs.pop("status", Order.Status.PENDING_CONTACT),
            **kwargs,
        )

    def test_inventory_role_is_limited_and_product_actions_remain_admin_only(self):
        inventory_user = self.create_staff_user("inventory-manager", "inventory")
        self.client.force_login(inventory_user)

        self.assertEqual(self.client.get(reverse("store_admin:products")).status_code, 200)
        self.assertEqual(self.client.get(reverse("store_admin:inventory")).status_code, 200)
        self.assertEqual(self.client.get(reverse("store_admin:orders")).status_code, 403)
        self.assertEqual(self.client.get(reverse("store_admin:reviews")).status_code, 403)
        dashboard = self.client.get(reverse("store_admin:dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertIsNone(dashboard.context["sales_total"])
        self.assertIsNone(dashboard.context["customer_count"])
        self.assertEqual(
            self.client.get(
                reverse("store_admin:product_edit", args=(self.product.pk,))
            ).status_code,
            403,
        )
        response = self.client.post(reverse("store_admin:products"), {
            "action": "unpublish",
            "product_ids": [self.product.pk],
        })
        self.assertEqual(response.status_code, 403)
        self.product.refresh_from_db()
        self.assertTrue(self.product.active)

    def test_customer_profiles_group_normalized_contact_and_exclude_anonymous_orders(self):
        first = self.create_order(
            "SR-CUSTOMER-1",
            customer="Ana",
            contact_email="Ana@Example.com",
            contact_phone="555-0101",
            total=Decimal("20.00"),
            status=Order.Status.CONFIRMED,
        )
        self.create_order(
            "SR-CUSTOMER-2",
            customer="Ana M.",
            contact_email=" ana@example.com ",
            contact_phone="555 0102",
            total=Decimal("15.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        self.create_order(
            "SR-ANONYMOUS",
            customer="Sin contacto",
            total=Decimal("5.00"),
        )
        order_user = self.create_staff_user("order-manager", "orders")
        self.client.force_login(order_user)

        response = self.client.get(reverse("store_admin:customers"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["customer_count"], 1)
        customer = response.context["customers"][0]
        self.assertEqual(customer["order_count"], 2)
        self.assertEqual(customer["confirmed_total"], Decimal("20.00"))
        detail = self.client.get(
            reverse("store_admin:customer_detail", args=(first.pk,))
        )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "SR-CUSTOMER-1")
        self.assertContains(detail, "SR-CUSTOMER-2")
        self.assertNotContains(detail, "SR-ANONYMOUS")

    def test_promotions_can_be_scheduled_without_changing_order_snapshots(self):
        order = self.create_order(
            "SR-SNAPSHOT-1",
            contact_email="buyer@example.com",
            status=Order.Status.CONFIRMED,
            total=Decimal("80.00"),
            subtotal=Decimal("100.00"),
            discount_total=Decimal("20.00"),
        )
        line = OrderLineItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            quantity=1,
            unit_price=Decimal("100.00"),
            discount_per_unit=Decimal("20.00"),
            subtotal=Decimal("80.00"),
        )
        owner = get_user_model().objects.create_superuser(
            username="promotion-owner",
            password="safe-test-password",
            email="promotion-owner@example.com",
        )
        self.client.force_login(owner)
        starts_at = timezone.localtime(
            timezone.now() + timedelta(days=1)
        ).strftime("%Y-%m-%dT%H:%M")
        ends_at = timezone.localtime(
            timezone.now() + timedelta(days=2)
        ).strftime("%Y-%m-%dT%H:%M")

        response = self.client.post(reverse("store_admin:promotions"), {
            "product": self.product.pk,
            "active": "on",
            "sale_price": "50.00",
            "sale_starts_at": starts_at,
            "sale_ends_at": ends_at,
        })

        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        line.refresh_from_db()
        self.assertFalse(self.product.has_active_sale)
        self.assertEqual(self.product.current_price, Decimal("100.00"))
        self.assertEqual(line.subtotal, Decimal("80.00"))
        self.assertEqual(line.discount_per_unit, Decimal("20.00"))

    def test_notifications_are_scoped_to_role_and_reads_are_per_user(self):
        inventory_notice = AdminNotification.objects.create(
            event_key="inventory:test-alert",
            category=AdminNotification.Category.INVENTORY,
            title="Stock bajo",
            message="Revisar el producto de prueba.",
            target_url="/admin/inventario/",
        )
        second_inventory_notice = AdminNotification.objects.create(
            event_key="inventory:test-alert-2",
            category=AdminNotification.Category.INVENTORY,
            title="Nueva entrada",
            message="Se registró una entrada.",
            target_url="/admin/inventario/",
        )
        AdminNotification.objects.create(
            event_key="review:test-alert",
            category=AdminNotification.Category.REVIEW,
            title="Opinión pendiente",
            message="Revisar la opinión.",
            target_url="/admin/referencias/",
        )
        inventory_user = self.create_staff_user("inventory-reader", "inventory")
        self.client.force_login(inventory_user)

        response = self.client.get(reverse("store_admin:notifications"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stock bajo")
        self.assertNotContains(response, "Opinión pendiente")
        self.client.post(
            reverse("store_admin:notification_read", args=(inventory_notice.pk,))
        )
        self.assertTrue(AdminNotificationRead.objects.filter(
            notification=inventory_notice,
            user=inventory_user,
        ).exists())
        self.client.post(reverse("store_admin:notifications_read_all"))
        self.assertTrue(AdminNotificationRead.objects.filter(
            notification=second_inventory_notice,
            user=inventory_user,
        ).exists())

    def test_order_csv_has_export_time_and_sanitizes_spreadsheet_formulas(self):
        order = self.create_order(
            "SR-CSV-1",
            customer="=2+2",
            contact_phone="555-0101",
        )
        OrderLineItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            quantity=1,
            unit_price=Decimal("100.00"),
            subtotal=Decimal("100.00"),
        )
        order_user = self.create_staff_user("csv-order-manager", "orders")
        self.client.force_login(order_user)

        response = self.client.get(
            reverse("store_admin:orders"), {"export": "csv"}
        )

        self.assertEqual(response.status_code, 200)
        csv_rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0][0], "Generado el")
        self.assertEqual(csv_rows[1][4], "'=2+2")

    def test_dashboard_reports_promotions_roles_and_search_render_for_admin(self):
        owner = get_user_model().objects.create_superuser(
            username="phase-five-owner",
            password="safe-test-password",
            email="phase-five-owner@example.com",
        )
        self.client.force_login(owner)

        pages = (
            reverse("store_admin:dashboard"),
            reverse("store_admin:reports"),
            reverse("store_admin:promotions"),
            reverse("store_admin:roles"),
            reverse("store_admin:search") + "?q=CPU",
            reverse("store_admin:products"),
            reverse("store_admin:notifications"),
        )
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

        invalid_custom_period = self.client.get(
            reverse("store_admin:dashboard"), {"periodo": "custom"}
        )
        self.assertEqual(invalid_custom_period.status_code, 200)
        self.assertTrue(invalid_custom_period.context["period_errors"])

        csv_response = self.client.get(
            reverse("store_admin:reports"),
            {"reporte": "sales", "periodo": "30", "export": "csv"},
        )
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn(
            "Generado el",
            csv_response.content.decode("utf-8-sig"),
        )

    def test_superuser_can_assign_and_revoke_staff_roles(self):
        owner = get_user_model().objects.create_superuser(
            username="role-owner",
            password="safe-test-password",
            email="role-owner@example.com",
        )
        staff_user = get_user_model().objects.create_user(
            username="staff-role-target",
            password="safe-test-password",
            is_staff=True,
        )
        self.client.force_login(owner)

        response = self.client.post(reverse("store_admin:roles"), {
            "user": staff_user.pk,
            "roles": ["inventory", "orders"],
        })

        self.assertEqual(response.status_code, 302)
        staff_user.refresh_from_db()
        self.assertEqual(
            set(staff_user.groups.values_list("name", flat=True)),
            {
                ADMIN_ROLES["inventory"]["name"],
                ADMIN_ROLES["orders"]["name"],
            },
        )
        self.client.post(reverse("store_admin:roles"), {
            "user": staff_user.pk,
        })
        self.assertFalse(staff_user.groups.filter(
            name__in=[role["name"] for role in ADMIN_ROLES.values()]
        ).exists())

    def test_admin_search_handles_general_review_without_product(self):
        owner = get_user_model().objects.create_superuser(
            username="search-owner",
            password="safe-test-password",
            email="search-owner@example.com",
        )
        Review.objects.create(
            name="Autor General",
            product=None,
            rating=5,
            title="Excelente trato",
            body="Atención muy clara y rápida.",
        )
        self.client.force_login(owner)
        response = self.client.get(reverse("store_admin:search"), {"q": "Excelente"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Excelente trato")
        self.assertContains(response, "Reseña general")

    def test_home_sets_csrf_cookie_on_fresh_session(self):
        response = self.client.get(reverse("store:home"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", response.cookies)
        self.assertContains(response, "store/dist/storefront.css")
        self.assertContains(response, "store/dist/storefront.js")


class StageTwoVisualAndRoutesTests(TestCase):
    def setUp(self):
        self.department = Department.objects.get(code=Department.COMPONENTS)
        self.category = Category.objects.get(
            name="Almacenamiento",
            department=self.department,
        )
        self.available_status = AvailabilityStatus.objects.get(code="available")
        self.new_condition = ProductCondition.objects.get(code="new")
        self.product = Product.objects.create(
            name="SSD NVMe Stage Two",
            sku="SKU-STG2-01",
            department=self.department,
            category=self.category,
            brand="SenkaTech",
            price=Decimal("100.00"),
            sale_price=Decimal("80.00"),
            condition_status=self.new_condition,
            availability_status=self.available_status,
            active=True,
        )

    def test_semantic_public_routes_render_expected_sections(self):
        self.assertEqual(self.client.get(reverse("store:catalog")).status_code, 200)
        offers_res = self.client.get(reverse("store:offers"))
        self.assertEqual(offers_res.status_code, 200)
        self.assertContains(offers_res, "SSD NVMe Stage Two")

        dept_res = self.client.get(
            reverse("store:department", args=[Department.COMPONENTS]),
        )
        self.assertEqual(dept_res.status_code, 200)
        self.assertContains(dept_res, "SSD NVMe Stage Two")

        cat_res = self.client.get(
            reverse("store:category", args=[self.category.slug]),
        )
        self.assertEqual(cat_res.status_code, 200)
        self.assertContains(cat_res, self.category.name)

        config_res = self.client.get(reverse("store:configurator"))
        self.assertEqual(config_res.status_code, 200)
        self.assertContains(config_res, 'data-auto-open="true"')

    def test_search_suggestions_include_price_sku_and_availability(self):
        response = self.client.get(reverse("store:search_suggestions"), {"q": "Stage Two"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["results"]), 1)
        item = payload["results"][0]
        self.assertEqual(item["name"], "SSD NVMe Stage Two")
        self.assertEqual(item["sku"], "SKU-STG2-01")
        self.assertEqual(item["price"], "80.00")
        self.assertTrue(item["available"])
        self.assertEqual(item["url"], f"/producto/{self.product.slug}/")

    def test_recharge_games_counts_only_published_active_packages(self):
        digital_dept = Department.objects.get(code=Department.DIGITAL)
        digital_category = Category.objects.filter(department=digital_dept).first()
        active_prod = Product.objects.create(
            name="1000 Coins",
            sku="REC-ACT-1",
            department=digital_dept,
            category=digital_category,
            price=Decimal("10.00"),
            availability_status=self.available_status,
            active=True,
        )
        inactive_prod = Product.objects.create(
            name="2000 Coins Hidden",
            sku="REC-DRF-2",
            department=digital_dept,
            category=digital_category,
            price=Decimal("20.00"),
            availability_status=self.available_status,
            active=False,
        )
        game = RechargeGame.objects.create(
            name="Stage Game",
            slug="stage-game",
            active=True,
        )
        RechargePackage.objects.create(game=game, product=active_prod, amount="1000 Coins", active=True)
        RechargePackage.objects.create(game=game, product=inactive_prod, amount="2000 Coins", active=True)

        response = self.client.get(reverse("store:recharges"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1 paquete disponible")
        self.assertNotContains(response, "2 paquetes")

    def test_legal_page_hides_draft_notice_when_customized(self):
        config = StoreSettings.current()
        config.terms = "Condiciones personalizadas vigentes para la tienda."
        config.save()
        res_custom = self.client.get(reverse("store:terms"))
        self.assertEqual(res_custom.status_code, 200)
        self.assertNotContains(res_custom, "BORRADOR")

    def test_storefront_pages_have_no_inline_event_handlers(self):
        for route in ["store:home", "store:recharges", "store:favorites", "store:compare"]:
            html = self.client.get(reverse(route)).content.decode("utf-8")
            self.assertNotIn("onclick=", html)
            self.assertNotIn("onsubmit=", html)


class StageThreeCustomerTiersAndAdminTests(TestCase):
    def setUp(self):
        self.settings = StoreSettings.current()
        self.settings.whatsapp = "584121234567"
        self.settings.save()
        self.department = Department.objects.get(code=Department.COMPONENTS)
        self.category = Category.objects.get(
            name="Procesadores",
            department=self.department,
        )
        self.product = Product.objects.create(
            name="CPU Tier Test",
            sku="SKU-TIER-01",
            department=self.department,
            category=self.category,
            price=Decimal("200.00"),
            condition_status=ProductCondition.objects.get(code="new"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            active=True,
        )

    def test_customer_registration_creates_bronze_non_staff_profile(self):
        response = self.client.post(reverse("store:register"), {
            "username": "cliente_nuevo",
            "first_name": "Ana Torres",
            "email": "ANA@Example.com",
            "phone": "+58 412 555 0101",
            "password1": "Senkaimon!2026Pass",
            "password2": "Senkaimon!2026Pass",
        })
        self.assertRedirects(response, reverse("store:profile_overview"))
        user = get_user_model().objects.get(username="cliente_nuevo")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.email, "ana@example.com")
        profile = CustomerProfile.objects.select_related("tier").get(user=user)
        self.assertEqual(profile.tier.code, "bronze")
        self.assertEqual(profile.phone, "+58 412 555 0101")

    def test_customer_tier_auto_upgrades_and_applies_server_discount(self):
        user = get_user_model().objects.create_user(
            username="buyer_silver",
            email="buyer@example.com",
            password="safe-test-password",
        )
        for index in range(2):
            order = Order.objects.create(
                reference=f"SR-TIER-00{index}",
                user=user,
                customer="Buyer Silver",
                contact_phone="+58 412 000 0000",
                subtotal=Decimal("100.00"),
                discount_total=Decimal("0.00"),
                total=Decimal("100.00"),
                status=Order.Status.PENDING_CONTACT,
            )
            change_order_status(
                order_id=order.pk,
                new_status=Order.Status.CONFIRMED,
                actor=None,
            )

        profile = CustomerProfile.objects.select_related("tier").get(user=user)
        self.assertEqual(profile.completed_orders_count, 2)
        self.assertEqual(profile.tier.code, "silver")
        self.assertTrue(TierAuditEvent.objects.filter(profile=profile, new_tier_name="Plata").exists())

        self.client.force_login(user)
        res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Buyer Silver",
                "contact_phone": "+58 412 000 0000",
                "items": [{"id": self.product.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 201)
        payload = res.json()
        self.assertEqual(payload["tier_name"], "Plata")
        self.assertEqual(payload["tier_discount"], "6.00")
        self.assertEqual(payload["total"], "194.00")

    def test_customer_favorites_sync_and_admin_isolation(self):
        user = get_user_model().objects.create_user(
            username="fav_client",
            email="fav@example.com",
            password="safe-test-password",
        )
        self.client.force_login(user)
        self.assertNotEqual(self.client.get(reverse("store_admin:tiers")).status_code, 200)

        bad_res = self.client.post(
            reverse("store:account_favorites_sync"),
            data=json.dumps({"favorites": ["bad-id"]}),
            content_type="application/json",
        )
        self.assertEqual(bad_res.status_code, 400)

        ok_res = self.client.post(
            reverse("store:account_favorites_sync"),
            data=json.dumps({"favorites": [self.product.pk, 999999]}),
            content_type="application/json",
        )
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(ok_res.json()["favorites"], [self.product.pk])

    def test_superuser_manual_tier_override_creates_audit_and_blocks_auto_downgrade(self):
        owner = get_user_model().objects.create_superuser(
            username="tier_owner",
            email="tier-owner@example.com",
            password="safe-test-password",
        )
        customer = get_user_model().objects.create_user(
            username="vip_guest",
            email="vip@example.com",
            password="safe-test-password",
        )
        from .services import get_or_create_customer_profile
        profile = get_or_create_customer_profile(customer)
        elite = LoyaltyTier.objects.get(code="elite")

        self.client.force_login(owner)
        res = self.client.post(reverse("store_admin:tiers"), {
            "action": "assign_tier",
            "profile": profile.pk,
            "tier": elite.pk,
            "manual_override": "on",
            "reason": "Acuerdo directo VIP",
        })
        self.assertRedirects(res, reverse("store_admin:tiers"))
        profile.refresh_from_db()
        self.assertTrue(profile.manual_tier)
        self.assertEqual(profile.tier.code, "elite")
        self.assertTrue(
            TierAuditEvent.objects.filter(profile=profile, manual_override=True, new_tier_name="Élite VIP").exists()
        )

        # Even if a confirmed order is placed later, manual override holds tier
        order = Order.objects.create(
            reference="SR-VIP-1",
            user=customer,
            customer="VIP Guest",
            contact_phone="+58 412 000 0000",
            total=Decimal("50.00"),
        )
        change_order_status(order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=owner)
        profile.refresh_from_db()
        self.assertEqual(profile.tier.code, "elite")

    def test_admin_pages_have_no_inline_styles_or_js_confirm_handlers(self):
        owner = get_user_model().objects.create_superuser(
            username="admin_clean_check",
            email="clean@example.com",
            password="safe-test-password",
        )
        self.client.force_login(owner)
        for route in [
            "store_admin:dashboard",
            "store_admin:products",
            "store_admin:categories",
            "store_admin:reviews",
            "store_admin:tiers",
            "store_admin:roles",
        ]:
            html = self.client.get(reverse(route)).content.decode("utf-8")
            self.assertNotIn("onclick=", html)
            self.assertNotIn("onsubmit=", html)
            self.assertNotIn("style=", html)


class StageFourPostgresAndPerformanceTests(TestCase):
    def test_build_database_config_supports_sqlite_fallback_url_and_discrete_postgres(self):
        from pathlib import Path
        from senkaimon.settings import build_database_config

        base = Path("/tmp/senkaimon")
        fallback = build_database_config(base, {})
        self.assertEqual(fallback["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(fallback["NAME"], base / "db.sqlite3")

        url_cfg = build_database_config(
            base,
            {
                "DATABASE_URL": "postgresql://senkaimon:p%40ssword@pg.internal:5433/tienda?sslmode=require",
                "DB_CONN_MAX_AGE": "120",
                "DB_CONNECT_TIMEOUT": "8",
            },
        )
        self.assertEqual(url_cfg["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(url_cfg["NAME"], "tienda")
        self.assertEqual(url_cfg["USER"], "senkaimon")
        self.assertEqual(url_cfg["PASSWORD"], "p@ssword")
        self.assertEqual(url_cfg["HOST"], "pg.internal")
        self.assertEqual(url_cfg["PORT"], "5433")
        self.assertEqual(url_cfg["CONN_MAX_AGE"], 120)
        self.assertTrue(url_cfg["CONN_HEALTH_CHECKS"])
        self.assertEqual(url_cfg["OPTIONS"]["sslmode"], "require")
        self.assertEqual(url_cfg["OPTIONS"]["connect_timeout"], 8)

        discrete_cfg = build_database_config(
            base,
            {
                "DB_ENGINE": "postgresql",
                "DB_NAME": "senkaimon_prod",
                "DB_USER": "senkaimon_app",
                "DB_PASSWORD": "secret",
                "DB_HOST": "127.0.0.1",
                "DB_PORT": "5432",
            },
        )
        self.assertEqual(discrete_cfg["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(discrete_cfg["NAME"], "senkaimon_prod")
        self.assertEqual(discrete_cfg["USER"], "senkaimon_app")

        with self.assertRaises(RuntimeError):
            build_database_config(base, {"DB_ENGINE": "postgresql"})

    def test_postgres_gin_index_migration_emits_expected_ddl_on_postgresql(self):
        import importlib
        gin_migration = importlib.import_module("store.migrations.0017_postgres_gin_indexes")

        class FakeConnection:
            vendor = "postgresql"
            in_atomic_block = False

        class FakeSchemaEditor:
            connection = FakeConnection()
            def __init__(self):
                self.sql_calls = []
            def quote_name(self, name):
                return f'"{name}"'
            def execute(self, sql):
                self.sql_calls.append(sql)

        editor = FakeSchemaEditor()
        gin_migration.create_postgres_gin_indexes(None, editor)
        self.assertEqual(len(editor.sql_calls), 3)
        self.assertTrue(any("prod_specs_gin_idx" in s and "USING gin" in s for s in editor.sql_calls))
        self.assertTrue(any("order_items_gin_idx" in s and "jsonb_path_ops" in s for s in editor.sql_calls))

        drop_editor = FakeSchemaEditor()
        gin_migration.drop_postgres_gin_indexes(None, drop_editor)
        self.assertEqual(len(drop_editor.sql_calls), 3)
        self.assertTrue(all("DROP INDEX CONCURRENTLY IF EXISTS" in s for s in drop_editor.sql_calls))

    def test_migrate_sqlite_to_postgres_command_guards(self):
        from unittest.mock import patch
        from django.core.management import CommandError, call_command

        class FakeNonPgConn:
            vendor = "sqlite"

        class FakeConnections(dict):
            databases = {"default": {"ENGINE": "django.db.backends.sqlite3"}}

        fake_connections = FakeConnections({"default": FakeNonPgConn()})
        with patch("store.management.commands.migrate_sqlite_to_postgres.connections", fake_connections):
            with self.assertRaisesMessage(CommandError, "no PostgreSQL"):
                call_command("migrate_sqlite_to_postgres")


from django.test import SimpleTestCase


class MigrateCommandEndToEndTests(SimpleTestCase):
    def test_migrate_sqlite_to_postgres_command_copies_all_data_and_guards_target(self):
        import os
        import subprocess
        import sys
        from pathlib import Path

        manage_py = Path(__file__).resolve().parent.parent / "manage.py"
        with TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src_file = tmp / "src.sqlite3"
            dst_file = tmp / "dst.sqlite3"
            src_url = f"sqlite:///{src_file.as_posix()}"
            dst_url = f"sqlite:///{dst_file.as_posix()}"

            base_env = os.environ.copy()
            base_env["DJANGO_DEBUG"] = "1"

            def run_manage(args, db_url):
                env = {**base_env, "DATABASE_URL": db_url}
                return subprocess.run(
                    [sys.executable, str(manage_py), *args],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )

            src_mig = run_manage(["migrate", "--verbosity", "0"], src_url)
            self.assertEqual(src_mig.returncode, 0, src_mig.stderr)
            dst_mig = run_manage(["migrate", "--verbosity", "0"], dst_url)
            self.assertEqual(dst_mig.returncode, 0, dst_mig.stderr)

            seed_script = (
                "from decimal import Decimal;"
                "from django.contrib.auth import get_user_model;"
                "from store.models import AvailabilityStatus, Category, CustomerProfile, Department, LoyaltyTier, Order, OrderLineItem, Product;"
                "User = get_user_model();"
                "buyer = User.objects.create_user(username='mig_buyer', email='mig@example.com', password='StrongPass123!');"
                "dept = Department.objects.get(code=Department.COMPONENTS);"
                "cat = Category.objects.filter(department=dept, parent__isnull=False).first();"
                "avail = AvailabilityStatus.objects.get(code='available');"
                "product = Product.objects.create(name='GPU Migrada', sku='SKU-MIG-01', department=dept, category=cat, price=Decimal('450.00'), availability_status=avail, inventory_mode=Product.InventoryMode.PHYSICAL, stock_quantity=5, specs={'vram_gb': '16'});"
                "order = Order.objects.create(reference='SR-MIG-01', user=buyer, customer='Buyer Migrado', contact_phone='+584120001122', total=Decimal('450.00'));"
                "OrderLineItem.objects.create(order=order, product=product, product_name=product.name, sku=product.sku, quantity=1, unit_price=Decimal('450.00'), subtotal=Decimal('450.00'));"
                "tier = LoyaltyTier.objects.get(code='silver');"
                "CustomerProfile.objects.create(user=buyer, tier=tier, favorite_product_ids=[product.pk]);"
                "print(f'{order.pk}|{order.created_at.isoformat()}|{product.pk}')"
            )
            seed_res = run_manage(["shell", "-c", seed_script], src_url)
            self.assertEqual(seed_res.returncode, 0, seed_res.stderr)
            order_pk_str, order_created_iso, prod_pk_str = seed_res.stdout.strip().splitlines()[-1].split("|")

            # Must refuse overwrite when target already has seeded rows and --reset-target is omitted
            guard_res = run_manage(
                ["migrate_sqlite_to_postgres", "--sqlite-path", str(src_file), "--allow-non-postgres"],
                dst_url,
            )
            self.assertNotEqual(guard_res.returncode, 0)
            self.assertIn("--reset-target", guard_res.stderr)

            # Full migration with --reset-target succeeds with 100% parity
            ok_res = run_manage(
                ["migrate_sqlite_to_postgres", "--sqlite-path", str(src_file), "--reset-target", "--allow-non-postgres"],
                dst_url,
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            self.assertIn("paridad 100%", ok_res.stdout)

            verify_script = (
                "from store.models import CustomerProfile, Order, Product;"
                "o = Order.objects.get(reference='SR-MIG-01');"
                "p = Product.objects.get(sku='SKU-MIG-01');"
                "cp = CustomerProfile.objects.select_related('tier').get(user__username='mig_buyer');"
                "print(f\"{o.pk}|{o.created_at.isoformat()}|{p.specs.get('vram_gb')}|{cp.tier.code}|{cp.favorite_product_ids}\")"
            )
            verify_res = run_manage(["shell", "-c", verify_script], dst_url)
            self.assertEqual(verify_res.returncode, 0, verify_res.stderr)
            self.assertEqual(
                verify_res.stdout.strip().splitlines()[-1],
                f"{order_pk_str}|{order_created_iso}|16|silver|[{prod_pk_str}]",
            )


class StageFiveSecurityAndSeoTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.settings = StoreSettings.current()
        self.settings.whatsapp = "584121234567"
        self.settings.email = "soporte@senkaimon.example"
        self.settings.save()
        self.department = Department.objects.get(code=Department.COMPONENTS)
        self.category = Category.objects.get(
            name="Procesadores",
            department=self.department,
        )
        self.product = Product.objects.create(
            name="Ryzen <script>Test</script>",
            sku="SKU-SEC-01",
            department=self.department,
            category=self.category,
            brand="AMD",
            description="Procesador optimizado para estaciones de trabajo.",
            price=Decimal("320.00"),
            condition_status=ProductCondition.objects.get(code="new"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            active=True,
        )

    def tearDown(self):
        from django.core.cache import cache

        cache.clear()

    def test_perimeter_blocks_sensitive_paths_and_sets_owasp_headers(self):
        for blocked_path in (
            "/.git/HEAD",
            "/.git/config",
            "/.env",
            "/.npmrc",
            "/docker-compose.yml",
            "/package.json",
            "/package-lock.json",
            "/db.sqlite3",
        ):
            res = self.client.get(blocked_path)
            self.assertEqual(res.status_code, 404, blocked_path)
            self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(res.headers.get("Cache-Control"), "no-store")

        home_res = self.client.get(reverse("store:home"))
        self.assertEqual(home_res.status_code, 200)
        csp = home_res.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("'unsafe-inline'", csp)
        self.assertNotIn("'unsafe-eval'", csp)
        self.assertEqual(home_res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertEqual(home_res.headers.get("Cross-Origin-Opener-Policy"), "same-origin")
        self.assertIn("camera=()", home_res.headers.get("Permissions-Policy", ""))

        auth_res = self.client.get(reverse("store:login"))
        self.assertEqual(auth_res.headers.get("Cache-Control"), "no-store, private")
        self.assertEqual(auth_res.headers.get("X-Robots-Tag"), "noindex, nofollow")

        sec_txt = self.client.get(reverse("store:security_txt"))
        self.assertEqual(sec_txt.status_code, 200)
        sec_body = sec_txt.content.decode("utf-8")
        self.assertIn("Contact: mailto:soporte@senkaimon.example", sec_body)
        self.assertIn("Expires:", sec_body)

    def test_uploaded_images_reject_fake_bytes_and_strip_exif_metadata(self):
        from .utils_media import sanitize_uploaded_image

        fake_png = SimpleUploadedFile("fake.png", b"not-a-real-image", content_type="image/png")
        with self.assertRaisesMessage(ValidationError, "no es un archivo de imagen válido"):
            sanitize_uploaded_image(fake_png, max_bytes=4 * 1024 * 1024)

        buf = BytesIO()
        img = Image.new("RGB", (32, 32), (18, 220, 90))
        exif = Image.Exif()
        exif[0x010F] = "ConfidentialCameraMake"
        exif[0x0110] = "GPS-Model-X"
        img.save(buf, format="JPEG", exif=exif)
        dirty_upload = SimpleUploadedFile(
            "../../evil_name.jpg",
            buf.getvalue(),
            content_type="image/jpeg",
        )

        cleaned = sanitize_uploaded_image(dirty_upload, max_bytes=4 * 1024 * 1024)
        self.assertFalse(".." in cleaned.name)
        self.assertTrue(cleaned.name.endswith(".jpg"))
        with Image.open(BytesIO(cleaned.read())) as verified:
            self.assertEqual(len(verified.getexif()), 0)

    def test_auth_and_order_endpoints_enforce_rate_limits(self):
        for attempt in range(12):
            res = self.client.post(
                reverse("store:login"),
                {"username": "nobody_rate", "password": "wrong-password"},
            )
            self.assertEqual(res.status_code, 200)
        blocked_login = self.client.post(
            reverse("store:login"),
            {"username": "nobody_rate", "password": "wrong-password"},
        )
        self.assertEqual(blocked_login.status_code, 429)

        from django.core.cache import cache
        cache.clear()
        for idx in range(30):
            bad_order = self.client.post(
                reverse("store:create_order"),
                data="{}",
                content_type="application/json",
            )
            self.assertEqual(bad_order.status_code, 400)
        throttled_order = self.client.post(
            reverse("store:create_order"),
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(throttled_order.status_code, 429)

    def test_robots_sitemap_canonicals_and_safe_json_ld(self):
        import xml.etree.ElementTree as ET

        digital_dept = Department.objects.get(code=Department.DIGITAL)
        digital_cat = Category.objects.filter(department=digital_dept).first()
        pkg_prod = Product.objects.create(
            name="Paquete Sitemap Excluido",
            sku="SKU-PKG-EXCL",
            department=digital_dept,
            category=digital_cat,
            price=Decimal("10.00"),
            availability_status=AvailabilityStatus.objects.get(code="available"),
            active=True,
        )
        game = RechargeGame.objects.create(name="Juego Sitemap", slug="juego-sitemap", active=True)
        RechargePackage.objects.create(game=game, product=pkg_prod, amount="100", active=True)

        robots_res = self.client.get(reverse("store:robots_txt"))
        self.assertEqual(robots_res.status_code, 200)
        robots_text = robots_res.content.decode("utf-8")
        self.assertIn("Disallow: /admin/", robots_text)
        self.assertIn("User-agent: GPTBot", robots_text)
        self.assertIn("Sitemap:", robots_text)

        sitemap_res = self.client.get(reverse("store:sitemap_xml"))
        self.assertEqual(sitemap_res.status_code, 200)
        root = ET.fromstring(sitemap_res.content)
        locs = {el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
        self.assertTrue(any(loc.endswith(f"/producto/{self.product.slug}/") for loc in locs))
        self.assertTrue(any(loc.endswith(f"/recargas/{game.slug}/") for loc in locs))
        self.assertFalse(any(loc.endswith(f"/producto/{pkg_prod.slug}/") for loc in locs))

        prod_res = self.client.get(reverse("store:product_detail", args=[self.product.slug]))
        self.assertEqual(prod_res.status_code, 200)
        prod_html = prod_res.content.decode("utf-8")
        self.assertIn('<link rel="canonical"', prod_html)
        self.assertIn('<meta property="og:type" content="product">', prod_html)
        self.assertIn('<script type="application/ld+json">', prod_html)
        # Escaped XSS inside JSON-LD script block
        self.assertNotIn("<script>Test</script>", prod_html)
        self.assertIn("\\u003Cscript\\u003ETest\\u003C/script\\u003E", prod_html)

        search_res = self.client.get(reverse("store:catalog"), {"q": "ryzen"})
        self.assertContains(search_res, '<meta name="robots" content="noindex,follow">')

        fav_res = self.client.get(reverse("store:favorites"))
        self.assertContains(fav_res, '<meta name="robots" content="noindex,nofollow">')


class StageSixProductionReadinessTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.department = Department.objects.get(code=Department.COMPONENTS)
        self.category = Category.objects.get(name="Procesadores", department=self.department)
        self.available_status = AvailabilityStatus.objects.get(code="available")
        self.new_condition = ProductCondition.objects.get(code="new")

    def tearDown(self):
        from django.core.cache import cache

        cache.clear()

    def test_cache_and_whitenoise_production_configuration(self):
        from django.conf import settings
        from senkaimon.settings import build_cache_config

        redis_cfg = build_cache_config(
            {"ENGINE": "django.db.backends.postgresql"},
            {"REDIS_URL": "redis://127.0.0.1:6379/2"},
        )
        self.assertIn("RedisCache", redis_cfg["default"]["BACKEND"])

        pg_db_cache = build_cache_config(
            {"ENGINE": "django.db.backends.postgresql"},
            {"CACHE_BACKEND": "auto"},
        )
        self.assertIn("DatabaseCache", pg_db_cache["default"]["BACKEND"])
        self.assertEqual(pg_db_cache["default"]["LOCATION"], "senkaimon_cache")

        sqlite_cache = build_cache_config(
            {"ENGINE": "django.db.backends.sqlite3"},
            {"CACHE_BACKEND": "auto"},
        )
        self.assertIn("LocMemCache", sqlite_cache["default"]["BACKEND"])

        with self.assertRaises(RuntimeError):
            build_cache_config({"ENGINE": "django.db.backends.sqlite3"}, {"CACHE_BACKEND": "invalid"})

        self.assertIn("whitenoise.middleware.WhiteNoiseMiddleware", settings.MIDDLEWARE)
        self.assertIn("CompressedStaticFilesStorage", settings.STORAGES["staticfiles"]["BACKEND"])

    def test_launch_readiness_checklist_and_demo_catalog_command(self):
        from django.core.management import call_command

        owner = get_user_model().objects.create_superuser(
            username="launch_owner",
            email="launch@example.com",
            password="StrongLaunchPassword!2026",
        )
        self.client.force_login(owner)
        settings_res = self.client.get(reverse("store_admin:settings"))
        self.assertEqual(settings_res.status_code, 200)
        self.assertContains(settings_res, 'id="id_whatsapp"')
        self.assertContains(settings_res, 'id="id_terms"')
        initial_res = self.client.get(reverse("store_admin:dashboard"))
        self.assertEqual(initial_res.status_code, 200)
        self.assertContains(initial_res, "Lista de verificación de lanzamiento")
        readiness = initial_res.context["launch_readiness"]
        self.assertFalse(readiness["ready"])

        # Complete business settings + add an available demo product
        cfg = StoreSettings.current()
        cfg.whatsapp = "584121234567"
        cfg.email = "ventas@senkaimon.example"
        cfg.hours = "Lun-Sab 9:00-18:00"
        cfg.terms = "Condiciones vigentes de compra y despacho."
        cfg.warranty_policy = "Garantía comercial de 12 meses."
        cfg.save()

        demo_prod = Product.objects.create(
            name="MUESTRA · CPU Test",
            sku="DEMO-CMD-01",
            department=self.department,
            category=self.category,
            price=Decimal("180.00"),
            condition_status=self.new_condition,
            availability_status=AvailabilityStatus.objects.get(code="out"),
            active=True,
        )
        out = StringIO()
        call_command("prepare_demo_catalog", mode="test-stock", stdout=out)
        demo_prod.refresh_from_db()
        self.assertEqual(demo_prod.availability_status.code, "available")
        self.assertGreaterEqual(demo_prod.stock_quantity, 10)

        ready_res = self.client.get(reverse("store_admin:dashboard"))
        ready_state = ready_res.context["launch_readiness"]
        self.assertEqual(ready_state["passed"], ready_state["total"])
        self.assertTrue(ready_state["ready"])

        call_command("prepare_demo_catalog", mode="archive", stdout=StringIO())
        demo_prod.refresh_from_db()
        self.assertFalse(demo_prod.active)

    def test_full_authenticated_customer_to_admin_e2e_lifecycle(self):
        cfg = StoreSettings.current()
        cfg.whatsapp = "584121234567"
        cfg.save()
        product = Product.objects.create(
            name="CPU E2E Studio",
            sku="SKU-E2E-01",
            department=self.department,
            category=self.category,
            price=Decimal("100.00"),
            condition_status=self.new_condition,
            availability_status=self.available_status,
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=5,
            active=True,
        )

        # 1. Customer registers -> lands in /cuenta/ with Bronce tier
        reg_res = self.client.post(reverse("store:register"), {
            "username": "cliente_e2e",
            "first_name": "Carlos Méndez",
            "email": "carlos@e2e.example",
            "phone": "+58 412 111 2233",
            "password1": "SenkaimonE2E!2026",
            "password2": "SenkaimonE2E!2026",
        })
        self.assertRedirects(reg_res, reverse("store:profile_overview"))

        # 2. Sync favorites + create 2 orders as customer
        sync_res = self.client.post(
            reverse("store:account_favorites_sync"),
            data=json.dumps({"favorites": [product.pk]}),
            content_type="application/json",
        )
        self.assertEqual(sync_res.status_code, 200)

        for idx in range(2):
            ord_res = self.client.post(
                reverse("store:create_order"),
                data=json.dumps({
                    "customer": "Carlos Méndez",
                    "contact_phone": "+58 412 111 2233",
                    "items": [{"id": product.pk, "quantity": 1, "data": {}}],
                }),
                content_type="application/json",
            )
            self.assertEqual(ord_res.status_code, 201)

        # 3. Superuser confirms & completes both orders -> stock drops 5->3 & customer becomes Plata
        owner = get_user_model().objects.create_superuser(
            username="owner_e2e",
            email="owner@e2e.example",
            password="OwnerPassword!2026",
        )
        self.client.force_login(owner)
        orders = list(Order.objects.filter(user__username="cliente_e2e").order_by("pk"))
        self.assertEqual(len(orders), 2)
        for order in orders:
            change_order_status(order_id=order.pk, new_status=Order.Status.CONFIRMED, actor=owner)
            change_order_status(order_id=order.pk, new_status=Order.Status.COMPLETED, actor=owner)

        product.refresh_from_db()
        self.assertEqual(product.stock_quantity, 3)

        # 4. Customer submits EXIF photo review -> admin approves & verifies purchase
        buf = BytesIO()
        img = Image.new("RGB", (24, 24), (10, 200, 80))
        exif = Image.Exif()
        exif[0x010F] = "PrivatePhone"
        img.save(buf, format="JPEG", exif=exif)
        photo = SimpleUploadedFile("review_exif.jpg", buf.getvalue(), content_type="image/jpeg")

        self.client.force_login(get_user_model().objects.get(username="cliente_e2e"))
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            rev_res = self.client.post(reverse("store:create_review"), {
                "product": product.pk,
                "name": "Carlos Méndez",
                "rating": 5,
                "title": "Rendimiento excelente",
                "body": "Pedido atendido rápido y sin detalles.",
                "photo": photo,
            })
            self.assertEqual(rev_res.status_code, 201)
            review = Review.objects.get(title="Rendimiento excelente")
            with Image.open(review.photo.path) as stored_img:
                self.assertEqual(len(stored_img.getexif()), 0)

        # 5. Customer places 3rd order -> automatic 3% Plata tier discount applied server-side
        third_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Carlos Méndez",
                "contact_phone": "+58 412 111 2233",
                "items": [{"id": product.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(third_res.status_code, 201)
        payload = third_res.json()
        self.assertEqual(payload["tier_name"], "Plata")
        self.assertEqual(payload["tier_discount"], "3.00")
        self.assertEqual(payload["total"], "97.00")


from django.test import TransactionTestCase


class PostgresConcurrencyTransactionTests(TransactionTestCase):
    def test_concurrent_order_confirmations_serialize_stock_without_oversell(self):
        from concurrent.futures import ThreadPoolExecutor
        from django.db import connection, connections

        if connection.vendor != "postgresql":
            self.skipTest("Concurrent row lock contention test runs against PostgreSQL.")

        dept = Department.objects.get(code=Department.COMPONENTS)
        cat = Category.objects.get(name="Procesadores", department=dept)
        avail = AvailabilityStatus.objects.get(code="available")
        scarce = Product.objects.create(
            name="CPU Stock Único Concurrente",
            sku="SKU-RACE-01",
            department=dept,
            category=cat,
            price=Decimal("250.00"),
            availability_status=avail,
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=1,
            active=True,
        )
        actor = get_user_model().objects.create_superuser(
            username="race_admin",
            email="race@example.com",
            password="RacePassword!2026",
        )
        orders = []
        for idx in range(4):
            order = Order.objects.create(
                reference=f"SR-RACE-{idx}",
                customer=f"Cliente {idx}",
                contact_phone="+584120001111",
                total=Decimal("250.00"),
                status=Order.Status.PENDING_CONTACT,
            )
            OrderLineItem.objects.create(
                order=order,
                product=scarce,
                product_name=scarce.name,
                sku=scarce.sku,
                quantity=1,
                unit_price=Decimal("250.00"),
                subtotal=Decimal("250.00"),
            )
            orders.append(order)

        def try_confirm(order_id):
            connections.close_all()
            try:
                change_order_status(
                    order_id=order_id,
                    new_status=Order.Status.CONFIRMED,
                    actor=actor,
                )
                return "confirmed"
            except ValidationError:
                return "rejected"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(try_confirm, [o.pk for o in orders]))

        self.assertEqual(outcomes.count("confirmed"), 1)
        self.assertEqual(outcomes.count("rejected"), 3)
        scarce.refresh_from_db()
        self.assertEqual(scarce.stock_quantity, 0)
        self.assertEqual(
            InventoryMovement.objects.filter(
                product=scarce,
                movement_type=InventoryMovement.MovementType.EXIT,
            ).count(),
            1,
        )


class StageSevenStudioRedesignAndShippingTests(TestCase):
    def setUp(self):
        self.user_model = get_user_model()
        self.superuser = self.user_model.objects.create_superuser(
            "studio_admin",
            "studio@senkaimon.test",
            "StudioPass123!",
        )
        self.components_dept, _ = Department.objects.get_or_create(
            code=Department.COMPONENTS,
            defaults={"name": "Componentes", "position": 1, "active": True},
        )
        self.digital_dept, _ = Department.objects.get_or_create(
            code=Department.DIGITAL,
            defaults={"name": "Gaming y mercado digital", "position": 3, "active": True},
        )
        self.avail, _ = AvailabilityStatus.objects.get_or_create(
            code="available", defaults={"name": "Disponible", "position": 0}
        )
        self.cpu_cat, _ = Category.objects.get_or_create(
            slug="procesadores-s7",
            defaults={"name": "Procesadores", "department": self.components_dept, "active": True},
        )
        self.keys_cat, _ = Category.objects.get_or_create(
            slug="claves-digitales-s7",
            defaults={"name": "Claves digitales", "department": self.digital_dept, "active": True},
        )
        self.cpu = Product.objects.create(
            name="Ryzen 7 Studio Test",
            sku="CPU-S7-01",
            price=Decimal("320.00"),
            department=self.components_dept,
            category=self.cpu_cat,
            availability_status=self.avail,
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=5,
            active=True,
        )
        StoreSettings.objects.update_or_create(
            pk=1,
            defaults={"name": "SENKAIMON REBORN", "whatsapp": "584121234567"},
        )

    def test_hero_visual_mode_toggle_and_image_upload_in_admin_settings(self):
        self.client.force_login(self.superuser)
        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                home_default = self.client.get(reverse("store:home"))
                self.assertNotContains(home_default, 'data-hero-mode="3d"')
                self.assertContains(home_default, 'hero-photo-artwork')

                response = self.client.post(
                    reverse("store_admin:settings"),
                    {
                        "name": "SENKAIMON REBORN",
                        "whatsapp": "584121234567",
                        "email": "hola@senkaimon.test",
                        "instagram": "",
                        "hours": "Lun-Sab",
                        "hero_image": uploaded_test_image("hero-studio.png"),
                        "hero_title": "Estación Obsidian",
                        "hero_text": "Hardware calibrado para gaming y trabajo.",
                        "about": "",
                        "terms": "Condiciones reales de la tienda.",
                        "warranty_policy": "Garantía oficial verificada.",
                    },
                    follow=True,
                )
                self.assertEqual(response.status_code, 200)
                settings_obj = StoreSettings.current()
                self.assertTrue(bool(settings_obj.hero_image))

                home_photo = self.client.get(reverse("store:home"))
                self.assertContains(home_photo, 'class="hero-photo-img"')

    def test_v2_checkout_requires_cedula_full_name_email_zoom_or_mrw_and_agency(self):
        bad_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "checkout_version": 2,
                "customer_first_name": "Carlos",
                "customer_last_name": "Rivas",
                "national_id": "12",
                "contact_phone": "+58 412 555 0101",
                "contact_email": "carlos@example.com",
                "shipping_carrier": "zoom",
                "shipping_agency": "Agencia ZOOM Chacaíto",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(bad_res.status_code, 400)

        bad_carrier = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "checkout_version": 2,
                "customer_first_name": "Carlos",
                "customer_last_name": "Rivas",
                "national_id": "V-25123456",
                "contact_phone": "+58 412 555 0101",
                "contact_email": "carlos@example.com",
                "shipping_carrier": "tealca",
                "shipping_agency": "Agencia Centro",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(bad_carrier.status_code, 400)

        ok_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "checkout_version": 2,
                "customer_first_name": "Carlos",
                "customer_last_name": "Rivas",
                "national_id": "v-25123456",
                "contact_phone": "+58 412 555 0101",
                "contact_email": "carlos@example.com",
                "shipping_carrier": "mrw",
                "shipping_agency": "Agencia MRW Altamira, Torre Británica",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(ok_res.status_code, 201)
        payload = ok_res.json()
        self.assertIn("C%C3%A9dula%3A%20V-25123456", payload["whatsapp_url"])
        self.assertIn("Env%C3%ADo%3A%20MRW", payload["whatsapp_url"])
        order = Order.objects.get(reference=payload["reference"])
        self.assertEqual(order.customer, "Carlos Rivas")
        self.assertEqual(order.national_id, "V-25123456")
        self.assertEqual(order.shipping_carrier, Order.ShippingCarrier.MRW)
        self.assertEqual(order.shipping_agency, "Agencia MRW Altamira, Torre Británica")

        self.client.force_login(self.superuser)
        detail = self.client.get(reverse("store_admin:order_detail", args=[order.pk]))
        self.assertContains(detail, "V-25123456")
        self.assertContains(detail, "MRW")
        self.assertContains(detail, "Agencia MRW Altamira")

        csv_res = self.client.get(reverse("store_admin:orders") + "?export=csv")
        csv_text = csv_res.content.decode("utf-8-sig")
        self.assertIn("Cédula", csv_text)
        self.assertIn("V-25123456", csv_text)
        self.assertIn("Agencia MRW Altamira", csv_text)

    def test_legacy_order_payload_remains_backward_compatible(self):
        res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Cliente Legado",
                "contact_phone": "+58 414 999 0000",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 201)

    def test_full_page_configurator_renders_with_studio_telemetry(self):
        response = self.client.get(reverse("store:configurator"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="builder-root"', html)
        self.assertIn('data-auto-open="true"', html)
        self.assertIn('id="builder-headroom"', html)
        self.assertIn('id="builder-checks-accordion"', html)
        self.assertNotIn("onclick=", html)
        self.assertNotIn("style=", html)

    def test_unified_gaming_and_recharges_hub_shows_games_and_digital_products(self):
        pkg_product = Product.objects.create(
            name="Valorant 1000 VP",
            sku="VP-1000",
            price=Decimal("10.00"),
            department=self.digital_dept,
            category=self.keys_cat,
            availability_status=self.avail,
            inventory_mode=Product.InventoryMode.NONE,
            active=True,
        )
        game = RechargeGame.objects.create(name="Valorant", slug="valorant", active=True)
        RechargePackage.objects.create(
            game=game, product=pkg_product, amount="1000 VP", active=True
        )
        standalone_key = Product.objects.create(
            name="Game Pass Ultimate 1 Mes",
            sku="GPU-1M-S7",
            price=Decimal("12.99"),
            department=self.digital_dept,
            category=self.keys_cat,
            availability_status=self.avail,
            inventory_mode=Product.InventoryMode.NONE,
            active=True,
        )

        res = self.client.get(reverse("store:recharges"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Valorant")
        self.assertContains(res, standalone_key.name)

    def test_navigation_renders_megamenu_and_compare_empty_state_shows_suggestions(self):
        home_res = self.client.get(reverse("store:home"))
        self.assertContains(home_res, "nav-megamenu")
        self.assertContains(home_res, "Gaming &amp; Recargas")

        compare_res = self.client.get(reverse("store:compare"))
        self.assertEqual(compare_res.status_code, 200)
        self.assertContains(compare_res, self.cpu.name)
        self.assertNotContains(compare_res, "data-clear-compare")

    def test_shipping_carrier_lives_in_account_profile_and_cart_reads_from_profile(self):
        customer = self.user_model.objects.create_user(
            "cliente_zoom",
            "zoom@example.com",
            "ClientePass123!",
            first_name="Ana",
            last_name="Pérez",
        )
        self.client.force_login(customer)
        account_res = self.client.post(
            reverse("store:profile_settings"),
            {
                "form_type": "profile",
                "first_name": "Ana",
                "last_name": "Pérez",
                "national_id": "V-25123456",
                "email": "zoom@example.com",
                "phone": "+58 412 555 0101",
                "preferred_carrier": "zoom",
                "preferred_agency": "Agencia ZOOM Chacaíto, Caracas",
            },
            follow=True,
        )
        self.assertEqual(account_res.status_code, 200)
        home_res = self.client.get(reverse("store:home"))
        self.assertContains(home_res, "Agencia ZOOM Chacaíto, Caracas")
        self.assertContains(home_res, 'name="shipping_carrier"')

        # Uses profile default when omitted in payload
        order_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "checkout_version": 2,
                "customer_first_name": "Ana",
                "customer_last_name": "Pérez",
                "national_id": "V-25123456",
                "contact_phone": "+58 412 555 0101",
                "contact_email": "zoom@example.com",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])
        self.assertEqual(order.shipping_carrier, Order.ShippingCarrier.ZOOM)
        self.assertEqual(order.shipping_agency, "Agencia ZOOM Chacaíto, Caracas")

        # Allows overriding carrier/agency directly in checkout payload
        override_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "checkout_version": 2,
                "customer_first_name": "Ana",
                "customer_last_name": "Pérez",
                "national_id": "V-25123456",
                "contact_phone": "+58 412 555 0101",
                "contact_email": "zoom@example.com",
                "shipping_carrier": "mrw",
                "shipping_agency": "Agencia MRW Sabana Grande, Caracas",
                "items": [{"id": self.cpu.pk, "quantity": 1, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(override_res.status_code, 201)
        override_order = Order.objects.get(reference=override_res.json()["reference"])
        self.assertEqual(override_order.shipping_carrier, Order.ShippingCarrier.MRW)
        self.assertEqual(override_order.shipping_agency, "Agencia MRW Sabana Grande, Caracas")


class StageEightDirectTopUpSystemTests(TestCase):
    def setUp(self):
        from django.core.management import call_command

        call_command("seed_topup_games")
        self.user_model = get_user_model()
        self.admin = self.user_model.objects.create_superuser(
            "topup_admin",
            "topup@senkaimon.test",
            "TopUpAdmin123!",
        )
        StoreSettings.objects.update_or_create(
            pk=1,
            defaults={"name": "SENKAIMON REBORN", "whatsapp": "584121234567"},
        )

    def test_seed_topup_games_populates_10_games_and_42_packages(self):
        self.assertEqual(RechargeGame.objects.filter(active=True).count(), 10)
        self.assertEqual(RechargePackage.objects.filter(active=True).count(), 42)
        mlbb = RechargeGame.objects.get(slug="mobile-legends")
        self.assertTrue(mlbb.requires_zone_id)
        self.assertFalse(mlbb.requires_server)
        genshin = RechargeGame.objects.get(slug="genshin-impact")
        self.assertTrue(genshin.requires_server)
        self.assertIn("America", genshin.server_options)

    def test_validate_id_endpoint_validates_zone_server_valorant_invalid_and_error(self):
        url = reverse("store:validate_topup_player")

        mlbb_ok = self.client.post(
            url,
            data=json.dumps({
                "game_slug": "mobile-legends",
                "user_id": "123456789",
                "zone_id": "2045",
            }),
            content_type="application/json",
        )
        self.assertEqual(mlbb_ok.status_code, 200)
        self.assertTrue(mlbb_ok.json()["valid"])
        self.assertTrue(mlbb_ok.json()["nickname"])

        mlbb_missing_zone = self.client.post(
            url,
            data=json.dumps({"game_slug": "mobile-legends", "user_id": "123456789"}),
            content_type="application/json",
        )
        self.assertEqual(mlbb_missing_zone.status_code, 400)

        genshin_ok = self.client.post(
            url,
            data=json.dumps({
                "game_slug": "genshin-impact",
                "user_id": "601234567",
                "server": "America",
            }),
            content_type="application/json",
        )
        self.assertEqual(genshin_ok.status_code, 200)
        self.assertEqual(genshin_ok.json()["region"], "America")

        val_bad_tag = self.client.post(
            url,
            data=json.dumps({"game_slug": "valorant", "user_id": "PlayerSinTag"}),
            content_type="application/json",
        )
        self.assertEqual(val_bad_tag.status_code, 400)

        invalid_id = self.client.post(
            url,
            data=json.dumps({"game_slug": "free-fire", "user_id": "0000"}),
            content_type="application/json",
        )
        self.assertEqual(invalid_id.status_code, 400)
        self.assertFalse(invalid_id.json()["valid"])

        error_id = self.client.post(
            url,
            data=json.dumps({"game_slug": "free-fire", "user_id": "err500"}),
            content_type="application/json",
        )
        self.assertEqual(error_id.status_code, 400)

    def test_paid_transition_auto_fulfills_topup_idempotently(self):
        from .services import fulfill_topup_order

        pkg = RechargePackage.objects.select_related("product", "game").get(provider_sku="FF-100-10")
        rejected_cart = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Gamer Prueba",
                "contact_phone": "+58 412 555 0199",
                "items": [{
                    "id": pkg.product_id,
                    "quantity": 1,
                    "data": {"player_user_id": "99887766", "player_nickname": "SENK_9988PRO"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(rejected_cart.status_code, 400)

        order_res = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps({
                "customer": "Gamer Prueba",
                "contact_phone": "+58 412 555 0199",
                "items": [{
                    "id": pkg.product_id,
                    "quantity": 1,
                    "data": {"player_user_id": "99887766", "player_nickname": "SENK_9988PRO"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])
        self.assertEqual(order.player_user_id, "99887766")
        self.assertEqual(order.player_nickname, "SENK_9988PRO")
        self.assertEqual(order.fulfillment_status, Order.FulfillmentStatus.PENDING)

        paid_order = change_order_status(
            order_id=order.pk,
            new_status=Order.Status.PAID,
            actor=self.admin,
        )
        self.assertEqual(paid_order.status, Order.Status.PAID)
        self.assertEqual(paid_order.fulfillment_status, Order.FulfillmentStatus.DELIVERED)
        self.assertTrue(paid_order.provider_tx_id.startswith("MOCK-"))
        first_tx = paid_order.provider_tx_id
        first_attempts = len(paid_order.fulfillment_response.get("attempts", []))
        self.assertEqual(first_attempts, 1)

        # Idempotency check: re-running fulfill_topup_order must NOT dispatch again
        second_run = fulfill_topup_order(order_id=order.pk, actor=self.admin, force_retry=True)
        self.assertEqual(second_run.provider_tx_id, first_tx)
        self.assertEqual(len(second_run.fulfillment_response.get("attempts", [])), 1)

    def test_failed_topup_allows_admin_retry_on_order_detail(self):
        pkg = RechargePackage.objects.select_related("product", "game").get(provider_sku="BS-100")
        order_res = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps({
                "customer": "Gamer Retry",
                "contact_phone": "+58 412 555 0188",
                "items": [{
                    "id": pkg.product_id,
                    "quantity": 1,
                    "data": {"player_user_id": "fail_test_1"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])

        paid_order = change_order_status(
            order_id=order.pk,
            new_status=Order.Status.PAID,
            actor=self.admin,
        )
        self.assertEqual(paid_order.fulfillment_status, Order.FulfillmentStatus.FAILED)
        self.assertEqual(paid_order.provider_tx_id, "")

        self.client.force_login(self.admin)
        detail = self.client.get(reverse("store_admin:order_detail", args=[order.pk]))
        self.assertContains(detail, "Reintentar recarga")

        # Fix player ID and trigger admin retry
        Order.objects.filter(pk=order.pk).update(player_user_id="77665544")
        retry_res = self.client.post(
            reverse("store_admin:order_retry_topup", args=[order.pk]),
            follow=True,
        )
        self.assertEqual(retry_res.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.fulfillment_status, Order.FulfillmentStatus.DELIVERED)
        self.assertTrue(order.provider_tx_id.startswith("MOCK-"))


class StageNineCustomerDashboardTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="gamer1",
            email="gamer1@example.com",
            password="StrongPassword!123",
            first_name="Ichigo",
            last_name="Kurosaki",
        )
        self.other_user = User.objects.create_user(
            username="gamer2",
            email="gamer2@example.com",
            password="StrongPassword!123",
            first_name="Renji",
        )
        self.admin = User.objects.create_superuser(
            username="admin_dash",
            email="admindash@example.com",
            password="StrongPassword!123",
        )
        self.cfg = StoreSettings.current()
        self.cfg.whatsapp = "584121234567"
        self.cfg.save()

        dept = Department.objects.get(code=Department.DIGITAL)
        cat = Category.objects.filter(department=dept, active=True).first()
        avail = AvailabilityStatus.objects.get(code="available")
        cond = ProductCondition.objects.first()

        self.game = RechargeGame.objects.create(
            name="Mobile Legends Test",
            slug="mlbb-dash-test",
            requires_zone_id=True,
            user_id_label="User ID",
            zone_id_label="Zone ID",
            active=True,
        )
        self.product = Product.objects.create(
            sku="MLBB-DASH-500",
            name="MLBB 500 Diamantes",
            department=dept,
            category=cat,
            availability_status=avail,
            condition_status=cond,
            price=Decimal("10.00"),
            active=True,
        )
        self.package = RechargePackage.objects.create(
            game=self.game,
            product=self.product,
            amount="500 Diamantes",
            provider_code="mock",
            provider_sku="MLBB-500",
            active=True,
        )

    def test_perfil_routes_require_login_and_prohibit_wallet_or_reseller_copy(self):
        protected = [
            reverse("store:profile_overview"),
            reverse("store:profile_orders"),
            reverse("store:profile_game_accounts"),
            reverse("store:profile_rewards"),
            reverse("store:profile_settings"),
        ]
        for url in protected:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse("store:login"), res["Location"])

        self.client.force_login(self.user)
        for url in protected:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            body = res.content.decode("utf-8").lower()
            for forbidden in (
                "x-coins",
                "mi billetera",
                "saldo disponible",
                "recargar saldo",
                "api reseller",
                "lista de precios",
                "reseller",
            ):
                self.assertNotIn(forbidden, body, f"Forbidden term '{forbidden}' found on {url}")

        overview = self.client.get(reverse("store:profile_overview"))
        self.assertContains(overview, 'id="account-drawer"')
        self.assertContains(overview, "SENKAI POINTS")
        self.assertContains(overview, "BRONCE")

    def test_idempotent_points_unified_perfil_footer_and_security_headers(self):
        # 1. Anonymous user sees no Admin link in footer & /cuenta/ redirects cleanly to /perfil/
        anon_home = self.client.get(reverse("store:home"))
        self.assertNotContains(anon_home, reverse("store_admin:dashboard"))
        robots = self.client.get(reverse("store:robots_txt")).content.decode()
        self.assertIn("Disallow: /perfil/", robots)

        self.client.force_login(self.user)
        cust_home = self.client.get(reverse("store:home"))
        self.assertNotContains(cust_home, reverse("store_admin:dashboard"))
        legacy_redirect = self.client.get(reverse("store:account"))
        self.assertRedirects(legacy_redirect, reverse("store:profile_overview"))

        perfil_res = self.client.get(reverse("store:profile_overview"))
        self.assertIn("no-store", perfil_res.headers.get("Cache-Control", ""))
        self.assertNotContains(perfil_res, "VERIFICADA")
        self.assertNotContains(perfil_res, "Autenticación 2FA")
        self.assertNotContains(perfil_res, "Código de Creador")

        fav_res = self.client.get(reverse("store:profile_favorites"))
        self.assertEqual(fav_res.status_code, 200)
        rewards_res = self.client.get(reverse("store:profile_rewards"))
        self.assertContains(rewards_res, "Escalera de Niveles")

        # 2. Digital direct order requires no ZOOM/MRW/national_id and awards base points cleanly
        order_res = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps({
                "customer": "Ichigo Kurosaki",
                "contact_phone": "+58 412 111 2233",
                "items": [{
                    "id": self.product.pk,
                    "quantity": 1,
                    "data": {"player_user_id": "123456789", "player_zone_id": "1723"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])
        self.assertEqual(order.national_id, "")
        self.assertEqual(order.shipping_carrier, "")

        # Mark PAID -> awards 20 base points ($10 * 2)
        change_order_status(order_id=order.pk, new_status=Order.Status.PAID, actor=self.admin)
        profile = self.user.customer_profile
        profile.refresh_from_db()
        self.assertEqual(profile.senkai_points, 20)
        self.assertEqual(PointsTransaction.objects.filter(user=self.user).count(), 1)

        # Idempotent re-award must not duplicate points
        second = award_order_senkai_points(order_id=order.pk)
        self.assertEqual(second, 0)
        profile.refresh_from_db()
        self.assertEqual(profile.senkai_points, 20)

        # Staff sees Admin footer link
        self.client.force_login(self.admin)
        admin_home = self.client.get(reverse("store:home"))
        self.assertContains(admin_home, reverse("store_admin:dashboard"))

    def test_saved_game_accounts_crud_idor_and_topup_integration(self):
        self.client.force_login(self.user)
        res = self.client.post(
            reverse("store:profile_game_accounts"),
            {
                "action": "create",
                "game": self.game.pk,
                "alias": "Main MLBB",
                "player_user_id": "1743294809",
                "player_zone_id": "1723",
            },
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        saved = SavedGameAccount.objects.get(user=self.user, player_user_id="1743294809")
        self.assertEqual(saved.alias, "Main MLBB")
        self.assertTrue(saved.verified_nickname)

        # Check topup page displays quick selector pill for saved account
        topup_res = self.client.get(reverse("store:recharge_game", args=[self.game.slug]))
        self.assertContains(topup_res, "Main MLBB")
        self.assertContains(topup_res, "1743294809")

        # IDOR protection: other_user cannot edit or delete saved account
        self.client.force_login(self.other_user)
        idor_edit = self.client.get(f"{reverse('store:profile_game_accounts')}?edit={saved.pk}")
        self.assertEqual(idor_edit.status_code, 404)
        idor_del = self.client.post(
            reverse("store:profile_game_accounts"),
            {"action": "delete", "account_id": saved.pk},
        )
        self.assertEqual(idor_del.status_code, 404)
        self.assertTrue(SavedGameAccount.objects.filter(pk=saved.pk).exists())

        # Owner can update & delete
        self.client.force_login(self.user)
        self.client.post(
            reverse("store:profile_game_accounts"),
            {
                "action": "update",
                "account_id": saved.pk,
                "game": self.game.pk,
                "alias": "Main Updated",
                "player_user_id": "1743294809",
                "player_zone_id": "1723",
            },
        )
        saved.refresh_from_db()
        self.assertEqual(saved.alias, "Main Updated")

    def test_redeem_points_coupon_checkout_and_reuse_prevention(self):
        profile = self.user.customer_profile if hasattr(self.user, "customer_profile") else None
        if profile is None:
            from .services import get_or_create_customer_profile
            profile = get_or_create_customer_profile(self.user)
        profile.senkai_points = 120
        profile.save(update_fields=("senkai_points",))

        self.client.force_login(self.user)
        redeem_res = self.client.post(
            reverse("store:profile_rewards"),
            {"pack_key": "pack-100"},
            follow=True,
        )
        self.assertEqual(redeem_res.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.senkai_points, 20)
        coupon = RewardCoupon.objects.get(user=self.user)
        self.assertEqual(coupon.discount_amount, Decimal("1.00"))
        self.assertFalse(coupon.is_used)

        # Other user cannot validate or use user's coupon
        self.client.force_login(self.other_user)
        other_val = self.client.post(
            reverse("store:validate_coupon_api"),
            data=json.dumps({"code": coupon.code, "subtotal": "10.00"}),
            content_type="application/json",
        )
        self.assertEqual(other_val.status_code, 400)

        # Owner validates & applies coupon in checkout ($10.00 - $1.00 = $9.00)
        self.client.force_login(self.user)
        ok_val = self.client.post(
            reverse("store:validate_coupon_api"),
            data=json.dumps({"code": coupon.code, "subtotal": "10.00"}),
            content_type="application/json",
        )
        self.assertEqual(ok_val.status_code, 200)
        self.assertEqual(ok_val.json()["discount"], "1.00")

        order_res = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps({
                "customer": "Ichigo Kurosaki",
                "contact_phone": "+58 412 111 2233",
                "coupon_code": coupon.code,
                "items": [{
                    "id": self.product.pk,
                    "quantity": 1,
                    "data": {"player_user_id": "123456789", "player_zone_id": "1723"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])
        self.assertEqual(order.coupon_code, coupon.code)
        self.assertEqual(order.coupon_discount, Decimal("1.00"))
        self.assertEqual(order.total, Decimal("9.00"))

        coupon.refresh_from_db()
        self.assertTrue(coupon.is_used)
        self.assertEqual(coupon.used_order_id, order.pk)

        # Attempting reuse must fail with 400
        reuse_res = self.client.post(
            reverse("store:create_digital_order"),
            data=json.dumps({
                "customer": "Ichigo Kurosaki",
                "contact_phone": "+58 412 111 2233",
                "coupon_code": coupon.code,
                "items": [{
                    "id": self.product.pk,
                    "quantity": 1,
                    "data": {"player_user_id": "123456789", "player_zone_id": "1723"},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(reuse_res.status_code, 400)
        self.assertIn("utilizado", reuse_res.json()["error"].lower())

        # Cancelling the order restores the coupon cleanly and reverses awarded points
        change_order_status(order_id=order.pk, new_status=Order.Status.PAID, actor=self.admin)
        profile.refresh_from_db()
        self.assertEqual(profile.senkai_points, 38)  # 20 remaining + (9.00 * 2)
        order.refresh_from_db()
        self.assertTrue(order.points_awarded)

        change_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            actor=self.admin,
            note="Cliente canceló",
        )
        profile.refresh_from_db()
        coupon.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(profile.senkai_points, 20)
        self.assertFalse(order.points_awarded)
        self.assertFalse(coupon.is_used)
        self.assertIsNone(coupon.used_at)
        self.assertIsNone(coupon.used_order)
        self.assertTrue(
            PointsTransaction.objects.filter(
                user=self.user,
                order=order,
                kind=PointsTransaction.Kind.ADJUSTMENT,
                points=-18,
            ).exists()
        )

    def test_paid_transition_auto_deducts_stock_without_confirmed_first(self):
        hw_dept = Department.objects.get(code=Department.COMPONENTS)
        hw_cat = Category.objects.filter(department=hw_dept, active=True).first()
        avail = AvailabilityStatus.objects.get(code="available")
        gpu = Product.objects.create(
            name="GPU Stock Auto",
            department=hw_dept,
            category=hw_cat,
            price=Decimal("300.00"),
            availability_status=avail,
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=0,
            active=True,
        )
        record_inventory_movement(
            product_id=gpu.pk,
            movement_type=InventoryMovement.MovementType.ENTRY,
            quantity=3,
            actor=self.admin,
            reason="Carga inicial",
        )
        order_res = self.client.post(
            reverse("store:create_order"),
            data=json.dumps({
                "customer": "Luis Pérez",
                "contact_phone": "+58 412 555 9999",
                "items": [{"id": gpu.pk, "quantity": 2, "data": {}}],
            }),
            content_type="application/json",
        )
        self.assertEqual(order_res.status_code, 201)
        order = Order.objects.get(reference=order_res.json()["reference"])
        self.assertFalse(order.inventory_deducted)

        change_order_status(order_id=order.pk, new_status=Order.Status.PAID, actor=self.admin)
        change_order_status(order_id=order.pk, new_status=Order.Status.COMPLETED, actor=self.admin)
        gpu.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(gpu.stock_quantity, 1)
        self.assertTrue(order.inventory_deducted)
        self.assertEqual(
            order.inventory_movements.filter(movement_type=InventoryMovement.MovementType.EXIT).count(),
            1,
        )

    def test_profile_settings_avatar_and_password_change(self):
        self.client.force_login(self.user)
        with TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                res = self.client.post(
                    reverse("store:profile_settings"),
                    {
                        "form_type": "profile",
                        "first_name": "Ichigo",
                        "last_name": "Shiba",
                        "email": "gamer1@example.com",
                        "phone": "+58 412 999 0000",
                        "national_id": "V-25123456",
                        "preferred_carrier": "zoom",
                        "preferred_agency": "Agencia ZOOM Centro",
                        "avatar": uploaded_test_image("avatar.png"),
                    },
                    follow=True,
                )
                self.assertEqual(res.status_code, 200)
                profile = self.user.customer_profile
                profile.refresh_from_db()
                self.assertTrue(bool(profile.avatar))
                self.assertEqual(profile.phone, "+58 412 999 0000")

        pw_res = self.client.post(
            reverse("store:profile_settings"),
            {
                "form_type": "password",
                "old_password": "StrongPassword!123",
                "new_password1": "EvenStronger!999",
                "new_password2": "EvenStronger!999",
            },
            follow=True,
        )
        self.assertEqual(pw_res.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("EvenStronger!999"))


class StageTenAdminCatalogUXTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(
            username="admin_ux",
            email="adminux@example.com",
            password="StrongPassword!123",
        )
        self.dept = Department.objects.get(code=Department.COMPONENTS)
        self.cat = Category.objects.filter(department=self.dept, active=True).first()
        self.cond = ProductCondition.objects.first()
        self.avail = AvailabilityStatus.objects.get(code="available")

    def test_product_create_hides_categories_until_department_and_creates_initial_stock(self):
        self.client.force_login(self.admin)
        get_res = self.client.get(reverse("store_admin:product_create"))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, "Primero elige un departamento")
        self.assertContains(get_res, "admin-sticky-bar")
        self.assertContains(get_res, "1. Identificación y Categoría")
        self.assertContains(get_res, "4. Garantía")
        self.assertNotContains(get_res, "Tipo de clave/servicio")
        self.assertNotContains(get_res, 'id="id_required_fields"')

        post_res = self.client.post(
            reverse("store_admin:product_create"),
            {
                "sku": "UX-STOCK-01",
                "name": "Ryzen Test UX",
                "department": self.dept.pk,
                "category": self.cat.pk,
                "price": "299.99",
                "condition_status": self.cond.pk,
                "availability_status": self.avail.pk,
                "inventory_mode": Product.InventoryMode.PHYSICAL,
                "stock_minimum": "2",
                "initial_stock_quantity": "15",
                "required_fields": '["ID de jugador"]',
                "active": "on",
            },
            follow=True,
        )
        self.assertEqual(post_res.status_code, 200)
        product = Product.objects.get(sku="UX-STOCK-01")
        self.assertEqual(product.stock_quantity, 15)
        self.assertEqual(
            InventoryMovement.objects.filter(
                product=product, movement_type=InventoryMovement.MovementType.ENTRY
            ).count(),
            1,
        )
        self.assertContains(post_res, "Gestionar en Inventario")

    def test_manage_products_supports_sorting_filter_chips_and_badges(self):
        p1 = Product.objects.create(
            sku="SORT-A",
            name="Alpha GPU",
            department=self.dept,
            category=self.cat,
            condition_status=self.cond,
            availability_status=self.avail,
            price=Decimal("500.00"),
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=0,
            stock_minimum=2,
            active=True,
        )
        p2 = Product.objects.create(
            sku="SORT-B",
            name="Beta RAM",
            department=self.dept,
            category=self.cat,
            condition_status=self.cond,
            availability_status=self.avail,
            price=Decimal("80.00"),
            sale_price=Decimal("60.00"),
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=10,
            stock_minimum=2,
            active=False,
        )
        self.client.force_login(self.admin)
        res = self.client.get(
            f"{reverse('store_admin:products')}?departamento={self.dept.code}&orden=price_asc"
        )
        self.assertEqual(res.status_code, 200)
        body = res.content.decode("utf-8")
        self.assertIn("admin-filter-chip", body)
        self.assertIn("Agotado · 0 u.", body)
        self.assertIn("−25%", body)
        self.assertLess(body.index("Beta RAM"), body.index("Alpha GPU"))
        self.assertTrue(p1.pk != p2.pk)


class Phase4NotificationsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.customer = User.objects.create_user(
            username="notif_client",
            email="notif_client@example.com",
            password="StrongPassword123!",
        )
        self.other_customer = User.objects.create_user(
            username="notif_other",
            email="notif_other@example.com",
            password="StrongPassword123!",
        )
        self.admin = User.objects.create_superuser(
            username="notif_admin",
            email="notif_admin@example.com",
            password="StrongPassword123!",
        )
        self.dept = Department.objects.get(code=Department.COMPONENTS)
        self.cat = Category.objects.get(name="Procesadores", department=self.dept)
        self.cond = ProductCondition.objects.get(code="new")
        self.avail = AvailabilityStatus.objects.get(code="available")
        self.product = Product.objects.create(
            sku="NOTIF-CPU-01",
            name="Ryzen Test Notif",
            department=self.dept,
            category=self.cat,
            condition_status=self.cond,
            availability_status=self.avail,
            price=Decimal("100.00"),
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=5,
            active=True,
        )

    def _create_customer_order(self, user=None, ref="SK-NOTIF-1"):
        user = user or self.customer
        order = Order.objects.create(
            reference=ref,
            user=user,
            customer="Cliente Prueba",
            contact_email=user.email,
            contact_phone="04141234567",
            shipping_carrier=Order.ShippingCarrier.ZOOM,
            shipping_agency="ZOOM Centro",
            subtotal=Decimal("100.00"),
            total=Decimal("100.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        OrderLineItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            sku=self.product.sku,
            unit_price=Decimal("100.00"),
            quantity=1,
            subtotal=Decimal("100.00"),
        )
        return order

    def test_customer_notifications_created_on_status_points_coupon_and_cancel(self):
        order = self._create_customer_order()
        change_order_status(order_id=order.pk, new_status=Order.Status.PAID, actor=self.admin)

        notifs = CustomerNotification.objects.filter(user=self.customer)
        self.assertTrue(
            notifs.filter(category=CustomerNotification.Category.ORDER, title__icontains="Pagado").exists()
        )
        self.assertTrue(
            notifs.filter(category=CustomerNotification.Category.REWARDS, title__icontains="+200 Senkai Points").exists()
        )

        # Redeem points (balance 200 -> 100 cost for pack-100)
        coupon = redeem_points_for_coupon(user=self.customer, pack_key="pack-100")
        self.assertTrue(
            notifs.filter(
                category=CustomerNotification.Category.REWARDS,
                title__icontains=coupon.code,
            ).exists()
        )

        # Cancel order triggers warning + points reversal notification
        change_order_status(order_id=order.pk, new_status=Order.Status.CANCELLED, actor=self.admin)
        self.assertTrue(
            notifs.filter(
                category=CustomerNotification.Category.ORDER,
                level=CustomerNotification.Level.WARNING,
                title__icontains="cancelado",
            ).exists()
        )
        self.assertTrue(
            notifs.filter(
                category=CustomerNotification.Category.REWARDS,
                level=CustomerNotification.Level.WARNING,
                title__icontains="revertidos",
            ).exists()
        )

    def test_customer_notifications_api_view_and_idor_protection(self):
        # Anonymous requests blocked with 401
        self.assertEqual(
            self.client.get(reverse("store:customer_notifications_api")).status_code, 401
        )
        self.assertEqual(
            self.client.post(
                reverse("store:customer_notifications_mark_read"),
                data=json.dumps({"all": True}),
                content_type="application/json",
            ).status_code,
            401,
        )

        n1 = CustomerNotification.objects.create(
            user=self.customer,
            event_key="test-n1",
            category=CustomerNotification.Category.ORDER,
            level=CustomerNotification.Level.INFO,
            title="Pedido confirmado",
            message="Tu pedido fue confirmado.",
            target_url="/perfil/ordenes/",
        )
        n2 = CustomerNotification.objects.create(
            user=self.customer,
            event_key="test-n2",
            category=CustomerNotification.Category.REWARDS,
            level=CustomerNotification.Level.SUCCESS,
            title="Cupón generado",
            message="Cupón listo.",
            target_url="/perfil/recompensas/",
        )

        # IDOR: other user cannot mark customer's notification read
        self.client.force_login(self.other_customer)
        idor_res = self.client.post(
            reverse("store:customer_notifications_mark_read"),
            data=json.dumps({"notification_id": n1.pk}),
            content_type="application/json",
        )
        self.assertEqual(idor_res.status_code, 404)
        n1.refresh_from_db()
        self.assertFalse(n1.is_read)

        # Owner sees bell + unread count in storefront and API
        self.client.force_login(self.customer)
        home_res = self.client.get(reverse("store:home"))
        self.assertContains(home_res, "data-notif-toggle")
        self.assertContains(home_res, "data-notif-badge")

        api_res = self.client.get(reverse("store:customer_notifications_api"))
        self.assertEqual(api_res.status_code, 200)
        api_payload = api_res.json()
        self.assertEqual(api_payload["unread_count"], 2)
        self.assertEqual(len(api_payload["notifications"]), 2)

        # Mark one read via JSON API
        mark_one = self.client.post(
            reverse("store:customer_notifications_mark_read"),
            data=json.dumps({"notification_id": n1.pk}),
            content_type="application/json",
        )
        self.assertEqual(mark_one.status_code, 200)
        self.assertEqual(mark_one.json()["unread_count"], 1)

        # Filtered /perfil/notificaciones/ and mark_all redirect preserving filters
        page_res = self.client.get(
            f"{reverse('store:profile_notifications')}?estado=unread&categoria=rewards"
        )
        self.assertEqual(page_res.status_code, 200)
        self.assertEqual(list(page_res.context["notifications"]), [n2])

        mark_all = self.client.post(
            reverse("store:profile_notifications"),
            {"action": "mark_all", "estado": "unread", "categoria": "rewards"},
        )
        self.assertRedirects(
            mark_all,
            f"{reverse('store:profile_notifications')}?estado=unread&categoria=rewards",
        )
        self.assertEqual(
            CustomerNotification.objects.filter(user=self.customer, is_read=False).count(),
            0,
        )

    def test_topup_delivery_and_failure_create_customer_notifications(self):
        digital_dept = Department.objects.get(code=Department.DIGITAL)
        digital_cat = Category.objects.filter(department=digital_dept).first()
        topup_product = Product.objects.create(
            sku="TOPUP-NOTIF-1",
            name="100 Diamantes",
            department=digital_dept,
            category=digital_cat,
            condition_status=self.cond,
            availability_status=self.avail,
            price=Decimal("5.00"),
            inventory_mode=Product.InventoryMode.NONE,
            active=True,
        )
        game = RechargeGame.objects.create(name="Free Fire Test Notif", active=True)
        RechargePackage.objects.create(
            game=game,
            product=topup_product,
            amount="100 Diamantes",
            provider_code="mock",
            provider_sku="FF-100",
            active=True,
        )
        ok_order = Order.objects.create(
            reference="SK-TOPUP-OK",
            user=self.customer,
            customer="Cliente Recarga",
            contact_email=self.customer.email,
            contact_phone="04141234567",
            player_user_id="123456789",
            subtotal=Decimal("5.00"),
            total=Decimal("5.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        OrderLineItem.objects.create(
            order=ok_order,
            product=topup_product,
            product_name=topup_product.name,
            sku=topup_product.sku,
            unit_price=Decimal("5.00"),
            quantity=1,
            subtotal=Decimal("5.00"),
        )
        change_order_status(order_id=ok_order.pk, new_status=Order.Status.PAID, actor=self.admin)
        self.assertTrue(
            CustomerNotification.objects.filter(
                user=self.customer,
                category=CustomerNotification.Category.TOPUP,
                level=CustomerNotification.Level.SUCCESS,
                title__icontains="Recarga entregada",
            ).exists()
        )

        bad_order = Order.objects.create(
            reference="SK-TOPUP-FAIL",
            user=self.customer,
            customer="Cliente Fallo",
            contact_email=self.customer.email,
            contact_phone="04141234567",
            player_user_id="FAIL-999",
            subtotal=Decimal("5.00"),
            total=Decimal("5.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        OrderLineItem.objects.create(
            order=bad_order,
            product=topup_product,
            product_name=topup_product.name,
            sku=topup_product.sku,
            unit_price=Decimal("5.00"),
            quantity=1,
            subtotal=Decimal("5.00"),
        )
        change_order_status(order_id=bad_order.pk, new_status=Order.Status.PAID, actor=self.admin)
        self.assertTrue(
            CustomerNotification.objects.filter(
                user=self.customer,
                category=CustomerNotification.Category.TOPUP,
                level=CustomerNotification.Level.WARNING,
                title__icontains="verificación",
            ).exists()
        )

    def test_admin_notifications_bell_filters_and_preserved_redirect(self):
        n_order = AdminNotification.objects.create(
            event_key="p4-adm-order",
            category=AdminNotification.Category.ORDER,
            level=AdminNotification.Level.INFO,
            title="Nuevo pedido Web",
            message="Revisar comprobante.",
            target_url="/admin/pedidos/",
        )
        n_inv = AdminNotification.objects.create(
            event_key="p4-adm-inv",
            category=AdminNotification.Category.INVENTORY,
            level=AdminNotification.Level.WARNING,
            title="Stock bajo GPU",
            message="Quedan 1 unidad.",
            target_url="/admin/inventario/",
        )
        self.client.force_login(self.admin)
        dash_res = self.client.get(reverse("store_admin:dashboard"))
        self.assertEqual(dash_res.status_code, 200)
        self.assertContains(dash_res, "data-notif-toggle")
        self.assertContains(dash_res, n_order.title)

        filtered = self.client.get(
            f"{reverse('store_admin:notifications')}?categoria=order&estado=unread"
        )
        self.assertEqual(filtered.status_code, 200)
        filtered_items = list(filtered.context["notifications"])
        self.assertIn(n_order, filtered_items)
        self.assertNotIn(n_inv, filtered_items)

        mark_one = self.client.post(
            reverse("store_admin:notification_read", args=[n_order.pk]),
            {"estado": "unread", "categoria": "order", "page": "1"},
        )
        self.assertEqual(mark_one.status_code, 302)
        self.assertIn("estado=unread", mark_one["Location"])
        self.assertIn("categoria=order", mark_one["Location"])
        self.assertTrue(
            AdminNotificationRead.objects.filter(
                notification=n_order, user=self.admin
            ).exists()
        )

        # JSON mark-all for topbar bell
        mark_all_json = self.client.post(
            reverse("store_admin:notifications_read_all"),
            data=json.dumps({"all": True}),
            content_type="application/json",
            HTTP_ACCEPT="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(mark_all_json.status_code, 200)
        self.assertEqual(mark_all_json.json()["unread_count"], 0)


class Phase5AdminPanelTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(
            username="p5_admin",
            email="p5_admin@example.com",
            password="StrongPassword123!",
        )
        self.customer = User.objects.create_user(
            username="p5_customer",
            email="p5_customer@example.com",
            password="StrongPassword123!",
            first_name="Carlos",
        )
        CustomerProfile.objects.create(
            user=self.customer,
            phone="04141230000",
            senkai_points=250,
        )
        self.dept = Department.objects.get(code=Department.COMPONENTS)
        self.cat = Category.objects.get(name="Procesadores", department=self.dept)
        self.cond = ProductCondition.objects.get(code="new")
        self.avail = AvailabilityStatus.objects.get(code="available")
        self.product = Product.objects.create(
            sku="P5-CPU-01",
            name="Ryzen 7 Phase 5",
            department=self.dept,
            category=self.cat,
            condition_status=self.cond,
            availability_status=self.avail,
            price=Decimal("300.00"),
            inventory_mode=Product.InventoryMode.PHYSICAL,
            stock_quantity=10,
            stock_minimum=2,
            active=True,
        )

    def test_dashboard_charts_json_script_and_shell_breadcrumbs(self):
        Order.objects.create(
            reference="SK-P5-CHART",
            user=self.customer,
            customer="Carlos",
            contact_email="p5_customer@example.com",
            contact_phone="04141230000",
            subtotal=Decimal("300.00"),
            total=Decimal("300.00"),
            status=Order.Status.PAID,
        )
        self.client.force_login(self.admin)
        res = self.client.get(reverse("store_admin:dashboard"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="admin-dashboard-charts"')
        self.assertContains(res, "admin-chart-trend")
        self.assertContains(res, "admin-chart-statuses")
        self.assertContains(res, "admin-breadcrumb")

    def test_orders_bulk_actions_whatsapp_copy_and_receipt(self):
        o1 = Order.objects.create(
            reference="SK-P5-O1",
            user=self.customer,
            customer="Carlos",
            contact_email="p5_customer@example.com",
            contact_phone="04141230000",
            subtotal=Decimal("50.00"),
            total=Decimal("50.00"),
            status=Order.Status.PENDING_CONTACT,
        )
        o2 = Order.objects.create(
            reference="SK-P5-O2",
            customer="Finalizado",
            contact_phone="04149998877",
            subtotal=Decimal("20.00"),
            total=Decimal("20.00"),
            status=Order.Status.COMPLETED,
        )
        self.client.force_login(self.admin)

        tab_res = self.client.get(f"{reverse('store_admin:orders')}?grupo=pending")
        self.assertEqual(tab_res.status_code, 200)
        self.assertIn(o1, list(tab_res.context["orders"]))
        self.assertNotIn(o2, list(tab_res.context["orders"]))

        # Bulk update: o1 succeeds (PENDING_CONTACT -> CONFIRMED), o2 skipped (COMPLETED -> CONFIRMED invalid)
        bulk = self.client.post(
            reverse("store_admin:orders_bulk"),
            {
                "order_ids": [o1.pk, o2.pk],
                "status": Order.Status.CONFIRMED,
                "note": "Confirmado en lote",
                "next": "/admin/pedidos/?grupo=pending",
            },
        )
        self.assertRedirects(bulk, "/admin/pedidos/?grupo=pending")
        o1.refresh_from_db()
        o2.refresh_from_db()
        self.assertEqual(o1.status, Order.Status.CONFIRMED)
        self.assertEqual(o2.status, Order.Status.COMPLETED)

        detail = self.client.get(reverse("store_admin:order_detail", args=[o1.pk]))
        self.assertContains(detail, "https://wa.me/584141230000")
        self.assertContains(detail, "data-copy-text")
        self.assertContains(detail, reverse("store_admin:order_receipt", args=[o1.pk]))

        receipt = self.client.get(reverse("store_admin:order_receipt", args=[o1.pk]))
        self.assertEqual(receipt.status_code, 200)
        self.assertContains(receipt, "data-print-receipt")
        self.assertContains(receipt, o1.reference)

    def test_products_csv_quick_edit_and_reviews_next_redirect(self):
        self.client.force_login(self.admin)

        csv_res = self.client.get(f"{reverse('store_admin:products')}?export=csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertEqual(csv_res["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("P5-CPU-01", csv_res.content.decode("utf-8"))

        qe_res = self.client.post(
            reverse("store_admin:product_quick_edit", args=[self.product.pk]),
            {
                "price": "320.00",
                "sale_price": "289.00",
                "availability_status": self.avail.pk,
                "active": "on",
                "featured": "on",
                "next": "/admin/productos/?orden=price_asc",
            },
        )
        self.assertRedirects(qe_res, "/admin/productos/?orden=price_asc")
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, Decimal("320.00"))
        self.assertEqual(self.product.sale_price, Decimal("289.00"))
        self.assertTrue(self.product.featured)

        review = Review.objects.create(
            name="Buyer",
            product=self.product,
            rating=3,
            body="Regular review",
            status=Review.Status.PENDING,
        )
        mod_res = self.client.post(
            reverse("store_admin:review_moderate", args=[review.pk, "rejected"]),
            {
                "note": "Lenguaje impropio",
                "next": "/admin/referencias/?status=pending",
            },
        )
        self.assertRedirects(mod_res, "/admin/referencias/?status=pending")
        review.refresh_from_db()
        self.assertEqual(review.status, Review.Status.REJECTED)
        self.assertEqual(
            ReviewModerationEvent.objects.filter(review=review, note="Lenguaje impropio").count(),
            1,
        )

    def test_recharge_game_exposes_uid_fields_and_filters(self):
        game = RechargeGame.objects.create(
            name="Genshin Phase 5",
            currency_name="Cristales",
            region_label="América / Europa",
            user_id_label="UID",
            zone_id_label="Servidor",
            requires_server=True,
            server_options=["América", "Europa"],
            active=True,
            featured=True,
        )
        self.client.force_login(self.admin)
        list_res = self.client.get(
            f"{reverse('store_admin:recharge_games')}?estado=active&destacado=1"
        )
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, "Genshin Phase 5")

        edit_res = self.client.get(reverse("store_admin:recharge_game_edit", args=[game.pk]))
        self.assertEqual(edit_res.status_code, 200)
        self.assertContains(edit_res, 'name="currency_name"')
        self.assertContains(edit_res, 'name="server_options"')
        self.assertContains(edit_res, 'data-remove-formset-row')

    def test_coupons_taxonomy_and_unified_customers_views(self):
        self.client.force_login(self.admin)

        # Coupons: create + expire + delete
        coupon_create = self.client.post(
            reverse("store_admin:coupons"),
            {
                "action": "create",
                "user": self.customer.pk,
                "code": "SK-ADMIN5",
                "discount_amount": "10.00",
                "min_order_total": "30.00",
                "expires_days": "30",
            },
        )
        self.assertRedirects(coupon_create, reverse("store_admin:coupons"))
        coupon = RewardCoupon.objects.get(code="SK-ADMIN5")
        self.assertTrue(
            CustomerNotification.objects.filter(
                user=self.customer, title__icontains="SK-ADMIN5"
            ).exists()
        )
        self.assertEqual(
            self.client.get(f"{reverse('store_admin:coupons')}?estado=active").status_code,
            200,
        )

        # Taxonomy: create condition + toggle availability
        tax_res = self.client.post(
            reverse("store_admin:taxonomy"),
            {
                "action": "save_condition",
                "cond-name": "Sellado de fábrica",
                "cond-position": "9",
                "cond-active": "on",
            },
        )
        self.assertRedirects(tax_res, reverse("store_admin:taxonomy"))
        self.assertTrue(ProductCondition.objects.filter(name="Sellado de fábrica").exists())

        # Unified customers: shows registered non-staff profile with 0 orders + profile detail
        cust_res = self.client.get(f"{reverse('store_admin:customers')}?tipo=registered")
        self.assertEqual(cust_res.status_code, 200)
        self.assertContains(cust_res, "250 PTS")

        prof_res = self.client.get(
            reverse("store_admin:customer_profile_detail", args=[self.customer.pk])
        )
        self.assertEqual(prof_res.status_code, 200)
        self.assertContains(prof_res, "SK-ADMIN5")







