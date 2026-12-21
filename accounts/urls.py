"""Routes for login, logout, teams and members."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from accounts import views

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("teams/", views.TeamList.as_view(), name="team-list"),
    path("teams/add/", views.TeamCreate.as_view(), name="team-add"),
    path("teams/<int:pk>/", views.TeamUpdate.as_view(), name="team-edit"),
    path("members/", views.MemberList.as_view(), name="member-list"),
    path("members/<int:pk>/", views.MemberUpdate.as_view(), name="member-edit"),
]
