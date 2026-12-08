import re
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Q
from django.forms import BaseInlineFormSet, inlineformset_factory

from .access import ADMIN_ROLES
from .utils_media import sanitize_uploaded_image
from .models import (
    AvailabilityStatus,
    Category,
    CategorySpecification,
    CustomerProfile,
    Department,
    LoyaltyTier,
    Product,
    ProductImage,
    ProductCondition,
    Review,
    RewardCoupon,
    SavedGameAccount,
    StoreSettings,
    InventoryMovement,
    Order,
    OrderLineItem,
    ProductOrderField,
    RechargeGame,
    RechargeGameField,
    RechargePackage,
)


class CategoryChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        if obj.parent_id:
            return f"{obj.parent.name} / {obj.name}"
        return obj.name


class ProductForm(forms.ModelForm):
    department = forms.ModelChoiceField(
        queryset=Department.objects.none(), label="departamento"
    )
    category = CategoryChoiceField(
        queryset=Category.objects.none(), label="categoría / subcategoría"
    )
    initial_stock_quantity = forms.IntegerField(
        label="Existencias iniciales",
        required=False,
        min_value=0,
        max_value=100000,
        initial=0,
        help_text="Opcional al crear un producto con control de inventario (luego se gestiona en Inventario).",
    )
    section_groups = (
        (
            "1. Identificación y Categoría",
            ("sku", "name", "department", "category", "brand", "model_name", "description"),
        ),
        (
            "2. Precios y Promoción",
            ("price", "sale_price", "sale_starts_at", "sale_ends_at", "condition_status", "availability_status", "featured", "active"),
        ),
        (
            "3. Inventario y Stock",
            ("inventory_mode", "stock_minimum", "stock_maximum", "initial_stock_quantity"),
        ),
        (
            "4. Garantía",
            ("warranty",),
        ),
        (
            "5. Imagen Principal de Portada",
            ("image",),
        ),
    )

    class Meta:
        model = Product
        fields = (
            "sku", "name", "department", "category", "brand", "model_name",
            "description", "price", "sale_price", "sale_starts_at", "sale_ends_at",
            "condition_status", "availability_status",
            "featured", "active", "image", "warranty",
            "inventory_mode", "stock_minimum", "stock_maximum",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "warranty": forms.Textarea(attrs={"rows": 2, "placeholder": "Ej. 1 año de garantía directa por defectos de fábrica."}),
            "inventory_mode": forms.Select(),
            "sale_starts_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
            "sale_ends_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
        }
        labels = {
            "brand": "Marca / fabricante",
            "model_name": "Modelo",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.order_by("position", "name")
        self.fields["inventory_mode"].required = False
        self.fields["stock_minimum"].required = False
        self.fields["stock_maximum"].required = False
        if not self.is_bound:
            self.fields["inventory_mode"].initial = (
                self.instance.inventory_mode
                if self.instance and self.instance.pk
                else Product.InventoryMode.NONE
            )
            self.fields["stock_minimum"].initial = (
                self.instance.stock_minimum if self.instance and self.instance.pk else 0
            )
        categories = Category.objects.select_related("department", "parent")
        selected_department = None
        if self.is_bound:
            selected_department = self.data.get(self.add_prefix("department"))
        elif self.instance and self.instance.pk:
            selected_department = self.instance.department_id
        if selected_department:
            categories = categories.filter(department_id=selected_department)
            self.fields["category"].empty_label = "Selecciona una categoría"
            self.fields["category"].queryset = categories.order_by(
                "department__position", "position", "name"
            )
        else:
            self.fields["category"].empty_label = "Primero elige un departamento"
            self.fields["category"].queryset = Category.objects.none()

        if self.instance and self.instance.pk:
            self.fields.pop("initial_stock_quantity", None)
            self.section_groups = tuple(
                (title, tuple(f for f in fields if f != "initial_stock_quantity"))
                for title, fields in self.section_groups
            )
        self.fields["condition_status"].queryset = ProductCondition.objects.filter(active=True)
        if self.instance and self.instance.pk and self.instance.condition_status_id:
            self.fields["condition_status"].queryset = ProductCondition.objects.filter(
                Q(active=True) | Q(pk=self.instance.condition_status_id)
            )
        self.fields["availability_status"].queryset = AvailabilityStatus.objects.filter(active=True)
        if self.instance and self.instance.pk and self.instance.availability_status_id:
            self.fields["availability_status"].queryset = AvailabilityStatus.objects.filter(
                Q(active=True) | Q(pk=self.instance.availability_status_id)
            )
        self.specification_definitions = []
        self.specification_fields = []
        selected_category = None
        if selected_department:
            category_id = (
                self.data.get(self.add_prefix("category"))
                if self.is_bound else getattr(self.instance, "category_id", None)
            )
            if category_id:
                selected_category = Category.objects.filter(
                    pk=category_id, department_id=selected_department
                ).select_related("parent").first()
        if selected_category:
            category_ids = [selected_category.pk]
            if selected_category.parent_id:
                category_ids.append(selected_category.parent_id)
            self.specification_definitions = list(
                CategorySpecification.objects.filter(category_id__in=category_ids)
                .order_by("category__parent_id", "position", "label")
            )
        current_specs = self.instance.specs if isinstance(self.instance.specs, dict) else {}
        for definition in self.specification_definitions:
            name = f"spec__{definition.key}"
            if definition.field_type == CategorySpecification.FieldType.NUMBER:
                field = forms.DecimalField(
                    required=definition.required, max_digits=14, decimal_places=4,
                    min_value=0, label=definition.label,
                )
                if definition.key in current_specs:
                    try:
                        field.initial = current_specs[definition.key]
                    except (TypeError, ValueError):
                        pass
            elif definition.field_type == CategorySpecification.FieldType.BOOLEAN:
                field = forms.TypedChoiceField(
                    choices=(("", "Selecciona"), ("true", "Sí"), ("false", "No")),
                    coerce=lambda value: value == "true",
                    empty_value=None, required=definition.required, label=definition.label,
                )
                if definition.key in current_specs and isinstance(
                    current_specs[definition.key], bool
                ):
                    field.initial = str(current_specs[definition.key]).lower()
            elif definition.field_type == CategorySpecification.FieldType.CHOICE:
                options = definition.options if isinstance(definition.options, list) else []
                field = forms.ChoiceField(
                    choices=[("", "Selecciona")] + [
                        (option, option) for option in options if isinstance(option, str)
                    ],
                    required=definition.required, label=definition.label,
                )
                field.initial = current_specs.get(definition.key, "")
            else:
                field = forms.CharField(
                    required=definition.required, max_length=500, label=definition.label
                )
                field.initial = current_specs.get(definition.key, "")
            field.widget.attrs.update({"class": "admin-specification-input"})
            self.fields[name] = field
            self.specification_fields.append(name)

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("inventory_mode"):
            cleaned["inventory_mode"] = (
                self.instance.inventory_mode
                if self.instance and self.instance.pk
                else Product.InventoryMode.NONE
            )
        if cleaned.get("stock_minimum") is None:
            cleaned["stock_minimum"] = (
                self.instance.stock_minimum if self.instance and self.instance.pk else 0
            )
        price = cleaned.get("price")
        sale_price = cleaned.get("sale_price")
        if price is not None and sale_price is not None and sale_price >= price:
            self.add_error("sale_price", "El precio de oferta debe ser menor que el precio original.")
        if sale_price is None and (
            cleaned.get("sale_starts_at") or cleaned.get("sale_ends_at")
        ):
            self.add_error(
                "sale_price",
                "Indica un precio de oferta antes de programar sus fechas.",
            )
        if (
            cleaned.get("sale_starts_at") and cleaned.get("sale_ends_at")
            and cleaned["sale_ends_at"] <= cleaned["sale_starts_at"]
        ):
            self.add_error("sale_ends_at", "La oferta debe terminar después de su inicio.")
        if cleaned.get("category") and cleaned.get("department") != cleaned["category"].department:
            self.add_error("category", "La categoría debe pertenecer al departamento seleccionado.")
        if "required_fields" in cleaned and not isinstance(cleaned["required_fields"], list):
            self.add_error("required_fields", "Usa una lista JSON de datos requeridos.")
        initial_stock = cleaned.get("initial_stock_quantity") or 0
        if initial_stock > 0 and cleaned.get("inventory_mode") == Product.InventoryMode.NONE:
            self.add_error(
                "initial_stock_quantity",
                "Selecciona un modo de control de inventario antes de cargar existencias iniciales.",
            )
        specifications = dict(self.instance.specs) if isinstance(self.instance.specs, dict) else {}
        for definition in self.specification_definitions:
            value = cleaned.get(f"spec__{definition.key}")
            if value is None or value == "":
                specifications.pop(definition.key, None)
            elif isinstance(value, Decimal):
                specifications[definition.key] = format(value.normalize(), "f")
            else:
                specifications[definition.key] = value
        cleaned["specs"] = specifications
        return cleaned

    def clean_image(self):
        image = self.cleaned_data.get("image")
        uploaded_image = self.files.get(self.add_prefix("image"))
        if uploaded_image and image:
            return sanitize_uploaded_image(
                image,
                max_bytes=8 * 1024 * 1024,
                field_label="La imagen principal",
            )
        return image

    def save(self, commit=True):
        self.instance.specs = self.cleaned_data.get("specs", {})
        return super().save(commit=commit)


class ProductImageForm(forms.ModelForm):
    class Meta:
        model = ProductImage
        fields = ("image", "alt_text", "position", "is_primary")

    def clean_image(self):
        image = self.cleaned_data.get("image")
        uploaded_image = self.files.get(self.add_prefix("image"))
        if uploaded_image and image:
            return sanitize_uploaded_image(
                image,
                max_bytes=8 * 1024 * 1024,
                field_label="Cada imagen",
            )
        return image


class ProductImageFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        primary_count = sum(
            1 for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE", False)
            and form.cleaned_data.get("is_primary", False)
        )
        if primary_count > 1:
            raise forms.ValidationError("Selecciona como máximo una imagen principal.")


class ProductOrderFieldForm(forms.ModelForm):
    class Meta:
        model = ProductOrderField
        fields = ("key", "label", "field_type", "required", "options", "position")
        widgets = {
            "options": forms.Textarea(attrs={
                "rows": 2, "placeholder": '["PC", "PlayStation", "Xbox"]',
            }),
        }

    def clean_options(self):
        options = self.cleaned_data.get("options")
        return [] if options is None else options

    def clean_key(self):
        key = self.cleaned_data["key"].strip().lower().replace("-", "_")
        if (
            not key
            or not key.replace("_", "").isalnum()
            or not key[0].isalpha()
        ):
            raise forms.ValidationError("Usa una clave que empiece con letra y solo incluya letras, números o guiones bajos.")
        return key


class RechargeGameForm(forms.ModelForm):
    class Meta:
        model = RechargeGame
        fields = (
            "name",
            "slug",
            "description",
            "instructions",
            "image",
            "currency_name",
            "region_label",
            "user_id_label",
            "zone_id_label",
            "requires_zone_id",
            "requires_server",
            "server_options",
            "active",
            "featured",
            "position",
        )
        widgets = {
            "slug": forms.TextInput(attrs={"placeholder": "Opcional (se genera automático)"}),
            "description": forms.Textarea(attrs={"rows": 3}),
            "instructions": forms.Textarea(attrs={"rows": 4}),
            "server_options": forms.Textarea(
                attrs={"rows": 2, "placeholder": '["América", "Europa", "Asia"]'}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for fname in ("user_id_label", "zone_id_label", "currency_name", "region_label"):
            self.fields[fname].required = False

    def clean_user_id_label(self):
        return (self.cleaned_data.get("user_id_label") or "").strip() or "Player ID"

    def clean_zone_id_label(self):
        return (self.cleaned_data.get("zone_id_label") or "").strip() or "Zone ID"

    def clean_currency_name(self):
        return (self.cleaned_data.get("currency_name") or "").strip() or "Diamantes"

    def clean_region_label(self):
        return (self.cleaned_data.get("region_label") or "").strip() or "Global"

    def clean_server_options(self):
        value = self.cleaned_data.get("server_options")
        if value in (None, ""):
            return []
        if not isinstance(value, list) or not all(
            isinstance(opt, str) and opt.strip() for opt in value
        ):
            raise forms.ValidationError(
                'Ingresa una lista JSON válida de servidores, por ejemplo ["América", "Europa"].'
            )
        return [opt.strip() for opt in value]

    def clean_image(self):
        image = self.cleaned_data.get("image")
        uploaded_image = self.files.get(self.add_prefix("image"))
        if uploaded_image and image:
            return sanitize_uploaded_image(
                image,
                max_bytes=8 * 1024 * 1024,
                field_label="La imagen del juego",
            )
        return image


class RechargeGameFieldForm(forms.ModelForm):
    class Meta:
        model = RechargeGameField
        fields = (
            "key", "label", "field_type", "required", "help_text",
            "options", "position",
        )
        widgets = {
            "help_text": forms.TextInput(attrs={"maxlength": 180}),
            "options": forms.Textarea(attrs={
                "rows": 2, "placeholder": '["América", "Europa"]',
            }),
        }

    def clean_options(self):
        options = self.cleaned_data.get("options")
        return [] if options is None else options

    def clean_key(self):
        key = self.cleaned_data["key"].strip().lower().replace("-", "_")
        if (
            not key
            or not key.replace("_", "").isalnum()
            or not key[0].isalpha()
        ):
            raise forms.ValidationError(
                "Usa una clave que empiece con letra y solo incluya letras, números o guiones bajos."
            )
        return key


class RechargePackageForm(forms.ModelForm):
    class Meta:
        model = RechargePackage
        fields = (
            "product",
            "amount",
            "bonus_amount",
            "description",
            "provider_code",
            "provider_sku",
            "active",
            "position",
        )
        widgets = {
            "amount": forms.TextInput(attrs={"placeholder": "Ej.: 100 diamantes"}),
            "bonus_amount": forms.TextInput(attrs={"placeholder": "Ej.: +10 bono"}),
            "provider_sku": forms.TextInput(attrs={"placeholder": "Ej.: MLBB-100"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["provider_code"].required = False
        products = Product.objects.filter(
            department__code=Department.DIGITAL
        ).select_related("department", "category")
        if self.instance and self.instance.pk:
            products = Product.objects.filter(
                Q(department__code=Department.DIGITAL)
                | Q(pk=self.instance.product_id)
            ).select_related("department", "category")
        self.fields["product"].queryset = products.order_by("name")

    def clean_provider_code(self):
        return (self.cleaned_data.get("provider_code") or "").strip() or "mock"

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        if product and product.department.code != Department.DIGITAL:
            self.add_error("product", "Elige un producto del departamento Gaming y mercado digital.")
        return cleaned


RechargeGameFieldFormSet = inlineformset_factory(
    RechargeGame, RechargeGameField, form=RechargeGameFieldForm,
    extra=0, can_delete=True,
)

RechargePackageFormSet = inlineformset_factory(
    RechargeGame, RechargePackage, form=RechargePackageForm,
    extra=0, can_delete=True,
)


class OrderStatusUpdateForm(forms.Form):
    status = forms.ChoiceField(label="Nuevo estado", choices=Order.Status.choices)
    note = forms.CharField(
        label="Observación para el historial",
        required=False,
        max_length=400,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("status") == Order.Status.CANCELLED and not cleaned.get("note", "").strip():
            self.add_error("note", "Es obligatorio indicar el motivo de cancelación.")
        return cleaned


class OrderInternalNoteForm(forms.Form):
    body = forms.CharField(
        label="Observación interna", max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class OrderReturnForm(forms.Form):
    line = forms.ModelChoiceField(
        queryset=OrderLineItem.objects.none(), label="Artículo devuelto"
    )
    quantity = forms.IntegerField(label="Cantidad", min_value=1)
    reason = forms.CharField(label="Motivo", max_length=400)
    restocked = forms.BooleanField(
        label="Reincorporar al stock (producto revisado y apto)",
        required=False,
    )

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.order = order
        deducted_product_ids = order.inventory_movements.filter(
            movement_type=InventoryMovement.MovementType.EXIT
        ).values_list("product_id", flat=True)
        self.fields["line"].queryset = order.lines.filter(
            product_id__in=deducted_product_ids,
            product__inventory_mode__in=(
                Product.InventoryMode.PHYSICAL, Product.InventoryMode.DIGITAL,
            )
        ).select_related("product")

    def clean(self):
        cleaned = super().clean()
        line = cleaned.get("line")
        quantity = cleaned.get("quantity")
        if line and quantity and quantity > line.quantity:
            self.add_error("quantity", "La cantidad no puede superar la del artículo pedido.")
        if not (cleaned.get("reason") or "").strip():
            self.add_error("reason", "Indica el motivo de la devolución.")
        if (
            self.order.status != Order.Status.CANCELLED
            or not self.order.inventory_deducted
        ):
            raise forms.ValidationError(
                "Solo se registran devoluciones de pedidos cancelados que descontaron inventario."
            )
        return cleaned


class InventoryMovementForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(), label="Producto"
    )
    movement_type = forms.ChoiceField(
        label="Tipo",
        choices=(
            (InventoryMovement.MovementType.ENTRY, "Entrada de mercancía"),
            (InventoryMovement.MovementType.EXIT, "Salida de mercancía"),
            (InventoryMovement.MovementType.ADJUSTMENT_IN, "Ajuste positivo"),
            (InventoryMovement.MovementType.ADJUSTMENT_OUT, "Ajuste negativo"),
            (InventoryMovement.MovementType.CORRECTION, "Corrección administrativa"),
        ),
    )
    direction = forms.ChoiceField(
        label="Dirección de corrección",
        choices=(("", "Selecciona"),) + tuple(InventoryMovement.Direction.choices),
        required=False,
    )
    quantity = forms.IntegerField(label="Cantidad", min_value=1)
    reason = forms.CharField(label="Motivo", max_length=400)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.exclude(
            inventory_mode=Product.InventoryMode.NONE
        ).select_related("department", "category").order_by("name")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("movement_type") == InventoryMovement.MovementType.CORRECTION:
            if not cleaned.get("direction"):
                self.add_error("direction", "Indica si las existencias aumentan o disminuyen.")
        elif cleaned.get("direction"):
            self.add_error("direction", "La dirección solo aplica a correcciones.")
        if not (cleaned.get("reason") or "").strip():
            self.add_error("reason", "Indica el motivo del movimiento.")
        return cleaned


class CategorySpecificationForm(forms.ModelForm):
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(), label="categoría"
    )

    class Meta:
        model = CategorySpecification
        fields = (
            "category", "key", "label", "field_type", "options",
            "required", "filterable", "position",
        )
        widgets = {
            "options": forms.Textarea(attrs={
                "rows": 3, "placeholder": '["AM4", "AM5"]',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.select_related(
            "department"
        ).order_by("department__position", "position", "name")

    def clean_key(self):
        key = self.cleaned_data["key"].strip().lower().replace("-", "_")
        if not key.replace("_", "").isalnum() or not key[0].isalpha():
            raise forms.ValidationError(
                "Usa una clave que empiece con letra y solo contenga letras, números o guiones bajos."
            )
        return key

    def clean_options(self):
        options = self.cleaned_data.get("options")
        return [] if options is None else options


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ("name", "description", "image", "position", "active")

    def clean_image(self):
        image = self.cleaned_data.get("image")
        uploaded_image = self.files.get(self.add_prefix("image"))
        if uploaded_image and image:
            return sanitize_uploaded_image(
                image,
                max_bytes=8 * 1024 * 1024,
                field_label="La imagen del departamento",
            )
        return image


class CategoryForm(forms.ModelForm):
    department = forms.ModelChoiceField(
        queryset=Department.objects.none(), label="departamento"
    )

    class Meta:
        model = Category
        fields = ("name", "department", "parent", "image", "description", "position", "active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["department"].queryset = Department.objects.order_by("position", "name")
        selected_department = None
        if self.is_bound:
            selected_department = self.data.get(self.add_prefix("department"))
        elif self.instance and self.instance.pk:
            selected_department = self.instance.department_id
        parents = Category.objects.filter(parent__isnull=True)
        if selected_department:
            parents = parents.filter(department_id=selected_department)
        if self.instance and self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents.order_by("position", "name")

    def clean_image(self):
        image = self.cleaned_data.get("image")
        uploaded_image = self.files.get(self.add_prefix("image"))
        if uploaded_image and image:
            return sanitize_uploaded_image(
                image,
                max_bytes=8 * 1024 * 1024,
                field_label="La imagen de la categoría",
            )
        return image

    def clean(self):
        cleaned = super().clean()
        parent = cleaned.get("parent")
        if parent and parent.department != cleaned.get("department"):
            self.add_error("parent", "La categoría superior debe pertenecer al mismo departamento.")
        if parent and parent.parent_id:
            self.add_error("parent", "Las subcategorías solo pueden depender de una categoría principal.")
        if self.instance.pk and parent and parent.pk == self.instance.pk:
            self.add_error("parent", "Una categoría no puede ser superior de sí misma.")
        if (
            self.instance.pk
            and cleaned.get("department")
            and self.instance.department_id != cleaned["department"].pk
            and (self.instance.products.exists() or self.instance.children.exists())
        ):
            self.add_error(
                "department",
                "No se puede cambiar de departamento si la categoría tiene productos o subcategorías.",
            )
        return cleaned


class StoreSettingsForm(forms.ModelForm):
    section_groups = (
        (
            "Identidad y canales de atención",
            ("name", "whatsapp", "email", "instagram", "hours"),
        ),
        (
            "Portada y banner principal",
            ("hero_image", "hero_title", "hero_text"),
        ),
        (
            "Historia de marca y políticas legales",
            ("about", "terms", "warranty_policy"),
        ),
    )

    class Meta:
        model = StoreSettings
        fields = (
            "name", "whatsapp", "email", "instagram", "hours",
            "hero_image", "hero_title", "hero_text",
            "about", "terms", "warranty_policy",
        )
        widgets = {
            "hero_text": forms.Textarea(attrs={"rows": 3}),
            "about": forms.Textarea(attrs={"rows": 4}),
            "terms": forms.Textarea(attrs={"rows": 5}),
            "warranty_policy": forms.Textarea(attrs={"rows": 5}),
        }
        help_texts = {
            "hero_image": "Imagen o banner ligero de la portada (máximo 8 MB, formato JPG/PNG/WebP). Si no subes una imagen, se mostrará el arte editorial predeterminado.",
        }

    def clean_hero_image(self):
        uploaded_file = self.cleaned_data.get("hero_image")
        if not uploaded_file:
            return uploaded_file
        if getattr(uploaded_file, "file", None) and hasattr(uploaded_file, "size"):
            sanitize_uploaded_image(
                uploaded_file,
                max_bytes=8 * 1024 * 1024,
                field_label="La imagen de portada",
            )
        return uploaded_file


class PromotionForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(), label="Producto"
    )
    active = forms.BooleanField(
        label="Oferta activa o programada",
        required=False,
        initial=True,
    )
    sale_price = forms.DecimalField(
        label="Precio promocional",
        required=False,
        min_value=0,
        max_digits=10,
        decimal_places=2,
    )
    sale_starts_at = forms.DateTimeField(
        label="Inicio (opcional)",
        required=False,
        input_formats=("%Y-%m-%dT%H:%M",),
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    sale_ends_at = forms.DateTimeField(
        label="Fin (opcional)",
        required=False,
        input_formats=("%Y-%m-%dT%H:%M",),
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.select_related(
            "department", "category"
        ).order_by("name")

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        active = cleaned.get("active")
        sale_price = cleaned.get("sale_price")
        starts_at = cleaned.get("sale_starts_at")
        ends_at = cleaned.get("sale_ends_at")
        if active and sale_price is None:
            self.add_error("sale_price", "Indica el precio para activar la oferta.")
        if not active and (starts_at or ends_at):
            self.add_error(
                "active", "Activa la oferta para programar fechas."
            )
        if product and sale_price is not None and sale_price >= product.price:
            self.add_error("sale_price", "El precio de oferta debe ser menor que el precio original.")
        if starts_at and ends_at and ends_at <= starts_at:
            self.add_error("sale_ends_at", "La oferta debe terminar después de su inicio.")
        return cleaned


class AdminRoleAssignmentForm(forms.Form):
    user = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),
        label="Cuenta de personal",
    )
    roles = forms.MultipleChoiceField(
        choices=tuple(
            (key, role["label"]) for key, role in ADMIN_ROLES.items()
        ),
        required=False,
        label="Roles",
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = get_user_model().objects.filter(
            is_staff=True, is_superuser=False
        ).order_by("username")


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ("product", "name", "rating", "title", "body", "photo")
        widgets = {
            "product": forms.HiddenInput(),
            "body": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["website"] = forms.CharField(
            required=False,
            label="Deja este campo vacío",
            widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
        )
        products = Product.objects.filter(
            active=True, department__active=True, category__active=True
        )
        self.fields["product"].queryset = products

    def clean_website(self):
        value = self.cleaned_data.get("website", "").strip()
        if value:
            raise forms.ValidationError("La reseña no pudo validarse.")
        return value

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        uploaded_photo = self.files.get(self.add_prefix("photo"))
        if uploaded_photo and photo:
            return sanitize_uploaded_image(
                photo,
                max_bytes=4 * 1024 * 1024,
                field_label="La fotografía",
            )
        return photo

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("product"):
            self.add_error("product", "Selecciona un producto para opinar.")
        return cleaned


class ReviewAdminForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ("product", "name", "rating", "title", "body", "photo")

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        uploaded_photo = self.files.get(self.add_prefix("photo"))
        if uploaded_photo and photo:
            return sanitize_uploaded_image(
                photo,
                max_bytes=4 * 1024 * 1024,
                field_label="La fotografía",
            )
        return photo


class ReviewVerificationForm(forms.Form):
    verified_order = forms.ModelChoiceField(
        queryset=Order.objects.none(),
        label="Pedido completado",
    )
    confirmation = forms.BooleanField(
        required=True,
        label="Confirmé manualmente que esta compra corresponde a la persona autora.",
    )

    def __init__(self, *args, review, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["verified_order"].queryset = Order.objects.filter(
            status=Order.Status.COMPLETED,
            lines__product_id=review.product_id,
        ).distinct().order_by("-created_at")


def _validate_optional_phone(value):
    phone = str(value or "").strip()
    if not phone:
        return ""
    if (
        len(phone) > 24
        or not re.fullmatch(r"[0-9+()\-\s]+", phone)
        or len(re.sub(r"\D", "", phone)) < 6
    ):
        raise forms.ValidationError("Ingresa un teléfono válido con al menos 6 dígitos.")
    return phone


class CustomerRegistrationForm(UserCreationForm):
    first_name = forms.CharField(
        label="Nombre completo",
        max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Tu nombre"}),
    )
    email = forms.EmailField(
        label="Correo electrónico",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "nombre@correo.com"}),
    )
    phone = forms.CharField(
        label="Teléfono de contacto (opcional)",
        max_length=24,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "+58 412 123 4567"}),
    )

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "first_name", "email")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta registrada con este correo.")
        return email

    def clean_phone(self):
        return _validate_optional_phone(self.cleaned_data.get("phone", ""))

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["first_name"].strip()
        user.email = self.cleaned_data["email"]
        user.is_staff = False
        user.is_superuser = False
        if commit:
            user.save()
        return user


class CustomerLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Usuario",
        widget=forms.TextInput(attrs={"autocomplete": "username", "placeholder": "Tu usuario"}),
    )
    password = forms.CharField(
        label="Contraseña",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class CustomerProfileForm(forms.Form):
    first_name = forms.CharField(
        label="Nombre",
        max_length=100,
        widget=forms.TextInput(attrs={"autocomplete": "given-name"}),
    )
    last_name = forms.CharField(
        label="Apellido",
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "family-name"}),
    )
    national_id = forms.CharField(
        label="Cédula de identidad",
        max_length=24,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ej. V-25123456"}),
    )
    email = forms.EmailField(
        label="Correo electrónico",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    phone = forms.CharField(
        label="Teléfono de contacto",
        max_length=24,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )
    preferred_carrier = forms.ChoiceField(
        label="Empresa de envío (ZOOM o MRW)",
        required=False,
        choices=Order.ShippingCarrier.choices,
        widget=forms.RadioSelect,
    )
    preferred_agency = forms.CharField(
        label="Dirección de la agencia ZOOM / MRW más cercana",
        max_length=240,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ej. Agencia ZOOM Chacaíto, Caracas"}),
    )
    avatar = forms.ImageField(
        label="Avatar de cuenta",
        required=False,
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        carrier = (cleaned.get("preferred_carrier") or "").strip().lower()
        agency = (cleaned.get("preferred_agency") or "").strip()
        if carrier and len(agency) < 5:
            self.add_error(
                "preferred_agency",
                "Indica la dirección de la agencia más cercana para la empresa seleccionada.",
            )
        if agency and not carrier:
            self.add_error(
                "preferred_carrier",
                "Elige ZOOM o MRW para guardar tu agencia de envío.",
            )
        return cleaned

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        User = get_user_model()
        if User.objects.exclude(pk=self.user.pk).filter(email__iexact=email).exists():
            raise forms.ValidationError("Otro usuario ya utiliza este correo.")
        return email

    def clean_phone(self):
        return _validate_optional_phone(self.cleaned_data.get("phone", ""))

    def clean_national_id(self):
        value = self.cleaned_data.get("national_id", "").strip().upper()
        if not value:
            return ""
        digits = re.sub(r"\D", "", value)
        if len(digits) < 6 or not re.fullmatch(r"[VEJPG]?-?[\d.\s]{5,18}", value):
            raise forms.ValidationError("Ingresa una cédula válida (ejemplo: V-25123456).")
        return value

    def clean_avatar(self):
        uploaded = self.cleaned_data.get("avatar")
        if not uploaded:
            return None
        return sanitize_uploaded_image(
            uploaded, max_bytes=4 * 1024 * 1024, field_label="El avatar"
        )


class SavedGameAccountForm(forms.ModelForm):
    class Meta:
        model = SavedGameAccount
        fields = ("game", "alias", "player_user_id", "player_zone_id")
        widgets = {
            "alias": forms.TextInput(attrs={"placeholder": "Ej. Cuenta principal"}),
            "player_user_id": forms.TextInput(attrs={"placeholder": "ID / UID / Player Tag"}),
            "player_zone_id": forms.TextInput(attrs={"placeholder": "Zone ID o Servidor (si aplica)"}),
        }
        labels = {
            "game": "Juego",
            "alias": "Alias o etiqueta (opcional)",
            "player_user_id": "ID de jugador / UID",
            "player_zone_id": "Zone ID / Servidor",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["game"].queryset = RechargeGame.objects.filter(active=True).order_by("position", "name")
        self.fields["player_zone_id"].required = False

    def clean(self):
        cleaned = super().clean()
        game = cleaned.get("game")
        user_id = (cleaned.get("player_user_id") or "").strip()
        zone_id = (cleaned.get("player_zone_id") or "").strip()
        cleaned["player_user_id"] = user_id
        cleaned["player_zone_id"] = zone_id
        if not user_id:
            self.add_error("player_user_id", "Ingresa el ID de jugador.")
        if game and (game.requires_zone_id or game.requires_server) and not zone_id:
            label = game.zone_id_label or ("Servidor" if game.requires_server else "Zone ID")
            self.add_error("player_zone_id", f"Este juego requiere indicar «{label}».")
        return cleaned


class LoyaltyTierForm(forms.ModelForm):
    class Meta:
        model = LoyaltyTier
        fields = (
            "name",
            "min_orders",
            "min_spent",
            "discount_percent",
            "badge_theme",
            "perks",
            "active",
        )
        widgets = {
            "perks": forms.Textarea(attrs={"rows": 3}),
        }


class CustomerTierAssignmentForm(forms.Form):
    profile = forms.ModelChoiceField(
        queryset=CustomerProfile.objects.none(),
        label="Cliente",
    )
    tier = forms.ModelChoiceField(
        queryset=LoyaltyTier.objects.none(),
        required=False,
        label="Nivel asignado",
    )
    manual_override = forms.BooleanField(
        required=False,
        initial=True,
        label="Fijar nivel manualmente (omite cálculo automático)",
    )
    reason = forms.CharField(
        required=False,
        max_length=240,
        label="Motivo del ajuste",
        widget=forms.TextInput(attrs={"placeholder": "Opcional: ej. Cliente recurrente VIP"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["profile"].queryset = CustomerProfile.objects.select_related(
            "user", "tier"
        ).order_by("user__username")
        self.fields["tier"].queryset = LoyaltyTier.objects.filter(active=True).order_by("rank")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("manual_override") and not cleaned.get("tier"):
            self.add_error("tier", "Selecciona un nivel cuando actives el ajuste manual.")
        return cleaned


class ProductConditionForm(forms.ModelForm):
    class Meta:
        model = ProductCondition
        fields = ("name", "position", "active")


class AvailabilityStatusForm(forms.ModelForm):
    class Meta:
        model = AvailabilityStatus
        fields = ("name", "position", "active")


class AdminRewardCouponForm(forms.ModelForm):
    expires_days = forms.IntegerField(
        label="Vigencia (días)",
        min_value=1,
        max_value=365,
        initial=60,
        required=False,
    )

    class Meta:
        model = RewardCoupon
        fields = ("user", "code", "discount_amount", "min_order_total", "points_cost")
        widgets = {
            "code": forms.TextInput(attrs={"placeholder": "Opcional (ej. SK-VIP20)"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["code"].required = False
        self.fields["points_cost"].required = False
        self.fields["points_cost"].initial = 0
        self.fields["user"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")

    def clean_code(self):
        raw = (self.cleaned_data.get("code") or "").strip().upper()
        if not raw:
            import uuid
            return f"SK-{uuid.uuid4().hex[:8].upper()}"
        return raw

    def clean_points_cost(self):
        return self.cleaned_data.get("points_cost") or 0
