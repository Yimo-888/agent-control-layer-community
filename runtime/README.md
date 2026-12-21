<a name="english"></a>

# Connect an enterprise agent

**English** · [简体中文](#zh-cn)

Use the existing Django deployment and run migrations before starting the server. Company administrators can open **Agents → Connection**, save a policy, issue a random key once and resume the agent. Rotating or revoking a key takes effect on the next request. Use a separate registration for each trust boundary. The Shopify flow has its own order policies.

Use any HTTP client or the standalone [Python client](../sdk/client.py). The server doesn't import or execute tenant code. In production, terminate TLS at your trusted proxy and keep secrets in the host's credential store. Do not log request headers or bodies at the proxy. Use the restricted database role described in [Operations](../docs/operations.md).

## Policy

```json
{
  "reads": {"catalog": {"item": {"type":"integer","minimum":1,"maximum":99999}}},
  "tickets": true,
  "max_calls": 10,
  "max_tokens": 100000,
  "prices": {"example-model":["1.00","4.00"]}
}
```

This example uses illustrative prices in USD per million input and output tokens. Configure each actual model ID separately. Rates apply when usage arrives. A missing price makes the total unavailable. This estimates ordinary input and output only and excludes provider fees, cache pricing and calls that return no usage.

The read policy supports a flat object of string, integer and boolean fields. All fields are required unless marked `"required":false`. Strings accept `enum` and `maxLength`, integers accept `minimum` and `maximum`. Additional arguments are rejected.

## Wire protocol

Send `Authorization: Bearer <agent key>` and `Content-Type: application/json` to `/api/v1/runs/<uuid>/`. Generate and persist a random UUID per logical task. Each body is at most 32 KiB. Labels contain 1–80 ASCII letters, digits, underscores, periods or hyphens. Use non-sensitive labels, never paste a prompt, token or error body into a label.

- PUT once with `{"goal":"catalog_lookup","environment":"prod","version":"v1"}`. Retry with identical context after transport failures.
- GET returns status, agent ID, last accepted event key, pending review, feedback by event key, usage, estimated USD and remaining budgets. A checkpoint key is a cursor. The caller persists private model and tool state locally.
- POST one event per step, in execution order. Serialize requests for each trace. Retry a lost response with exactly the same key and payload, including timing. The server stores a keyed fingerprint. A reused key with different data returns 409. A read permit can be replayed only while current and still permitted.

| Action | POST body |
|---|---|
| Before calling the provider | `{"kind":"decision","key":"m1","code":"request_model"}` |
| Report provider usage once | `{"kind":"usage","key":"u1","model":"example-model","inputs":84,"outputs":9,"ms":420}` |
| Before an external read | `{"kind":"read","key":"t1","tool":"catalog","arguments":{"item":9}}` |
| After an authorized read | `{"kind":"result","key":"r1","tool":"catalog","code":"ok","ms":18,"attempts":1}` |
| Request a human decision on failure | `{"kind":"blocked","key":"b1","code":"http_403","tool":"catalog"}` |
| Request an internal incident ticket | `{"kind":"create_ticket","key":"w1","category":"access","reference":"70155f6b-deea-4235-8079-b8990c02bbea"}` |
| Finish | `{"kind":"finish","key":"end","code":"ok"}` |

For a read, require HTTP 200, status `running` and decision `allow` together. Denials also return HTTP 200 with a reason. Never execute on an exception. Only dispatch pre-registered read functions. A 401 means invalid key, 403 means paused, 404 means the trace is unknown to this agent and 409 indicates conflicting state. Keep real write credentials outside the agent. The platform's only write tool creates an internal ticket after human approval. Its business UUID must come from the host and stay stable across runs. The database makes it unique per agent. No generic SQL, arbitrary URL, company database write or Shopify mutation is exposed.

On `waiting`, stop and poll GET. Administrators review the exact pending step in **Runs → Needs review**. For `retry`, obtain a fresh authorization with a new event key. For `alternate`, exclude the failed path and plan another permitted read. On `stop`, terminate. Notes are shared with that agent and retained in its company's audit trail. Omit credentials and confidential data. Ticket approval and creation are one transaction. A finished task is final.

## Enforcement and storage

The platform enforces its own data boundaries. It cannot independently verify claims made by a customer's process. Place the authorization call inside the trusted dispatcher, deny direct network or database access from the model, and keep external credentials in that dispatcher. A pause prevents the next request. It cannot cancel a remote request already in flight. Provider usage can exceed a remaining budget in the last call because input counts arrive after completion.

PostgreSQL holds the run, policy, tickets and append-only events. Raw read arguments reach the policy service for validation. They are discarded before audit logging. Only validated field names, decision codes and a keyed fingerprint are retained. Redis caches timeline presentation for 60 seconds. Authorization, checkpoint state, operator notes and idempotency use PostgreSQL. Protect local checkpoint storage and scope its retention to the task.

## Review and checks

Start with `schema.py`, then `api.py`, `services.exchange`, `_apply`, `respond`, `models.py`, `views.py` and `templates/runtime/`. The two migrations create the new state and index the existing audit trail.

See [the example agent](../examples/agent.py). The Python client retries transient transport errors and HTTP 408, 429, 500, 502, 503 and 504 up to two times with the original request. It never follows redirects. A tool needs its own safe retry policy. Treat an ambiguous write outcome as pending until the destination confirms its business reference.

Run the [local checks](../CONTRIBUTING.md). The integration test in [test_connector.py](../tests/test_connector.py) starts the agent in a second process after a human review and checks the resulting reads and token totals.

---

<a name="zh-cn"></a>

## 接入企业智能体

[English](#english) · **简体中文**

部署 Django 并执行迁移后，公司管理员可打开“智能体 → 连接设置”，保存策略、生成一次性显示的密钥，再恢复智能体运行。密钥更换或吊销后，从下一次请求起生效。不同信任边界应分别注册。Shopify 订单使用独立的订单策略。

可使用任意 HTTP 客户端或[标准库 Python 客户端](../sdk/client.py)。平台不执行租户代码。生产环境应使用可信代理和 TLS，密钥保存在主机的凭据管理器中，代理不应记录请求头或正文。数据库权限见[部署指南](../docs/operations.md#zh-cn)。

### 读取策略

请使用上方的 [JSON 策略示例](#policy)。

`prices` 中为每个模型分别填写每百万输入和输出 token 的美元单价。费用按上报时的价格估算。缺少单价时总费用不可用。估算不含额外服务费、缓存计价或未上报的调用。

工具参数为扁平对象，支持字符串、整数和布尔值。默认必填，设置 `"required":false` 可改为可选。字符串支持 `enum` 和 `maxLength`，整数支持 `minimum` 和 `maximum`，多余字段会被拒绝。

### HTTP 接口

为每个逻辑任务生成并持久化一个随机 UUID。向 `/api/v1/runs/<uuid>/` 发送 `Authorization: Bearer <agent key>` 及 `Content-Type: application/json`。单个请求体上限 32 KiB。标签长度 1 至 80，只使用 ASCII 字母、数字、下划线、句点和连字符。不要把提示词、密钥或错误正文放入标签。

- PUT 创建任务，示例为 `{"goal":"catalog_lookup","environment":"prod","version":"v1"}`。传输失败后重试须使用相同上下文。
- GET 返回状态、智能体 ID、最后接收的事件键、待处理事项、按事件键索引的人工反馈、用量、估算费用和剩余预算。检查点是进度游标，模型和工具的私有状态由调用方保存。
- POST 按执行顺序逐个上报事件。同一条追踪记录应串行发送。响应丢失时重发相同的事件键及完整载荷，包括耗时。服务端保存带密钥的指纹。键相同但内容不同会返回 409。读取许可仅在仍为当前步骤且策略仍允许时可重放。

| 操作 | POST 请求体 |
| --- | --- |
| 调用模型前 | `{"kind":"decision","key":"m1","code":"request_model"}` |
| 上报一次模型用量 | `{"kind":"usage","key":"u1","model":"example-model","inputs":84,"outputs":9,"ms":420}` |
| 请求读取权限 | `{"kind":"read","key":"t1","tool":"catalog","arguments":{"item":9}}` |
| 记录读取结果 | `{"kind":"result","key":"r1","tool":"catalog","code":"ok","ms":18,"attempts":1}` |
| 请求人工处理 | `{"kind":"blocked","key":"b1","code":"http_403","tool":"catalog"}` |
| 申请内部工单 | `{"kind":"create_ticket","key":"w1","category":"access","reference":"70155f6b-deea-4235-8079-b8990c02bbea"}` |
| 结束任务 | `{"kind":"finish","key":"end","code":"ok"}` |

只有同时满足 HTTP 200、状态 `running` 和决策 `allow` 才能执行读取。策略拒绝也可能返回 HTTP 200 并附带原因。遇到异常时停止执行。401 表示密钥无效，403 表示已暂停，404 表示当前智能体无此任务，409 表示状态冲突。

可信入口只应分发已注册的读取工具。智能体不持有业务写入凭据。运行时唯一支持的写操作是人工批准后创建内部工单。业务 UUID 由宿主提供，同一事项跨任务复用，数据库保证每个智能体内唯一。接口不提供任意 SQL、任意网址访问、直接业务库写入或 Shopify 修改能力。

### 人工处理与恢复

收到 `waiting` 时暂停并轮询 GET，管理员在“任务 → 待人工处理”中核实对应步骤。

| 选择 | 连接器行为 |
| --- | --- |
| `retry` | 修复后以新事件键重新授权 |
| `alternate` | 排除失败路径，选择另一条获准路径并重新授权 |
| `stop` | 终止当前任务 |
| `approve` | 批准内部工单，审批和创建在同一个事务中完成 |

备注会返回给该智能体，并进入本公司审计记录，请勿包含机密信息。终态任务无法重新开启。客户端对传输超时、连接中断及 HTTP 408、429、500、502、503、504 最多额外重试两次，不跟随重定向。外部工具应独立定义安全重试策略。若写操作结果未知，请先到目标系统核对业务编号。

### 存储与执行边界

平台只能处理连接器上报的事件。将授权检查放在可信工具入口，限制模型直接访问网络及数据库。暂停无法撤回已经发出的请求。模型用量在调用完成后才上报，最后一次调用可能超过剩余预算。

PostgreSQL 保存任务、策略、工单和只追加事件。原始读取参数在校验后丢弃，审计记录保留必要的字段名、决策码和指纹。Redis 缓存用于展示的时间线 60 秒。授权、检查点、人工备注和幂等判断均以数据库为准。请限制本地检查点的访问权限及保留时间。

可从[示例智能体](../examples/agent.py)和[跨进程恢复测试](../tests/test_connector.py)开始审查，然后阅读[代码审查指南](../docs/review.md#zh-cn)。
