# 公司、团队与成员

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/accounts/README.md) · **简体中文**

`Company` 是租户边界。`Team` 属于一家公司，每名普通用户属于一家公司，最多加入一个团队。`Role` 定义管理员、审批人和查看者。新用户默认为查看者。邀请和重置密码仍在规划中。

| 身份 | 列表权限 | 新增与修改 |
| --- | --- | --- |
| 未登录 | 跳转到登录页 | 跳转到登录页 |
| 无所属公司的用户 | 403 | 403 |
| 查看者、审批人 | 仅本公司 | 403 |
| 管理员 | 仅本公司 | 仅本公司，其他公司对象返回 404 |

- `models.py` 在保存时检查所属公司和团队，禁止跨公司迁移。变更最后一名管理员时会锁定公司记录，确保至少保留一名启用的管理员。`NoBulkUpdate` 禁止批量绕过检查。修改订单限额须调用 `limits.services.set_limit`。
- `services.company_for` 按角色决定是否能访问公司。`CompanyMixin` 限制查询范围。`EditMixin` 在同一事务内保存表单及审计记录，`UniqueNameMixin` 处理重名冲突。
- `services.record_session` 记录公司用户登录和退出。审计失败会阻止登录。`record_failed_login` 记录失败登录，不保存密码。
- 同一用户名和地址连续失败五次后锁定 15 分钟。任意地址对同一用户名一小时内失败二十次后，所有地址都暂时无法登录。已被锁定的请求不会延长锁定，成功登录会重置计数。代理配置详见[运维指南](../docs/operations.md)。
- 在 `/login/`、`/teams/`、`/members/` 管理登录、团队及成员。平台人员可在 Django 后台创建公司和第一位管理员。后台禁止删除公司、团队及用户，修改密码时只记录操作。无所属公司的平台账号使用 Django 自身的后台记录。
- `apps.grant_app_role` 在迁移后为受限角色授予表数据操作权限。详见[审计模块](../audit/README.md)。

执行 `uv run --env-file .env pytest tests/accounts`，重点阅读 `test_isolation.py`。
