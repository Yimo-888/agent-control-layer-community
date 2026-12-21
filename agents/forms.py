"""Form for agents."""

from django import forms
from django.utils.translation import gettext_lazy as _

from agents.models import Agent


class AgentForm(forms.ModelForm[Agent]):
    """Create or edit an agent. `EditMixin` sets the company and limits the team choices."""

    class Meta:
        model = Agent
        labels = {"name": _("Name"), "description": _("Description")}
        fields = ("name", "description", "team")
