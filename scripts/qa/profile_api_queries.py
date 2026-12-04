"""Profile list endpoint query counts against disposable seeded PostgreSQL data."""
import json

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Category, Listing, SellerProfile
from commerce.models import Order

User = get_user_model()
buyer = User.objects.get(email="buyer.e2e@example.test")
seller = User.objects.get(email="seller.e2e@example.test")
profile = SellerProfile.objects.get(user=seller)
category = Category.objects.get(slug="e2e-acceptance")

listings = []
for index in range(8):
    listing, _ = Listing.objects.get_or_create(
        slug=f"e2e-query-profile-{index}",
        defaults={
            "seller": profile,
            "category": category,
            "title": f"E2E Query Profile {index}",
            "summary": "Disposable query-profile listing.",
            "description": "Used only to detect accidental list-endpoint N+1 queries.",
            "kind": Listing.Kind.PROFESSIONAL_SERVICE,
            "price_minor_units": 1000 + index,
            "currency": "AFN",
            "status": Listing.Status.PUBLISHED,
            "published_at": timezone.now(),
        },
    )
    listings.append(listing)
    Order.objects.get_or_create(
        buyer=buyer,
        idempotency_key=f"e2e-query-profile-order-{index}",
        defaults={
            "seller": profile,
            "listing": listing,
            "item_title": listing.title,
            "item_kind": listing.kind,
            "unit_price_minor_units": listing.price_minor_units,
            "quantity": 1,
            "currency": listing.currency,
            "status": Order.Status.AWAITING_PAYMENT,
        },
    )

client = APIClient()
client.force_authenticate(user=buyer)

def measure(path):
    with CaptureQueriesContext(connection) as captured:
        response = client.get(path)
    if response.status_code != 200:
        raise AssertionError(f"{path} returned HTTP {response.status_code}: {response.content!r}")
    return {
        "path": path,
        "http_status": response.status_code,
        "query_count": len(captured),
        "result_count": response.data.get("count"),
    }

report = {
    "database_vendor": connection.vendor,
    "listing_catalog": measure("/api/v1/listings/"),
    "buyer_order_history": measure("/api/v1/orders/?role=buyer"),
}
print("QA_QUERY_PROFILE " + json.dumps(report, sort_keys=True))
# These conservative budgets are intended to catch per-row query regressions
# with 9 visible listings and 10 buyer orders, not to claim production latency.
if report["listing_catalog"]["query_count"] > 12:
    raise AssertionError("Marketplace list query count exceeded 12 for 9 rows; investigate N+1 behavior.")
if report["buyer_order_history"]["query_count"] > 12:
    raise AssertionError("Buyer order list query count exceeded 12 for 10 rows; investigate N+1 behavior.")
