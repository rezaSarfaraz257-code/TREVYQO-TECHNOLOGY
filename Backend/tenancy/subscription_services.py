import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, Organization, Subscription, SubscriptionEvent


ALLOWED_EVENT_METADATA_KEYS = {
    "provider_event_type",
    "reason_code",
    "period_start",
    "period_end",
    "billing_cycle",
    "attempt_number",
    "source_reference_hash",
}


def _validate_event_metadata(metadata):
    if metadata is None:
        return {}
    if not isinstance(metadata, dict) or len(metadata) > 20:
        raise ValidationError({"metadata": "Must be an object with at most 20 entries."})
    sanitized = {}
    for key, value in metadata.items():
        if (
            not isinstance(key, str)
            or not key.strip()
            or len(key) > 64
            or key not in ALLOWED_EVENT_METADATA_KEYS
        ):
            raise ValidationError({"metadata": "Metadata contains an unsupported key."})
        if isinstance(value, (dict, list)) or not (
            value is None or isinstance(value, (str, int, float, bool))
        ):
            raise ValidationError({"metadata": "Values must be scalar JSON values."})
        if isinstance(value, str) and len(value) > 256:
            raise ValidationError({"metadata": "String metadata values cannot exceed 256 characters."})
        sanitized[key] = value
    return sanitized


ALLOWED_TRANSITIONS = {
    Subscription.Status.INCOMPLETE: {
        Subscription.Status.TRIALING,
        Subscription.Status.ACTIVE,
        Subscription.Status.CANCELED,
    },
    Subscription.Status.TRIALING: {
        Subscription.Status.ACTIVE,
        Subscription.Status.PAST_DUE,
        Subscription.Status.CANCELED,
        Subscription.Status.SUSPENDED,
        Subscription.Status.EXPIRED,
    },
    Subscription.Status.ACTIVE: {
        Subscription.Status.PAST_DUE,
        Subscription.Status.CANCELED,
        Subscription.Status.SUSPENDED,
        Subscription.Status.EXPIRED,
    },
    Subscription.Status.PAST_DUE: {
        Subscription.Status.ACTIVE,
        Subscription.Status.CANCELED,
        Subscription.Status.SUSPENDED,
        Subscription.Status.EXPIRED,
    },
    Subscription.Status.SUSPENDED: {
        Subscription.Status.ACTIVE,
        Subscription.Status.CANCELED,
        Subscription.Status.EXPIRED,
    },
    Subscription.Status.CANCELED: set(),
    Subscription.Status.EXPIRED: set(),
}


@transaction.atomic
def transition_subscription(
    *,
    organization_id,
    new_status,
    actor=None,
    source=SubscriptionEvent.Source.SYSTEM,
    new_plan=None,
    current_period_end=None,
    event_type="subscription.status_changed",
    idempotency_key=None,
    metadata=None,
):
    """Apply a validated lifecycle transition and append immutable evidence.

    This is an internal domain service, not a payment API. Provider-originated
    calls must happen only after signature and event authenticity verification.
    It never treats a browser callback or an event row as proof of payment.
    """
    if new_status not in Subscription.Status.values:
        raise ValidationError({"status": "Unsupported subscription status."})
    if source not in SubscriptionEvent.Source.values:
        raise ValidationError({"source": "Unsupported event source."})
    if not isinstance(event_type, str) or not event_type.strip() or len(event_type) > 64:
        raise ValidationError({"event_type": "Must be a non-empty string up to 64 characters."})
    if idempotency_key is not None and (
        not isinstance(idempotency_key, str) or not idempotency_key.strip()
        or len(idempotency_key) > 160
    ):
        raise ValidationError({"idempotency_key": "Must be a non-empty string up to 160 characters."})
    safe_metadata = _validate_event_metadata(metadata)

    organization = Organization.objects.select_for_update().filter(pk=organization_id).first()
    if organization is None:
        raise ValidationError({"organization": "Organization does not exist."})
    subscription = Subscription.objects.select_for_update().select_related("plan").filter(
        organization=organization
    ).first()
    if subscription is None:
        raise ValidationError({"subscription": "Organization has no subscription."})

    effective_period_end = current_period_end if current_period_end is not None else subscription.current_period_end
    requested_plan_id = new_plan.pk if new_plan is not None else subscription.plan_id
    actor_id = actor.pk if getattr(actor, "is_authenticated", False) else None
    fingerprint_payload = {
        "actor_id": actor_id,
        "event_type": event_type,
        "metadata": safe_metadata,
        "new_status": new_status,
        "period_end": effective_period_end.isoformat() if effective_period_end else None,
        "plan_id": requested_plan_id,
        "source": source,
    }
    request_fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    if idempotency_key:
        existing = SubscriptionEvent.objects.filter(
            organization=organization, idempotency_key=idempotency_key
        ).first()
        if existing:
            if existing.subscription_id != subscription.pk or existing.request_fingerprint != request_fingerprint:
                raise ValidationError({"idempotency_key": "Key was already used for a different event payload."})
            return existing

    old_status = subscription.status
    old_plan = subscription.plan
    if new_status != old_status and new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
        raise ValidationError({"status": f"Transition from {old_status} to {new_status} is not allowed."})

    if new_status in {Subscription.Status.ACTIVE, Subscription.Status.TRIALING}:
        if effective_period_end is None or effective_period_end <= timezone.now():
            raise ValidationError({"current_period_end": "Active and trialing subscriptions require a future period end."})

    if new_plan is not None and not new_plan.is_active:
        raise ValidationError({"plan": "An inactive plan cannot be assigned."})

    changed_fields = []
    if new_status != old_status:
        subscription.status = new_status
        changed_fields.append("status")
    if new_plan is not None and new_plan.pk != subscription.plan_id:
        subscription.plan = new_plan
        changed_fields.append("plan")
    if current_period_end is not None and current_period_end != subscription.current_period_end:
        subscription.current_period_end = current_period_end
        changed_fields.append("current_period_end")
    if changed_fields:
        subscription.save(update_fields=changed_fields)

    event = SubscriptionEvent.objects.create(
        organization=organization,
        subscription=subscription,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        event_type=event_type,
        source=source,
        from_status=old_status,
        to_status=subscription.status,
        from_plan=old_plan,
        to_plan=subscription.plan,
        idempotency_key=idempotency_key or None,
        metadata=safe_metadata,
        request_fingerprint=request_fingerprint,
    )
    AuditEvent.objects.create(
        organization=organization,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action="subscription.lifecycle_changed",
        target_type="subscription",
        target_id=str(subscription.pk),
        metadata={
            "event_id": event.pk,
            "from_status": old_status,
            "to_status": subscription.status,
            "from_plan_id": old_plan.pk,
            "to_plan_id": subscription.plan_id,
        },
    )
    return event
