from django.urls import path

from .asset_views import ListingAssetView, OrderAssetDownloadView, OrderAssetListView
from .payment_views import HesabPayWebhookView, OrderPaymentListCreateView
from .refund_views import OrderRefundRequestView, StaffRefundExecuteView, StaffRefundReconcileView, StaffRefundReviewView
from .views import CancelOrderView, OrderDetailView, OrderListCreateView
from .ledger_views import SellerLedgerSummaryView

urlpatterns = [
    path("seller/ledger/", SellerLedgerSummaryView.as_view(), name="seller-ledger-summary"),
    path("staff/refunds/<uuid:refund_id>/review/", StaffRefundReviewView.as_view(), name="staff-refund-review"),
    path("staff/refunds/<uuid:refund_id>/execute/", StaffRefundExecuteView.as_view(), name="staff-refund-execute"),
    path("staff/refund-executions/<uuid:execution_id>/reconcile/", StaffRefundReconcileView.as_view(), name="staff-refund-reconcile"),

    path("orders/", OrderListCreateView.as_view(), name="order-list-create"),
    path("orders/<uuid:order_id>/", OrderDetailView.as_view(), name="order-detail"),
    path("orders/<uuid:order_id>/cancel/", CancelOrderView.as_view(), name="order-cancel"),
    path("orders/<uuid:order_id>/payments/", OrderPaymentListCreateView.as_view(), name="order-payments"),
    path("orders/<uuid:order_id>/refunds/", OrderRefundRequestView.as_view(), name="order-refunds"),
    path("webhooks/hesabpay/", HesabPayWebhookView.as_view(), name="hesabpay-webhook"),
    path("orders/<uuid:order_id>/assets/", OrderAssetListView.as_view(), name="order-assets"),
    path(
        "orders/<uuid:order_id>/assets/<uuid:asset_id>/download/",
        OrderAssetDownloadView.as_view(),
        name="order-asset-download",
    ),
    path("listings/<int:listing_id>/assets/", ListingAssetView.as_view(), name="listing-assets"),
]
