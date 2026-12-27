# Connect an enterprise agent

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/runtime/README.md)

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

## Python example

Use the policy above. Set `CONTROL_URL` to the service origin and `CONTROL_TOKEN` to the agent key on the trusted host. Generate a UUID for each new task and save it as `TRACE_ID` before the first request. Reuse it when resuming the task.

```python
import os
from uuid import UUID

from sdk.client import Control

# Persist TRACE_ID once per task in your own job store.
control = Control(
    os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], UUID(os.environ["TRACE_ID"])
)
state = control.start("catalog_lookup", "v1", "dev")
if state["status"] == "running" and not state["checkpoint"]:
    if control.authorize("read_1", "catalog", {"item": 42}):
        print("Authorized to read catalog item 42")
```

This example checks permission before the first read. The [restartable agent](../examples/agent.py) shows how to report a blocked step, retrieve feedback and request a fresh authorization.

## Financial Research Agent

Use a Financial Research Agent checkout that includes `finagent.managed` and `evals.connector_demo`. The managed CLI sends events to Community. The agent's regular CLI and evidence web app run independently.

To test the connection without a provider account, prepare the [local test services](../CONTRIBUTING.md#local-checks) and run this command from the Community checkout. Use an absolute path to a trusted checkout with its dependencies installed. Set `FINAGENT_PYTHON` if the agent's interpreter is outside `venv/bin/python`.

```sh
FINAGENT_ROOT=/path/to/financial-research-agent \
  uv run --locked --env-file .env pytest --no-cov -q tests/test_financial_bridge.py
```

The [integration test](../tests/test_financial_bridge.py) imports the exported tool policy and runs the connector in separate processes against a temporary Django server. It simulates the model and an SEC access failure. It checks switching sources, stopping, retrying after a tool is removed from the policy, and resuming without duplicate usage. These tests skip when `FINAGENT_ROOT` is unset.

For a live run, start the [local service](../docs/operations.md#create-your-first-company) on `127.0.0.1:8001` if the agent's UI uses port 8000. In the financial checkout, run `venv/bin/python -m finagent.managed --policy`. Save the JSON under **Agents → Connection** for a dedicated registration, issue a key and resume the agent. Set `CONTROL_URL=http://127.0.0.1:8001`, `CONTROL_TOKEN` and `CONTROL_ENV=local` in the agent's private `.env`. If a proxy is configured, include `127.0.0.1,localhost,::1` in `NO_PROXY`. Keep the agent's provider and SEC settings on the agent host.

```sh
# Run in the financial checkout. This uses the configured model and may incur charges.
venv/bin/python -m finagent.managed --ticker AAPL "What was Apple's FY2023 revenue?"
```

Search **Runs** for the printed trace ID. After reviewing a blocked step, use `venv/bin/python -m finagent.managed --resume TRACE_ID` from the same directory. Keep the private checkpoint directory available across restarts.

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
