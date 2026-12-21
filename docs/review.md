# Code review guide

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/docs/review.md)

Run `sh scripts/demo.sh` and leave the demo at the simulated `http_403`. Follow one trace from the caller to the review inbox.

| Step | Files | What to verify |
| --- | --- | --- |
| 1 | [Editions](editions.md), [license](../LICENSE), [security](../SECURITY.md) | Scope of this release and the trust boundary |
| 2 | [Demo](../examples/demo.py), [agent](../examples/agent.py) | Tenant isolation, first execution and restart |
| 3 | [Client](../sdk/client.py), [protocol](../runtime/README.md) | HTTPS, bounded retries, redirect handling and stable event keys |
| 4 | [API](../runtime/api.py), [schemas](../runtime/schema.py) | Credentials, size limits, types and business checks |
| 5 | [Models](../runtime/models.py), [services](../runtime/services.py) | Follow `exchange`, `_apply`, `_charge` and `respond` for deduplication, budgets and review |
| 6 | [Company views](../accounts/views.py), [audit services](../audit/services.py), [trigger](../audit/migrations/0002_append_only_trigger.py) | Tenant boundaries, rollback and append-only records |
| 7 | [Run views](../runtime/views.py), [detail page](../runtime/templates/runtime/detail.html) | Who can respond and how the server handles stale replies |
| 8 | [Runtime tests](../tests/test_runtime.py), [process tests](../tests/test_connector.py) | Unauthorized access, duplicate approvals, alternate sources and stop |
| 9 | [Comparison tool](../evals/compare.py), [cases](../evals/cases.json) | Matched IDs, missed cases, latency and prices |
| 10 | [Local settings](../scripts/init_env.py), [CI](../.github/workflows/ci.yml) | Reproducibility, credentials and verification commands |
| 11 | [Language selection](../config/language.py), [tests](../tests/test_language.py) | English defaults, Chinese display and unchanged event values |

Open one pending task in two tabs. Pick another source in one tab. The second tab should reject a stale decision. Confirm that resuming the original task counts the model call only once.
