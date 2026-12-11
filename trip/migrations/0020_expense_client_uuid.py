from django.db import migrations, models


class Migration(migrations.Migration):
    """Idempotency key for offline-synced expenses (existing rows stay NULL)."""

    dependencies = [
        ("trip", "0019_settlementpayment_utr"),
    ]

    operations = [
        migrations.AddField(
            model_name="expense",
            name="client_uuid",
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
    ]
