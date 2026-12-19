from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

# The seven fixed items the old per-person checklist had. Their ticks are carried
# over so nobody loses progress they already made.
OLD_ITEMS = {
    "id_docs":      ("ID / Aadhaar / Passport ready", "docs"),
    "hotel_booked": ("Hotel / stay booked", "booking"),
    "transport":    ("Transport tickets booked", "booking"),
    "emergency":    ("Emergency contacts saved", "other"),
    "cash":         ("Cash withdrawn", "money"),
    "chargers":     ("Chargers & power bank packed", "packing"),
    "offline_maps": ("Downloaded offline maps", "other"),
}


def carry_over_old_ticks(apps, schema_editor):
    TripChecklist = apps.get_model("trip", "TripChecklist")
    ChecklistItem = apps.get_model("trip", "ChecklistItem")
    ChecklistConfirmation = apps.get_model("trip", "ChecklistConfirmation")
    for old in TripChecklist.objects.select_related("trip"):
        for key, ticked in (old.manual_items or {}).items():
            if not ticked or key not in OLD_ITEMS:
                continue
            title, category = OLD_ITEMS[key]
            item = ChecklistItem.objects.filter(trip_id=old.trip_id, title=title).first()
            if item is None:
                count = ChecklistItem.objects.filter(trip_id=old.trip_id).count()
                item = ChecklistItem.objects.create(
                    trip_id=old.trip_id, title=title, category=category,
                    position=count, created_by_id=old.trip.created_by_id,
                )
            ChecklistConfirmation.objects.get_or_create(item=item, user_id=old.user_id)


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("trip", "0020_expense_client_uuid"),
    ]

    operations = [
        migrations.CreateModel(
            name="ChecklistItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=120)),
                ("note", models.CharField(blank=True, default="", max_length=200)),
                ("category", models.CharField(
                    choices=[("docs", "Documents"), ("booking", "Bookings"), ("packing", "Packing"),
                             ("money", "Money"), ("other", "Other")],
                    default="other", max_length=10)),
                ("position", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL)),
                ("trip", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="checklist_items", to="trip.trip")),
            ],
            options={"ordering": ["position", "id"]},
        ),
        migrations.CreateModel(
            name="ChecklistConfirmation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("confirmed_at", models.DateTimeField(auto_now_add=True)),
                ("item", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="confirmations", to="trip.checklistitem")),
                ("user", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="checklist_confirmations", to=settings.AUTH_USER_MODEL)),
            ],
            options={"unique_together": {("item", "user")}},
        ),
        migrations.RunPython(carry_over_old_ticks, migrations.RunPython.noop),
    ]
