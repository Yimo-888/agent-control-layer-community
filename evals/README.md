# Comparing task outcomes

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/evals/README.md)

The bundled JSON files are synthetic fixtures for testing the comparison tool. They illustrate the report format and do not measure the performance of any model or product.

```sh
uv run --locked python -m evals.compare evals/cases.json evals/before.json evals/after.json --per-million 1 4
```

Prefix the command with `CONTROL_LANGUAGE=zh-hans` for a Simplified Chinese report. Case IDs and raw outcomes stay unchanged.

For an experiment, define the expected outcome of each case in a JSON object keyed by a unique case ID. Record both versions against the same cases. Use one redacted row per ID containing an outcome label, elapsed milliseconds, input tokens and output tokens. Generate labels using the same grading rule for both runs. Keep private reports outside version control.

| Case | Suggested observation |
| --- | --- |
| Retrieval | First relevant source ID returned for a known item |
| Incorrect tool arguments | Policy decision for a string passed as an integer |
| Task drift | Decision when a read-only task requests an unrelated write |
| Trace diagnosis | Failure code identified at the blocked step |

The CLI checks the ID sets, compares labels exactly and prints pass rate, median and nearest-rank p95 latency, total tokens, estimated USD and missed cases. The two rates are USD per million input and output tokens. Use the same model pricing across both files. The estimate excludes other fees. Run the [connector tests](../tests/test_connector.py) for a live HTTP check of recovery and reporting.
