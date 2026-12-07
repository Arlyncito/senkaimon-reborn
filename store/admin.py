from django.contrib import admin

from .forms import (
    CategoryForm,
    ProductForm,
    ProductImageForm,
    ProductImageFormSet,
    ProductOrderFieldForm,
    DepartmentForm,
    RechargeGameForm,
    RechargeGameFieldForm,
    RechargePackageForm,
    ReviewAdminForm,
)
from .models import (
    AvailabilityStatus,
    Category,
    CategorySpecification,
    CreatorCode,
    CustomerProfile,
    Department,
    InventoryMovement,
    LoyaltyTier,
    Order,
    OrderInternalNote,
    OrderLineItem,
    OrderStatusHistory,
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
from .services import delete_review as delete_review_record


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    form = DepartmentForm
    list_display = ("name", "code", "position", "active")
    list_editable = ("position", "active")
    search_fields = ("name", "code", "description")
    ordering = ("position", "name")
    readonly_fields = ("code",)


@admin.register(ProductCondition)
class ProductConditionAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "position", "active")
    list_editable = ("position", "active")
    search_fields = ("name", "code")
    ordering = ("position", "name")
    readonly_fields = ("code",)


@admin.register(AvailabilityStatus)
class AvailabilityStatusAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "position", "active")
    list_editable = ("position", "active")
    search_fields = ("name", "code")
    ordering = ("position", "name")
    readonly_fields = ("code",)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    form = CategoryForm
    list_display = ("name", "department", "parent", "position", "active")
    list_filter = ("department", "active")
    search_fields = ("name", "description")


@admin.register(CategorySpecification)
class CategorySpecificationAdmin(admin.ModelAdmin):
    list_display = ("label", "category", "field_type", "required", "filterable", "position")
    list_filter = ("category__department", "field_type", "required", "filterable")
    search_fields = ("label", "key", "category__name")
    ordering = ("category__department__position", "category__position", "position", "label")


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    formset = ProductImageFormSet
    extra = 1
    fields = ("image", "alt_text", "position", "is_primary")


class ProductOrderFieldInline(admin.TabularInline):
    model = ProductOrderField
    form = ProductOrderFieldForm
    extra = 1
    fields = ("key", "label", "field_type", "required", "options", "position")


class RechargeGameFieldInline(admin.TabularInline):
    model = RechargeGameField
    form = RechargeGameFieldForm
    extra = 1


class RechargePackageInline(admin.TabularInline):
    model = RechargePackage
    form = RechargePackageForm
    extra = 1


@admin.register(RechargeGame)
class RechargeGameAdmin(admin.ModelAdmin):
    form = RechargeGameForm
    inlines = (RechargeGameFieldInline, RechargePackageInline)
    list_display = ("name", "active", "featured", "position", "updated_at")
    list_filter = ("active", "featured")
    search_fields = ("name", "description")
    list_editable = ("active", "featured", "position")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    inlines = (ProductImageInline, ProductOrderFieldInline)
    list_display = (
        "name", "sku", "department", "category", "brand", "price",
        "sale_price", "availability_status", "inventory_mode", "stock_quantity",
        "stock_minimum", "featured", "active",
    )
    list_filter = ("department", "category", "availability_status", "condition_status", "featured", "active")
    search_fields = ("name", "sku", "brand", "model_name")
    list_editable = ("availability_status", "featured", "active")
    readonly_fields = ("created_at", "updated_at", "stock_quantity", "stock_updated_at")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer", "total", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("reference", "customer", "contact_phone", "contact_email")
    readonly_fields = (
        "reference", "customer", "contact_phone", "contact_email", "notes",
        "items", "subtotal", "discount_total", "total", "inventory_deducted",
        "client_token", "status", "created_at", "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(InventoryMovement)
class InventoryMovementAdmin(admin.ModelAdmin):
    list_display = (
        "created_at", "product", "movement_type", "quantity",
        "previous_quantity", "new_quantity", "order", "actor",
    )
    list_filter = ("movement_type", "created_at", "product__department")
    search_fields = ("product__name", "product__sku", "order__reference", "reason")
    readonly_fields = tuple(field.name for field in InventoryMovement._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(OrderLineItem)
class OrderLineItemAdmin(admin.ModelAdmin):
    list_display = ("order", "product_name", "sku", "quantity", "subtotal")
    search_fields = ("order__reference", "product_name", "sku")
    readonly_fields = tuple(field.name for field in OrderLineItem._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(OrderStatusHistory)
class OrderStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("order", "previous_status", "new_status", "actor", "created_at")
    list_filter = ("new_status", "created_at")
    search_fields = ("order__reference", "note")
    readonly_fields = tuple(field.name for field in OrderStatusHistory._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(OrderInternalNote)
class OrderInternalNoteAdmin(admin.ModelAdmin):
    list_display = ("order", "author", "created_at")
    search_fields = ("order__reference", "body")
    readonly_fields = tuple(field.name for field in OrderInternalNote._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    form = ReviewAdminForm
    list_display = (
        "name", "product", "rating", "status", "purchase_verified", "created_at",
    )
    list_filter = ("status", "rating", "product", "purchase_verified")
    search_fields = ("name", "title", "body", "product__name", "verified_order__reference")
    readonly_fields = (
        "status", "purchase_verified", "verified_order", "moderated_by",
        "moderated_at", "created_at",
    )
    actions = None

    def delete_model(self, request, obj):
        delete_review_record(
            review_id=obj.pk,
            moderator=request.user,
            note="Eliminada desde Administración avanzada.",
        )


@admin.register(ReviewModerationEvent)
class ReviewModerationEventAdmin(admin.ModelAdmin):
    list_display = (
        "reviewer_name", "product_name", "previous_status", "new_status",
        "moderator", "created_at",
    )
    list_filter = ("new_status", "created_at")
    search_fields = ("reviewer_name", "product_name", "note")
    readonly_fields = tuple(field.name for field in ReviewModerationEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not StoreSettings.objects.exists()


@admin.register(LoyaltyTier)
class LoyaltyTierAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "rank", "min_orders", "min_spent", "discount_percent", "active")
    list_editable = ("min_orders", "min_spent", "discount_percent", "active")
    ordering = ("rank",)


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "tier", "manual_tier", "completed_orders_count", "lifetime_spent")
    list_filter = ("tier", "manual_tier")
    search_fields = ("user__username", "user__email", "user__first_name", "phone")
    raw_id_fields = ("user",)


@admin.register(TierAuditEvent)
class TierAuditEventAdmin(admin.ModelAdmin):
    list_display = ("profile", "previous_tier_name", "new_tier_name", "manual_override", "actor", "created_at")
    list_filter = ("manual_override", "created_at")
    readonly_fields = tuple(field.name for field in TierAuditEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CreatorCode)
class CreatorCodeAdmin(admin.ModelAdmin):
    list_display = ("code", "creator_name", "bonus_points_per_order", "active", "created_at")
    list_editable = ("bonus_points_per_order", "active")
    search_fields = ("code", "creator_name")


@admin.register(SavedGameAccount)
class SavedGameAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "game", "alias", "player_user_id", "player_zone_id", "verified_nickname")
    list_filter = ("game",)
    search_fields = ("user__username", "player_user_id", "verified_nickname", "alias")
    raw_id_fields = ("user",)


@admin.register(PointsTransaction)
class PointsTransactionAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "points", "balance_after", "description", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("user__username", "description")
    readonly_fields = tuple(field.name for field in PointsTransaction._meta.fields)


@admin.register(RewardCoupon)
class RewardCouponAdmin(admin.ModelAdmin):
    list_display = ("code", "user", "discount_amount", "min_order_total", "is_used", "expires_at")
    list_filter = ("is_used",)
    search_fields = ("code", "user__username")
    raw_id_fields = ("user", "used_order")
