# Generalise the effort-estimate AI quota into per-user AI and Canvas budgets (#182).

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assignments", "0007_effortestimateaicall"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RenameModel(old_name="EffortEstimateAICall", new_name="ProviderCall"),
        migrations.RemoveIndex(
            model_name="providercall",
            name="assignments_user_id_d41250_idx",
        ),
        migrations.AlterField(
            model_name="providercall",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="provider_calls",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Existing rows were all automatic effort estimates, so they stay AI calls.
        migrations.AddField(
            model_name="providercall",
            name="kind",
            field=models.CharField(
                choices=[("ai", "AI"), ("canvas", "Canvas")],
                default="ai",
                max_length=10,
            ),
        ),
        migrations.AddIndex(
            model_name="providercall",
            index=models.Index(
                fields=["user", "kind", "created_at"],
                name="assignments_call_budget_idx",
            ),
        ),
    ]
