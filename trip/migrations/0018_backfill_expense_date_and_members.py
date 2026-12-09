"""
Data migration (separate from the schema migration so it is safe on PostgreSQL):

1. Expense.expense_date <- the IST calendar day of created_at, for every existing expense.
2. TripMember rows: make sure every name in Trip.participants has one, and set
   `position` to the order of Trip.participants. Rows that already exist (created
   by 0016_upi_settlement_and_trip_member, with their UPI IDs / account links)
   are matched by name, ignoring case, and are never duplicated or deleted.
"""
import json

from django.db import migrations
from django.utils import timezone


def backfill(apps, schema_editor):
    Expense = apps.get_model("trip", "Expense")
    Trip = apps.get_model("trip", "Trip")
    TripMember = apps.get_model("trip", "TripMember")

    # 1. expense_date (IST, matching settings.TIME_ZONE)
    batch = []
    for exp in Expense.objects.only("id", "created_at", "expense_date").iterator(chunk_size=500):
        exp.expense_date = timezone.localtime(exp.created_at).date()
        batch.append(exp)
        if len(batch) >= 500:
            Expense.objects.bulk_update(batch, ["expense_date"])
            batch = []
    if batch:
        Expense.objects.bulk_update(batch, ["expense_date"])

    # 2. members
    for trip in Trip.objects.all().iterator():
        try:
            raw = json.loads(trip.participants or "[]")
        except ValueError:
            raw = []
        existing = {m.name.casefold(): m for m in TripMember.objects.filter(trip=trip)}
        seen = set()
        pos = 0
        for name in raw:
            name = name.strip() if isinstance(name, str) else ""
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            member = existing.get(name.casefold())
            if member is None:
                TripMember.objects.create(trip=trip, name=name, position=pos)
            elif member.position != pos:
                member.position = pos
                member.save(update_fields=["position"])
            pos += 1


class Migration(migrations.Migration):

    dependencies = [
        ("trip", "0017_budgets_expense_date_member_order"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
