from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Listing
from .models import Order, PaymentAttempt
from .serializers import OrderSerializer


class OrderListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        orders = (
            Order.objects.select_related("listing", "seller", "buyer")
            .filter(Q(buyer=request.user) | Q(seller__user=request.user))
            .distinct()
        )
        role = request.query_params.get("role", "all")
        if role == "buyer":
            orders = orders.filter(buyer=request.user)
        elif role == "seller":
            orders = orders.filter(seller__user=request.user)
        elif role != "all":
            raise ValidationError({"role": "Role must be buyer, seller, or all."})

        requested_status = request.query_params.get("status")
        if requested_status:
            valid_statuses = {choice for choice, _ in Order.Status.choices}
            if requested_status not in valid_statuses:
                raise ValidationError({"status": "Unsupported order status filter."})
            orders = orders.filter(status=requested_status)

        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(orders, request, view=self)
        serializer = OrderSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        raw_key = request.headers.get("Idempotency-Key", "").strip()
        if not 8 <= len(raw_key) <= 64:
            raise ValidationError({
                "Idempotency-Key": "A unique key between 8 and 64 characters is required."
            })

        listing_id = request.data.get("listing_id")
        if isinstance(listing_id, bool) or not str(listing_id).isdecimal():
            raise ValidationError({"listing_id": "A valid listing ID is required."})
        listing_id = int(listing_id)

        try:
            with transaction.atomic():
                existing = Order.objects.filter(
                    buyer=request.user, idempotency_key=raw_key
                ).first()
                if existing:
                    if existing.listing_id != listing_id:
                        return Response(
                            {"detail": "This idempotency key was already used for another listing."},
                            status=status.HTTP_409_CONFLICT,
                        )
                    return Response(
                        OrderSerializer(existing).data, status=status.HTTP_200_OK
                    )

                listing = get_object_or_404(
                    Listing.objects.select_for_update().select_related("seller", "category"),
                    pk=listing_id,
                    status=Listing.Status.PUBLISHED,
                    seller__is_approved=True,
                    category__is_active=True,
                )
                if listing.seller.user_id == request.user.id:
                    return Response(
                        {"detail": "You cannot purchase your own listing."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                order = Order.objects.create(
                    buyer=request.user,
                    seller=listing.seller,
                    listing=listing,
                    item_title=listing.title,
                    item_kind=listing.kind,
                    unit_price_minor_units=listing.price_minor_units,
                    quantity=1,
                    currency=listing.currency,
                    idempotency_key=raw_key,
                )
        except IntegrityError:
            # A concurrent retry may win the unique (buyer, key) constraint.
            existing = Order.objects.filter(
                buyer=request.user, idempotency_key=raw_key
            ).first()
            if existing and existing.listing_id == listing_id:
                return Response(OrderSerializer(existing).data, status=status.HTTP_200_OK)
            if existing:
                return Response(
                    {"detail": "This idempotency key was already used for another listing."},
                    status=status.HTTP_409_CONFLICT,
                )
            raise

        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)


class OrderDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_order(self, request, order_id):
        return get_object_or_404(
            Order.objects.select_related("listing", "seller", "buyer"),
            Q(id=order_id) & (Q(buyer=request.user) | Q(seller__user=request.user)),
        )

    def get(self, request, order_id):
        return Response(OrderSerializer(self.get_order(request, order_id)).data)


class CancelOrderView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, order_id):
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                id=order_id,
                buyer=request.user,
            )
            if order.status != Order.Status.AWAITING_PAYMENT:
                return Response(
                    {"detail": "Only orders awaiting payment can be cancelled."},
                    status=status.HTTP_409_CONFLICT,
                )
            active_attempt = (
                PaymentAttempt.objects.select_for_update()
                .filter(
                    order=order,
                    status__in=[
                        PaymentAttempt.Status.INITIALIZING,
                        PaymentAttempt.Status.PENDING,
                        PaymentAttempt.Status.UNKNOWN,
                        PaymentAttempt.Status.REVIEW_REQUIRED,
                    ],
                )
                .order_by("-created_at")
                .first()
            )
            if active_attempt:
                if (
                    active_attempt.status == PaymentAttempt.Status.PENDING
                    and active_attempt.expires_at
                    and active_attempt.expires_at <= timezone.now()
                ):
                    active_attempt.status = PaymentAttempt.Status.EXPIRED
                    active_attempt.save(update_fields=["status", "updated_at"])
                else:
                    return Response(
                        {"detail": "An active or unresolved payment attempt must be reconciled before cancellation."},
                        status=status.HTTP_409_CONFLICT,
                    )
            order.status = Order.Status.CANCELLED
            order.save(update_fields=["status", "updated_at"])
        return Response(OrderSerializer(order).data)
