from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import LedgerReversalEntry, Order, RefundRequest
from .refund_services import (
    RefundWorkflowError,
    request_full_refund,
    review_refund_request,
    execute_approved_refund,
    reconcile_unknown_refund_execution,
)


def refund_execution_is_accounted(execution):
    """Only report success when provider confirmation and its balanced reversal agree."""
    if (
        execution is None
        or execution.status != "succeeded"
        or not execution.provider_refund_transaction_id
    ):
        return False

    reversal = getattr(execution, "reversal_journal", None)
    if reversal is None or (
        reversal.provider_refund_transaction_id != execution.provider_refund_transaction_id
        or reversal.gross_minor_units != execution.amount_minor_units
        or reversal.currency != execution.currency
    ):
        return False

    refund = execution.refund_request
    original = reversal.original_journal
    if (
        refund.amount_minor_units != execution.amount_minor_units
        or refund.currency != execution.currency
        or original.order_id != refund.order_id
        or original.payment_attempt_id != refund.payment_attempt_id
        or original.provider_transaction_id != execution.original_transaction_id
        or original.gross_minor_units != execution.amount_minor_units
        or original.currency != execution.currency
    ):
        return False

    debit = 0
    credit = 0
    entries = reversal.entries.select_related("account").all()
    found_entry = False
    for entry in entries:
        found_entry = True
        if entry.amount_minor_units <= 0 or entry.account.currency != reversal.currency:
            return False
        if entry.side == LedgerReversalEntry.Side.DEBIT:
            debit += entry.amount_minor_units
        elif entry.side == LedgerReversalEntry.Side.CREDIT:
            credit += entry.amount_minor_units
        else:
            return False

    return found_entry and debit == credit == reversal.gross_minor_units


def refund_payload(refund):
    execution = getattr(refund, "execution", None)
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
        "provider_refund_executed": refund_execution_is_accounted(execution),
        "execution_status": getattr(execution, "status", None),
        "provider_refund_transaction_id": getattr(execution, "provider_refund_transaction_id", None),
    }


class OrderRefundRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @staticmethod
    def buyer_order_or_not_found(request, order_id):
        # Deliberately scope the lookup to the authenticated buyer. A missing
        # order and an order owned by somebody else share the same response.
        return Order.objects.filter(id=order_id, buyer=request.user).first()

    @staticmethod
    def order_not_found_response():
        return Response(
            {"code": "order_not_found", "detail": "Order not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    def post(self, request, order_id):
        order = self.buyer_order_or_not_found(request, order_id)
        if order is None:
            return self.order_not_found_response()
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
        order = self.buyer_order_or_not_found(request, order_id)
        if order is None:
            return self.order_not_found_response()
        try:
            refund = order.refund_request
        except RefundRequest.DoesNotExist:
            # Absence is a documented, intentional 404. The web client maps
            # this exact detail to a null refund state; it is not an order 404.
            return Response(
                {
                    "code": "refund_request_not_found",
                    "detail": "No refund request exists.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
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
        data = request.data
        pin = data.pop("pin", None) if isinstance(data, dict) else None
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
            "provider_refund_executed": refund_execution_is_accounted(execution),
            "provider_refund_transaction_id": execution.provider_refund_transaction_id,
            "message": execution.provider_message,
        })


class StaffRefundReconcileView(APIView):
    permission_classes = [permissions.IsAdminUser]

    def post(self, request, execution_id):
        refund_transaction_id = request.data.get("provider_refund_transaction_id")
        try:
            execution = reconcile_unknown_refund_execution(
                execution_id=execution_id,
                actor=request.user,
                provider_refund_transaction_id=refund_transaction_id,
            )
        except RefundWorkflowError as exc:
            return Response({"code": exc.code, "detail": str(exc)}, status=exc.status_code)
        return Response({
            "execution_id": str(execution.id),
            "status": execution.status,
            "provider_refund_executed": refund_execution_is_accounted(execution),
            "provider_refund_transaction_id": execution.provider_refund_transaction_id,
            "message": execution.provider_message,
        })
