"""Team and member pages. Every query is limited to the logged-in user's company."""

from typing import Any

from django.contrib.auth.mixins import UserPassesTestMixin
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, models, transaction
from django.db.models import QuerySet
from django.forms import ModelChoiceField, ModelForm
from django.http import HttpRequest, HttpResponse
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext
from django.views.generic import CreateView, ListView, UpdateView
from django.views.generic.edit import ModelFormMixin

from accounts.forms import MemberForm, TeamForm
from accounts.models import Company, Team, User
from accounts.services import company_for
from audit.services import form_changes, record


class Login(LoginView):
    """Keep Django's safe next URL handling and choose a landing page by role."""

    def get_default_redirect_url(self) -> str:
        """Open the dashboard for users who can view runs."""
        if company_for(self.request.user, admin_only=True) is not None:
            return reverse("runtime-dashboard")
        return super().get_default_redirect_url()


class CompanyMixin(UserPassesTestMixin):
    """Limit a view to one company's data. Admin-only unless the view says otherwise.

    Logged-out users go to the login page. Users that `company_for` rejects get 403.
    An object from another company is not found (404).
    """

    admin_only = True
    company: Company
    model: type[models.Model]
    request: HttpRequest

    def test_func(self) -> bool:
        """Check access before any query runs, and remember the user's company."""
        company = company_for(self.request.user, admin_only=self.admin_only)
        if company is None:
            return False
        self.company = company
        return True

    def get_queryset(self) -> QuerySet[Any]:
        """Return only the objects of the user's company."""
        return self.model._default_manager.filter(company=self.company)

    def can_edit(self) -> bool:
        """Tell the template whether to show links to admin-only pages."""
        return company_for(self.request.user, admin_only=True) is not None


class EditMixin(CompanyMixin, ModelFormMixin[Any, Any]):
    """An add or edit page. It saves the form and its audit entry in one transaction."""

    def get_form_kwargs(self) -> dict[str, Any]:
        """On an add page, start from a new object that already belongs to the company."""
        kwargs = super().get_form_kwargs()
        if kwargs.get("instance") is None:
            kwargs["instance"] = self.model(company=self.company)
        return kwargs

    def get_form(self, form_class: type[ModelForm[Any]] | None = None) -> ModelForm[Any]:
        """Offer only the company's teams."""
        form: ModelForm[Any] = super().get_form(form_class)
        if "team" in form.fields:
            form.fields["team"] = ModelChoiceField(
                self.company.teams.all(), required=False, label=gettext("Team")
            )
        return form

    def form_valid(self, form: ModelForm[Any]) -> HttpResponse:
        """Save the object and record who changed what."""
        action = "updated" if form.instance.pk else "created"
        with transaction.atomic():
            response = super().form_valid(form)
            if form.changed_data:
                record(
                    company=self.company,
                    actor=self.request.user,
                    action=action,
                    target=form.instance,
                    changes=form_changes(form),
                )
        return response


class TeamList(CompanyMixin, ListView[Team]):
    """List the company's teams."""

    admin_only = False
    model = Team


class UniqueNameMixin(EditMixin):
    """An add or edit page for an object whose name is unique in its company."""

    def form_valid(self, form: ModelForm[Any]) -> HttpResponse:
        """Save the object. The database refuses a name the company already uses."""
        try:
            return super().form_valid(form)
        except IntegrityError:
            form.add_error("name", gettext("This name is already used in your company."))
            return self.form_invalid(form)


class TeamEdit(UniqueNameMixin):
    """Shared by the add and rename pages."""

    model = Team
    form_class = TeamForm
    success_url = reverse_lazy("team-list")


class TeamCreate(TeamEdit, CreateView[Team, TeamForm]):
    """Add a team to the company."""

    template_name = "accounts/form.html"


class TeamUpdate(TeamEdit, UpdateView[Team, TeamForm]):
    """Rename one of the company's teams."""

    template_name = "accounts/form.html"


class MemberList(CompanyMixin, ListView[User]):
    """List the company's users."""

    admin_only = False
    model = User

    def get_queryset(self) -> QuerySet[User]:
        """Load each member's team in the same query."""
        return super().get_queryset().select_related("team").order_by("username")


class MemberUpdate(EditMixin, UpdateView[User, MemberForm]):
    """Change the role, team or active flag of one of the company's users."""

    model = User
    form_class = MemberForm
    template_name = "accounts/form.html"
    success_url = reverse_lazy("member-list")
