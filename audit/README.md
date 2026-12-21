# audit

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/audit/README.md)

**Purpose:** The audit log: who did what to which object, and when, per company. Entries can be added but never changed or deleted. It also holds what platform staff change in the Django admin, and every login and logout of a company user (`accounts.services.record_session`). A failed login of a company user is recorded as `login failed` (`accounts.services.record_failed_login`), without an actor and without the password.

**Main parts:**
- `services.record(company=, actor=, action=, target=, changes=)`: adds one entry. `actor` is a user of the company, platform staff (a staff user without a company), or `None` when the system acted. Any other user is refused. Call it in the same transaction as the change it describes.
- `services.save_change(target, field, value, company=, actor=, action=)`: sets one field of a stored object and calls `record`, in one transaction. It locks the row first and does nothing if the value is already set. Pause, resume and limit changes use it.
- `services.form_changes(form)`: turns a valid form into `{field: {"from": old, "to": new}}` for `changes`. Related objects are stored by ID, lists of them as lists of IDs. A password field is always left out.
- `accounts.views.EditMixin`: use it on every add or edit page. It saves the form and calls `record` in one transaction, so a change without an entry cannot happen.
- `models.AuditEntry`: company, actor, action, target (type, ID, label at the time), changes, time.
- `accounts.admin.Audited`: use it on every model in the Django admin. It calls `record` with `form_changes` when staff add or change an object, inside the admin page's transaction. Companies, teams, users and shops use it. Agents are not in the Django admin.
- `views.AuditList`: `/audit/`, newest first, 50 per page, admins only, own company only. An entry by platform staff shows "(platform staff)" after the name.

**Append-only, two layers:**
- Model: `save()` on an existing entry, `delete()`, and queryset `update()`, `bulk_update()` and `delete()` raise `AppendOnlyError`.
- Database: migration `0002` adds a PostgreSQL trigger that refuses every `UPDATE` and `DELETE` on the table, also from raw SQL.
- Companies and users that appear in an entry cannot be deleted (`PROTECT`). Deactivate users instead.
- Database role: `TRUNCATE`, dropping the table, and dropping or disabling the trigger need the table owner's rights. The app's database role does not have them (`tests/test_database_role.py` logs in as that role and tries each). Only the owner role, which runs `migrate`, could do it.

**How to test:** `uv run --env-file .env pytest tests/audit tests/accounts/test_audit_trail.py tests/test_database_role.py`
