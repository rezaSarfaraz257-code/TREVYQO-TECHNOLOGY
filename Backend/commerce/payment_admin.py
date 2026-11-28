from django.contrib import admin

from .models import PaymentAttempt, PaymentEvent


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    list_display = (
        "id", "order", "provider", "status", "amount_minor_units",
        "currency", "provider_transaction_id", "created_at",
    )
    list_filter = ("provider", "status", "currency")
    search_fields = ("id", "order__id", "provider_session_id", "provider_transaction_id")
    readonly_fields = (
        "id", "order", "provider", "status", "idempotency_key", "amount_minor_units",
        "currency", "provider_session_id", "checkout_url", "expires_at",
        "provider_transaction_id", "failure_code", "created_at", "updated_at",
    )
    actions = ()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = (
        "id", "provider", "event_type", "merchant_reference", "transaction_id",
        "processing_result", "signature_verified", "received_at",
    )
    list_filter = ("provider", "event_type", "processing_result", "signature_verified")
    search_fields = ("id", "merchant_reference", "transaction_id", "session_id")
    readonly_fields = (
        "id", "attempt", "provider", "event_type", "merchant_reference",
        "transaction_id", "session_id", "amount_minor_units", "failure_stage",
        "payload_sha256", "signature_verified", "processing_result", "received_at",
    )
    actions = ()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
