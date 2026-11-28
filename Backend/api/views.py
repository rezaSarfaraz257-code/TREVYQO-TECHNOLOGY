from django.db import connection, transaction
from django.db.models import Q
from django.db.utils import DatabaseError
from rest_framework import filters, generics, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import Category, Listing, SellerProfile
from .permissions import IsListingOwnerOrReadOnly
from .serializers import (
    CategorySerializer,
    EmailTokenObtainPairSerializer,
    ListingSerializer,
    RegistrationSerializer,
    SellerProfileSerializer,
)


class LivenessView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = []

    def get(self, request):
        # Deliberately dependency-free: a live process must not depend on PostgreSQL.
        return Response({"status": "ok"})


class HealthView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = []

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except DatabaseError:
            return Response(
                {"status": "unhealthy", "database": "unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"status": "ok", "database": "ok"})


class EmailTokenObtainPairView(TokenObtainPairView):
    serializer_class = EmailTokenObtainPairSerializer


class RegisterView(generics.CreateAPIView):
    serializer_class = RegistrationSerializer
    permission_classes = [permissions.AllowAny]


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        profile, _ = SellerProfile.objects.get_or_create(
            user=request.user,
            defaults={"display_name": request.user.get_username()[:80]},
        )
        return Response({
            "id": request.user.id,
            "email": request.user.email,
            "seller_profile": SellerProfileSerializer(profile).data,
        })


class SellerProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = SellerProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        profile, _ = SellerProfile.objects.get_or_create(
            user=self.request.user,
            defaults={"display_name": self.request.user.get_username()[:80]},
        )
        return profile


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [permissions.AllowAny]
    queryset = Category.objects.filter(is_active=True)


class ListingViewSet(viewsets.ModelViewSet):
    serializer_class = ListingSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsListingOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["title", "summary", "description"]
    ordering_fields = ["created_at", "price_minor_units"]
    ordering = ["-created_at", "-id"]

    def get_queryset(self):
        queryset = Listing.objects.select_related("seller", "category")
        public_listings = Q(
            status=Listing.Status.PUBLISHED,
            seller__is_approved=True,
            category__is_active=True,
        )
        if self.request.user.is_authenticated:
            queryset = queryset.filter(
                public_listings | Q(seller__user_id=self.request.user.id)
            )
        else:
            queryset = queryset.filter(public_listings)

        mine = self.request.query_params.get("mine")
        if mine not in {None, "true", "false"}:
            raise ValidationError({"mine": "The mine filter must be true or false."})
        if mine == "true":
            if not self.request.user.is_authenticated:
                return queryset.none()
            queryset = queryset.filter(seller__user_id=self.request.user.id)

        category_id = self.request.query_params.get("category")
        if category_id:
            if not category_id.isdecimal():
                return queryset.none()
            queryset = queryset.filter(category_id=int(category_id))
        return queryset

    def perform_create(self, serializer):
        profile, _ = SellerProfile.objects.get_or_create(
            user=self.request.user,
            defaults={"display_name": self.request.user.get_username()[:80]},
        )
        serializer.save(seller=profile, status=Listing.Status.DRAFT)

    def perform_update(self, serializer):
        instance = self.get_object()
        if instance.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
            raise ValidationError("Only draft or rejected listings can be edited.")
        serializer.save(status=Listing.Status.DRAFT, moderation_note="")

    def perform_destroy(self, instance):
        if instance.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
            raise ValidationError("Only draft or rejected listings can be deleted.")
        instance.delete()

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated])
    def submit(self, request, pk=None):
        self.get_object()  # Enforce the viewset's object-level permission before locking.
        with transaction.atomic():
            listing = Listing.objects.select_for_update().select_related("seller").get(pk=pk)
            if listing.seller.user_id != request.user.id:
                return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
            if not listing.seller.is_approved:
                return Response(
                    {"detail": "Seller approval is required before submitting listings."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if listing.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
                return Response(
                    {"detail": "Only draft or rejected listings can be submitted."},
                    status=status.HTTP_409_CONFLICT,
                )
            if listing.kind == Listing.Kind.DIGITAL_PRODUCT and not listing.digital_assets.filter(
                is_active=True, scan_status="ready"
            ).exists():
                return Response(
                    {"detail": "At least one malware-scanned digital asset is required before review."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            listing.status = Listing.Status.PENDING_REVIEW
            listing.moderation_note = ""
            listing.save(update_fields=["status", "moderation_note", "updated_at"])
        return Response(self.get_serializer(listing).data)

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated])
    def archive(self, request, pk=None):
        listing = self.get_object()
        if listing.seller.user_id != request.user.id:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        if listing.status not in {
            Listing.Status.DRAFT,
            Listing.Status.REJECTED,
            Listing.Status.PUBLISHED,
        }:
            return Response(
                {"detail": "This listing cannot be archived in its current state."},
                status=status.HTTP_409_CONFLICT,
            )
        listing.status = Listing.Status.ARCHIVED
        listing.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(listing).data)
