"""Enforce case-insensitive unique usernames on auth_user (#177)."""

from collections import defaultdict

from django.db import migrations
from django.db.models import Count
from django.db.models.functions import Lower


def check_no_case_insensitive_username_duplicates(apps, _schema_editor):
    """Abort with conflicting username groups instead of failing with a raw DB error."""
    user_model = apps.get_model("auth", "User")
    duplicate_lowers = list(
        user_model.objects.annotate(lower_username=Lower("username"))
        .values("lower_username")
        .annotate(user_count=Count("id"))
        .filter(user_count__gt=1)
        .values_list("lower_username", flat=True)
    )
    if not duplicate_lowers:
        return

    grouped = defaultdict(list)
    for username in (
        user_model.objects.annotate(lower_username=Lower("username"))
        .filter(lower_username__in=duplicate_lowers)
        .values_list("username", flat=True)
        .order_by("username")
    ):
        grouped[username.lower()].append(username)

    conflicts = "; ".join(
        f"{lower}: {', '.join(names)}" for lower, names in sorted(grouped.items())
    )
    raise RuntimeError(
        "Cannot create case-insensitive unique username index because conflicting "
        f"usernames exist ({conflicts}). Rename or delete the duplicate accounts "
        "before re-running migrate."
    )


class Migration(migrations.Migration):
    """Add a case-insensitive unique index on auth_user.username."""

    dependencies = [
        ("accounts", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(
            check_no_case_insensitive_username_duplicates,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RunSQL(
            sql=(
                "CREATE UNIQUE INDEX accounts_auth_user_username_lower_uniq "
                "ON auth_user (LOWER(username));"
            ),
            reverse_sql="DROP INDEX accounts_auth_user_username_lower_uniq;",
        ),
    ]
