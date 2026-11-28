from django.db import IntegrityError, transaction
from django.utils import timezone

from .ledger_services import LedgerPostingError, post_hesabpay_order_payment
from .models import LedgerJournal, Order, RefundRequest, RefundReviewEvent


class RefundWorkflowError(Exception):
    status_code = 400
    code = "refund_workflow_error"


class RefundConflict(RefundWorkflowError):
    status_code = 409
    code = "refund_conflict"


class RefundNotEligible(RefundWorkflowError):
    status_code = 409
    code = "refund_not_eligible"


def request_full_refund(*, order_id, buyer, idempotency_key, reason):
    reason = reason.strip() if isinstance(reason, str) else ""
    if not 1 <= len(reason) <= 500:
        raise RefundWorkflowError("A refund reason between 1 and 500 characters is required.")
    if not 8 <= len(idempotency_key) <= 64:
        raise RefundWorkflowError("An Idempotency-Key between 8 and 64 characters is required.")

    with transaction.atomic():
        order = Order.objects.select_for_update().get(id=order_id, buyer=buyer)
        existing_key = RefundRequest.objects.filter(
            requested_by=buyer, idempotency_key=idempotency_key
        ).first()
        if existing_key:
            if existing_key.order_id != order.id:
                raise RefundConflict("This idempotency key was already used for another refund.")
            return existing_key, False

        if order.status not in {Order.Status.PAID, Order.Status.FULFILLED}:
            raise RefundNotEligible("Only paid or fulfilled orders can request a refund.")
        try:
            journal = order.ledger_journal
        except LedgerJournal.DoesNotExist as exc:
            raise RefundNotEligible("A verified financial ledger entry is required before a refund request.") from exc

        if journal.gross_minor_units != order.total_minor_units or journal.currency != order.currency:
            raise RefundNotEligible("The financial ledger does not match the order snapshot.")
        try:
            # A refund must not be requested against a journal whose persisted
            # accounting legs are incomplete or inconsistent. The posting
            # service reconciles the existing journal without creating a payout
            # or moving funds; the order lock is already held by this workflow.
            validated_journal, created = post_hesabpay_order_payment(
                order, journal.payment_attempt
            )
        except LedgerPostingError as exc:
            raise RefundNotEligible(
                "The financial ledger requires reconciliation before a refund can be requested."
            ) from exc
        if created or validated_journal.pk != journal.pk:
            raise RefundNotEligible("The financial ledger could not be validated safely.")
        if RefundRequest.objects.filter(order=order).exists():
            raise RefundConflict("A refund request already exists for this order.")

        try:
            refund = RefundRequest.objects.create(
                order=order,
                payment_attempt=journal.payment_attempt,
                requested_by=buyer,
                amount_minor_units=journal.gross_minor_units,
                currency=journal.currency,
                idempotency_key=idempotency_key,
                reason=reason,
            )
        except IntegrityError as exc:
            raise RefundConflict("A refund request already exists or the idempotency key was reused.") from exc
        return refund, True


@transaction.atomic
def review_refund_request(*, refund_id, actor, decision, note=""):
    if not actor.is_authenticated or not actor.is_staff:
        raise RefundWorkflowError("Staff permission is required to review refund requests.")
    if decision not in {RefundRequest.Status.APPROVED, RefundRequest.Status.REJECTED}:
        raise RefundWorkflowError("Decision must be approved or rejected.")
    note = note.strip() if isinstance(note, str) else ""
    if len(note) > 500:
        raise RefundWorkflowError("Review note cannot exceed 500 characters.")

    refund = RefundRequest.objects.select_for_update().select_related(
        "order", "requested_by"
    ).get(pk=refund_id)
    if refund.requested_by_id == actor.id:
        raise RefundWorkflowError("A requester cannot review their own refund request.")
    if refund.status != RefundRequest.Status.REQUESTED:
        raise RefundConflict("Only pending refund requests can be reviewed.")

    refund.status = decision
    refund.reviewed_by = actor
    refund.review_note = note
    refund.reviewed_at = timezone.now()
    refund.save(update_fields=["status", "reviewed_by", "review_note", "reviewed_at"])
    RefundReviewEvent.objects.create(
        refund_request=refund,
        actor=actor,
        decision=decision,
        note=note,
    )
    return refund
