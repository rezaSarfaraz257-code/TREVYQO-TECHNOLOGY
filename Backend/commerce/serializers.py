from rest_framework import serializers

from .models import Order


class OrderSerializer(serializers.ModelSerializer):
    listing_id = serializers.IntegerField(source="listing.id", read_only=True)
    seller_name = serializers.CharField(source="seller.display_name", read_only=True)
    total_minor_units = serializers.IntegerField(read_only=True)

    class Meta:
        model = Order
        fields = [
            "id", "listing_id", "item_title", "item_kind", "seller_name",
            "unit_price_minor_units", "quantity", "total_minor_units", "currency",
            "status", "created_at", "updated_at",
        ]
        read_only_fields = fields
