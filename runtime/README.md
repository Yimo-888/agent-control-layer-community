# Connect an enterprise agent

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/runtime/README.md)

Use the existing Django deployment and run migrations before starting the server. Company administrators can open **Agents → Connection**, save a policy, issue a random key once and resume the agent. Rotating or revoking a key takes effect on the next request. Use a separate registration for each trust boundary. The Shopify flow has its own order policies.

Use any HTTP client or the standalone [Python client](../sdk/client.py). The server doesn't import or execute tenant code. In production, terminate TLS at your trusted proxy and keep secrets in the host's credential store. Do not log request headers or bodies at the proxy. Use the restricted database role described in [Operations](../docs/operations.md).

## Dashboard

Company admins land on **Dashboard** (`/dashboard/`) after login unless they followed a link to another page. The oldest requests for a decision appear first. **Review** opens the run where you can respond. The dashboard updates every 15 seconds. You can pause updates, and the review form never refreshes automatically.

All times are UTC. Running and waiting counts are current. The failure card counts runs that failed or stopped in the past seven days. Each agent's seven-day count uses start times. Its success rate divides successes by finished runs in that group, including failures and stops. A dash means none have finished. The ten latest runs are ordered by last activity. **No recent update** marks a running task with no update for at least 30 minutes.

The monthly cost sums priced usage events by call time, even for runs that started earlier. When any calls are unpriced, the dashboard shows their count alongside any known subtotal. Open a run for its exact recorded cost.

## Policy

```json
{
  "reads": {"catalog": {"item": {"type":"integer","minimum":1,"maximum":99999}}},
  "tickets": true,
  "max_calls": 10,
  "max_tokens": 100000
}
```

The read policy supports a flat object of string, integer and boolean fields. All fields are required unless marked `"required":false`. Strings accept `enum` and `maxLength`, integers accept `minimum` and `maximum`. Additional arguments are rejected.

## Model prices

Company admins manage USD rates per million tokens at **Model prices** (`/model-prices/`). Use the exact provider and model identifiers, including any model prefix in the catalog. A company price overrides the entire shared entry. Its start is inclusive and its end is exclusive, in UTC. Leave the start blank for now or the end blank for an open-ended price. Adding a new version closes the previous company version. Leave an unknown rate blank. Enter zero only for a category you know is free.

On upgrade, run Django migrations as the schema owner. Migration `0002` enables PostgreSQL's bundled `btree_gist` extension to prevent overlapping versions. Migration `0003` copies existing policy prices without guessing a provider. It counts earlier unpriced calls from the audit log and preserves prior totals. Old calls stay in the original audit log. New calls also have a `UsageEvent` with the selected price ID, amount and status. The server never recalculates historical charges when prices change.

Set **Agents → Connection → Default provider** for an agent that omits the provider. If both the call and the setting omit it, only migrated rates apply. The reserved label `@legacy` identifies a company rate. Where agents had conflicting rates, `@legacy/<agent ID>` preserves each agent's rate. **Model prices** shows each agent's name and ID and lets an admin choose one rate for future provider-less calls in that company. A configured provider with no matching price leaves the call unpriced. Saving a policy preserves the agent's original prices, even if an older exporter sends an empty `prices` object. Manage new rates under **Model prices**.

### Context and cache rates

Legacy pricing applies only to reports containing `kind`, `key`, `model`, `inputs`, `outputs`, `ms` and optionally `provider`. Reports with any additional usage field require a complete input breakdown for pricing, even on flat rates. A price with a context tier or any duration-specific write rate always leaves legacy reports **unpriced**, including below the threshold and after free confirmation. The event still records the matched price ID and counts toward usage. Flat prices retain the previous behavior. See the [catalog review](../docs/pricing-coverage.md) for the distinction between imported rates and priced calls.

For a tiered company override, enter the base rates and expand **Long context rates**. Entering any long rate enables the provider's threshold. Leave this section empty for flat-rate models. The calculator selects one set of rates per request. It never uses a short rate to fill a missing long rate.

| Provider | Input counted for the threshold | When long rates apply |
|---|---|---|
| [OpenAI](https://developers.openai.com/api/docs/pricing) | All input, including cached input | Above 272,000 tokens, for all input and output |
| [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing) | Uncached input, cache hits and both write durations | Above 100,000 tokens on Haiku 5.5, for all input and output |

Output never contributes to the threshold. Each token belongs to one category. Writes with unknown duration are unpriced. Migration `0004` preserves the original `cache_write_price` as unspecified. Each version has a base `cache_write_prices` map and a `long_cache_write_prices` map. Each key is a duration and each value is an exact decimal string in USD per million. Direct Anthropic rates use `5m` and `1h`. Direct OpenAI rates use `30m` and `12h`. A generic write price alone never establishes a lifetime.

To support a new lifetime, register its canonical label in `runtime.costs.WRITE_DURATIONS` and its reviewed provider key in the importer's `WRITE_FIELDS`. The form, version comparison, calculator and audit use the same two maps. Adding a minute or hour duration requires no new columns.

<a id="planned-part-b-usage-reports"></a>

### Detailed usage reports

POST one `usage` event per completed call to the [run endpoint](#wire-protocol). Keep `kind`, `key` and `ms`. Supply at least one model identifier. All new fields are optional. For example, a report can include two cache lifetimes in the same request.

```json
{
  "kind": "usage", "key": "u1", "ms": 420,
  "provider": "openai", "provider_request_id": "req_example",
  "request_model": "example", "response_model": "example-2026-12-01",
  "service_tier": "default", "occurred_at": "2026-12-31T12:00:00Z",
  "uncached_input": 100, "cache_read": 40,
  "cache_write_tokens": {"30m": 20, "12h": 10}, "output": 9,
  "reported_cost_usd": "0.005"
}
```

- The server selects `response_model`, then `request_model` if absent, then the legacy `model`. An unmatched response model stays unpriced. The selected identifier is preserved even when a dated alias supplies the price.
- Report disjoint, nonnegative integer counts. The example adds 170 inputs and 9 outputs to the run. Include cached reads and writes once each. Include reasoning tokens already counted in output only once. Use zero for a known empty category and `{}` for no writes. The map accepts `5m`, `30m`, `1h`, `12h` and `unknown`. Put writes without a known duration under `unknown`.
- A positive unknown write count, an incomplete breakdown or a missing rate for a used category leaves the event **unpriced** with a null cost. Known tokens and the call still count against budgets. With incomplete details, send a known total as `inputs` so the entire input counts toward the limit. The server counts this total once and leaves the cost null. The old `inputs` and `outputs` can also accompany a complete breakdown. Totals must agree with complete counts and cover all known counts. Contradictions, unsupported keys and invalid values return 400.
- A reported `service_tier` overrides the agent setting. OpenAI `default` means `standard`. Detailed usage requires standard service. Any other reported tier is unpriced. For compatibility, legacy aggregate reports without a reported tier can still use unrestricted flat prices when the agent setting is unknown.
- Use an ISO 8601 timestamp with a UTC offset for `occurred_at`. The server accepts times from 24 hours before receipt through 5 minutes after receipt, inclusive. Outside that window it records server time and sets `occurred_at_adjusted` to true in the event, audit and reply. An omitted timestamp uses server time without a flag. The final timestamp selects both the price version and alias.
- Agent keys always produce `usage_source=self_reported`. The optional `reported_cost_usd` is a nonnegative decimal with up to 12 fractional digits. The server saves it as `unverified_cost_usd`. Only the server calculation contributes to `usd` and `known_usd`. Never send secrets, prompts or response bodies. The server rejects extra fields, including a client-supplied source or `usd`.
- With `provider_request_id`, PostgreSQL enforces uniqueness across the company and effective provider, including concurrent submissions. An identical report in the same run returns `replayed: true` even with a fresh event key. The original checkpoint, cost and audit entry stay intact. Changing any other reported data or using that ID in another run under the same company and provider returns 409 without a charge. Without an ID the existing per-run event key applies.

#### OpenAI cache details

[OpenAI's prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching) defines `30m` (default) and `12h` as minimum cache lifetimes. An entry can last longer. Individual breakpoints may override the request's `prompt_cache_options.ttl`. The older `prompt_cache_retention` setting describes a different policy.

For supported Responses API models, read `usage.input_tokens_details.cache_write_tokens_details.ttl_30m_tokens` and `ttl_12h_tokens`. Check that their sum equals `usage.input_tokens_details.cache_write_tokens`. Subtract billed reads and total writes once from `usage.input_tokens` to get uncached input. Charge each write at its own rate. If the split is absent or inconsistent, keep the event unpriced and preserve the known total. Never infer the split from a request default, elapsed time or a model name.

### Dated model aliases

Operators can add a shared mapping after importing its target. For example, to map a local identifier to an existing OpenAI price for January 2027, run

```sh
python manage.py add_model_alias openai local-mini gpt-5.4-mini --start 2027-01-01T00:00:00Z --end 2027-02-01T00:00:00Z
```

Omit `--start` for now or `--end` for no expiry. Dates require a UTC offset. A new mapping closes the active one at its start. PostgreSQL rejects overlapping versions, self-references, chains, loops and gaps in the target's shared price history during the mapping. A failed change preserves the previous mapping.

Lookup tries the exact model first, then a single active alias for the same provider. For either name, the company price wins over the shared price. An exact price with a missing rate still wins. The original identifier stays on the event and audit entry. No date stripping, prefix removal or approximate matching occurs.

### Rollback

Back up the database before upgrading.

Migration `0005` adds nullable usage counts, metadata and the conditional request ID constraint. Earlier charges and audit entries are unchanged. Reversing to `0004` stops before dropping any recorded details, including the server-assigned source on new legacy-format reports. Use a forward fix or restore a pre-upgrade backup if the guard fires.

Reversing `0004` to `0003` stops before dropping any data if **any** alias, tiered price or duration-specific rate exists, including expired versions and zero rates. Use a forward fix or restore a pre-upgrade backup. With only Phase 1 data, reversal removes the empty additions and preserves existing records.

Reversing `0003` with `python manage.py migrate runtime 0002` keeps prices, charges and unpriced counts. Reapplying it preserves existing price versions and conflict resolutions.

Reversing `0002` with `python manage.py migrate runtime 0001` stops if **any** `UsageEvent` exists, including unpriced events. Recovery then requires restoring a pre-upgrade backup or applying a forward fix. A restore loses changes since the backup. With no events, reversal removes the price and usage tables, free confirmations, unpriced counts, default providers and service tiers. Original policy prices, run totals, audit entries and `btree_gist` remain.

### Import the shared catalog

Use a reviewed local copy of [LiteLLM's JSON](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json). Preview it first.

```sh
uv run --locked --env-file .env python manage.py import_model_prices /path/to/model_prices_and_context_window.json --dry-run
uv run --locked --env-file .env python manage.py import_model_prices /path/to/model_prices_and_context_window.json
```

The command uses `litellm_provider` and the exact JSON key. It converts per-token prices to USD per million using decimals. Rates must fit six integer and six fractional digits per million. The importer recognizes the two context rules above and duration-specific writes from both providers. It skips unsupported pricing fields, conflicting nested copies, incomplete tiers and entries without token rates. It prints the reason and leaves the previous version in place for skipped or absent entries. Changes to rates or pricing scope create a shared version at import time. Repeating the same import leaves existing versions and company overrides intact.

When only known optional charges are omitted, **Model prices** labels the result **standard tier, token cost only**. Expand the label to see the ignored field names. **Agents → Connection → Service tier** defaults to **Unknown** for new and existing agents. These rates require standard service, either reported on the call or configured by an admin when the call omits its tier. Use Standard only if the agent uses standard service. Optional fees are excluded. This includes batch, flex, priority, fast mode, regional processing, FedRAMP and search. For OpenAI models with paired write rates the importer also separates [Ultrafast and background discounts](https://developers.openai.com/api/docs/pricing.md) and [Decisions API rates](https://developers.openai.com/api/docs/guides/decisions). Only scheduled changes confined to recognized Ultrafast rates may be excluded. Unknown fields or scheduled changes to base prices cause a skip.

If all supplied token rates are zero, calls stay unpriced until an admin verifies that the model is free and selects **Confirm free for this company**. Confirmation covers future calls for that company and price version only. The service tier requirement still applies. Earlier events keep their original status.

The server cannot infer cache usage, provider fees or calls the connector never reports. The [offline comparison CLI](../evals/README.md) uses the same decimal arithmetic with its supplied flat rates.

## Python example

Use the policy above. Set `CONTROL_URL` to the service origin and `CONTROL_TOKEN` to the agent key on the trusted host. Generate a UUID for each new task and save it as `TRACE_ID` before the first request. Reuse it when resuming the task.

```python
import os
from uuid import UUID

from sdk.client import Control

# Persist TRACE_ID once per task in your own job store.
trace_id = UUID(os.environ["TRACE_ID"])
control = Control(os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], trace_id)
state = control.start("catalog_lookup", "v1", "dev")
if state["status"] == "running" and not state["checkpoint"]:
    if control.authorize("read_1", "catalog", {"item": 42}):
        print("Authorized to read catalog item 42")
```

This example checks permission before the first read. The [restartable agent](../examples/agent.py) shows how to report a blocked step, retrieve feedback and request a fresh authorization.

### Python usage helpers

Use [`sdk.usage`](../sdk/usage.py) with provider SDK objects or dictionaries. Each helper returns a complete [usage event](#detailed-usage-reports) for `Control.event(**report)`. It only reads identifiers, timing, tier and usage counters. Keep prompts, generated content, headers and provider credentials out of the event and its identifiers.

| API and official fields | Finished response helper | Stream collector |
|---|---|---|
| [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/retrieve/) | `openai_responses` | `OpenAIResponsesStream` |
| [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/retrieve) | `openai_chat_completions` | `OpenAIChatStream` |
| [Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create) | `anthropic_messages` | `AnthropicMessagesStream` |

Pass the original request model and measured latency in whole milliseconds. The helper takes `provider_request_id` from the response body’s `id`, `response_model` from `model`, and the reported tier from OpenAI’s `service_tier` or Anthropic’s `usage.service_tier`. Pass a timezone-aware `datetime` as `occurred_at` to use your recorded call time. Otherwise the helper uses OpenAI’s `created_at` (Responses) or `created` (Chat), falling back to the current UTC time when building the event, including for Anthropic.

For example, given a finished Responses object named `response` and the `control` client above, **save the JSON before sending it**. Use the same trace and saved event on retry. Keep a distinct event key and private storage location per call.

```python
import json
from pathlib import Path
from sdk.usage import openai_responses

report = openai_responses(response, key="u1", request_model=requested_model, ms=elapsed_ms)
path = Path(f"{trace_id}-u1.json")
with path.open("x", encoding="utf-8") as saved:
    json.dump(report, saved, allow_nan=False)

# On retry, load the existing file and repeat only this step.
result = control.event(**json.loads(path.read_text(encoding="utf-8")))
```

For streaming, create one collector per request. Feed the raw provider events in order while your application processes the stream. Call `finish` after normal iteration and persist its result as above. A stream interrupted before its terminal event returns `None`. Each collector returns at most one report.

```python
from sdk.usage import AnthropicMessagesStream

collector = AnthropicMessagesStream()
for event in stream:
    collector.feed(event)
report = collector.finish(key="u2", request_model=requested_model, ms=elapsed_ms)
```

- [Responses streaming](https://developers.openai.com/api/reference/resources/responses/streaming-events) uses the first terminal response. With usage, `response.completed`, `response.incomplete` and `response.failed` all produce a normal report. Without usage, `response.incomplete` produces a metadata-only report so the call stays unpriced. A failed or completed response without usage returns `None`.
- [Chat streaming](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/) requires `stream_options={"include_usage": True}`. Its final usage chunk has empty `choices`.
- [Anthropic streaming](https://platform.claude.com/docs/en/build-with-claude/streaming) uses input and cache details from `message_start.message.usage`, updates them when reported, and takes cumulative output from the final `message_delta.usage`. Completion requires `message_stop`.
- The OpenAI helpers subtract `cached_tokens` and `cache_write_tokens` once from `input_tokens` (Responses) or `prompt_tokens` (Chat), using the corresponding `*_tokens_details`. See [OpenAI cache details](#openai-cache-details) for the Responses split. Only [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/retrieve) defaults omitted `cached_tokens` and `cache_write_tokens` to zero inside a supplied `prompt_tokens_details` object. If the entire object is missing, the breakdown remains unknown. Both OpenAI helpers preserve a valid total as `inputs` when the breakdown is incomplete, including writes with unknown duration. Chat exposes a write total without a documented duration split. Use `output_tokens` or `completion_tokens` as reported. [Reasoning tokens](https://developers.openai.com/api/docs/guides/reasoning) are already included.
- For Anthropic, [fast mode](https://platform.claude.com/docs/en/build-with-claude/fast-mode) reports `usage.speed` as `fast` or `standard`. [Inference geography](https://platform.claude.com/docs/en/manage-claude/data-residency) reports `usage.inference_geo` as `us` or `global`. A `fast` or `us` value on a message or stream sets `service_tier` to that value and leaves the call unpriced. If both occur, `fast` takes precedence.
- [Anthropic cache accounting](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) reports uncached `input_tokens` separately from `cache_read_input_tokens` and `cache_creation_input_tokens`. The split comes from `cache_creation.ephemeral_5m_input_tokens` and `cache_creation.ephemeral_1h_input_tokens`. The helper takes `output_tokens` directly.
- Missing or contradictory counts stay absent. An explicit zero write total permits an empty map. A positive total with an absent, partial or inconsistent split goes entirely under `unknown`. A finished response with no usage produces a metadata-only event. The server records incomplete reports as unpriced.

## Connect your own agent

Allow about 10 minutes. You need [uv](https://docs.astral.sh/uv/), Docker with Compose and Python 3.11+ for the agent. This test uses a local lookup and a fake OpenAI Responses result. It needs no provider key or paid call.

1. **Start the demo.** From a clean Community checkout, run `sh scripts/demo.sh`. Leave it running. Open [Runs](http://127.0.0.1:8000/runs/) and sign in with the username and password printed in the terminal. Use this server for your own agent and leave **Catalog agent** waiting.

2. **Add an agent.** Choose **Agents → Add agent**, name it `My agent` and click **Save**. Open **Connection** on its row. Paste this policy into the text box above **Save policy**, replacing the existing JSON.

   ```json
   {"reads":{"lookup":{"item":{"type":"integer","minimum":1}}}}
   ```

   Click **Save policy**, then **Issue key**. Copy the key before leaving the page. It appears only once. Return to **Agents** and click **Resume** on the same row to activate the agent.

3. **Copy the SDK.** In a second terminal at the Community root, run these commands. Use an empty project for this test. In an existing project, put `sdk/` beside your agent's entry point. Paste the agent key at the hidden prompt.

   ```sh
   mkdir ../my-agent
   cp -R sdk ../my-agent/
   cd ../my-agent
   export CONTROL_URL=http://127.0.0.1:8000
   export CONTROL_TOKEN="$(python3 -c 'from getpass import getpass; print(getpass("Agent key: "))')"
   export TRACE_ID="$(python3 -c 'from uuid import uuid4; print(uuid4())')"
   ```

4. **Run one task.** Save this as `agent.py` next to `sdk/` and run `python3 agent.py` in the same terminal. The agent checks permission before reading. The lookup value stays local.

   ```python
   import os
   from uuid import UUID, uuid4

   from sdk.client import Control
   from sdk.usage import openai_responses

   trace = UUID(os.environ["TRACE_ID"])
   control = Control(os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], trace)
   state = control.start("check_stock", "v1", "demo")
   if state["status"] != "running" or state["checkpoint"]:
       raise SystemExit("Use a fresh TRACE_ID for this example")

   inventory = {42: "in stock"}
   args = {"item": 42}
   if not control.authorize("read1", "lookup", args):
       raise SystemExit("Read denied")
   print(inventory[args["item"]])  # Local lookup
   control.event("result1", "result", tool="lookup", code="ok")
   if control.event("plan1", "decision", code="request_model")["status"] != "running":
       raise SystemExit("Run stopped")

   response = {
       "id": f"resp_{uuid4().hex}",
       "model": "demo-model",
       "usage": {
           "input_tokens": 100,
           "output_tokens": 25,
           "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
       },
   }
   report = openai_responses(response, key="usage1", request_model="demo-model", ms=80)
   usage = control.event(**report)
   if usage["status"] != "running":
       raise SystemExit("Run stopped")
   done = control.event("done", "finish", code="ok")
   print(trace, done["status"], usage["pricing_status"])
   ```

5. **Check the timeline.** In **Runs**, search for the printed trace ID and open **My agent · check_stock**. Look for an allowed read, a successful result, one model call (100 in / 25 out) and a successful finish. Expect **Cost unavailable** on this first run.

6. **See a cost.** In **Agents → Connection**, set **Default provider** to `openai` and **Service tier** to **Standard**, then click **Save policy**. In **Model prices**, enter provider `openai`, model `demo-model`, input `1` and output `4` (sample USD rates per million tokens). Leave the other fields blank and click **Save price**.

   Repeat just the `export TRACE_ID` line, then run `python3 agent.py` again. Look for `Est. $0.000200000000` on the new run. The first stays unpriced because prices apply only to new calls.

For real calls, pass the finished response, requested model and elapsed milliseconds to [the usage helper](#python-usage-helpers). It supplies the provider. A reported tier overrides the connection setting. Use the exact response model for pricing.

**If an authorized read returns HTTP 403**, send `control.event("block1", "blocked", tool="lookup", code="http_403")` instead of the success result. Save your place and pause for review in **Runs → Needs review**. Reconnect with the same `TRACE_ID` and fetch `state = control.status()`. Wait while the status is `waiting` and exit on `stopped`.

Once `running`, read `state["feedback"]["block1"]["choice"]`. For `retry`, use the same tool. For `alternate`, choose another allowed source. In both cases, call `control.authorize()` with a fresh event key such as `read2` before reading. See [examples/agent.py](../examples/agent.py).

## Wire protocol

Send `Authorization: Bearer <agent key>` and `Content-Type: application/json` to `/api/v1/runs/<uuid>/`. Generate and persist a random UUID per logical task. Each body is at most 32 KiB. Labels contain 1–80 ASCII letters, digits, underscores, periods or hyphens. Use non-sensitive labels, never paste a prompt, token or error body into a label.

- PUT once with `{"goal":"catalog_lookup","environment":"prod","version":"v1"}`. Retry with identical context after transport failures.
- GET returns status, agent ID, last accepted event key, pending review, feedback by event key, usage, estimated USD and remaining budgets. A checkpoint key is a cursor. The caller persists private model and tool state locally.
- [Usage](#detailed-usage-reports) accepts an optional `provider` label. Model identifiers and provider request IDs also accept slashes and colons, up to 255 characters. A usage reply includes `pricing_status` (`priced` or `unpriced`). When any call lacks a required rate, `usd` is null. Check `unpriced_count` and `known_usd` for the known subtotal, which is null when all calls are unpriced.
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

Start with `schema.py`, then `api.py`, `services.exchange`, `_apply`, `pricing.py`, `costs.py`, `respond`, `models.py`, `views.py` and `templates/runtime/`.

See [the example agent](../examples/agent.py). The Python client retries transient transport errors and HTTP 408, 429, 500, 502, 503 and 504 up to two times with the original request. It never follows redirects. A tool needs its own safe retry policy. Treat an ambiguous write outcome as pending until the destination confirms its business reference.

Run the [local checks](../CONTRIBUTING.md). The integration test in [test_connector.py](../tests/test_connector.py) starts the agent in a second process after a human review and checks the resulting reads and token totals.

### Known limits

- If a run has stopped, has finished or is waiting for review, the server rejects new usage reports with HTTP 409 and does not count them.
- Agents with direct provider access can make calls this project cannot see.
