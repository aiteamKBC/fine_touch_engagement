"""Shopify identity changes and background runs (B049 finalisation, 2026-12-30). PREPARED, NOT
APPLIED.

- `shopify_identity_baseline` and `shopify_identity_change` (SH-9): later changes of a linked
  Shopify identity are recorded for staff review under the website channels' rules, never applied.
- `shopify_sync_run`: new status `queued` and progress fields, so a manual import runs in the
  background worker.
- The no-delete trigger of shopify.0002 covers the two new tables.

Reverse drops the triggers, then the tables and fields.
"""

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0011_shopify_channel'),
        ('shopify', '0002_integrity_and_seed'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='IdentityBaseline',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('reference_type', models.CharField(max_length=40)),
                ('external_id', models.CharField(max_length=60)),
                ('name_hash', models.CharField(blank=True, default='', max_length=64)),
                ('phone_hash', models.CharField(blank=True, default='', max_length=64)),
                ('email_hash', models.CharField(blank=True, default='', max_length=64)),
                ('observed_at', models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                'db_table': 'shopify_identity_baseline',
                'ordering': ('reference_type', 'external_id'),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='IdentityChange',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid7, editable=False, primary_key=True, serialize=False)),
                ('reference_type', models.CharField(max_length=40)),
                ('external_id', models.CharField(max_length=60)),
                ('field_name', models.CharField(max_length=10)),
                ('rule', models.CharField(max_length=60)),
                ('crm_value_hash', models.CharField(blank=True, default='', max_length=64)),
                ('source_value_hash', models.CharField(blank=True, default='', max_length=64)),
                ('status', models.CharField(default='open', max_length=20)),
                ('outcome', models.CharField(blank=True, default='', max_length=20)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('detected_at', models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                'db_table': 'shopify_identity_change',
                'ordering': ('-detected_at', '-id'),
                'default_permissions': (),
            },
        ),
        migrations.RemoveConstraint(
            model_name='syncrun',
            name='shopify_run_status_valid',
        ),
        migrations.AddField(
            model_name='syncrun',
            name='current_resource',
            field=models.CharField(blank=True, default='', max_length=30),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='progressed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='syncrun',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('queued', 'running', 'completed', 'failed'))), name='shopify_run_status_valid'),
        ),
        migrations.AddField(
            model_name='identitybaseline',
            name='customer',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.customer'),
        ),
        migrations.AddField(
            model_name='identitybaseline',
            name='store',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='shopify.store'),
        ),
        migrations.AddField(
            model_name='identitychange',
            name='customer',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.customer'),
        ),
        migrations.AddField(
            model_name='identitychange',
            name='reviewed_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='identitychange',
            name='store',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='identity_changes', to='shopify.store'),
        ),
        migrations.AddConstraint(
            model_name='identitybaseline',
            constraint=models.UniqueConstraint(fields=('reference_type', 'external_id'), name='shopify_baseline_unique'),
        ),
        migrations.AddIndex(
            model_name='identitychange',
            index=models.Index(fields=['store', 'status'], name='shopify_change_store_idx'),
        ),
        migrations.AddConstraint(
            model_name='identitychange',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('open', 'reviewed'))), name='shopify_change_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='identitychange',
            constraint=models.CheckConstraint(condition=models.Q(('rule__in', ('channel_name_changed', 'channel_phone_changed', 'channel_phone_on_other_customer', 'channel_email_changed', 'channel_email_on_other_customer', 'source_record_deleted'))), name='shopify_change_rule_valid'),
        ),
        migrations.AddConstraint(
            model_name='identitychange',
            constraint=models.CheckConstraint(condition=models.Q(('field_name__in', ('name', 'phone', 'email', '*'))), name='shopify_change_field_valid'),
        ),
        migrations.AddConstraint(
            model_name='identitychange',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('outcome', ''), ('status', 'open')), models.Q(('outcome__in', ('crm_updated', 'no_change')), ('status', 'reviewed')), _connector='OR'), name='shopify_change_outcome_valid'),
        ),
        migrations.AddConstraint(
            model_name='identitychange',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'open')), fields=('reference_type', 'external_id', 'field_name', 'source_value_hash'), name='shopify_change_open_unique'),
        ),
        migrations.RunSQL(
            sql=[
                f"CREATE TRIGGER shopify_no_delete_{t} BEFORE DELETE ON public.shopify_{t} "
                "FOR EACH ROW EXECUTE FUNCTION public.shopify_forbid_delete()"
                for t in ("identity_baseline", "identity_change")
            ],
            reverse_sql=[
                f"DROP TRIGGER IF EXISTS shopify_no_delete_{t} ON public.shopify_{t}"
                for t in ("identity_baseline", "identity_change")
            ],
        ),
    ]
