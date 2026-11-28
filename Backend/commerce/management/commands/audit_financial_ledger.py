import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

from commerce.models import LedgerEntry, LedgerJournal


class Command(BaseCommand):
    help = "Read-only audit of double-entry ledger balance and journal completeness."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--format", choices=("text", "json"), default="text")

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 1000:
            raise CommandError("--limit must be between 1 and 1000.")

        issues = []
        journals = LedgerJournal.objects.order_by("created_at")
        for journal in journals.iterator():
            totals = journal.entries.values("side").annotate(total=Sum("amount_minor_units"))
            amounts = {row["side"]: row["total"] or 0 for row in totals}
            debit = amounts.get(LedgerEntry.Side.DEBIT, 0)
            credit = amounts.get(LedgerEntry.Side.CREDIT, 0)
            entry_count = journal.entries.count()
            if debit != credit or debit != journal.gross_minor_units:
                issues.append({
                    "journal_id": str(journal.id),
                    "order_id": str(journal.order_id),
                    "issue": "unbalanced_or_incomplete",
                    "debit_minor_units": debit,
                    "credit_minor_units": credit,
                    "expected_minor_units": journal.gross_minor_units,
                })
            if entry_count < 2:
                issues.append({
                    "journal_id": str(journal.id),
                    "order_id": str(journal.order_id),
                    "issue": "insufficient_entries",
                    "entry_count": entry_count,
                })
            mismatched = journal.entries.exclude(account__currency=journal.currency).exists()
            if mismatched:
                issues.append({
                    "journal_id": str(journal.id),
                    "order_id": str(journal.order_id),
                    "issue": "currency_mismatch",
                })

        report = {
            "read_only": True,
            "journal_count": journals.count(),
            "issue_count": len(issues),
            "issues": issues[:limit],
            "automatic_repairs": 0,
            "automatic_payouts": 0,
        }
        if options["format"] == "json":
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
            return

        self.stdout.write("TREVYQO financial ledger audit")
        self.stdout.write("READ ONLY: no ledger entries or financial states were changed.")
        self.stdout.write(f"Journals: {report['journal_count']}; issues: {report['issue_count']}")
        for issue in report["issues"]:
            self.stdout.write(
                f"  journal={issue['journal_id']} order={issue['order_id']} issue={issue['issue']}"
            )
