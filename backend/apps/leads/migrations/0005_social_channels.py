"""Social lead sources (B045/B047, prepared 2026-12-29; NOT applied): opportunities may come from
Facebook, Instagram and Meta Lead Ads. Only the check constraint of `source_channel` changes; no
row is modified. Applied together with messaging.0001 (which depends on it)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("leads", "0004_opportunity_pipeline"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="opportunity",
            name="leads_opp_channel_valid",
        ),
        migrations.AddConstraint(
            model_name="opportunity",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "source_channel__in",
                        (
                            "inbound_call",
                            "outbound_call",
                            "website",
                            "whatsapp",
                            "walk_in",
                            "historical_import",
                            "other",
                            "facebook",
                            "instagram",
                            "meta_lead_ad",
                        ),
                    )
                ),
                name="leads_opp_channel_valid",
            ),
        ),
    ]
