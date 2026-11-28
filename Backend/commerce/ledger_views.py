from django.db.models import Sum
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import SellerProfile
from .models import LedgerAccount, LedgerEntry


class SellerLedgerSummaryView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        try:
            seller = SellerProfile.objects.get(user=request.user)
        except SellerProfile.DoesNotExist:
            return Response({"detail": "Seller profile not found."}, status=404)

        entries = LedgerEntry.objects.filter(
            account__seller=seller,
            account__account_type=LedgerAccount.AccountType.SELLER_PAYABLE,
        )
        balances = entries.aggregate(
            credits=Sum("amount_minor_units", filter=__import__("django.db.models", fromlist=["Q"]).Q(side=LedgerEntry.Side.CREDIT)),
            debits=Sum("amount_minor_units", filter=__import__("django.db.models", fromlist=["Q"]).Q(side=LedgerEntry.Side.DEBIT)),
        )
        credit_total = balances["credits"] or 0
        debit_total = balances["debits"] or 0

        recent_entries = entries.select_related("journal", "account").order_by("-created_at")[:50]
        return Response({
            "currency": "AFN",
            "payable_balance_minor_units": credit_total - debit_total,
            "total_credited_minor_units": credit_total,
            "total_debited_minor_units": debit_total,
            "payouts_enabled": False,
            "entries": [
                {
                    "id": str(entry.id),
                    "journal_id": str(entry.journal_id),
                    "order_id": str(entry.journal.order_id),
                    "side": entry.side,
                    "amount_minor_units": entry.amount_minor_units,
                    "currency": entry.account.currency,
                    "created_at": entry.created_at.isoformat(),
                }
                for entry in recent_entries
            ],
        })
