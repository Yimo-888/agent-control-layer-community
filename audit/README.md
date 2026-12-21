<a name="english"></a>

# audit

**English** · [简体中文](#zh-cn)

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

---

<a name="zh-cn"></a>

## 审计记录

[English](#english) · **简体中文**

审计记录按公司保存操作人、动作、对象、变更和时间。登录、退出、登录失败及平台人员在后台进行的公司相关操作也会记录。登录失败不记录密码。

- `services.record` 接受本公司用户、平台工作人员或代表系统的 `None`。调用方应在业务变更事务中调用。
- `services.save_change` 先锁定已有行，字段发生变化时才保存并记录。`form_changes` 输出变更前后的值，关联对象使用 ID，排除密码。
- `accounts.views.EditMixin` 和 `accounts.admin.Audited` 分别覆盖产品页面和 Django 后台的保存操作。没有公司归属的平台账号不使用公司审计记录。
- 只有管理员能访问 `/audit/`，仅显示本公司记录，每页 50 条，按时间倒序排列。

### 只追加保护

`AuditEntry` 拒绝更新已有行、删除和批量修改。迁移 `0002` 创建 PostgreSQL 触发器，拒绝对审计表的 UPDATE 和 DELETE，包括原始 SQL。被引用的用户和公司由 `PROTECT` 保护。受限数据库角色不能清空表、删除表或关闭触发器。数据库所有者的凭据必须与应用隔离。

执行 `uv run --env-file .env pytest tests/audit tests/accounts/test_audit_trail.py tests/test_database_role.py`。
