# 订单审批

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/approvals/README.md) · **简体中文**

规则引擎无法直接放行的订单会进入待审批列表。管理员或审批人只能做出一次最终决定。系统记录审批结果，不会向 Shopify 写入数据。

- `models.Approval` 保存公司、智能体、订单编号、金额、币种、原因、状态和时间。每次保存都检查公司归属，并禁用批量更新。
- `services.check_order` 调用规则引擎，允许时返回 `None`。超额、未设限额、币种错误或金额无效时调用 `hold_order`，在同一事务内创建记录并写审计。无法解析的金额会置空。暂停智能体的订单也会进入审批。
- `services.may_decide` 允许本公司管理员审批任意金额。审批人可以拒绝任意订单，只能批准个人限额以内的美元订单。无个人限额或金额无法读取时不能批准。审批人的权限不采用智能体、团队或公司的放行限额。
- `services.resolve` 加锁后确认订单仍待审批，再写入决定和审计记录。重复提交返回 409，无权审批返回 403。
- `/approvals/` 只向管理员和审批人开放，按等待时间从早到晚分页，每页 50 条。仅有权限时显示批准按钮。订单编号为纯文本。

执行 `uv run --env-file .env pytest tests/approvals`。
