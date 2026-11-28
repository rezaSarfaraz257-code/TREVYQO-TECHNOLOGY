from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Order, PaymentAttempt
from .payment_serializers import PaymentAttemptSerializer
from .payment_services import PaymentFlowError, process_hesabpay_webhook, start_hesabpay_attempt


class OrderPaymentListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_checkout"

    def get_order(self, request, order_id):
        return get_object_or_404(Order, id=order_id, buyer=request.user)

    def get(self, request, order_id):
        order = self.get_order(request, order_id)
        attempts = PaymentAttempt.objects.filter(order=order)
        return Response(PaymentAttemptSerializer(attempts, many=True).data)

    def post(self, request, order_id):
        self.get_order(request, order_id)
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not 8 <= len(idempotency_key) <= 64:
            return Response(
                {"detail": "An Idempotency-Key between 8 and 64 characters is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            attempt, created = start_hesabpay_attempt(
                order_id=order_id,
                buyer=request.user,
                idempotency_key=idempotency_key,
            )
        except PaymentFlowError as exc:
            return Response(
                {"code": exc.code, "detail": str(exc)},
                status=exc.status_code,
            )
        return Response(
            PaymentAttemptSerializer(attempt).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class HesabPayWebhookView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_webhook"
    parser_classes = [JSONParser]

    def post(self, request):
        try:
            result = process_hesabpay_webhook(request.data)
        except PaymentFlowError as exc:
            return Response(
                {"code": exc.code, "detail": str(exc)},
                status=exc.status_code,
            )
        return Response(result, status=status.HTTP_200_OK)
