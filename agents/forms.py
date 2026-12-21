"""Form for agents."""

from django import forms

from agents.models import Agent


class AgentForm(forms.ModelForm[Agent]):
    """Create or edit an agent. `EditMixin` sets the company and limits the team choices."""

    class Meta:
        model = Agent
        fields = ("name", "description", "team")
