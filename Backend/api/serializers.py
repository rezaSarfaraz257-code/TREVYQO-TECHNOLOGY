from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import Category, Listing, SellerProfile

User = get_user_model()


class RegistrationSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, min_length=12, max_length=128, trim_whitespace=False)
    display_name = serializers.CharField(max_length=80)

    def validate_email(self, value):
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value):
        from django.contrib.auth.password_validation import validate_password
        validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data):
        email = validated_data["email"]
        user = User.objects.create_user(username=email, email=email, password=validated_data["password"])
        SellerProfile.objects.create(user=user, display_name=validated_data["display_name"].strip())
        return user

    def to_representation(self, instance):
        profile = instance.seller_profile
        return {
            "id": instance.id,
            "email": instance.email,
            "display_name": profile.display_name,
            "seller_approved": profile.is_approved,
        }


class SellerProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = SellerProfile
        fields = ["display_name", "bio", "website_url", "is_approved", "created_at"]
        read_only_fields = ["is_approved", "created_at"]


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description"]


class ListingSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.display_name", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Listing
        fields = [
            "id", "title", "slug", "summary", "description", "kind",
            "price_minor_units", "currency", "category", "category_name",
            "seller_name", "status", "moderation_note", "created_at",
            "updated_at", "published_at",
        ]
        read_only_fields = [
            "id", "slug", "seller_name", "category_name", "status",
            "moderation_note", "created_at", "updated_at", "published_at",
        ]

    def validate_category(self, value):
        if not value.is_active:
            raise serializers.ValidationError("This category is not available.")
        return value

class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("username", None)
        self.fields["email"] = serializers.EmailField(write_only=True)

    def validate(self, attrs):
        attrs["username"] = attrs.pop("email").strip().lower()
        return super().validate(attrs)
