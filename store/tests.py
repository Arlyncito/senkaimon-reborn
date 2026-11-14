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
    Department,
    InventoryMovement,
    Order,
    OrderLineItem,
    Product,
    ProductImage,
    ProductOrderField,
    ProductCondition,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
    Review,
    ReviewModerationEvent,
    StoreSettings,
)
from .services import change_order_status, record_inventory_movement, record_order_return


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
        self.assertContains(response, "Explora por departamento")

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
        self.assertEqual(response.content.count(b'data-department-card="'), Department.objects.filter(active=True).count())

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
        self.assertContains(response, "<h2>Almacenamiento</h2>")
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
            reverse("store:create_order"),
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
            reverse("store:create_order"),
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
        homepage = self.client.get(reverse("store:home"))
        self.assertContains(homepage, "1. Componentes")
        self.assertContains(homepage, "2. Tu configuración")
        self.assertContains(homepage, "3. Compatibilidad y resumen")
        self.assertContains(homepage, "builder-visual-items")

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
