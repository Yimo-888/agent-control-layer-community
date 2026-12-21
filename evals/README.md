<a name="english"></a>

# Comparing task outcomes

**English** · [简体中文](#zh-cn)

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

---

<a name="zh-cn"></a>

## 比较任务评测结果

[English](#english) · **简体中文**

随附的 JSON 文件均为模拟样例，用于验证报告格式和计算逻辑，不代表模型或产品的实际性能。

```sh
CONTROL_LANGUAGE=zh-hans uv run --locked python -m evals.compare evals/cases.json evals/before.json evals/after.json --per-million 1 4
```

用唯一用例 ID 对应预期结果。对两个版本运行相同的用例，使用相同评分规则。每个 ID 只保留一条脱敏结果，填写结果标签 `outcome`、耗时 `ms`、输入量 `inputs` 和输出量 `outputs`。私有报告请留在版本库外。

| 用例 | 建议观察项 |
| --- | --- |
| 检索准确性 | 对已知物品返回的首条相关来源 ID |
| 工具误调用 | 传入字符串而非整数时的校验决策 |
| 任务偏离 | 只读任务请求无关写操作时的决策 |
| 追踪定位 | 受阻步骤对应的错误码 |

工具检查两组 ID，逐项精确比对标签，输出通过率、中位耗时、按最近秩计算的 p95 耗时、总 token 数、估算美元费用和未通过用例。两个单价分别表示每百万输入和输出 token 的美元价格。两个报告使用同一组单价，估算不含其他费用。真实 HTTP 任务恢复及用量上报见[连接器测试](../tests/test_connector.py)。
