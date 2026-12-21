# Shopify 订单接入

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/intake/README.md) · **简体中文**

接收订单 webhook、校验签名，使用 Celery 处理每笔订单。规则引擎决定放行或送审。示例只读取订单，不会向 Shopify 回写，也不会调用模型。

## 处理流程

1. 平台工作人员通过 Django 后台为公司添加 `Shop`，填写唯一的店铺域名，关联同公司的智能体。店铺不能迁往另一家公司。后台变更写入审计记录。
2. `POST /shopify/webhooks/orders/` 使用 `SHOPIFY_APP_SECRET` 验证原始请求体的签名。密钥为空时始终拒绝。签名无效返回 401，已签名但格式错误的订单返回 400，入队后返回 200。
3. `services.read_order` 只读取订单 ID、总金额和币种。客户备注等文本不会入队。无法解析的金额或币种会触发审批。
4. `tasks.handle_order` 调用 `start_run`。同一公司、店铺和订单编号只能创建一个任务。未知店铺只记警告。若智能体已暂停，任务停止并将订单送审。
5. `finish_run` 锁定任务，再次检查智能体状态，调用 `approvals.services.check_order` 并记录最终结果。终态只写入一次。`running` 表示处理中，`allowed` 表示放行，`held` 表示送审，`stopped` 表示暂停导致任务终止。

## 版本告警与限制

- 当收到的版本与 `SHOPIFY_API_VERSION` 不同时记录警告。未固定版本时不发送告警。版本响应头不在签名覆盖范围内。
- `alert_due` 使用 Redis 在 24 小时内按版本去重，并限制所有版本合计最多十次。超过上限的版本仍保留 24 小时标记。
- 只有 `SHOPIFY_VERSION_ALERT_SENDING=1` 才会尝试发送邮件。收件人由 `SHOPIFY_VERSION_ALERT_RECIPIENTS` 指定。默认关闭，启用前需配置邮件服务和发件人。
- `send_version_alert` 遇到发送错误后按 1、2、4 分钟间隔重试。最终失败会清除该版本的去重标记，但仍计入当日总数。
- 若工作进程在开始和结束之间中断，任务会保持运行中。重试可继续处理，当前未自动重试。重复投递只处理首份数据，包括同一订单之后的编辑。

执行 `uv run --env-file .env pytest tests/intake`。测试使用合成的订单数据，`test_worker.py` 会启动真实工作进程并清理其专用队列。
