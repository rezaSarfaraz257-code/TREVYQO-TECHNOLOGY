from django.conf import settings
from django.db import transaction

from .models import (
    LedgerAccount,
    LedgerEntry,
    LedgerJournal,
    Order,
    PaymentAttempt,
)


class LedgerPostingError(Exception):
    """Raised when a verified payment cannot be represented safely in the ledger."""


def _account(account_type, currency, seller=None):
    account, _ = LedgerAccount.objects.get_or_create(
        account_type=account_type,
        currency=currency,
        seller=seller,
    )
    return account


@transaction.atomic
def post_hesabpay_order_payment(order, attempt):
    """
    Post the accounting representation of a verified, successful payment.

    This records provider clearing, seller payable and (when configured)
    platform fee revenue. It never transfers funds or marks a payout complete.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)

    if order.status not in {Order.Status.PAID, Order.Status.FULFILLED}:
        raise LedgerPostingError("Only a paid or fulfilled order can be posted.")
    if attempt.provider != PaymentAttempt.Provider.HESABPAY:
        raise LedgerPostingError("Only HesabPay payment attempts are supported by this posting service.")
    if attempt.status != PaymentAttempt.Status.SUCCEEDED:
        raise LedgerPostingError("Only a succeeded payment attempt can be posted.")
    if attempt.order_id != order.id:
        raise LedgerPostingError("Payment attempt does not belong to this order.")
    if not attempt.provider_transaction_id:
        raise LedgerPostingError("A provider transaction ID is required.")
    if attempt.amount_minor_units != order.total_minor_units or attempt.currency != order.currency:
        raise LedgerPostingError("Payment snapshot does not match the immutable order amount.")
    if order.currency != "AFN":
        raise LedgerPostingError("The ledger currently supports AFN only.")

    existing = LedgerJournal.objects.filter(order=order).first()
    if existing:
        if (
            existing.payment_attempt_id != attempt.id
            or existing.provider_transaction_id != attempt.provider_transaction_id
            or existing.gross_minor_units != attempt.amount_minor_units
            or existing.platform_fee_minor_units + existing.seller_net_minor_units
            != existing.gross_minor_units
            or existing.currency != order.currency
            or existing.source != LedgerJournal.Source.HESABPAY_PAYMENT
        ):
            raise LedgerPostingError("This order already has a conflicting ledger journal.")

        # Idempotency must not turn a partial or corrupted journal into a success.
        # Reconcile every persisted entry against the immutable journal snapshot.
        expected = {
            (
                LedgerAccount.AccountType.PROVIDER_CLEARING,
                None,
                LedgerEntry.Side.DEBIT,
            ): existing.gross_minor_units,
            (
                LedgerAccount.AccountType.SELLER_PAYABLE,
                order.seller_id,
                LedgerEntry.Side.CREDIT,
            ): existing.seller_net_minor_units,
        }
        if existing.platform_fee_minor_units:
            expected[
                (
                    LedgerAccount.AccountType.PLATFORM_REVENUE,
                    None,
                    LedgerEntry.Side.CREDIT,
                )
            ] = existing.platform_fee_minor_units

        actual = {}
        for entry in existing.entries.select_related("account").all():
            key = (entry.account.account_type, entry.account.seller_id, entry.side)
            if key in actual:
                raise LedgerPostingError("Existing ledger journal contains duplicate accounting legs.")
            if entry.account.currency != existing.currency:
                raise LedgerPostingError("Existing ledger journal contains a currency mismatch.")
            actual[key] = entry.amount_minor_units

        if actual != expected:
            raise LedgerPostingError(
                "Existing ledger journal is incomplete or inconsistent; reconciliation is required."
            )
        debit_total = sum(
            amount for (_, _, side), amount in actual.items()
            if side == LedgerEntry.Side.DEBIT
        )
        credit_total = sum(
            amount for (_, _, side), amount in actual.items()
            if side == LedgerEntry.Side.CREDIT
        )
        if debit_total != credit_total or debit_total != existing.gross_minor_units:
            raise LedgerPostingError("Existing ledger journal is not balanced.")
        return existing, False

    fee_bps = settings.TREVYQO_PLATFORM_FEE_BPS
    if isinstance(fee_bps, bool) or not isinstance(fee_bps, int) or not 0 <= fee_bps <= 10000:
        raise LedgerPostingError("TREVYQO_PLATFORM_FEE_BPS must be an integer from 0 to 10000.")

    gross = attempt.amount_minor_units
    fee = (gross * fee_bps) // 10000
    net = gross - fee
    if net <= 0:
        raise LedgerPostingError("The configured platform fee leaves no seller payable amount.")

    journal = LedgerJournal.objects.create(
        order=order,
        payment_attempt=attempt,
        source=LedgerJournal.Source.HESABPAY_PAYMENT,
        provider_transaction_id=attempt.provider_transaction_id,
        gross_minor_units=gross,
        platform_fee_minor_units=fee,
        seller_net_minor_units=net,
        currency=order.currency,
        description=f"Verified HesabPay payment for order {order.id}",
    )

    clearing = _account(LedgerAccount.AccountType.PROVIDER_CLEARING, order.currency)
    seller_payable = _account(
        LedgerAccount.AccountType.SELLER_PAYABLE, order.currency, seller=order.seller
    )
    LedgerEntry.objects.create(
        journal=journal,
        account=clearing,
        side=LedgerEntry.Side.DEBIT,
        amount_minor_units=gross,
    )
    LedgerEntry.objects.create(
        journal=journal,
        account=seller_payable,
        side=LedgerEntry.Side.CREDIT,
        amount_minor_units=net,
    )
    if fee:
        platform_revenue = _account(
            LedgerAccount.AccountType.PLATFORM_REVENUE, order.currency
        )
        LedgerEntry.objects.create(
            journal=journal,
            account=platform_revenue,
            side=LedgerEntry.Side.CREDIT,
            amount_minor_units=fee,
        )

    debit_total = sum(
        entry.amount_minor_units
        for entry in journal.entries.filter(side=LedgerEntry.Side.DEBIT)
    )
    credit_total = sum(
        entry.amount_minor_units
        for entry in journal.entries.filter(side=LedgerEntry.Side.CREDIT)
    )
    if debit_total != credit_total or debit_total != gross:
        raise LedgerPostingError("Ledger journal is not balanced; transaction was rolled back.")

    return journal, True
