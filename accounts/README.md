# accounts

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/accounts/README.md)

**Purpose:** Companies, teams, users and roles, plus login and logout. Every other module scopes its data to a `Company` from here. Failed logins are rate limited. Invites and password reset are backlog items.

**Main parts:**
- `models.py`: `Company`, `Team`, `User` (the custom user model) and `Role` (admin, approver, viewer). A user belongs to one company and at most one team. New users are viewers. `User.save()` refuses a team from another company, and no team or user can move to another company: a user who has a company cannot get another one or lose it (deactivate the user instead), while a user without a company can still be given one. The Django admin shows the refusal as a form error (`models.validate_company_unchanged`, also used by shops). `User.save()` also refuses a change that would leave a company without an active admin; it locks the company row first, so two such changes at once cannot both pass. `update()` and `bulk_update()` are blocked on `User` and `Team`, so every change goes through `save()`. `HasOrderLimit` adds the optional `order_limit` column to `Company`, `Team` and `User`; change it only with `limits.services.set_limit`.
- `services.company_for(user, admin_only=...)`: returns the company whose data the user may open, or `None` to reject. Reading needs a logged-in user with a company; admin-only actions also need the admin role.
- `services.record_session`: writes `logged in` and `logged out` to the audit log of the user's company. It listens to Django's login and logout signals (connected in `apps.py`), so every login path is covered, also the Django admin's. If the entry cannot be written, the login fails. Platform staff have no company, so their logins are not recorded.
- `login_limits.py`: login rate limiting on top of `django-axes` 9.1.0 (pinned, unmodified, MIT). The package applies rule 1 from the `AXES_*` settings: five failed logins for one username from one address lock that pair for 15 minutes. It hooks into Django's authentication, so the product login and the Django admin login are both covered. A locked login is refused before the password is checked and answered with 429.
  - `login_limits.LoginLimitHandler` (set as `AXES_HANDLER`) adds rule 2: twenty failed logins for one username in one hour lock that username from any address, until fewer than twenty are left in the last hour. It also writes each counted failure to the audit log (`services.record_failed_login`: action `login failed`, no actor, never the password).
  - An attempt that a lock refuses is not counted and not recorded, so a lock cannot be extended and the audit log cannot be filled. A successful login resets both counts for that user.
  - `login_limits.client_address` reads the client address with `TRUSTED_PROXIES` (see "Deployment checklist" in [Operations](../docs/operations.md)). `django-axes` has proxy settings of its own, but they need a second package, `django-ipware`, which is not installed.
  - `django-axes` keeps its counts in its own tables (`axes_accessattempt`, `axes_accessfailurelog`). Failures older than one hour are removed. Its own login log and its Django admin pages are switched off.
- `views.CompanyMixin`: use it on every view that shows company data. It calls `company_for`, filters the queryset by company, and is admin-only unless the view sets `admin_only = False`.
- `views.EditMixin`: use it on every add or edit page. It gives a new object the user's company, offers only the company's teams, and saves the form and its audit entry in one transaction. `views.UniqueNameMixin` adds a form message when the name is already used in the company.
- `urls.py`: `/login/`, `/logout/` (Django's built-in views), `/teams/`, `/teams/add/`, `/teams/<id>/`, `/members/`, `/members/<id>/`.
- `apps.grant_app_role`: runs at the end of every `migrate` and lets the app's database role (`POSTGRES_APP_USER`) select, insert, update and delete rows in every table. That role owns nothing and gets no other right, so it cannot drop or truncate a table.
- `admin.py`: Django admin for platform staff. It is the only place that sees all companies; use it to create a company and its first admin. It offers no delete for companies, teams and users (`admin.NoDelete`); deactivate a user instead. Order limits are read-only or hidden there, because a limit changes only through `set_limit`. Every add and change is written to the company's audit log with the staff user as the actor (`admin.Audited`), and so is a password that staff set or remove (`password changed`; the password itself is never stored). A change to a user without a company (platform staff) has no company log to go to; only Django's own admin history has it.

**Who gets what:**

| Visitor | Lists | Add or change |
|---|---|---|
| Logged out | to login page | to login page |
| No company | 403 | 403 |
| Viewer, approver | own company | 403 |
| Admin | own company | own company; another company's object is 404 |

**How to test:** `uv run --env-file .env pytest tests/accounts`. `test_isolation.py` holds the proof that one company cannot read or change another's data.
