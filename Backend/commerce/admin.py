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
