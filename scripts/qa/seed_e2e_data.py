from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.utils import timezone

from api.models import Category, Listing, SellerProfile
from commerce.models import DigitalAsset, Order, PaymentAttempt
from commerce.ledger_services import post_hesabpay_order_payment
from tenancy.models import Membership, Organization, Plan, Subscription, SubscriptionEvent

User = get_user_model()

def account(email, password, display_name, approved=False):
    user, created = User.objects.get_or_create(username=email, defaults={"email": email, "is_active": True})
    if created:
        user.set_password(password)
        user.save(update_fields=["password"])
    profile, _ = SellerProfile.objects.get_or_create(user=user, defaults={"display_name": display_name, "is_approved": approved})
    if approved and not profile.is_approved:
        profile.is_approved = True
        profile.save(update_fields=["is_approved"])
    return user, profile

category, _ = Category.objects.get_or_create(slug="e2e-acceptance", defaults={"name": "E2E Acceptance", "description": "Disposable browser test category."})
seller, seller_profile = account("seller.e2e@example.test", "TrevYqo-E2E-Seller-Password-91!", "E2E Acceptance Seller", approved=True)
buyer, _ = account("buyer.e2e@example.test", "TrevYqo-E2E-Buyer-Password-91!", "E2E Acceptance Buyer")
mobile_buyer, _ = account("buyer.mobile.e2e@example.test", "TrevYqo-E2E-Mobile-Buyer-Password-91!", "E2E Mobile Acceptance Buyer")
mobile_seller, mobile_seller_profile = account("seller.mobile.e2e@example.test", "TrevYqo-E2E-Mobile-Seller-Password-91!", "E2E Mobile Acceptance Seller", approved=True)

subscription_org, _ = Organization.objects.get_or_create(
    slug="e2e-subscription-tenant",
    defaults={"name": "E2E Subscription Tenant", "created_by": seller},
)
Membership.objects.get_or_create(
    organization=subscription_org,
    user=seller,
    defaults={"role": Membership.Role.OWNER},
)
Membership.objects.get_or_create(
    organization=subscription_org,
    user=mobile_seller,
    defaults={"role": Membership.Role.OWNER},
)
pro_plan, _ = Plan.objects.get_or_create(
    code="e2e-pro",
    defaults={
        "name": "E2E Pro",
        "monthly_price_minor_units": 2900,
        "currency": "USD",
        "entitlements": {"private_workspaces": True, "digital_products": True},
        "is_active": True,
    },
)
subscription, _ = Subscription.objects.get_or_create(
    organization=subscription_org,
    defaults={"plan": pro_plan, "status": Subscription.Status.ACTIVE, "billing_provider": "test-fixture"},
)
SubscriptionEvent.objects.get_or_create(
    idempotency_key="e2e-subscription-activated",
    defaults={
        "organization": subscription_org,
        "subscription": subscription,
        "actor": seller,
        "event_type": "subscription.activated",
        "source": SubscriptionEvent.Source.SYSTEM,
        "to_status": Subscription.Status.ACTIVE,
        "to_plan": pro_plan,
        "metadata": {"fixture": "disposable-e2e"},
    },
)
listing, _ = Listing.objects.get_or_create(slug="e2e-acceptance-product", defaults={
    "seller": seller_profile, "category": category, "title": "E2E Acceptance Product",
    "summary": "Disposable listing for isolated browser tests.",
    "description": "This listing exists only in the disposable PostgreSQL E2E database.",
    "kind": Listing.Kind.DIGITAL_PRODUCT, "price_minor_units": 15000, "currency": "AFN",
    "status": Listing.Status.PUBLISHED, "published_at": timezone.now(),
})
Order.objects.get_or_create(buyer=buyer, idempotency_key="e2e-seed-pending-order", defaults={
    "seller": seller_profile, "listing": listing, "item_title": "E2E Pending Order",
    "item_kind": listing.kind, "unit_price_minor_units": listing.price_minor_units,
    "quantity": 1, "currency": listing.currency, "status": Order.Status.AWAITING_PAYMENT,
})
mobile_listing, _ = Listing.objects.get_or_create(slug="e2e-acceptance-product-mobile", defaults={
    "seller": mobile_seller_profile, "category": category, "title": "Mobile E2E Acceptance Product",
    "summary": "Isolated mobile seller listing for browser tests.",
    "description": "This listing exists only in the disposable PostgreSQL E2E database.",
    "kind": Listing.Kind.DIGITAL_PRODUCT, "price_minor_units": 15000, "currency": "AFN",
    "status": Listing.Status.PUBLISHED, "published_at": timezone.now(),
})
Order.objects.get_or_create(buyer=mobile_buyer, idempotency_key="e2e-seed-pending-order-mobile", defaults={
    "seller": mobile_seller_profile, "listing": mobile_listing, "item_title": "E2E Pending Order Mobile",
    "item_kind": mobile_listing.kind, "unit_price_minor_units": mobile_listing.price_minor_units,
    "quantity": 1, "currency": mobile_listing.currency, "status": Order.Status.AWAITING_PAYMENT,
})
paid_order, _ = Order.objects.get_or_create(buyer=buyer, idempotency_key="e2e-seed-paid-order", defaults={
    "seller": seller_profile, "listing": listing, "item_title": "E2E Paid Download",
    "item_kind": listing.kind, "unit_price_minor_units": listing.price_minor_units,
    "quantity": 1, "currency": listing.currency, "status": Order.Status.PAID,
})
payment_attempt, _ = PaymentAttempt.objects.get_or_create(
    order=paid_order,
    idempotency_key="e2e-seed-paid-attempt",
    defaults={
        "provider": PaymentAttempt.Provider.HESABPAY,
        "status": PaymentAttempt.Status.SUCCEEDED,
        "amount_minor_units": paid_order.total_minor_units,
        "currency": paid_order.currency,
        "provider_session_id": "e2e-paid-session",
        "provider_transaction_id": "e2e-paid-provider-transaction",
    },
)
post_hesabpay_order_payment(paid_order, payment_attempt)

# Give the mobile Chromium project its own paid order and immutable ledger fixture.
# This prevents the desktop and mobile browser projects from racing over one refund request.
mobile_paid_order, _ = Order.objects.get_or_create(
    buyer=mobile_buyer,
    idempotency_key="e2e-seed-paid-order-mobile",
    defaults={
        "seller": seller_profile,
        "listing": listing,
        "item_title": "E2E Paid Download Mobile",
        "item_kind": listing.kind,
        "unit_price_minor_units": listing.price_minor_units,
        "quantity": 1,
        "currency": listing.currency,
        "status": Order.Status.PAID,
    },
)
mobile_payment_attempt, _ = PaymentAttempt.objects.get_or_create(
    order=mobile_paid_order,
    idempotency_key="e2e-seed-paid-attempt-mobile",
    defaults={
        "provider": PaymentAttempt.Provider.HESABPAY,
        "status": PaymentAttempt.Status.SUCCEEDED,
        "amount_minor_units": mobile_paid_order.total_minor_units,
        "currency": mobile_paid_order.currency,
        "provider_session_id": "e2e-mobile-paid-session",
        "provider_transaction_id": "e2e-mobile-paid-provider-transaction",
    },
)
post_hesabpay_order_payment(mobile_paid_order, mobile_payment_attempt)

if not DigitalAsset.objects.filter(listing=listing, original_filename="e2e-acceptance.txt").exists():
    DigitalAsset.objects.create(
        listing=listing, uploaded_by=seller,
        file=ContentFile(b"TREVYQO isolated E2E digital delivery fixture.\n", name="e2e-acceptance.txt"),
        original_filename="e2e-acceptance.txt", size_bytes=48, scan_status=DigitalAsset.ScanStatus.READY,
    )
print("Created disposable E2E desktop/mobile sellers and buyers, isolated seller listings and pending orders, isolated desktop/mobile synthetic paid ledger fixtures, subscription entitlement fixture and ready digital asset. No provider transaction was performed.")
