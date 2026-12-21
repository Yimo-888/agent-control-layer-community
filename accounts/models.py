"""Companies, teams and users. All other data will belong to a company."""

from typing import Any, ClassVar, NoReturn

from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _


class BulkUpdateError(Exception):
    """Raised when code tries to change rows without calling `save()`."""


class NoBulkUpdate:
    """Queryset mixin that refuses `update()`, so every change runs the checks in `save()`.

    This also blocks `bulk_update()`, which calls `update()`.
    """

    def update(self, **kwargs: Any) -> NoReturn:
        """Refuse the bulk update."""
        raise BulkUpdateError("Change each object with save(), so its checks run.")


class TeamQuerySet(NoBulkUpdate, models.QuerySet["Team"]):
    """Teams can only be changed one at a time, with `save()`."""


class UserQuerySet(NoBulkUpdate, models.QuerySet["User"]):
    """Users can only be changed one at a time, with `save()`."""


class SaveOnlyUserManager(UserManager["User"]):
    """The built-in user manager, with bulk updates blocked."""

    def get_queryset(self) -> UserQuerySet:
        """Use the queryset that refuses `update()`."""
        return UserQuerySet(self.model, using=self._db)


class HasOrderLimit(models.Model):
    """Adds an optional order limit in USD. Empty means no limit is set at this level.

    Change it only with `limits.services.set_limit`, which writes the audit entry.
    """

    order_limit = models.DecimalField(
        _("order limit"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    class Meta:
        abstract = True


def validate_company_unchanged(obj: models.Model, company_id: int | None) -> None:
    """Reject a new company for a stored object that has one. Its history stays behind.

    A user stored without a company (platform staff) may still get one.
    """
    objects: models.Manager[Any] = type(obj)._default_manager
    stored = objects.filter(pk=obj.pk, company__isnull=False)
    if obj.pk and stored.exclude(company=company_id).exists():
        raise ValidationError(
            gettext("The company of a %(object)s cannot be changed.")
            % {"object": gettext(str(obj._meta.verbose_name))}
        )


class Company(HasOrderLimit):
    """A customer organisation. It owns its teams, users and all later data."""

    name = models.CharField(_("name"), max_length=200, unique=True)

    class Meta:
        verbose_name = _("company")
        verbose_name_plural = _("companies")

    def __str__(self) -> str:
        return self.name


class Team(HasOrderLimit):
    """A group of users inside one company."""

    company = models.ForeignKey(
        Company, on_delete=models.PROTECT, related_name="teams", verbose_name=_("company")
    )
    name = models.CharField(_("name"), max_length=200)

    objects = TeamQuerySet.as_manager()

    class Meta:
        verbose_name = _("team")
        verbose_name_plural = _("teams")
        ordering = ("name",)
        constraints = (
            models.UniqueConstraint(
                fields=("company", "name"), name="unique_team_name_per_company"
            ),
        )

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Run `clean` on every save, not only in forms."""
        self.clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Refuse to move a team to another company. Its members and agents stay behind."""
        validate_company_unchanged(self, self.company_id)


def validate_team(team: Team | None, company_id: int | None) -> None:
    """Reject a team that belongs to another company than the object that uses it."""
    if team and team.company_id != company_id:
        raise ValidationError({"team": gettext("The team must belong to the same company.")})


class Role(models.TextChoices):
    """What a user may do inside their company."""

    ADMIN = "admin", _("Admin")
    APPROVER = "approver", _("Approver")
    VIEWER = "viewer", _("Viewer")


class User(AbstractUser, HasOrderLimit):  # noqa: DJ008 (AbstractUser has __str__)
    """A person who logs in. Company users have a company; platform staff have none.

    A person's order limit is the largest order they may approve themselves.
    """

    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
        verbose_name=_("company"),
    )
    team = models.ForeignKey(
        Team,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="members",
        verbose_name=_("team"),
    )
    role = models.CharField(_("role"), max_length=8, choices=Role.choices, default=Role.VIEWER)

    objects: ClassVar[SaveOnlyUserManager] = SaveOnlyUserManager()

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Run `clean` on every save, in one transaction with the write."""
        with transaction.atomic():
            self.clean()
            super().save(*args, **kwargs)

    def clean(self) -> None:
        """Reject a team from another company, the loss of the last admin, and a new company."""
        super().clean()
        validate_team(self.team, self.company_id)
        self._keep_one_active_admin()
        validate_company_unchanged(self, self.company_id)

    def _keep_one_active_admin(self) -> None:
        """Refuse a change that would leave a company without an active admin.

        The company row is locked first, so two such changes at once cannot both pass.
        """
        stored = User.objects.filter(pk=self.pk, role=Role.ADMIN, is_active=True)
        admin_of = stored.values_list("company", flat=True).first()
        stays = self.role == Role.ADMIN and self.is_active and self.company_id == admin_of
        if admin_of is None or stays:
            return
        with transaction.atomic():
            Company.objects.select_for_update().get(pk=admin_of)
            others = User.objects.filter(company=admin_of, role=Role.ADMIN, is_active=True)
            if not others.exclude(pk=self.pk).exists():
                raise ValidationError(
                    gettext(
                        "A company needs at least one active admin. "
                        "Make another member an admin first."
                    )
                )
