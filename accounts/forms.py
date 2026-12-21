"""Forms for teams and members."""

from django import forms

from accounts.models import Team, User


class TeamForm(forms.ModelForm[Team]):
    """Create or rename a team. `EditMixin` sets the team's company."""

    class Meta:
        model = Team
        fields = ("name",)


class MemberForm(forms.ModelForm[User]):
    """Change a member's role, team and active flag. `EditMixin` limits the team choices."""

    class Meta:
        model = User
        fields = ("role", "team", "is_active")
