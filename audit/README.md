# 审计记录

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/audit/README.md) · **简体中文**

审计记录按公司保存操作人、动作、对象、变更和时间。登录、退出、登录失败及平台人员在后台进行的公司相关操作也会记录。登录失败不记录密码。

- `services.record` 接受本公司用户、平台工作人员或代表系统的 `None`。调用方应在业务变更事务中调用。
- `services.save_change` 先锁定已有行，字段发生变化时才保存并记录。`form_changes` 输出变更前后的值，关联对象使用 ID，排除密码。
- `accounts.views.EditMixin` 和 `accounts.admin.Audited` 分别覆盖产品页面和 Django 后台的保存操作。没有公司归属的平台账号不使用公司审计记录。
- 只有管理员能访问 `/audit/`，仅显示本公司记录，每页 50 条，按时间倒序排列。

## 只追加保护

`AuditEntry` 拒绝更新已有行、删除和批量修改。迁移 `0002` 创建 PostgreSQL 触发器，拒绝对审计表的 UPDATE 和 DELETE，包括原始 SQL。被引用的用户和公司由 `PROTECT` 保护。受限数据库角色不能清空表、删除表或关闭触发器。数据库所有者的凭据必须与应用隔离。

执行 `uv run --env-file .env pytest tests/audit tests/accounts/test_audit_trail.py tests/test_database_role.py`。
