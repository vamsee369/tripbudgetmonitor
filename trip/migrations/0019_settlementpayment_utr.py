# Optional UPI reference (UTR) on a settlement payment. Existing rows get "".

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('trip', '0018_backfill_expense_date_and_members'),
    ]

    operations = [
        migrations.AddField(
            model_name='settlementpayment',
            name='utr',
            field=models.CharField(blank=True, default='', max_length=12),
        ),
    ]
