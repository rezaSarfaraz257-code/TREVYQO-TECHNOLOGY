from django.contrib import admin

from .models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id", "item_title", "buyer", "seller", "total_minor_units",
        "currency", "status", "created_at",
    )
    list_filter = ("status", "currency", "item_kind")
    search_fields = ("id", "item_title", "buyer__email", "seller__display_name")
    readonly_fields = (
        "id", "buyer", "seller", "listing", "item_title", "item_kind",
        "unit_price_minor_units", "quantity", "currency", "idempotency_key",
        "created_at", "updated_at", "status",
    )
    actions = ()

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


from .models import AssetDownload, DigitalAsset


@admin.register(DigitalAsset)
class DigitalAssetAdmin(admin.ModelAdmin):
    list_display = (
        "id", "original_filename", "listing", "size_bytes", "scan_status",
        "is_active", "created_at",
    )
    list_filter = ("scan_status", "is_active")
    search_fields = ("id", "original_filename", "listing__title", "sha256")
    readonly_fields = (
        "id", "listing", "uploaded_by", "file", "original_filename", "size_bytes",
        "sha256", "scan_status", "is_active", "created_at",
    )
    actions = ()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AssetDownload)
class AssetDownloadAdmin(admin.ModelAdmin):
    list_display = ("id", "order", "asset", "buyer", "downloaded_at")
    readonly_fields = ("id", "order", "asset", "buyer", "downloaded_at")
    list_filter = ("downloaded_at",)
    actions = ()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
