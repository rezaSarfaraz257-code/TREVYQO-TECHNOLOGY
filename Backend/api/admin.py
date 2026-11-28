from django.contrib import admin
from django.utils import timezone

from .models import Category, Listing, SellerProfile


@admin.register(SellerProfile)
class SellerProfileAdmin(admin.ModelAdmin):
    list_display = ("display_name", "user", "is_approved", "created_at")
    list_filter = ("is_approved",)
    search_fields = ("display_name", "user__email")
    readonly_fields = ("created_at", "updated_at")
    actions = ("approve_sellers", "suspend_sellers")

    @admin.action(description="Approve selected seller profiles")
    def approve_sellers(self, request, queryset):
        queryset.update(is_approved=True)

    @admin.action(description="Suspend selected seller profiles")
    def suspend_sellers(self, request, queryset):
        queryset.update(is_approved=False)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "seller", "kind", "price_minor_units", "currency", "status", "created_at")
    list_filter = ("status", "kind", "currency", "category")
    search_fields = ("title", "seller__display_name", "seller__user__email")
    readonly_fields = ("slug", "created_at", "updated_at", "published_at")
    actions = ("approve_selected", "reject_selected")

    @admin.action(description="Approve selected listings for publication")
    def approve_selected(self, request, queryset):
        queryset.filter(
            status=Listing.Status.PENDING_REVIEW,
            seller__is_approved=True,
            category__is_active=True,
        ).update(
            status=Listing.Status.PUBLISHED,
            published_at=timezone.now(),
            moderation_note="",
        )

    @admin.action(description="Reject selected listings")
    def reject_selected(self, request, queryset):
        queryset.filter(status=Listing.Status.PENDING_REVIEW).update(
            status=Listing.Status.REJECTED,
            published_at=None,
        )
