from rest_framework import serializers

from .models import DigitalAsset


class DigitalAssetSerializer(serializers.ModelSerializer):
    class Meta:
        model = DigitalAsset
        fields = [
            "id", "original_filename", "size_bytes", "sha256",
            "scan_status", "created_at",
        ]
        read_only_fields = fields
