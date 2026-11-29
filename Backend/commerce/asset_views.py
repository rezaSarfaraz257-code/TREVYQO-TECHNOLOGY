from pathlib import PurePosixPath

from django.conf import settings
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Listing
from .asset_serializers import DigitalAssetSerializer
from .assets import (
    ALLOWED_ASSET_EXTENSIONS,
    MAX_ASSET_BYTES,
    MAX_ASSETS_PER_LISTING,
    MAX_DOWNLOADS_PER_ORDER_ASSET,
    safe_original_filename,
)
from .models import AssetDownload, DigitalAsset, Order


def storage_unavailable_response():
    return Response(
        {
            "detail": (
                "Private digital-asset storage is not configured. "
                "Uploads and downloads are temporarily unavailable."
            ),
            "code": "private_asset_storage_unavailable",
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class ListingAssetView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_listing(self, request, listing_id):
        return get_object_or_404(
            Listing.objects.select_related("seller"),
            pk=listing_id,
            seller__user=request.user,
        )

    def get(self, request, listing_id):
        listing = self.get_listing(request, listing_id)
        if not settings.PRIVATE_ASSET_STORAGE_ENABLED:
            return storage_unavailable_response()
        assets = DigitalAsset.objects.filter(listing=listing, is_active=True)
        return Response(DigitalAssetSerializer(assets, many=True).data)

    def post(self, request, listing_id):
        listing = self.get_listing(request, listing_id)
        if not settings.PRIVATE_ASSET_STORAGE_ENABLED:
            return storage_unavailable_response()
        if listing.kind != Listing.Kind.DIGITAL_PRODUCT:
            return Response(
                {"detail": "Digital files can only be attached to digital-product listings."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if listing.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
            return Response(
                {"detail": "Assets can only be changed while the listing is a draft or rejected."},
                status=status.HTTP_409_CONFLICT,
            )
        if not listing.seller.is_approved:
            return Response(
                {"detail": "Seller approval is required before uploading product assets."},
                status=status.HTTP_403_FORBIDDEN,
            )

        uploaded = request.FILES.get("file")
        if uploaded is None:
            return Response({"file": "A file is required."}, status=status.HTTP_400_BAD_REQUEST)
        original_name = safe_original_filename(uploaded.name)
        extension = PurePosixPath(original_name).suffix.lower()
        if extension not in ALLOWED_ASSET_EXTENSIONS:
            return Response(
                {"file": "This file type is not allowed for digital delivery."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if uploaded.size <= 0 or uploaded.size > MAX_ASSET_BYTES:
            return Response(
                {"file": "File size must be between 1 byte and 50 MiB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            listing = Listing.objects.select_for_update().select_related("seller").get(pk=listing.pk)
            if listing.kind != Listing.Kind.DIGITAL_PRODUCT:
                return Response(
                    {"detail": "Digital files can only be attached to digital-product listings."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if listing.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
                return Response(
                    {"detail": "Assets can only be changed while the listing is a draft or rejected."},
                    status=status.HTTP_409_CONFLICT,
                )
            if not listing.seller.is_approved:
                return Response(
                    {"detail": "Seller approval is required before uploading product assets."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            current_count = DigitalAsset.objects.filter(
                listing=listing, is_active=True
            ).count()
            if current_count >= MAX_ASSETS_PER_LISTING:
                return Response(
                    {"detail": "The listing has reached its digital asset limit."},
                    status=status.HTTP_409_CONFLICT,
                )
            asset = DigitalAsset.objects.create(
                listing=listing,
                uploaded_by=request.user,
                file=uploaded,
                original_filename=original_name,
                size_bytes=uploaded.size,
            )

        return Response(
            DigitalAssetSerializer(asset).data, status=status.HTTP_201_CREATED
        )

    def delete(self, request, listing_id):
        with transaction.atomic():
            listing = get_object_or_404(
                Listing.objects.select_for_update(),
                pk=listing_id,
                seller__user=request.user,
            )
            if listing.status not in {Listing.Status.DRAFT, Listing.Status.REJECTED}:
                return Response(
                    {"detail": "Assets can only be removed while the listing is a draft or rejected."},
                    status=status.HTTP_409_CONFLICT,
                )
            asset_id = request.data.get("asset_id")
            asset = get_object_or_404(
                DigitalAsset, id=asset_id, listing=listing, is_active=True
            )
            asset.is_active = False
            asset.save(update_fields=["is_active"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class OrderAssetListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_id):
        order = get_object_or_404(
            Order, id=order_id, buyer=request.user,
            status__in=[Order.Status.PAID, Order.Status.FULFILLED]
        )
        if order.item_kind != Listing.Kind.DIGITAL_PRODUCT:
            return Response(
                {"detail": "This order is not a digital product."},
                status=status.HTTP_409_CONFLICT,
            )
        if not settings.PRIVATE_ASSET_STORAGE_ENABLED:
            return storage_unavailable_response()
        assets = DigitalAsset.objects.filter(
            listing=order.listing, is_active=True, scan_status=DigitalAsset.ScanStatus.READY
        )
        return Response(DigitalAssetSerializer(assets, many=True).data)


class OrderAssetDownloadView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_id, asset_id):
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                id=order_id,
                buyer=request.user,
                status__in=[Order.Status.PAID, Order.Status.FULFILLED],
            )
            if order.item_kind != Listing.Kind.DIGITAL_PRODUCT:
                return Response(
                    {"detail": "This order is not a digital product."},
                    status=status.HTTP_409_CONFLICT,
                )
            if not settings.PRIVATE_ASSET_STORAGE_ENABLED:
                return storage_unavailable_response()
            asset = get_object_or_404(
                DigitalAsset,
                id=asset_id,
                listing=order.listing,
                is_active=True,
                scan_status=DigitalAsset.ScanStatus.READY,
            )
            downloads = AssetDownload.objects.filter(
                order=order, asset=asset, buyer=request.user
            ).count()
            if downloads >= MAX_DOWNLOADS_PER_ORDER_ASSET:
                return Response(
                    {"detail": "The download limit for this purchase has been reached."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            try:
                file_handle = asset.file.open("rb")
            except (FileNotFoundError, OSError, ValueError):
                return Response(
                    {"detail": "The digital asset is temporarily unavailable."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            AssetDownload.objects.create(order=order, asset=asset, buyer=request.user)

        response = FileResponse(
            file_handle,
            as_attachment=True,
            filename=asset.original_filename,
            content_type="application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["Content-Security-Policy"] = "sandbox"
        return response
