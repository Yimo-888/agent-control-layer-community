"""App setup: database rights after every migrate, and login and logout records."""

from typing import Any

from django.apps import AppConfig
from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.db import connections
from django.db.models.signals import post_migrate
from django.utils.translation import gettext_lazy as _


class AccountsConfig(AppConfig):
    """The accounts app."""

    name = "accounts"
    verbose_name = _("Accounts")

    def ready(self) -> None:
        """Run `grant_app_role` once after each migrate, and record every login and logout."""
        from accounts.services import record_session  # models are not loaded before this

        post_migrate.connect(grant_app_role, sender=self)
        user_logged_in.connect(record_session)
        user_logged_out.connect(record_session)


def grant_app_role(using: str, **kwargs: Any) -> None:
    """Let the app role read and write the rows of every table, and nothing more.

    `migrate` runs as the owner role, so tables it has just created are covered too.
    The app role owns no table and gets no TRUNCATE right, so it cannot drop or empty one.
    """
    connection = connections[using]
    role = connection.ops.quote_name(settings.POSTGRES_APP_USER)
    with connection.cursor() as cursor:
        cursor.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"
        )
