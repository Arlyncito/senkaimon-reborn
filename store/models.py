import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def _unique_code(model, name):
    base = slugify(name)[:48] or "estado"
    code = base
    while model.objects.filter(code=code).exists():
        code = f"{base[:39]}-{uuid.uuid4().hex[:6]}"
    return code


class Department(models.Model):
    COMPONENTS = "components"
    PERIPHERALS = "peripherals"
    DIGITAL = "gaming-digital"
    COMPUTERS = "computers"

    code = models.SlugField("código", max_length=60, unique=True, blank=True)
    name = models.CharField("nombre", max_length=100)
    description = models.CharField("descripción", max_length=240, blank=True)
    image = models.ImageField("imagen", upload_to="departments/", blank=True)
    position = models.PositiveSmallIntegerField("orden", default=0)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ("position", "name")
        verbose_name = "departamento"
        verbose_name_plural = "departamentos"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _unique_code(type(self), self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProductCondition(models.Model):
    code = models.SlugField("código", max_length=60, unique=True, blank=True)
    name = models.CharField("nombre", max_length=80)
    position = models.PositiveSmallIntegerField("orden", default=0)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ("position", "name")
        verbose_name = "condición de producto"
        verbose_name_plural = "condiciones de productos"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _unique_code(type(self), self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class AvailabilityStatus(models.Model):
    code = models.SlugField("código", max_length=60, unique=True, blank=True)
    name = models.CharField("nombre", max_length=80)
    position = models.PositiveSmallIntegerField("orden", default=0)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ("position", "name")
        verbose_name = "estado de disponibilidad"
        verbose_name_plural = "estados de disponibilidad"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _unique_code(type(self), self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


def default_availability_status():
    status, _ = AvailabilityStatus.objects.get_or_create(
        code="available", defaults={"name": "Disponible", "position": 0}
    )
    return status.pk


class Category(models.Model):
    name = models.CharField("nombre", max_length=80)
    slug = models.SlugField(max_length=90, unique=True, blank=True)
    department = models.ForeignKey(
        Department, verbose_name="departamento", on_delete=models.PROTECT,
        related_name="categories",
    )
    legacy_department = models.CharField(
        "departamento anterior", max_length=40, blank=True, editable=False,
    )
    parent = models.ForeignKey(
        "self", verbose_name="categoría principal", blank=True, null=True,
        on_delete=models.PROTECT, related_name="children",
    )
    image = models.ImageField("imagen", upload_to="categories/", blank=True)
    description = models.CharField("descripción", max_length=240, blank=True)
    position = models.PositiveSmallIntegerField("orden", default=0)
    active = models.BooleanField("activa", default=True)

    class Meta:
        ordering = ("position", "name")
        indexes = [
            models.Index(fields=("active", "department", "position"), name="cat_act_dept_pos_idx"),
        ]
        verbose_name = "categoría"
        verbose_name_plural = "categorías"

    def clean(self):
        if self.parent_id:
            if self.parent_id == self.pk:
                raise ValidationError({"parent": "Una categoría no puede ser superior de sí misma."})
            if self.parent.parent_id:
                raise ValidationError({"parent": "Las subcategorías solo pueden depender de una categoría principal."})
            if self.department_id and self.parent.department_id != self.department_id:
                raise ValidationError({"parent": "La categoría superior debe pertenecer al mismo departamento."})
        if self.pk and self.products.exists() and self.department_id != self._original_department_id():
            raise ValidationError({"department": "No se puede cambiar el departamento mientras haya productos asociados."})

    def _original_department_id(self):
        return type(self).objects.filter(pk=self.pk).values_list("department_id", flat=True).first()

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:80] or "categoria"
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        if self.department_id:
            self.legacy_department = self.department.code
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class CategorySpecification(models.Model):
    class FieldType(models.TextChoices):
        TEXT = "text", "Texto"
        NUMBER = "number", "Número"
        BOOLEAN = "boolean", "Sí o no"
        CHOICE = "choice", "Lista de opciones"

    category = models.ForeignKey(
        Category, verbose_name="categoría", on_delete=models.CASCADE,
        related_name="specification_fields",
    )
    key = models.SlugField(
        "clave estable", max_length=60,
        validators=[RegexValidator(r"^[a-z][a-z0-9_]*$")],
    )
    label = models.CharField("etiqueta", max_length=100)
    field_type = models.CharField(
        "tipo de campo", max_length=12, choices=FieldType.choices, default=FieldType.TEXT
    )
    options = models.JSONField("opciones", default=list, blank=True)
    required = models.BooleanField("obligatorio", default=False)
    filterable = models.BooleanField("disponible como filtro", default=False)
    position = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ("position", "label")
        constraints = [
            models.UniqueConstraint(fields=("category", "key"), name="unique_category_spec_key"),
        ]
        verbose_name = "campo técnico de categoría"
        verbose_name_plural = "campos técnicos de categorías"

    def clean(self):
        super().clean()
        if self.field_type == self.FieldType.CHOICE:
            if not isinstance(self.options, list) or not self.options or any(
                not isinstance(option, str) or not option.strip()
                for option in self.options
            ):
                raise ValidationError({"options": "Define una lista de opciones de texto no vacías."})
        elif self.options not in (None, []):
            raise ValidationError({"options": "Solo los campos de lista pueden tener opciones."})

    def __str__(self):
        return f"{self.category}: {self.label}"


class ProductImage(models.Model):
    product = models.ForeignKey(
        "Product", verbose_name="producto", on_delete=models.CASCADE, related_name="images"
    )
    image = models.ImageField("imagen", upload_to="products/gallery/")
    alt_text = models.CharField("texto alternativo", max_length=160, blank=True)
    position = models.PositiveSmallIntegerField("orden", default=0)
    is_primary = models.BooleanField("imagen principal", default=False)

    class Meta:
        ordering = ("position", "pk")
        verbose_name = "imagen de producto"
        verbose_name_plural = "imágenes de productos"

    def __str__(self):
        return f"{self.product}: imagen {self.position + 1}"


class Product(models.Model):
    class InventoryMode(models.TextChoices):
        NONE = "none", "Sin control de inventario"
        PHYSICAL = "physical", "Producto físico"
        DIGITAL = "digital", "Unidades digitales"

    sku = models.CharField("SKU", max_length=40, unique=True, blank=True)
    name = models.CharField("nombre", max_length=160)
    slug = models.SlugField(max_length=180, unique=True, blank=True)
    department = models.ForeignKey(
        Department, verbose_name="departamento", on_delete=models.PROTECT,
        related_name="products",
    )
    legacy_department = models.CharField(
        "departamento anterior", max_length=40, blank=True, editable=False,
    )
    category = models.ForeignKey(
        Category, verbose_name="categoría", on_delete=models.PROTECT, related_name="products"
    )
    brand = models.CharField("marca", max_length=80, blank=True)
    model_name = models.CharField("modelo", max_length=100, blank=True)
    description = models.TextField("descripción", blank=True)
    price = models.DecimalField(
        "precio", max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))]
    )
    sale_price = models.DecimalField(
        "precio de oferta", max_digits=10, decimal_places=2, blank=True, null=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    sale_starts_at = models.DateTimeField("inicio de oferta", blank=True, null=True)
    sale_ends_at = models.DateTimeField("fin de oferta", blank=True, null=True)
    condition = models.CharField(
        "condición anterior", max_length=20, blank=True, editable=False,
    )
    availability = models.CharField(
        "disponibilidad anterior", max_length=20, blank=True, editable=False,
    )
    condition_status = models.ForeignKey(
        ProductCondition, verbose_name="condición", on_delete=models.PROTECT,
        related_name="products", blank=True, null=True,
    )
    availability_status = models.ForeignKey(
        AvailabilityStatus, verbose_name="disponibilidad", on_delete=models.PROTECT,
        related_name="products", default=default_availability_status,
    )
    featured = models.BooleanField("destacado", default=False)
    active = models.BooleanField("visible en tienda", default=True)
    image = models.ImageField("fotografía", upload_to="products/", blank=True)
    gallery = models.JSONField("galería (URLs HTTPS)", default=list, blank=True)
    specs = models.JSONField("especificaciones", default=dict, blank=True)
    warranty = models.TextField("garantía específica", blank=True)
    game = models.CharField("juego", max_length=100, blank=True)
    platform = models.CharField("plataforma", max_length=80, blank=True)
    region = models.CharField("región", max_length=80, blank=True)
    digital_type = models.CharField("tipo de clave/servicio", max_length=80, blank=True)
    required_fields = models.JSONField("datos solicitados al cliente", default=list, blank=True)
    inventory_mode = models.CharField(
        "control de inventario", max_length=12, choices=InventoryMode.choices,
        default=InventoryMode.NONE,
    )
    stock_quantity = models.PositiveIntegerField("existencias", default=0)
    stock_minimum = models.PositiveIntegerField("stock mínimo", default=0)
    stock_maximum = models.PositiveIntegerField("stock máximo", blank=True, null=True)
    stock_updated_at = models.DateTimeField("actualización de existencias", blank=True, null=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ("-featured", "name")
        indexes = [
            models.Index(fields=("active", "department", "category"), name="prod_act_dept_cat_idx"),
            models.Index(fields=("active", "featured", "name"), name="prod_act_feat_name_idx"),
            models.Index(fields=("active", "-created_at"), name="prod_act_created_idx"),
            models.Index(fields=("brand",), name="prod_brand_idx"),
            models.Index(fields=("inventory_mode", "stock_quantity"), name="prod_inv_stock_idx"),
        ]
        verbose_name = "producto"
        verbose_name_plural = "productos"

    def clean(self):
        super().clean()
        if (
            self.stock_maximum is not None
            and self.stock_minimum > self.stock_maximum
        ):
            raise ValidationError({"stock_maximum": "El stock máximo no puede ser menor que el mínimo."})
        if (
            self.sale_price is not None and self.price is not None
            and self.sale_price >= self.price
        ):
            raise ValidationError({"sale_price": "El precio de oferta debe ser menor que el precio original."})
        if self.sale_price is None and (self.sale_starts_at or self.sale_ends_at):
            raise ValidationError({"sale_price": "Indica un precio de oferta antes de programar sus fechas."})
        if (
            self.sale_starts_at and self.sale_ends_at
            and self.sale_ends_at <= self.sale_starts_at
        ):
            raise ValidationError({"sale_ends_at": "La oferta debe terminar después de su inicio."})
        if (
            self.inventory_mode == self.InventoryMode.NONE
            and self.stock_quantity
        ):
            raise ValidationError({"stock_quantity": "Activa el control de inventario para registrar existencias."})
        if (
            self.pk
            and self.inventory_movements.exists()
            and self.inventory_mode != type(self).objects.filter(pk=self.pk).values_list(
                "inventory_mode", flat=True
            ).first()
        ):
            raise ValidationError({"inventory_mode": "No se puede cambiar el tipo de inventario después de registrar movimientos."})
        if self.category_id and self.department_id:
            category_department_id = Category.objects.filter(
                pk=self.category_id
            ).values_list("department_id", flat=True).first()
            if category_department_id and category_department_id != self.department_id:
                raise ValidationError({"category": "El producto y la categoría deben pertenecer al mismo departamento."})

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:160] or "producto"
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        if not self.sku:
            self.sku = f"SR-{uuid.uuid4().hex[:10].upper()}"
        if self.department_id:
            self.legacy_department = self.department.code
        if self.condition_status_id:
            self.condition = self.condition_status.code[:20]
        if self.availability_status_id:
            self.availability = self.availability_status.code[:20]
        super().save(*args, **kwargs)

    @property
    def current_price(self):
        if self.has_active_sale:
            return self.sale_price
        return self.price

    @property
    def has_active_sale(self):
        now = timezone.now()
        return bool(
            self.sale_price is not None
            and self.sale_price < self.price
            and (self.sale_starts_at is None or self.sale_starts_at <= now)
            and (self.sale_ends_at is None or self.sale_ends_at > now)
        )

    @property
    def discount_percent(self):
        if not self.has_active_sale or self.price <= 0:
            return 0
        return round((self.price - self.sale_price) * 100 / self.price)

    @property
    def is_available(self):
        if not self.availability_status_id:
            return False
        if self.availability_status.code not in ("available", "on_order"):
            return False
        if (
            self.inventory_mode != self.InventoryMode.NONE
            and self.availability_status.code == "available"
        ):
            return self.stock_quantity > 0
        return True

    @property
    def inventory_state(self):
        if self.availability_status_id and self.availability_status.code == "on_order":
            return "Por encargo"
        if self.inventory_mode == self.InventoryMode.NONE:
            return "Sin control"
        if (
            self.stock_quantity <= 0
            or (
                self.availability_status_id
                and self.availability_status.code == "out"
            )
        ):
            return "Agotado"
        if self.stock_quantity <= self.stock_minimum:
            return "Stock bajo"
        return "Disponible"

    @property
    def gallery_cover(self):
        images = list(self.images.all())
        primary = next((image for image in images if image.is_primary), None)
        if primary:
            return primary.image.url
        if images:
            return images[0].image.url
        return self.image.url if self.image else ""

    def __str__(self):
        return f"{self.name} ({self.sku or 'sin SKU'})"


class RechargeGame(models.Model):
    name = models.CharField("nombre del juego", max_length=100)
    slug = models.SlugField("URL", max_length=120, unique=True, blank=True)
    description = models.TextField("descripción", blank=True)
    instructions = models.TextField("instrucciones de compra", blank=True)
    image = models.ImageField("imagen", upload_to="recharge-games/", blank=True)
    requires_zone_id = models.BooleanField("requiere Zone ID", default=False)
    requires_server = models.BooleanField("requiere servidor", default=False)
    server_options = models.JSONField("opciones de servidor", default=list, blank=True)
    user_id_label = models.CharField("etiqueta de ID", max_length=60, default="Player ID")
    zone_id_label = models.CharField("etiqueta de Zone ID / Servidor", max_length=60, default="Zone ID")
    currency_name = models.CharField("moneda del juego", max_length=60, default="Diamantes")
    region_label = models.CharField("región", max_length=40, default="Global")
    active = models.BooleanField("disponible", default=True)
    featured = models.BooleanField("destacado", default=False)
    position = models.PositiveSmallIntegerField("orden", default=0)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ("-featured", "position", "name")
        indexes = [
            models.Index(fields=("active", "-featured", "position"), name="rgame_act_feat_pos_idx"),
        ]
        verbose_name = "juego de recarga"
        verbose_name_plural = "juegos de recarga"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:110] or "juego"
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class RechargeGameField(models.Model):
    class FieldType(models.TextChoices):
        TEXT = "text", "Texto"
        NUMBER = "number", "Número"
        CHOICE = "choice", "Lista de opciones"
        BOOLEAN = "boolean", "Sí o no"

    game = models.ForeignKey(
        RechargeGame, verbose_name="juego", on_delete=models.CASCADE,
        related_name="order_fields",
    )
    key = models.SlugField("clave", max_length=60)
    label = models.CharField("nombre del campo", max_length=100)
    field_type = models.CharField(
        "tipo", max_length=12, choices=FieldType.choices, default=FieldType.TEXT
    )
    required = models.BooleanField("obligatorio", default=True)
    help_text = models.CharField("texto de ayuda", max_length=180, blank=True)
    options = models.JSONField("opciones", default=list, blank=True)
    position = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("game", "key"), name="unique_recharge_game_field_key"),
        ]
        verbose_name = "dato solicitado para recarga"
        verbose_name_plural = "datos solicitados para recargas"

    def clean(self):
        super().clean()
        if (
            not self.key
            or not self.key.replace("-", "_").replace("_", "").isalnum()
            or not self.key[0].isalpha()
        ):
            raise ValidationError({
                "key": "Usa una clave que empiece con letra y solo incluya letras, números o guiones."
            })
        if self.field_type == self.FieldType.CHOICE:
            if not isinstance(self.options, list) or not self.options or any(
                not isinstance(option, str) or not option.strip()
                for option in self.options
            ):
                raise ValidationError({"options": "Define opciones de texto no vacías."})
        elif self.options not in (None, []):
            raise ValidationError({"options": "Solo las listas pueden tener opciones."})

    def __str__(self):
        return f"{self.game}: {self.label}"


class RechargePackage(models.Model):
    PROVIDER_CHOICES = (
        ("mock", "Mock (Simulación local)"),
        ("smileone", "SmileOne"),
        ("moogold", "MooGold"),
        ("reloadly", "Reloadly"),
        ("manual", "Manual (operador)"),
    )

    game = models.ForeignKey(
        RechargeGame, verbose_name="juego", on_delete=models.CASCADE,
        related_name="packages",
    )
    product = models.OneToOneField(
        Product, verbose_name="producto con precio e inventario", on_delete=models.PROTECT,
        related_name="recharge_package",
    )
    amount = models.CharField("cantidad incluida", max_length=100)
    bonus_amount = models.CharField("bono extra", max_length=60, blank=True)
    description = models.CharField("descripción", max_length=180, blank=True)
    provider_code = models.CharField(
        "proveedor", max_length=24, choices=PROVIDER_CHOICES, default="mock"
    )
    provider_sku = models.CharField("SKU de proveedor", max_length=120, blank=True)
    active = models.BooleanField("disponible", default=True)
    position = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ("position", "product__name")
        verbose_name = "paquete de recarga"
        verbose_name_plural = "paquetes de recarga"

    def clean(self):
        super().clean()
        if self.product_id and self.product.department.code != Department.DIGITAL:
            raise ValidationError({
                "product": "El paquete debe usar un producto del departamento Gaming y mercado digital."
            })

    def __str__(self):
        return f"{self.game}: {self.amount}"


class StoreSettings(models.Model):
    class HeroVisualMode(models.TextChoices):
        THREE_D = "3d", "Render 3D interactivo"
        PHOTO = "photo", "Fotografía de portada"

    name = models.CharField("nombre de la tienda", max_length=100, default="SENKAIMON REBORN")
    whatsapp = models.CharField("WhatsApp (código de país + número)", max_length=18, default="")
    email = models.EmailField("correo", blank=True)
    instagram = models.URLField("Instagram", blank=True)
    hours = models.CharField("horarios", max_length=180, blank=True)
    hero_title = models.CharField(
        "titular de portada", max_length=180, default="Tecnología para llevar tu setup más lejos."
    )
    hero_text = models.CharField(
        "texto de portada", max_length=260,
        default="Componentes, periféricos y experiencias digitales. Elige con calma; confirma tu compra directamente por WhatsApp.",
    )
    hero_visual_mode = models.CharField(
        "visual principal de portada",
        max_length=12,
        choices=HeroVisualMode.choices,
        default=HeroVisualMode.THREE_D,
    )
    hero_image = models.ImageField(
        "fotografía de portada",
        upload_to="settings/hero/",
        blank=True,
        null=True,
    )
    about = models.TextField("sobre nosotros", blank=True)
    terms = models.TextField(
        "términos y condiciones (borrador)",
        default="BORRADOR: define aquí las condiciones reales de compra, pagos, envíos y cancelaciones.",
    )
    warranty_policy = models.TextField(
        "política de garantía (borrador)",
        default="BORRADOR: define aquí los plazos, cobertura, exclusiones y procedimiento de garantía.",
    )

    class Meta:
        verbose_name = "configuración de tienda"
        verbose_name_plural = "configuración de tienda"

    def __str__(self):
        return self.name

    @classmethod
    def current(cls):
        settings_obj, _ = cls.objects.get_or_create(pk=1)
        return settings_obj


class Order(models.Model):
    class ShippingCarrier(models.TextChoices):
        ZOOM = "zoom", "ZOOM"
        MRW = "mrw", "MRW"

    class Status(models.TextChoices):
        PENDING_CONTACT = "pending_contact", "Pendiente de contacto"
        UNDER_REVIEW = "under_review", "En revisión"
        WAITING_CONFIRMATION = "waiting_confirmation", "Esperando confirmación"
        PAID = "paid", "Pagado"
        CONFIRMED = "confirmed", "Confirmado"
        PREPARING = "preparing", "En preparación"
        IN_PROCESS = "in_process", "En proceso"
        COMPLETED = "completed", "Completado"
        CANCELLED = "cancelled", "Cancelado"

    class FulfillmentStatus(models.TextChoices):
        PENDING = "PENDING", "Pendiente"
        PROCESSING = "PROCESSING", "Procesando"
        DELIVERED = "DELIVERED", "Entregado"
        FAILED = "FAILED", "Fallido"
        MANUAL = "MANUAL", "Manual"

    reference = models.CharField("referencia", max_length=24, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="cuenta de cliente",
        on_delete=models.SET_NULL, related_name="orders",
        null=True, blank=True,
    )
    customer = models.CharField("cliente", max_length=100, blank=True)
    customer_first_name = models.CharField("nombre", max_length=60, blank=True)
    customer_last_name = models.CharField("apellido", max_length=60, blank=True)
    national_id = models.CharField("cédula de identidad", max_length=24, blank=True)
    contact_phone = models.CharField("teléfono de contacto", max_length=24, blank=True)
    contact_email = models.EmailField("correo de contacto", blank=True)
    shipping_carrier = models.CharField(
        "empresa de envío",
        max_length=16,
        choices=ShippingCarrier.choices,
        blank=True,
    )
    shipping_agency = models.CharField("dirección de agencia", max_length=240, blank=True)
    notes = models.CharField("notas", max_length=400, blank=True)
    items = models.JSONField("artículos", default=list)
    subtotal = models.DecimalField("subtotal histórico", max_digits=10, decimal_places=2, default=Decimal("0"))
    discount_total = models.DecimalField("descuentos históricos", max_digits=10, decimal_places=2, default=Decimal("0"))
    tier_code = models.CharField("código de nivel", max_length=24, blank=True)
    tier_name = models.CharField("nivel aplicado", max_length=60, blank=True)
    tier_discount_total = models.DecimalField(
        "descuento por nivel", max_digits=10, decimal_places=2, default=Decimal("0")
    )
    total = models.DecimalField("total consultado", max_digits=10, decimal_places=2)
    inventory_deducted = models.BooleanField("inventario descontado", default=False)
    client_token = models.UUIDField("clave idempotente del cliente", unique=True, null=True, blank=True)
    player_user_id = models.CharField("ID de jugador", max_length=80, blank=True)
    player_zone_id = models.CharField("Zone ID / Servidor", max_length=80, blank=True)
    player_nickname = models.CharField("nickname verificado", max_length=100, blank=True)
    provider_tx_id = models.CharField("ID de transacción proveedor", max_length=120, blank=True)
    fulfillment_status = models.CharField(
        "estado de despacho",
        max_length=16,
        choices=FulfillmentStatus.choices,
        default=FulfillmentStatus.PENDING,
    )
    fulfillment_response = models.JSONField("log del proveedor", default=dict, blank=True)
    coupon_code = models.CharField("cupón aplicado", max_length=32, blank=True)
    coupon_discount = models.DecimalField(
        "descuento por cupón", max_digits=10, decimal_places=2, default=Decimal("0")
    )
    points_awarded = models.BooleanField("puntos acreditados", default=False)
    status = models.CharField(
        "estado", max_length=24, choices=Status.choices, default=Status.PENDING_CONTACT
    )
    created_at = models.DateTimeField("recibido", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "-created_at"), name="order_stat_created_idx"),
            models.Index(fields=("user", "-created_at"), name="order_user_created_idx"),
            models.Index(fields=("customer",), name="order_customer_idx"),
            models.Index(fields=("contact_email",), name="order_email_idx"),
            models.Index(fields=("contact_phone",), name="order_phone_idx"),
        ]
        verbose_name = "pedido"
        verbose_name_plural = "pedidos"

    def __str__(self):
        return self.reference


class ProductOrderField(models.Model):
    class FieldType(models.TextChoices):
        TEXT = "text", "Texto"
        NUMBER = "number", "Número"
        CHOICE = "choice", "Lista de opciones"
        BOOLEAN = "boolean", "Sí o no"

    product = models.ForeignKey(
        Product, verbose_name="producto o servicio", on_delete=models.CASCADE,
        related_name="order_fields",
    )
    key = models.SlugField("clave", max_length=60)
    label = models.CharField("etiqueta", max_length=100)
    field_type = models.CharField(
        "tipo de campo", max_length=12, choices=FieldType.choices, default=FieldType.TEXT
    )
    required = models.BooleanField("obligatorio", default=True)
    options = models.JSONField("opciones", default=list, blank=True)
    position = models.PositiveSmallIntegerField("orden", default=0)

    class Meta:
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("product", "key"), name="unique_product_order_field_key"),
        ]
        verbose_name = "dato solicitado para pedido"
        verbose_name_plural = "datos solicitados para pedidos"

    def clean(self):
        super().clean()
        if (
            not self.key
            or not self.key.replace("-", "_").replace("_", "").isalnum()
            or not self.key[0].isalpha()
        ):
            raise ValidationError({"key": "Usa una clave que empiece con letra y solo incluya letras, números o guiones."})
        if self.field_type == self.FieldType.CHOICE:
            if not isinstance(self.options, list) or not self.options or any(
                not isinstance(option, str) or not option.strip()
                for option in self.options
            ):
                raise ValidationError({"options": "Define opciones de texto no vacías."})
        elif self.options not in (None, []):
            raise ValidationError({"options": "Solo las listas pueden tener opciones."})

    def __str__(self):
        return f"{self.product}: {self.label}"


class OrderLineItem(models.Model):
    order = models.ForeignKey(
        Order, verbose_name="pedido", on_delete=models.CASCADE, related_name="lines"
    )
    product = models.ForeignKey(
        Product, verbose_name="producto actual", on_delete=models.SET_NULL,
        related_name="order_lines", blank=True, null=True,
    )
    product_name = models.CharField("nombre al solicitar", max_length=160)
    sku = models.CharField("SKU al solicitar", max_length=40, blank=True)
    quantity = models.PositiveIntegerField("cantidad")
    unit_price = models.DecimalField("precio original por unidad", max_digits=10, decimal_places=2)
    discount_per_unit = models.DecimalField("descuento por unidad", max_digits=10, decimal_places=2, default=Decimal("0"))
    subtotal = models.DecimalField("subtotal de la línea", max_digits=10, decimal_places=2)
    customer_data = models.JSONField("datos del servicio", default=dict, blank=True)

    class Meta:
        ordering = ("pk",)
        indexes = [
            models.Index(fields=("order", "product"), name="ordline_ord_prod_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="order_line_quantity_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="order_line_price_nonnegative"),
            models.CheckConstraint(condition=models.Q(discount_per_unit__gte=0), name="order_line_discount_nonnegative"),
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="order_line_subtotal_nonnegative"),
        ]
        verbose_name = "artículo de pedido"
        verbose_name_plural = "artículos de pedido"

    @property
    def effective_unit_price(self):
        return self.unit_price - self.discount_per_unit

    def __str__(self):
        return f"{self.product_name} × {self.quantity}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Las líneas históricas del pedido no se pueden modificar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Las líneas históricas del pedido no se pueden eliminar.")


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(
        Order, verbose_name="pedido", on_delete=models.CASCADE, related_name="status_history"
    )
    previous_status = models.CharField("estado anterior", max_length=24, blank=True)
    new_status = models.CharField("estado nuevo", max_length=24, choices=Order.Status.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="responsable", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="order_status_changes",
    )
    note = models.CharField("observación", max_length=400, blank=True)
    created_at = models.DateTimeField("fecha y hora", auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")
        verbose_name = "cambio de estado de pedido"
        verbose_name_plural = "historial de estados"

    def __str__(self):
        return f"{self.order.reference}: {self.get_new_status_display()}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("El historial del pedido es inmutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("El historial del pedido es inmutable.")


class OrderInternalNote(models.Model):
    order = models.ForeignKey(
        Order, verbose_name="pedido", on_delete=models.CASCADE, related_name="staff_notes"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="responsable", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="order_internal_notes",
    )
    body = models.CharField("observación interna", max_length=1000)
    created_at = models.DateTimeField("fecha y hora", auto_now_add=True)

    class Meta:
        ordering = ("created_at", "pk")
        verbose_name = "observación interna de pedido"
        verbose_name_plural = "observaciones internas de pedidos"

    def __str__(self):
        return f"{self.order.reference}: observación interna"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Las observaciones internas son inmutables; añade una nueva nota.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Las observaciones internas son inmutables.")


class InventoryMovement(models.Model):
    class MovementType(models.TextChoices):
        ENTRY = "entry", "Entrada de mercancía"
        EXIT = "exit", "Salida de mercancía"
        ADJUSTMENT_IN = "adjustment_in", "Ajuste positivo"
        ADJUSTMENT_OUT = "adjustment_out", "Ajuste negativo"
        RETURN = "return", "Devolución recibida"
        CORRECTION = "correction", "Corrección administrativa"

    class Direction(models.TextChoices):
        IN = "in", "Entrada"
        OUT = "out", "Salida"

    product = models.ForeignKey(
        Product, verbose_name="producto", on_delete=models.PROTECT,
        related_name="inventory_movements",
    )
    order = models.ForeignKey(
        Order, verbose_name="pedido relacionado", on_delete=models.PROTECT,
        blank=True, null=True, related_name="inventory_movements",
    )
    order_line = models.ForeignKey(
        OrderLineItem, verbose_name="artículo devuelto", on_delete=models.PROTECT,
        blank=True, null=True, related_name="return_movements",
    )
    movement_type = models.CharField(
        "tipo de movimiento", max_length=16, choices=MovementType.choices
    )
    direction = models.CharField(
        "dirección de la corrección", max_length=3, choices=Direction.choices, blank=True
    )
    quantity = models.PositiveIntegerField("cantidad")
    previous_quantity = models.PositiveIntegerField("existencias anteriores")
    new_quantity = models.PositiveIntegerField("existencias posteriores")
    restocked = models.BooleanField("reincorporada al inventario", default=True)
    reason = models.CharField("motivo", max_length=400)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="responsable", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="inventory_movements",
    )
    created_at = models.DateTimeField("fecha y hora", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("product", "-created_at"), name="invmove_prod_cr_idx"),
            models.Index(fields=("movement_type", "-created_at"), name="invmove_type_cr_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="inventory_movement_quantity_positive"),
            models.CheckConstraint(condition=models.Q(new_quantity__gte=0), name="inventory_new_quantity_nonnegative"),
            models.UniqueConstraint(
                fields=("order", "product", "movement_type"),
                condition=models.Q(movement_type="exit", order__isnull=False),
                name="unique_order_product_inventory_exit",
            ),
        ]
        verbose_name = "movimiento de inventario"
        verbose_name_plural = "movimientos de inventario"

    def clean(self):
        super().clean()
        if self.quantity <= 0:
            raise ValidationError({"quantity": "La cantidad debe ser mayor que cero."})
        if not self.reason.strip():
            raise ValidationError({"reason": "Indica el motivo del movimiento."})
        if self.movement_type == self.MovementType.CORRECTION:
            if self.direction not in self.Direction.values:
                raise ValidationError({"direction": "Indica si la corrección es entrada o salida."})
        elif self.direction:
            raise ValidationError({"direction": "La dirección solo se configura para correcciones."})
        if self.movement_type == self.MovementType.RETURN and not self.order_id:
            raise ValidationError({"order": "Relaciona la devolución con su pedido original."})
        if self.movement_type == self.MovementType.RETURN and not self.order_line_id:
            raise ValidationError({"order_line": "Selecciona la línea específica que fue devuelta."})
        if (
            self.movement_type == self.MovementType.RETURN
            and self.order_id
            and self.product_id
            and not self.order.inventory_movements.filter(
                product_id=self.product_id,
                movement_type=self.MovementType.EXIT,
            ).exists()
        ):
            raise ValidationError({"order": "No hay una salida de inventario que pueda devolverse."})
        if self.movement_type != self.MovementType.RETURN and self.order_line_id:
            raise ValidationError({"order_line": "Solo las devoluciones se relacionan con una línea del pedido."})
        if (
            self.order_line_id
            and (
                self.order_line.order_id != self.order_id
                or self.order_line.product_id != self.product_id
            )
        ):
            raise ValidationError({"order_line": "La línea devuelta debe pertenecer al pedido y producto relacionados."})
        if self.movement_type != self.MovementType.RETURN and not self.restocked:
            raise ValidationError({"restocked": "Esta opción solo aplica a devoluciones."})
        if self.movement_type in (
            self.MovementType.ENTRY, self.MovementType.ADJUSTMENT_IN,
        ):
            expected = self.previous_quantity + self.quantity
        elif self.movement_type in (
            self.MovementType.EXIT, self.MovementType.ADJUSTMENT_OUT,
        ):
            expected = self.previous_quantity - self.quantity
        elif self.movement_type == self.MovementType.RETURN:
            expected = self.previous_quantity + self.quantity if self.restocked else self.previous_quantity
        else:
            expected = self.previous_quantity + (
                self.quantity if self.direction == self.Direction.IN else -self.quantity
            )
        if expected < 0:
            raise ValidationError({"quantity": "El movimiento no puede dejar existencias negativas."})
        if self.new_quantity != expected:
            raise ValidationError({"new_quantity": "Las existencias posteriores no coinciden con el movimiento."})

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Los movimientos son inmutables; registra un movimiento compensatorio.")
        if self.pk:
            raise ValidationError("No se puede reemplazar un movimiento existente.")
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Los movimientos son inmutables; registra un movimiento compensatorio.")

    def __str__(self):
        return f"{self.product.sku}: {self.get_movement_type_display()} × {self.quantity}"


class Review(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        APPROVED = "approved", "Aprobada"
        REJECTED = "rejected", "Rechazada"

    name = models.CharField("nombre", max_length=60)
    product = models.ForeignKey(
        Product, verbose_name="producto", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="reviews",
    )
    rating = models.PositiveSmallIntegerField(
        "calificación", validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    title = models.CharField("título", max_length=120, blank=True)
    body = models.TextField("opinión", max_length=1000)
    photo = models.ImageField("fotografía", upload_to="reviews/", blank=True)
    verified_order = models.ForeignKey(
        Order, verbose_name="pedido verificado", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="verified_reviews",
    )
    purchase_verified = models.BooleanField("compra verificada", default=False)
    status = models.CharField(
        "estado", max_length=12, choices=Status.choices, default=Status.PENDING
    )
    created_at = models.DateTimeField("recibida", auto_now_add=True)
    moderated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="moderada por",
        on_delete=models.SET_NULL, blank=True, null=True,
        related_name="moderated_reviews",
    )
    moderated_at = models.DateTimeField("fecha de moderación", blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "-created_at"), name="rev_stat_created_idx"),
            models.Index(fields=("product", "status", "-created_at"), name="rev_prod_stat_cr_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("verified_order", "product"),
                condition=models.Q(verified_order__isnull=False, product__isnull=False),
                name="unique_verified_order_product_review",
            ),
        ]
        verbose_name = "referencia de cliente"
        verbose_name_plural = "referencias de clientes"

    def clean(self):
        super().clean()
        if self.purchase_verified and not self.verified_order_id:
            raise ValidationError({
                "verified_order": "Vincula un pedido real para verificar la compra."
            })
        if self.verified_order_id:
            if not self.product_id:
                raise ValidationError({
                    "product": "Selecciona el producto asociado al pedido verificado."
                })
            if self.verified_order.status != Order.Status.COMPLETED:
                raise ValidationError({
                    "verified_order": "Solo se verifican pedidos completados."
                })
            if not self.verified_order.lines.filter(product_id=self.product_id).exists():
                raise ValidationError({
                    "verified_order": "El pedido no contiene este producto."
                })

    def __str__(self):
        return f"{self.name} · {self.rating}/5"


class ReviewModerationEvent(models.Model):
    review = models.ForeignKey(
        Review, verbose_name="reseña", on_delete=models.SET_NULL,
        blank=True, null=True, related_name="moderation_events",
    )
    reviewer_name = models.CharField("autor", max_length=60)
    product_name = models.CharField("producto", max_length=160, blank=True)
    previous_status = models.CharField("estado anterior", max_length=12, blank=True)
    new_status = models.CharField("estado nuevo", max_length=12)
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="moderada por",
        on_delete=models.SET_NULL, blank=True, null=True,
        related_name="review_moderation_events",
    )
    note = models.CharField("nota", max_length=250, blank=True)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "acción de moderación"
        verbose_name_plural = "acciones de moderación"

    def __str__(self):
        return f"{self.reviewer_name}: {self.previous_status} → {self.new_status}"


class AdminNotification(models.Model):
    class Category(models.TextChoices):
        ORDER = "order", "Pedidos"
        INVENTORY = "inventory", "Inventario"
        REVIEW = "review", "Reseñas"

    class Level(models.TextChoices):
        INFO = "info", "Información"
        WARNING = "warning", "Atención"

    event_key = models.CharField("clave del evento", max_length=120, unique=True)
    category = models.CharField("categoría", max_length=12, choices=Category.choices)
    level = models.CharField("prioridad", max_length=12, choices=Level.choices, default=Level.INFO)
    title = models.CharField("título", max_length=120)
    message = models.CharField("mensaje", max_length=240)
    target_url = models.CharField("enlace interno", max_length=240, blank=True)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "notificación administrativa"
        verbose_name_plural = "notificaciones administrativas"

    def __str__(self):
        return self.title


class AdminNotificationRead(models.Model):
    notification = models.ForeignKey(
        AdminNotification, on_delete=models.CASCADE, related_name="read_records"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="admin_notification_reads",
    )
    read_at = models.DateTimeField("leída", auto_now_add=True)

    class Meta:
        ordering = ("-read_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("notification", "user"),
                name="unique_admin_notification_read",
            ),
        ]
        verbose_name = "lectura de notificación"
        verbose_name_plural = "lecturas de notificaciones"


class CustomerNotification(models.Model):
    class Category(models.TextChoices):
        ORDER = "order", "Pedido"
        TOPUP = "topup", "Recarga"
        REWARDS = "rewards", "Senkai Points"
        ACCOUNT = "account", "Cuenta"

    class Level(models.TextChoices):
        INFO = "info", "Información"
        SUCCESS = "success", "Éxito"
        WARNING = "warning", "Atención"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="customer_notifications",
    )
    event_key = models.CharField("clave de evento", max_length=140, blank=True)
    category = models.CharField(
        "categoría", max_length=24, choices=Category.choices, default=Category.ORDER
    )
    level = models.CharField(
        "nivel", max_length=16, choices=Level.choices, default=Level.INFO
    )
    title = models.CharField("título", max_length=120)
    message = models.CharField("mensaje", max_length=240)
    target_url = models.CharField("enlace", max_length=240, blank=True)
    is_read = models.BooleanField("leída", default=False)
    read_at = models.DateTimeField("leída el", null=True, blank=True)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [
            models.Index(
                fields=("user", "is_read", "-created_at"),
                name="idx_cust_notif_user_read",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("user", "event_key"),
                condition=models.Q(event_key__gt=""),
                name="uniq_cust_notif_user_event",
            ),
        ]
        verbose_name = "notificación de cliente"
        verbose_name_plural = "notificaciones de clientes"

    def __str__(self):
        return f"{self.user_id}: {self.title}"


class LoyaltyTier(models.Model):
    class BadgeTheme(models.TextChoices):
        BRONZE = "bronze", "Bronce"
        SILVER = "silver", "Plata"
        GOLD = "gold", "Oro"
        VOLT = "volt", "Élite Volt"

    code = models.SlugField("código", max_length=24, unique=True)
    name = models.CharField("nombre", max_length=60)
    rank = models.PositiveSmallIntegerField("rango", default=1)
    min_orders = models.PositiveIntegerField("pedidos confirmados mínimos", default=0)
    min_spent = models.DecimalField(
        "monto acumulado mínimo", max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    discount_percent = models.DecimalField(
        "descuento en tienda (%)", max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    badge_theme = models.CharField(
        "estilo visual", max_length=16, choices=BadgeTheme.choices, default=BadgeTheme.BRONZE
    )
    perks = models.TextField("beneficios visibles", blank=True)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ("rank", "min_orders", "min_spent")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(discount_percent__gte=0) & models.Q(discount_percent__lte=50),
                name="loyalty_tier_discount_bounds",
            ),
            models.CheckConstraint(
                condition=models.Q(min_spent__gte=0),
                name="loyalty_tier_min_spent_nonnegative",
            ),
        ]
        verbose_name = "nivel de cliente"
        verbose_name_plural = "niveles de clientes"

    def __str__(self):
        return f"{self.name} ({self.discount_percent:g}%)"

    @property
    def perk_lines(self):
        return [line.strip() for line in (self.perks or "").splitlines() if line.strip()]


class CustomerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="usuario",
        on_delete=models.CASCADE, related_name="customer_profile",
    )
    avatar = models.ImageField("avatar", upload_to="avatars/", blank=True)
    phone = models.CharField("teléfono", max_length=24, blank=True)
    national_id = models.CharField("cédula de identidad", max_length=24, blank=True)
    preferred_carrier = models.CharField(
        "empresa de envío preferida",
        max_length=16,
        choices=Order.ShippingCarrier.choices,
        blank=True,
    )
    preferred_agency = models.CharField("agencia preferida", max_length=240, blank=True)
    tier = models.ForeignKey(
        LoyaltyTier, verbose_name="nivel actual",
        on_delete=models.SET_NULL, related_name="customers",
        null=True, blank=True,
    )
    manual_tier = models.BooleanField("ajuste manual de nivel", default=False)
    favorite_product_ids = models.JSONField("favoritos sincronizados", default=list, blank=True)
    completed_orders_count = models.PositiveIntegerField("pedidos calificados", default=0)
    lifetime_spent = models.DecimalField(
        "gasto acumulado", max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    senkai_points = models.PositiveIntegerField("Senkai Points", default=0)
    two_factor_enabled = models.BooleanField("2FA activo", default=False)
    account_verified = models.BooleanField("cuenta verificada", default=False)
    created_at = models.DateTimeField("registro", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ("-lifetime_spent", "-completed_orders_count", "user__username")
        indexes = [
            models.Index(fields=("-lifetime_spent", "-completed_orders_count"), name="cprof_spent_ord_idx"),
        ]
        verbose_name = "perfil de cliente"
        verbose_name_plural = "perfiles de clientes"

    def __str__(self):
        tier_label = self.tier.name if self.tier_id else "Sin nivel"
        return f"{self.user.get_username()} · {tier_label}"


class SavedGameAccount(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="saved_game_accounts",
    )
    game = models.ForeignKey(
        RechargeGame,
        verbose_name="juego",
        on_delete=models.CASCADE,
        related_name="saved_accounts",
    )
    alias = models.CharField("alias", max_length=60, blank=True)
    player_user_id = models.CharField("ID de jugador", max_length=80)
    player_zone_id = models.CharField("Zone ID / Servidor", max_length=80, blank=True)
    verified_nickname = models.CharField("nickname verificado", max_length=100, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    updated_at = models.DateTimeField("actualizada", auto_now=True)

    class Meta:
        ordering = ("game__position", "-updated_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "game", "player_user_id", "player_zone_id"),
                name="uniq_saved_game_account",
            ),
        ]
        verbose_name = "cuenta de juego guardada"
        verbose_name_plural = "cuentas de juego guardadas"

    def __str__(self):
        label = self.alias or self.verified_nickname or self.player_user_id
        return f"{self.game.name}: {label}"


class PointsTransaction(models.Model):
    class Kind(models.TextChoices):
        EARN_ORDER = "earn_order", "Puntos por pedido"
        EARN_BONUS = "earn_bonus", "Bono de creador / evento"
        REDEEM_COUPON = "redeem_coupon", "Canje por cupón"
        ADJUSTMENT = "adjustment", "Ajuste administrativo"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="points_transactions",
    )
    order = models.ForeignKey(
        Order,
        verbose_name="pedido",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="points_transactions",
    )
    kind = models.CharField("tipo", max_length=24, choices=Kind.choices)
    points = models.IntegerField("puntos")
    balance_after = models.PositiveIntegerField("balance resultante", default=0)
    description = models.CharField("descripción", max_length=200)
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(fields=("user", "-created_at"), name="ptx_user_created_idx"),
        ]
        verbose_name = "movimiento de puntos"
        verbose_name_plural = "movimientos de puntos"

    def __str__(self):
        sign = "+" if self.points >= 0 else ""
        return f"{self.user.get_username()} {sign}{self.points} PTS"


class RewardCoupon(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="reward_coupons",
    )
    code = models.CharField("código", max_length=32, unique=True)
    discount_amount = models.DecimalField("descuento ($)", max_digits=8, decimal_places=2)
    min_order_total = models.DecimalField(
        "compra mínima ($)", max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    points_cost = models.PositiveIntegerField("costo en puntos", default=0)
    is_used = models.BooleanField("usado", default=False)
    used_at = models.DateTimeField("usado el", null=True, blank=True)
    used_order = models.ForeignKey(
        Order,
        verbose_name="pedido donde se usó",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="redeemed_coupons",
    )
    expires_at = models.DateTimeField("vence el", null=True, blank=True)
    created_at = models.DateTimeField("emitido el", auto_now_add=True)

    class Meta:
        ordering = ("is_used", "-created_at", "-pk")
        verbose_name = "cupón de recompensa"
        verbose_name_plural = "cupones de recompensa"

    def is_usable_for(self, subtotal: Decimal) -> bool:
        if self.is_used:
            return False
        if self.expires_at and timezone.now() > self.expires_at:
            return False
        return Decimal(subtotal) >= Decimal(self.min_order_total or 0)

    def __str__(self):
        return f"{self.code} (-${self.discount_amount})"


class TierAuditEvent(models.Model):
    profile = models.ForeignKey(
        CustomerProfile, verbose_name="perfil",
        on_delete=models.CASCADE, related_name="tier_events",
    )
    previous_tier_name = models.CharField("nivel anterior", max_length=60, blank=True)
    new_tier_name = models.CharField("nivel nuevo", max_length=60, blank=True)
    manual_override = models.BooleanField("ajuste manual", default=False)
    reason = models.CharField("motivo", max_length=240, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="responsable",
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tier_audit_events",
    )
    created_at = models.DateTimeField("fecha", auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "cambio de nivel"
        verbose_name_plural = "historial de niveles"

    def __str__(self):
        return f"{self.profile.user.get_username()}: {self.previous_tier_name or '—'} → {self.new_tier_name or '—'}"
