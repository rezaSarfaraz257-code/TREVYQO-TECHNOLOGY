from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Order, RefundRequest
from .refund_services import (
    RefundWorkflowError,
    request_full_refund,
    review_refund_request,
    execute_approved_refund,
    execute_approved_refund,
)


def refund_payload(refund):
    return {
        "id": str(refund.id),
        "order_id": str(refund.order_id),
        "amount_minor_units": refund.amount_minor_units,
        "currency": refund.currency,
        "reason": refund.reason,
        "status": refund.status,
        "requested_at": refund.requested_at.isoformat(),
        "reviewed_at": refund.reviewed_at.isoformat() if refund.reviewed_at else None,
        "review_note": refund.review_note,
        "provider_refund_executed": bool(getattr(getattr(refund, "execution", None), "status", None) == "succeeded"),
        "execution_status": getattr(getattr(refund, "execution", None), "status", None),
        "provider_refund_transaction_id": getattr(getattr(refund, "execution", None), "provider_refund_transaction_id", None),
    }


class OrderRefundRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, buyer=request.user)
        key = request.headers.get("Idempotency-Key", "").strip()
        try:
            refund, created = request_full_refund(
                order_id=order.id,
                buyer=request.user,
                idempotency_key=key,
                reason=request.data.get("reason", ""),
            )
        except RefundWorkflowError as exc:
            return Response(
                {"code": exc.code, "detail": str(exc)},
                status=exc.status_code,
            )
        return Response(
            refund_payload(refund),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def get(self, request, order_id):
        order = get_object_or_404(Order, id=order_id, buyer=request.user)
        try:
            refund = order.refund_request
        except RefundRequest.DoesNotExist:
            return Response({"detail": "No refund request exists."}, status=404)
        return Response(refund_payload(refund))


class StaffRefundReviewView(APIView):
    permission_classes = [permissions.IsAdminUser]

    def post(self, request, refund_id):
        decision = request.data.get("decision")
        note = request.data.get("note", "")
        try:
            refund = review_refund_request(
                refund_id=refund_id,
                actor=request.user,
                decision=decision,
                note=note,
            )
        except RefundRequest.DoesNotExist:
            return Response({"detail": "Refund request not found."}, status=404)
        except RefundWorkflowError as exc:
            return Response(
                {"code": exc.code, "detail": str(exc)},
                status=exc.status_code,
            )
        return Response(refund_payload(refund))



class StaffRefundExecuteView(APIView):
    permission_classes = [permissions.IsAdminUser]

    def post(self, request, refund_id):
        # PIN is used only for this synchronous provider call. It is never
        # persisted, echoed, or included in an application-generated log.
        pin = request.data.get("pin") if isinstance(request.data, dict) else None
        if not isinstance(pin, str) or not pin:
            return Response({"detail": "Receiver wallet PIN is required."}, status=400)
        try:
            execution = execute_approved_refund(
                refund_id=refund_id, actor=request.user, receiver_pin=pin
            )
        except RefundRequest.DoesNotExist:
            return Response({"detail": "Refund request not found."}, status=404)
        except RefundWorkflowError as exc:
            return Response({"code": exc.code, "detail": str(exc)}, status=exc.status_code)
        return Response({
            "refund_request_id": str(execution.refund_request_id),
            "execution_id": str(execution.id),
            "status": execution.status,
            "provider_refund_executed": execution.status == "succeeded",
            "provider_refund_transaction_id": execution.provider_refund_transaction_id,
            "message": execution.provider_message,
        })



class StaffRefundExecuteView(APIView):
    permission_classes = [permissions.IsAdminUser]

    def post(self, request, refund_id):
        # The PIN is consumed synchronously and is never persisted or echoed.
        pin = request.data.get("pin") if isinstance(request.data, dict) else None
        if not isinstance(pin, str) or not pin:
            return Response({"detail": "Receiver wallet PIN is required."}, status=400)
        try:
            execution = execute_approved_refund(
                refund_id=refund_id, actor=request.user, receiver_pin=pin
            )
        except RefundRequest.DoesNotExist:
            return Response({"detail": "Refund request not found."}, status=404)
        except RefundWorkflowError as exc:
            return Response({"code": exc.code, "detail": str(exc)}, status=exc.status_code)
        return Response({
            "refund_request_id": str(execution.refund_request_id),
            "execution_id": str(execution.id),
            "status": execution.status,
            "provider_refund_executed": execution.status == "succeeded",
            "provider_refund_transaction_id": execution.provider_refund_transaction_id,
            "message": execution.provider_message,
        })
