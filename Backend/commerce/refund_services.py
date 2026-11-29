from decimal import Decimal, InvalidOperation
from django.conf import settings
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .ledger_services import LedgerPostingError, post_hesabpay_order_payment
from .models import (LedgerAccount, LedgerEntry, LedgerJournal, LedgerReversalEntry, LedgerReversalJournal, Order, PaymentAttempt, RefundExecution, RefundExecutionEvent, RefundRequest, RefundReviewEvent)
from .providers.hesabpay import HesabPayConfigurationError, HesabPayError, HesabPayProtocolError, HesabPayRejected, HesabPayUnavailable, get_transaction_detail, refund_transaction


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



def _provider_amount_minor_units(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    minor = amount * Decimal(100)
    return int(minor) if minor == minor.to_integral_value() else None


def _record_execution_state(execution_id, *, actor, state, message="", refund_transaction_id=None):
    with transaction.atomic():
        execution = RefundExecution.objects.select_for_update().get(pk=execution_id)
        if execution.status != RefundExecution.Status.EXECUTING:
            return execution
        execution.status = state
        execution.provider_message = str(message or "")[:240]
        if refund_transaction_id:
            execution.provider_refund_transaction_id = refund_transaction_id
        execution.completed_at = timezone.now()
        execution.save(update_fields=[
            "status", "provider_message", "provider_refund_transaction_id", "completed_at"
        ])
        RefundExecutionEvent.objects.create(
            execution=execution, actor=actor, status=state, message=execution.provider_message
        )
        return execution


def _post_refund_reversal(*, execution, provider_refund_transaction_id):
    refund = RefundRequest.objects.select_related("order", "payment_attempt").get(
        pk=execution.refund_request_id
    )
    order = Order.objects.select_for_update().get(pk=refund.order_id)
    attempt = PaymentAttempt.objects.select_for_update().get(pk=refund.payment_attempt_id)
    if order.status not in {Order.Status.PAID, Order.Status.FULFILLED}:
        raise RefundNotEligible("Order is not in a refundable paid state.")
    if (
        attempt.status != PaymentAttempt.Status.SUCCEEDED
        or attempt.provider != PaymentAttempt.Provider.HESABPAY
        or attempt.provider_transaction_id != execution.original_transaction_id
        or attempt.order_id != order.pk
        or attempt.amount_minor_units != refund.amount_minor_units
        or attempt.currency != refund.currency
    ):
        raise RefundNotEligible("Original payment snapshot changed or does not match the refund.")
    original, created = post_hesabpay_order_payment(order, attempt)
    if created:
        raise RefundNotEligible("Original payment ledger was not previously posted.")
    if LedgerReversalJournal.objects.filter(execution=execution).exists():
        raise RefundConflict("A ledger reversal already exists for this refund execution.")

    reversal = LedgerReversalJournal.objects.create(
        execution=execution,
        original_journal=original,
        provider_refund_transaction_id=provider_refund_transaction_id,
        gross_minor_units=original.gross_minor_units,
        platform_fee_minor_units=original.platform_fee_minor_units,
        seller_net_minor_units=original.seller_net_minor_units,
        currency=original.currency,
        description=f"Confirmed HesabPay refund for order {order.id}",
    )
    entries = list(original.entries.select_related("account").all())
    expected = {
        (LedgerAccount.AccountType.PROVIDER_CLEARING, None, LedgerEntry.Side.DEBIT): original.gross_minor_units,
        (LedgerAccount.AccountType.SELLER_PAYABLE, order.seller_id, LedgerEntry.Side.CREDIT): original.seller_net_minor_units,
    }
    if original.platform_fee_minor_units:
        expected[(LedgerAccount.AccountType.PLATFORM_REVENUE, None, LedgerEntry.Side.CREDIT)] = original.platform_fee_minor_units
    actual = {}
    for entry in entries:
        key = (entry.account.account_type, entry.account.seller_id, entry.side)
        if key in actual or entry.account.currency != original.currency:
            raise RefundNotEligible("Original ledger entries are inconsistent.")
        actual[key] = entry.amount_minor_units
    if actual != expected:
        raise RefundNotEligible("Original ledger entries do not match the payment journal.")

    reversal_rows = []
    for entry in entries:
        inverse_side = (
            LedgerReversalEntry.Side.CREDIT
            if entry.side == LedgerEntry.Side.DEBIT
            else LedgerReversalEntry.Side.DEBIT
        )
        reversal_rows.append(LedgerReversalEntry(
            journal=reversal, account=entry.account, side=inverse_side,
            amount_minor_units=entry.amount_minor_units,
        ))
    LedgerReversalEntry.objects.bulk_create(reversal_rows)
    debit = sum(row.amount_minor_units for row in reversal_rows if row.side == LedgerReversalEntry.Side.DEBIT)
    credit = sum(row.amount_minor_units for row in reversal_rows if row.side == LedgerReversalEntry.Side.CREDIT)
    if debit != credit or debit != reversal.gross_minor_units:
        raise RefundNotEligible("Refund reversal journal is not balanced.")

    order.status = Order.Status.REFUNDED
    order.save(update_fields=["status", "updated_at"])
    return reversal


def execute_approved_refund(*, refund_id, actor, receiver_pin):
    if not actor.is_authenticated or not actor.is_staff:
        raise RefundWorkflowError("Staff permission is required to execute refunds.")
    if not getattr(settings, "HESABPAY_REFUNDS_ENABLED", False):
        raise RefundWorkflowError("HesabPay refund execution is disabled by configuration.")
    if getattr(settings, "HESABPAY_ENVIRONMENT", "sandbox") != "sandbox":
        raise RefundWorkflowError("Refund execution is restricted to the sandbox environment.")
    if not getattr(settings, "HESABPAY_API_KEY", "").strip():
        raise RefundWorkflowError("HesabPay API credentials are not configured.")
    if not getattr(settings, "HESABPAY_MERCHANT_ACCOUNT_NUMBER", "").strip():
        raise RefundWorkflowError("HesabPay merchant receiving account is not configured.")
    configured_status = getattr(settings, "HESABPAY_SUCCESS_TRANSACTION_STATUS", "")
    if not configured_status or not configured_status.isdecimal():
        raise RefundWorkflowError("The exact HesabPay successful transaction status must be configured.")
    if getattr(settings, "HESABPAY_RECEIVED_AMOUNT_MATCH_MODE", "") != "checkout_total":
        raise RefundWorkflowError("Merchant received-amount matching must be explicitly configured.")

    refund = RefundRequest.objects.select_related("order", "payment_attempt").filter(pk=refund_id).first()
    if refund is None:
        raise RefundWorkflowError("Refund request was not found.")
    if refund.requested_by_id == actor.id:
        raise RefundWorkflowError("A requester cannot execute their own refund.")
    if refund.status != RefundRequest.Status.APPROVED:
        raise RefundConflict("Only an approved refund can be executed.")
    if refund.order.status not in {Order.Status.PAID, Order.Status.FULFILLED}:
        raise RefundNotEligible("Only paid or fulfilled orders can be refunded.")
    attempt = refund.payment_attempt
    transaction_id = attempt.provider_transaction_id
    if (
        not transaction_id or attempt.status != PaymentAttempt.Status.SUCCEEDED
        or attempt.provider != PaymentAttempt.Provider.HESABPAY
        or attempt.order_id != refund.order_id
        or refund.amount_minor_units != attempt.amount_minor_units
        or refund.currency != attempt.currency
        or refund.currency != "AFN"
    ):
        raise RefundNotEligible("Original payment and refund snapshots do not match.")

    # Reconcile immediately before the one-shot refund call. A found transaction
    # is not sufficient: require exact ID, receiver, status and received amount.
    try:
        details = get_transaction_detail(transaction_id)
    except HesabPayError as exc:
        raise RefundNotEligible("HesabPay transaction could not be reconciled; no refund was submitted.") from exc
    received_amount = _provider_amount_minor_units(details.get("amount"))
    merchant_account = settings.HESABPAY_MERCHANT_ACCOUNT_NUMBER.strip()
    provider_status = details.get("status")
    status_matches = (
        not isinstance(provider_status, bool)
        and (
            (isinstance(provider_status, int) and str(provider_status) == configured_status)
            or (isinstance(provider_status, str) and provider_status == configured_status)
        )
    )
    if (
        details.get("hesab_transaction_id") != transaction_id
        or details.get("to_account_number") != merchant_account
        or not status_matches
        or received_amount != refund.amount_minor_units
    ):
        raise RefundNotEligible("HesabPay transaction receiver, status, or received amount did not match; no refund was submitted.")

    with transaction.atomic():
        locked = RefundRequest.objects.select_for_update().select_related("payment_attempt").get(pk=refund_id)
        if locked.status != RefundRequest.Status.APPROVED:
            raise RefundConflict("Refund approval changed before execution.")
        if locked.requested_by_id == actor.id:
            raise RefundWorkflowError("A requester cannot execute their own refund.")
        if hasattr(locked, "execution"):
            raise RefundConflict("A refund execution already exists; automatic retries are forbidden.")
        execution = RefundExecution.objects.create(
            refund_request=locked,
            actor=actor,
            status=RefundExecution.Status.EXECUTING,
            original_transaction_id=transaction_id,
            amount_minor_units=locked.amount_minor_units,
            currency=locked.currency,
        )
        RefundExecutionEvent.objects.create(
            execution=execution, actor=actor, status=RefundExecution.Status.EXECUTING,
            message="Provider execution started after transaction reconciliation.",
        )

    try:
        provider_result = refund_transaction(transaction_id, receiver_pin)
    except HesabPayRejected:
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.REJECTED,
            message="HesabPay explicitly rejected the refund request.",
        )
    except (HesabPayUnavailable, HesabPayProtocolError, HesabPayConfigurationError):
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.UNKNOWN,
            message="Refund outcome is unknown; reconcile with HesabPay before any further action.",
        )
    except HesabPayError:
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.UNKNOWN,
            message="Refund outcome is unknown; reconcile with HesabPay before any further action.",
        )
    finally:
        receiver_pin = None

    try:
        with transaction.atomic():
            locked_execution = RefundExecution.objects.select_for_update().get(pk=execution.id)
            if locked_execution.status != RefundExecution.Status.EXECUTING:
                raise RefundConflict("Refund execution state changed unexpectedly.")
            _post_refund_reversal(
                execution=locked_execution,
                provider_refund_transaction_id=provider_result["transaction_id"],
            )
            locked_execution.status = RefundExecution.Status.SUCCEEDED
            locked_execution.provider_refund_transaction_id = provider_result["transaction_id"]
            locked_execution.provider_message = provider_result["message"]
            locked_execution.completed_at = timezone.now()
            locked_execution.save(update_fields=[
                "status", "provider_refund_transaction_id", "provider_message", "completed_at"
            ])
            RefundExecutionEvent.objects.create(
                execution=locked_execution, actor=actor,
                status=RefundExecution.Status.SUCCEEDED,
                message="Provider refund confirmed and immutable ledger reversal posted.",
            )
            return locked_execution
    except Exception:
        # The provider has already confirmed success. Never retry the provider
        # call; preserve the provider reference for manual ledger reconciliation.
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.UNKNOWN,
            message="Provider confirmed refund but local ledger reversal needs manual reconciliation.",
            refund_transaction_id=provider_result["transaction_id"],
        )



def _provider_amount_minor_units(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    minor = amount * Decimal(100)
    return int(minor) if minor == minor.to_integral_value() else None


def _record_execution_state(execution_id, *, actor, state, message="", refund_transaction_id=None):
    with transaction.atomic():
        execution = RefundExecution.objects.select_for_update().get(pk=execution_id)
        if execution.status != RefundExecution.Status.EXECUTING:
            return execution
        execution.status = state
        execution.provider_message = str(message or "")[:240]
        if refund_transaction_id:
            execution.provider_refund_transaction_id = refund_transaction_id
        execution.completed_at = timezone.now()
        execution.save(update_fields=[
            "status", "provider_message", "provider_refund_transaction_id", "completed_at"
        ])
        RefundExecutionEvent.objects.create(
            execution=execution, actor=actor, status=state, message=execution.provider_message
        )
        return execution


def _post_refund_reversal(*, execution, provider_refund_transaction_id):
    refund = RefundRequest.objects.select_related("order", "payment_attempt").get(
        pk=execution.refund_request_id
    )
    order = Order.objects.select_for_update().get(pk=refund.order_id)
    attempt = PaymentAttempt.objects.select_for_update().get(pk=refund.payment_attempt_id)
    if order.status not in {Order.Status.PAID, Order.Status.FULFILLED}:
        raise RefundNotEligible("Order is not in a refundable paid state.")
    if (
        attempt.status != PaymentAttempt.Status.SUCCEEDED
        or attempt.provider != PaymentAttempt.Provider.HESABPAY
        or attempt.provider_transaction_id != execution.original_transaction_id
        or attempt.order_id != order.pk
        or attempt.amount_minor_units != refund.amount_minor_units
        or attempt.currency != refund.currency
        or refund.amount_minor_units != order.total_minor_units
        or refund.currency != order.currency
    ):
        raise RefundNotEligible("Original payment and refund snapshots do not match.")

    original, created = post_hesabpay_order_payment(order, attempt)
    if created:
        raise RefundNotEligible("Original payment ledger was not previously posted.")
    if LedgerReversalJournal.objects.filter(execution=execution).exists():
        raise RefundConflict("A ledger reversal already exists for this refund execution.")

    reversal = LedgerReversalJournal.objects.create(
        execution=execution,
        original_journal=original,
        provider_refund_transaction_id=provider_refund_transaction_id,
        gross_minor_units=original.gross_minor_units,
        platform_fee_minor_units=original.platform_fee_minor_units,
        seller_net_minor_units=original.seller_net_minor_units,
        currency=original.currency,
        description=f"Confirmed HesabPay refund for order {order.id}",
    )
    expected = {
        (LedgerAccount.AccountType.PROVIDER_CLEARING, None, LedgerEntry.Side.DEBIT): original.gross_minor_units,
        (LedgerAccount.AccountType.SELLER_PAYABLE, order.seller_id, LedgerEntry.Side.CREDIT): original.seller_net_minor_units,
    }
    if original.platform_fee_minor_units:
        expected[(LedgerAccount.AccountType.PLATFORM_REVENUE, None, LedgerEntry.Side.CREDIT)] = original.platform_fee_minor_units
    actual = {}
    for entry in original.entries.select_related("account").all():
        key = (entry.account.account_type, entry.account.seller_id, entry.side)
        if key in actual or entry.account.currency != original.currency:
            raise RefundNotEligible("Original ledger entries are inconsistent.")
        actual[key] = entry.amount_minor_units
    if actual != expected:
        raise RefundNotEligible("Original ledger entries do not match the payment journal.")

    rows = []
    for entry in original.entries.select_related("account").all():
        inverse_side = (
            LedgerReversalEntry.Side.CREDIT
            if entry.side == LedgerEntry.Side.DEBIT
            else LedgerReversalEntry.Side.DEBIT
        )
        rows.append(LedgerReversalEntry(
            journal=reversal, account=entry.account, side=inverse_side,
            amount_minor_units=entry.amount_minor_units,
        ))
    LedgerReversalEntry.objects.bulk_create(rows)
    debit = sum(row.amount_minor_units for row in rows if row.side == LedgerReversalEntry.Side.DEBIT)
    credit = sum(row.amount_minor_units for row in rows if row.side == LedgerReversalEntry.Side.CREDIT)
    if debit != credit or debit != reversal.gross_minor_units:
        raise RefundNotEligible("Refund reversal journal is not balanced.")

    order.status = Order.Status.REFUNDED
    order.save(update_fields=["status", "updated_at"])
    return reversal


def execute_approved_refund(*, refund_id, actor, receiver_pin):
    if not actor.is_authenticated or not actor.is_staff:
        raise RefundWorkflowError("Staff permission is required to execute refunds.")
    if not isinstance(receiver_pin, str) or not receiver_pin.isascii() or not receiver_pin.isdigit() or not 4 <= len(receiver_pin) <= 32:
        raise RefundWorkflowError("Receiver wallet PIN must contain 4 to 32 ASCII digits.")
    if not getattr(settings, "HESABPAY_REFUNDS_ENABLED", False):
        raise RefundWorkflowError("HesabPay refund execution is disabled by configuration.")
    if getattr(settings, "HESABPAY_ENVIRONMENT", "sandbox") != "sandbox":
        raise RefundWorkflowError("Refund execution is restricted to the sandbox environment.")
    if not getattr(settings, "HESABPAY_API_KEY", "").strip():
        raise RefundWorkflowError("HesabPay API credentials are not configured.")
    merchant_account = getattr(settings, "HESABPAY_MERCHANT_ACCOUNT_NUMBER", "").strip()
    if not merchant_account:
        raise RefundWorkflowError("HesabPay merchant receiving account is not configured.")
    configured_status = getattr(settings, "HESABPAY_SUCCESS_TRANSACTION_STATUS", "")
    if not configured_status or not configured_status.isdecimal():
        raise RefundWorkflowError("The exact HesabPay successful transaction status must be configured.")
    if getattr(settings, "HESABPAY_RECEIVED_AMOUNT_MATCH_MODE", "") != "checkout_total":
        raise RefundWorkflowError("Merchant received-amount matching must be explicitly configured.")

    refund = RefundRequest.objects.select_related("order", "payment_attempt").filter(pk=refund_id).first()
    if refund is None:
        raise RefundWorkflowError("Refund request was not found.")
    if refund.requested_by_id == actor.id:
        raise RefundWorkflowError("A requester cannot execute their own refund.")
    if refund.status != RefundRequest.Status.APPROVED:
        raise RefundConflict("Only an approved refund can be executed.")
    attempt = refund.payment_attempt
    transaction_id = attempt.provider_transaction_id
    if (
        not transaction_id or attempt.status != PaymentAttempt.Status.SUCCEEDED
        or attempt.provider != PaymentAttempt.Provider.HESABPAY
        or attempt.order_id != refund.order_id
        or refund.amount_minor_units != attempt.amount_minor_units
        or refund.currency != attempt.currency or refund.currency != "AFN"
    ):
        raise RefundNotEligible("Original payment and refund snapshots do not match.")

    # Verify the original transaction immediately before the one-shot refund call.
    try:
        details = get_transaction_detail(transaction_id)
    except HesabPayError as exc:
        raise RefundNotEligible("HesabPay transaction could not be reconciled; no refund was submitted.") from exc
    provider_status = details.get("status")
    status_matches = (
        not isinstance(provider_status, bool)
        and (
            (isinstance(provider_status, int) and str(provider_status) == configured_status)
            or (isinstance(provider_status, str) and provider_status == configured_status)
        )
    )
    if (
        details.get("hesab_transaction_id") != transaction_id
        or details.get("to_account_number") != merchant_account
        or not status_matches
        or _provider_amount_minor_units(details.get("amount")) != refund.amount_minor_units
    ):
        raise RefundNotEligible("HesabPay transaction receiver, status, or received amount did not match; no refund was submitted.")

    with transaction.atomic():
        locked = RefundRequest.objects.select_for_update().select_related("payment_attempt").get(pk=refund_id)
        if locked.status != RefundRequest.Status.APPROVED or locked.requested_by_id == actor.id:
            raise RefundConflict("Refund approval or operator eligibility changed before execution.")
        if hasattr(locked, "execution"):
            raise RefundConflict("A refund execution already exists; automatic retries are forbidden.")
        execution = RefundExecution.objects.create(
            refund_request=locked, actor=actor, status=RefundExecution.Status.EXECUTING,
            original_transaction_id=transaction_id, amount_minor_units=locked.amount_minor_units,
            currency=locked.currency,
        )
        RefundExecutionEvent.objects.create(
            execution=execution, actor=actor, status=RefundExecution.Status.EXECUTING,
            message="Provider execution started after transaction reconciliation.",
        )

    try:
        result = refund_transaction(transaction_id, receiver_pin)
    except HesabPayRejected:
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.REJECTED,
            message="HesabPay explicitly rejected the refund request.",
        )
    except (HesabPayUnavailable, HesabPayProtocolError, HesabPayError):
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.UNKNOWN,
            message="Refund outcome is unknown; reconcile with HesabPay before any further action.",
        )
    finally:
        receiver_pin = None

    try:
        with transaction.atomic():
            locked_execution = RefundExecution.objects.select_for_update().get(pk=execution.id)
            if locked_execution.status != RefundExecution.Status.EXECUTING:
                raise RefundConflict("Refund execution state changed unexpectedly.")
            _post_refund_reversal(
                execution=locked_execution,
                provider_refund_transaction_id=result["transaction_id"],
            )
            locked_execution.status = RefundExecution.Status.SUCCEEDED
            locked_execution.provider_refund_transaction_id = result["transaction_id"]
            locked_execution.provider_message = result["message"]
            locked_execution.completed_at = timezone.now()
            locked_execution.save(update_fields=[
                "status", "provider_refund_transaction_id", "provider_message", "completed_at"
            ])
            RefundExecutionEvent.objects.create(
                execution=locked_execution, actor=actor,
                status=RefundExecution.Status.SUCCEEDED,
                message="Provider refund confirmed and immutable ledger reversal posted.",
            )
            return locked_execution
    except Exception:
        # Provider success is already known. Never repeat the provider call.
        return _record_execution_state(
            execution.id, actor=actor, state=RefundExecution.Status.UNKNOWN,
            message="Provider confirmed refund but local ledger reversal needs manual reconciliation.",
            refund_transaction_id=result["transaction_id"],
        )
