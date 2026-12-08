"""Enforce case-insensitive unique usernames on auth_user (#177)."""

from django.db import migrations


class Migration(migrations.Migration):
    """Add a case-insensitive unique index on auth_user.username."""

    dependencies = [
        ("accounts", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunSQL(
            sql=(
                "CREATE UNIQUE INDEX accounts_auth_user_username_lower_uniq "
                "ON auth_user (LOWER(username));"
            ),
            reverse_sql="DROP INDEX accounts_auth_user_username_lower_uniq;",
        ),
    ]
