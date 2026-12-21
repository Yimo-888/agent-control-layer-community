# 订单限额

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/limits/README.md) · **简体中文**

限额以美元计价。`Company`、`Team`、`Agent`、`User` 均通过 `order_limit` 保存可选限额。个人限额只决定审批人能批准多大的订单。

- `services.limit_for` 按智能体、团队、公司的顺序返回第一个已设置的限额及来源。未设置时返回 `(None, None)`。调用方应预加载团队和公司。
- `services.decide` 从数据库读取最新限额。有效的美元订单在金额小于或等于限额时允许通过。金额无效、币种不符、没有限额或超额时送审。是否暂停由 `agents.services.runnable_agent` 检查。
- `services.set_limit` 是唯一修改入口。只有本公司管理员可以使用。限额必须为正数，最多两位小数。空值移除限额。修改和审计写入在同一事务完成。
- `forms.LimitForm` 提供层级和金额字段。“应用限额”保存金额，“恢复继承”清除该层级的限额。切换层级时，输入框不会自动改成新层级的金额。
- `/agents/<id>/limits/` 显示公司、团队、智能体和启用的审批人的限额，当前生效值及来源，以及本公司最近十次限额变更。非管理员返回 403，其他公司的智能体返回 404。

执行 `uv run --env-file .env pytest tests/limits`。
