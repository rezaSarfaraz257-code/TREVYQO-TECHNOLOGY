import hashlib
import json
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Order, PaymentAttempt, PaymentEvent
from .ledger_services import LedgerPostingError, post_hesabpay_order_payment
from .providers.hesabpay import (
    HesabPayConfigurationError,
    HesabPayError,
    HesabPayProtocolError,
    HesabPayRejected,
    HesabPayUnavailable,
    create_payment_session,
    verify_webhook_signature,
)

logger = logging.getLogger(__name__)


class PaymentFlowError(Exception):
    status_code = 400
    code = "payment_error"


class PaymentConflict(PaymentFlowError):
    status_code = 409
    code = "payment_conflict"


class PaymentUnavailable(PaymentFlowError):
    status_code = 503
    code = "payment_provider_unavailable"


class PaymentRejected(PaymentFlowError):
    status_code = 502
    code = "payment_provider_rejected"


class PaymentConfiguration(PaymentFlowError):
    status_code = 503
    code = "payment_not_configured"


class InvalidWebhook(PaymentFlowError):
    status_code = 400
    code = "invalid_webhook"


class InvalidWebhookSignature(PaymentFlowError):
    status_code = 401
    code = "invalid_signature"


def _ensure_live_payments_allowed():
    if (
        settings.HESABPAY_ENVIRONMENT == "production"
        and not getattr(settings, "HESABPAY_LIVE_PAYMENTS_ENABLED", False)
    ):
        raise PaymentConfiguration(
            "Live HesabPay payments are disabled pending explicit production launch approval."
        )


def start_hesabpay_attempt(order_id, buyer, idempotency_key):
    _ensure_live_payments_allowed()
    if not settings.HESABPAY_API_KEY:
        raise PaymentConfiguration("HesabPay merchant credentials are not configured.")

    with transaction.atomic():
        order = Order.objects.select_for_update().select_related("buyer").get(
            id=order_id, buyer=buyer
        )
        if order.status != Order.Status.AWAITING_PAYMENT:
            raise PaymentConflict("Only unpaid orders can start a payment attempt.")
        if order.currency != "AFN":
            raise PaymentConflict("HesabPay checkout currently supports AFN orders only.")
        if order.total_minor_units > 99_999_999:
            raise PaymentConflict("Order amount exceeds the HesabPay checkout limit.")

        existing = PaymentAttempt.objects.filter(
            order=order, idempotency_key=idempotency_key
        ).first()
        if existing:
            if (
                existing.status == PaymentAttempt.Status.PENDING
                and existing.checkout_url
                and existing.expires_at
                and existing.expires_at > timezone.now()
            ):
                return existing, False
            raise PaymentConflict(
                "This idempotency key already belongs to a payment attempt; use a new key only after its outcome is known."
            )

        active = (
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
        stale_initializing = False
        if active:
            if (
                active.status == PaymentAttempt.Status.PENDING
                and active.expires_at
                and active.expires_at <= timezone.now()
            ):
                active.status = PaymentAttempt.Status.EXPIRED
                active.save(update_fields=["status", "updated_at"])
            elif (
                active.status == PaymentAttempt.Status.INITIALIZING
                and active.created_at <= timezone.now() - timedelta(minutes=2)
            ):
                active.status = PaymentAttempt.Status.UNKNOWN
                active.failure_code = "stale_initialization_requires_reconciliation"
                active.save(update_fields=["status", "failure_code", "updated_at"])
                stale_initializing = True
            else:
                raise PaymentConflict(
                    "An existing payment attempt is active or requires reconciliation."
                )

        if not stale_initializing:
            attempt = PaymentAttempt.objects.create(
                order=order,
                provider=PaymentAttempt.Provider.HESABPAY,
                status=PaymentAttempt.Status.INITIALIZING,
                idempotency_key=idempotency_key,
                amount_minor_units=order.total_minor_units,
                currency=order.currency,
            )

    if stale_initializing:
        raise PaymentConflict(
            "A previous payment session may have been created. Reconcile it before retrying."
        )

    try:
        session = create_payment_session(attempt, order)
    except HesabPayConfigurationError as exc:
        _set_attempt_state(attempt.id, PaymentAttempt.Status.FAILED, "configuration_error")
        raise PaymentConfiguration(str(exc)) from exc
    except HesabPayRejected as exc:
        _set_attempt_state(attempt.id, PaymentAttempt.Status.FAILED, "provider_rejected")
        raise PaymentRejected(str(exc)) from exc
    except (HesabPayUnavailable, HesabPayProtocolError) as exc:
        _set_attempt_state(attempt.id, PaymentAttempt.Status.UNKNOWN, "provider_outcome_unknown")
        raise PaymentUnavailable(
            "Payment session outcome is unknown. Do not create another attempt until it is reconciled."
        ) from exc
    except HesabPayError as exc:
        _set_attempt_state(attempt.id, PaymentAttempt.Status.UNKNOWN, "provider_error_unknown")
        raise PaymentUnavailable("Payment provider outcome is unknown.") from exc

    with transaction.atomic():
        saved = PaymentAttempt.objects.select_for_update().get(pk=attempt.id)

        # A provider webhook can arrive before the create-session HTTP response
        # reaches this process. Never let the slower checkout response downgrade
        # a terminal/reconciliation state written by that verified webhook.
        if saved.provider_session_id and saved.provider_session_id != session.session_id:
            raise PaymentUnavailable(
                "HesabPay returned a session reference that conflicts with the verified callback."
            )

        fields = ["checkout_url", "expires_at", "updated_at"]
        saved.checkout_url = session.checkout_url
        saved.expires_at = session.expires_at
        if not saved.provider_session_id:
            saved.provider_session_id = session.session_id
            fields.append("provider_session_id")
        if saved.status == PaymentAttempt.Status.INITIALIZING:
            saved.status = PaymentAttempt.Status.PENDING
            saved.failure_code = ""
            fields.extend(["status", "failure_code"])
        saved.save(update_fields=fields)
    return saved, True


def _set_attempt_state(attempt_id, state, failure_code):
    # A provider timeout/error can race with a verified webhook. Only update an
    # attempt that is still awaiting the provider response; never overwrite a
    # terminal or reconciliation state already committed by the webhook.
    PaymentAttempt.objects.filter(
        pk=attempt_id,
        status=PaymentAttempt.Status.INITIALIZING,
    ).update(status=state, failure_code=failure_code, updated_at=timezone.now())


def _amount_to_minor_units(value):
    if isinstance(value, bool) or value is None:
        raise InvalidWebhook("Payment amount is missing.")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidWebhook("Payment amount is invalid.") from exc
    if not amount.is_finite() or amount <= 0:
        raise InvalidWebhook("Payment amount is invalid.")
    minor = amount * Decimal(100)
    if minor != minor.to_integral_value():
        raise InvalidWebhook("Payment amount has more than two decimal places.")
    return int(minor)


def _attempt_reference(value):
    if not isinstance(value, str) or len(value) > 64:
        raise InvalidWebhook("Merchant payment reference is missing or invalid.")
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidWebhook("Merchant payment reference is invalid.") from exc


def _payload_digest(payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def process_hesabpay_webhook(payload):
    if not isinstance(payload, dict):
        raise InvalidWebhook("Webhook body must be a JSON object.")

    signature = payload.get("signature")
    timestamp = payload.get("timestamp")
    try:
        verified = verify_webhook_signature(signature, timestamp)
    except HesabPayConfigurationError as exc:
        raise PaymentConfiguration("HesabPay webhook verification is not configured.") from exc
    except HesabPayError as exc:
        raise PaymentUnavailable("HesabPay signature verification is unavailable.") from exc
    if not verified:
        raise InvalidWebhookSignature("HesabPay webhook signature verification failed.")

    if payload.get("type") == "webhook.validation":
        if payload.get("test") is not True or not payload.get("validation_id"):
            raise InvalidWebhook("Webhook validation challenge is malformed.")
        return {"success": True, "validation": True}

    _ensure_live_payments_allowed()

    reference = _attempt_reference(payload.get("user_id"))
    transaction_id = payload.get("transaction_id")
    session_id = payload.get("session_id")
    if transaction_id is not None and (
        not isinstance(transaction_id, str) or not transaction_id or len(transaction_id) > 128
    ):
        raise InvalidWebhook("Provider transaction reference is invalid.")
    if session_id is not None and (
        not isinstance(session_id, str) or not session_id or len(session_id) > 64
    ):
        raise InvalidWebhook("Provider session reference is invalid.")

    success = payload.get("success")
    if success is True:
        raw_status_code = payload.get("status_code")
        if isinstance(raw_status_code, bool):
            status_code = None
        elif isinstance(raw_status_code, int):
            status_code = raw_status_code
        elif isinstance(raw_status_code, str) and raw_status_code.isdecimal():
            status_code = int(raw_status_code)
        else:
            # Do not truncate fractional floats (e.g. 10.9) into a valid
            # provider success code.
            status_code = None
        if status_code != 10 or not transaction_id:
            raise InvalidWebhook("Payment-success event is missing a confirmed transaction.")
        amount_minor = _amount_to_minor_units(payload.get("amount"))
        event_type = "payment_success"
    elif success is False:
        amount_minor = (
            _amount_to_minor_units(payload["amount"])
            if payload.get("amount") is not None
            else None
        )
        if not session_id and not transaction_id:
            raise InvalidWebhook("Payment-failure event has no stable provider reference.")
        event_type = "payment_failure"
    else:
        raise InvalidWebhook("Unsupported HesabPay event.")

    digest = _payload_digest(payload)
    try:
        with transaction.atomic():
            # Match checkout's lock order (Order -> PaymentAttempt). The initial
            # lookup is deliberately non-locking; both rows are then locked in
            # the same order used by start_hesabpay_attempt to avoid deadlocks.
            attempt_order_id = (
                PaymentAttempt.objects.filter(
                    id=reference, provider=PaymentAttempt.Provider.HESABPAY
                )
                .values_list("order_id", flat=True)
                .first()
            )
            if attempt_order_id is None:
                raise PaymentAttempt.DoesNotExist

            order = Order.objects.select_for_update().get(pk=attempt_order_id)
            attempt = PaymentAttempt.objects.select_for_update().get(
                id=reference, provider=PaymentAttempt.Provider.HESABPAY
            )
            if attempt.order_id != order.pk:
                raise InvalidWebhook("Payment attempt order changed during webhook processing.")

            if session_id and attempt.provider_session_id and session_id != attempt.provider_session_id:
                raise InvalidWebhook("Webhook session does not match the stored payment attempt.")
            if amount_minor is not None and amount_minor != attempt.amount_minor_units:
                raise InvalidWebhook("Webhook amount does not match the order snapshot.")
            if attempt.currency != "AFN" or order.currency != "AFN":
                raise InvalidWebhook("Webhook currency does not match the supported payment currency.")

            if transaction_id:
                duplicate = PaymentEvent.objects.filter(
                    provider=PaymentAttempt.Provider.HESABPAY,
                    transaction_id=transaction_id,
                ).first()
            else:
                duplicate = PaymentEvent.objects.filter(
                    provider=PaymentAttempt.Provider.HESABPAY,
                    session_id=session_id,
                    event_type=event_type,
                    transaction_id__isnull=True,
                ).first()
            if duplicate:
                if duplicate.attempt_id != attempt.id:
                    logger.error("HesabPay transaction reference was reused across attempts.")
                    raise InvalidWebhook(
                        "Provider transaction reference is already associated with another payment attempt."
                    )
                # A provider reference is an idempotency identity, not permission
                # to acknowledge a different event under the same reference.
                if duplicate.event_type != event_type:
                    raise InvalidWebhook(
                        "Provider transaction reference conflicts with a previously recorded event type."
                    )
                if amount_minor != duplicate.amount_minor_units:
                    raise InvalidWebhook(
                        "Provider transaction reference conflicts with the previously recorded amount."
                    )
                if session_id != duplicate.session_id:
                    raise InvalidWebhook(
                        "Provider transaction reference conflicts with the previously recorded session."
                    )
                failure_stage = (
                    str(payload.get("failure_stage") or "")[:64]
                    if event_type == "payment_failure"
                    else ""
                )
                if duplicate.failure_stage != failure_stage:
                    raise InvalidWebhook(
                        "Provider transaction reference conflicts with the previously recorded failure stage."
                    )
                return {"success": True, "duplicate": True}

            if session_id and not attempt.provider_session_id:
                attempt.provider_session_id = session_id

            if event_type == "payment_success":
                has_existing_transaction = bool(attempt.provider_transaction_id)
                if (
                    order.status == Order.Status.AWAITING_PAYMENT
                    and not has_existing_transaction
                    and attempt.status not in {
                        PaymentAttempt.Status.SUCCEEDED,
                        PaymentAttempt.Status.REVIEW_REQUIRED,
                    }
                ):
                    attempt.status = PaymentAttempt.Status.SUCCEEDED
                    attempt.provider_transaction_id = transaction_id
                    attempt.failure_code = ""
                    order.status = Order.Status.PAID
                    order.save(update_fields=["status", "updated_at"])
                    result = PaymentEvent.ProcessingResult.ACCEPTED
                elif has_existing_transaction:
                    # A second, distinct provider transaction on an attempt
                    # already bound to a provider transaction is an exception.
                    # Keep the original identity immutable: changing it could
                    # detach a ledger journal or review record from its evidence.
                    logger.error(
                        "HesabPay reported a distinct successful transaction for attempt %s with an existing provider transaction.",
                        attempt.id,
                    )
                    if attempt.status not in {
                        PaymentAttempt.Status.SUCCEEDED,
                        PaymentAttempt.Status.REVIEW_REQUIRED,
                    }:
                        # A persisted provider transaction on a non-terminal
                        # attempt is inconsistent evidence. Freeze the attempt
                        # for reconciliation without replacing its original ID.
                        attempt.status = PaymentAttempt.Status.REVIEW_REQUIRED
                        attempt.failure_code = "existing_transaction_requires_reconciliation"
                        attempt.save(
                            update_fields=[
                                "status", "provider_session_id", "failure_code", "updated_at"
                            ]
                        )
                    result = PaymentEvent.ProcessingResult.REVIEW_REQUIRED
                else:
                    attempt.status = PaymentAttempt.Status.REVIEW_REQUIRED
                    attempt.provider_transaction_id = transaction_id
                    attempt.failure_code = "payment_received_order_not_payable"
                    result = PaymentEvent.ProcessingResult.REVIEW_REQUIRED
                if result == PaymentEvent.ProcessingResult.ACCEPTED:
                    attempt.save(
                        update_fields=[
                            "status", "provider_transaction_id", "provider_session_id",
                            "failure_code", "updated_at"
                        ]
                    )
                    post_hesabpay_order_payment(order, attempt)
                elif not has_existing_transaction:
                    attempt.save(
                        update_fields=[
                            "status", "provider_transaction_id", "provider_session_id",
                            "failure_code", "updated_at"
                        ]
                    )
            else:
                failure_stage = (
                    str(payload.get("failure_stage") or "")[:64]
                    if event_type == "payment_failure"
                    else ""
                )
                if order.status == Order.Status.PAID or attempt.status == PaymentAttempt.Status.SUCCEEDED:
                    result = PaymentEvent.ProcessingResult.IGNORED
                elif attempt.status == PaymentAttempt.Status.REVIEW_REQUIRED:
                    result = PaymentEvent.ProcessingResult.REVIEW_REQUIRED
                elif failure_stage == "merchant_transfer":
                    attempt.status = PaymentAttempt.Status.REVIEW_REQUIRED
                    attempt.failure_code = "merchant_transfer_requires_reconciliation"
                    result = PaymentEvent.ProcessingResult.REVIEW_REQUIRED
                    attempt.save(update_fields=["status", "provider_session_id", "failure_code", "updated_at"])
                else:
                    attempt.status = PaymentAttempt.Status.FAILED
                    attempt.failure_code = str(payload.get("reason") or "payment_failed")[:64]
                    result = PaymentEvent.ProcessingResult.ACCEPTED
                    attempt.save(update_fields=["status", "failure_code", "updated_at"])

            PaymentEvent.objects.create(
                attempt=attempt,
                provider=PaymentAttempt.Provider.HESABPAY,
                event_type=event_type,
                merchant_reference=str(attempt.id),
                transaction_id=transaction_id,
                session_id=session_id,
                amount_minor_units=amount_minor,
                failure_stage=(
                    str(payload.get("failure_stage") or "")[:64]
                    if event_type == "payment_failure"
                    else ""
                ),
                payload_sha256=digest,
                signature_verified=True,
                processing_result=result,
            )
    except PaymentAttempt.DoesNotExist as exc:
        raise InvalidWebhook("Payment attempt was not found.") from exc
    except LedgerPostingError as exc:
        raise PaymentUnavailable(
            "Verified payment could not be committed to the financial ledger; provider retry is required."
        ) from exc
    except IntegrityError as exc:
        # Only acknowledge an integrity collision when the matching webhook event
        # was committed by a concurrent request. Other integrity failures (including
        # ledger-posting failures) must remain retryable and must not be reported paid.
        if transaction_id:
            duplicate = PaymentEvent.objects.filter(
                provider=PaymentAttempt.Provider.HESABPAY,
                transaction_id=transaction_id,
            ).first()
        else:
            duplicate = PaymentEvent.objects.filter(
                provider=PaymentAttempt.Provider.HESABPAY,
                session_id=session_id,
                event_type=event_type,
                transaction_id__isnull=True,
            ).first()
        if duplicate and duplicate.attempt_id == reference:
            # The concurrent-writer recovery path must enforce the same event
            # identity checks as the normal duplicate path. A unique-key race
            # must never turn a conflicting callback into an acknowledged retry.
            if duplicate.event_type != event_type:
                raise InvalidWebhook(
                    "Provider transaction reference conflicts with a previously recorded event type."
                ) from exc
            if amount_minor != duplicate.amount_minor_units:
                raise InvalidWebhook(
                    "Provider transaction reference conflicts with the previously recorded amount."
                ) from exc
            if session_id != duplicate.session_id:
                raise InvalidWebhook(
                    "Provider transaction reference conflicts with the previously recorded session."
                ) from exc
            failure_stage = (
                str(payload.get("failure_stage") or "")[:64]
                if event_type == "payment_failure"
                else ""
            )
            if duplicate.failure_stage != failure_stage:
                raise InvalidWebhook(
                    "Provider transaction reference conflicts with the previously recorded failure stage."
                ) from exc
            return {"success": True, "duplicate": True}
        if duplicate:
            raise InvalidWebhook(
                "Provider transaction reference is already associated with another payment attempt."
            ) from exc
        logger.exception("HesabPay webhook transaction failed an integrity constraint.")
        raise PaymentUnavailable(
            "Verified payment could not be committed; provider retry is required."
        ) from exc

    return {"success": True}
