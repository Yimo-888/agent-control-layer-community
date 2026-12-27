# Phase 2 Part A pricing review

**27 December 2026** · **43 of 44** direct IDs have a shared price. **4 of 44** can be priced from current aggregate reports on Standard service. The other 39 imported IDs require cache details. One ID has incomplete long-context pricing.

## Re-import

Both runs used the same 7,919-entry [LiteLLM catalog](https://github.com/BerriAI/litellm/blob/main/model_prices_and_context_window.json) snapshot, SHA-256 `c1f83d219c606758da6660773ed40493aa3568111a9d00deceab9175695c5e93`. The baseline is a rerun of commit `403e086`. The earlier review supplied the list of 44 IDs and predates Phase 1's handling of optional fees.

| Run on isolated PostgreSQL | Inserted | Unchanged | Skipped |
|---|---:|---:|---:|
| Phase 1, empty catalog | 4,106 | 0 | 3,813 |
| Part A, initial 5m/1h design | 4,143 | 0 | 3,776 |
| Part A, revised design on empty catalog | 4,165 | 0 | 3,754 |
| Part A, upgrading Phase 1 | 59 | 4,106 | 3,754 |
| Part A, repeated import | 0 | 4,165 | 3,754 |

The dry run predicted the upgrade exactly. The fresh and upgraded catalogs matched on provider, model, rates, thresholds and ignored fields. No prior version was closed. The 59 additions comprised 33 OpenAI and 26 Anthropic entries, including snapshots and IDs outside the fixed list.

The revised design preserved all 4,143 previously accepted prices, including every base, long-context and duration rate for the 18 Claude review IDs. The 22 additions over the initial design include 17 of the 44 review IDs.

| Scope | Entries | Phase 1 imported | Part A imported | Part A skipped |
|---|---:|---:|---:|---:|
| All direct `openai` catalog entries | 240 | 98 | 131 | 109 |
| All direct `anthropic` catalog entries | 26 | 0 | 26 | 0 |
| OpenAI review IDs | 26 | 4 | 25 | 1 |
| Anthropic review IDs | 18 | 0 | 18 | 0 |

## Same 44 IDs

I checked the exact names against both import results, then submitted synthetic aggregate usage through the runtime with Standard service. The extra regression case `gpt-5.4-mini-2026-03-17` is outside the 44. Its unchanged rate charged **$0.000600** for 200 input and 100 output tokens.

### Imported IDs

| Provider | IDs | Phase 1 | Part A | Current reports |
|---|---|---|---|---|
| OpenAI | `gpt-5.4-mini`, `gpt-5.2`, `gpt-5.2-pro`, `chat-latest` | Imported | Unchanged | Priced |
| OpenAI | `gpt-5.5`, `gpt-5.5-pro`, `gpt-5.4`, `gpt-5.4-pro` | Skipped | Context tiers | Unpriced |
| OpenAI | `gpt-6.3-astra`, `gpt-6.2-astra`, `gpt-6-astra` | Skipped | Context tiers and 30m/12h writes | Unpriced |
| OpenAI | `gpt-6.2-sol`, `gpt-6.1-sol`, `gpt-6-sol`, `gpt-6.1-terra`, `gpt-6-luna` | Skipped | Context tiers and 30m/12h writes | Unpriced |
| OpenAI | `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna` | Skipped | Context tiers and 30m/12h writes | Unpriced |
| OpenAI | `gpt-6.2-cyber`, `gpt-6-cyber`, `gpt-6-rosalind` | Skipped | Context tiers and 30m/12h writes | Unpriced |
| OpenAI | `gpt-6.3-astra-law`, `gpt-6.3-astra-healthcare`, `gpt-6.2-astra-healthcare` | Skipped | Context tiers and 30m/12h writes | Unpriced |
| Anthropic | `claude-fable-5-2`, `claude-fable-5-1`, `claude-fable-5` | Skipped | Two write rates | Unpriced |
| Anthropic | `claude-mythos-5-2`, `claude-mythos-5-1`, `claude-mythos-5` | Skipped | Two write rates | Unpriced |
| Anthropic | `claude-opus-5-6`, `claude-opus-5-5`, `claude-opus-5`, `claude-opus-4-8`, `claude-opus-4-7`, `claude-opus-4-6` | Skipped | Two write rates | Unpriced |
| Anthropic | `claude-sonnet-5-6`, `claude-sonnet-5-5`, `claude-sonnet-5`, `claude-sonnet-4-6` | Skipped | Two write rates | Unpriced |
| Anthropic | `claude-haiku-4-5-20251001` | Skipped | Two write rates | Unpriced |
| Anthropic | `claude-haiku-5-5` | Skipped | Context tiers and two write rates | Unpriced |

### Remaining skip

`gpt-5.6-cyber` has a partial set of long-context prices in the catalog. The 12-hour long write field is missing, and [OpenAI's published table](https://developers.openai.com/api/docs/pricing.md) shows no long-context rates for this model. The importer skips the entire row with `incomplete context rates: long_write.12h`. No short rate or multiplier fills the gap.

## Official price comparisons

The check compared stored decimals for 40 IDs with official standard USD prices per million tokens. It covered all 17 newly accepted OpenAI IDs in the review group, the five earlier OpenAI examples, and all 18 Claude IDs. No differences were found. The tables show five new OpenAI models alongside the ten original examples. A dash means no applicable published rate.

### Five newly supported OpenAI models

The order is **input / output / cache read / 30m write / 12h write**. [OpenAI's pricing table](https://developers.openai.com/api/docs/pricing.md) and [threshold rule](https://developers.openai.com/api/docs/pricing) count all input toward 272,000 tokens. A larger prompt switches the entire request to long rates, including output.

| OpenAI ID | Input tokens | Imported | Official |
|---|---:|---|---|
| `gpt-6.3-astra` | ≤ 272,000 | 8 / 40 / 0.4 / 10 / 20 | 8 / 40 / 0.4 / 10 / 20 |
| `gpt-6.3-astra` | > 272,000 | 16 / 60 / 0.8 / 20 / 40 | 16 / 60 / 0.8 / 20 / 40 |
| `gpt-6.2-sol` | ≤ 272,000 | 2 / 10 / 0.1 / 2.5 / 5 | 2 / 10 / 0.1 / 2.5 / 5 |
| `gpt-6.2-sol` | > 272,000 | 4 / 15 / 0.2 / 5 / 10 | 4 / 15 / 0.2 / 5 / 10 |
| `gpt-6.1-terra` | ≤ 272,000 | 1 / 5 / 0.05 / 1.25 / 2.5 | 1 / 5 / 0.05 / 1.25 / 2.5 |
| `gpt-6.1-terra` | > 272,000 | 2 / 7.5 / 0.1 / 2.5 / 5 | 2 / 7.5 / 0.1 / 2.5 / 5 |
| `gpt-6-luna` | ≤ 272,000 | 0.1 / 0.5 / 0.01 / 0.125 / 0.25 | 0.1 / 0.5 / 0.01 / 0.125 / 0.25 |
| `gpt-6-luna` | > 272,000 | 0.2 / 0.75 / 0.02 / 0.25 / 0.5 | 0.2 / 0.75 / 0.02 / 0.25 / 0.5 |
| `gpt-5.6-sol` | ≤ 272,000 | 5 / 30 / 0.5 / 6.25 / 12.5 | 5 / 30 / 0.5 / 6.25 / 12.5 |
| `gpt-5.6-sol` | > 272,000 | 10 / 45 / 1 / 12.5 / 25 | 10 / 45 / 1 / 12.5 / 25 |

### Earlier OpenAI examples

| OpenAI ID | Input tokens | Imported | Official |
|---|---:|---|---|
| `gpt-5.4` | ≤ 272,000 | 2.5 / 15 / 0.25 / — / — | 2.5 / 15 / 0.25 / — / — |
| `gpt-5.4` | > 272,000 | 5 / 22.5 / 0.5 / — / — | 5 / 22.5 / 0.5 / — / — |
| `gpt-5.4-pro` | ≤ 272,000 | 30 / 180 / — / — / — | 30 / 180 / — / — / — |
| `gpt-5.4-pro` | > 272,000 | 60 / 270 / — / — / — | 60 / 270 / — / — / — |
| `gpt-5.5` | ≤ 272,000 | 5 / 30 / 0.5 / — / — | 5 / 30 / 0.5 / — / — |
| `gpt-5.5` | > 272,000 | 10 / 45 / 1 / — / — | 10 / 45 / 1 / — / — |
| `gpt-5.5-pro` | ≤ 272,000 | 30 / 180 / — / — / — | 30 / 180 / — / — / — |
| `gpt-5.5-pro` | > 272,000 | 60 / 270 / — / — / — | 60 / 270 / — / — / — |
| `gpt-5.4-mini` | All | 0.75 / 4.5 / 0.075 / — / — | 0.75 / 4.5 / 0.075 / — / — |

### Claude examples

The order is **input / output / cache read / 5m write / 1h write**. [Anthropic's prices](https://platform.claude.com/docs/en/about-claude/pricing) distinguish both cache durations. Its [long-context rule](https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing) counts uncached input, cache hits and cache writes for Haiku 5.5. Exceeding 100,000 switches every category on that request to the higher rates.

| Anthropic ID | Input tokens | Imported | Official |
|---|---:|---|---|
| `claude-fable-5-2` | All | 8 / 40 / 0.2 / 10 / 16 | 8 / 40 / 0.2 / 10 / 16 |
| `claude-opus-5-6` | All | 4 / 20 / 0.2 / 5 / 8 | 4 / 20 / 0.2 / 5 / 8 |
| `claude-sonnet-5-6` | All | 2 / 10 / 0.1 / 2.5 / 4 | 2 / 10 / 0.1 / 2.5 / 4 |
| `claude-haiku-5-5` | ≤ 100,000 | 0.1 / 0.5 / 0.01 / 0.125 / 0.2 | 0.1 / 0.5 / 0.01 / 0.125 / 0.2 |
| `claude-haiku-5-5` | > 100,000 | 0.5 / 2.5 / 0.05 / 0.625 / 1 | 0.5 / 2.5 / 0.05 / 0.625 / 1 |
| `claude-haiku-4-5-20251001` | All | 1 / 5 / 0.1 / 1.25 / 2 | 1 / 5 / 0.1 / 1.25 / 2 |

## Worked examples

These synthetic inputs exercise the calculator directly. Aggregate reports for these models remain unpriced.

**GPT-6.3 Astra** has 260,000 uncached inputs, 4,000 cache reads, 3,000 writes at 30 minutes and 5,001 writes at 12 hours. All 272,001 input tokens and 1,000 output tokens use the long rates. The 8,001 writes are already part of input and are each billed once. See the [OpenAI usage fields planned for Part B](../runtime/README.md#planned-part-b-usage-reports).

`(260,000 × 16 + 4,000 × 0.80 + 3,000 × 20 + 5,001 × 40 + 1,000 × 60) / 1,000,000 = $4.48324`

**GPT-5.4** has 270,000 uncached input tokens and 2,001 cache reads. The 272,001-token prompt crosses the threshold. All 1,000 output tokens also use the long rate.

`(270,000 × 5 + 2,001 × 0.50 + 1,000 × 22.50) / 1,000,000 = $1.3735005`

**Claude Haiku 5.5** has 97,000 uncached input tokens, 2,000 reads, 800 five-minute writes, 201 one-hour writes and 500 output tokens. The 100,001-token prompt crosses the threshold. Each write is counted exactly once.

`(97,000 × 0.50 + 2,000 × 0.05 + 800 × 0.625 + 201 × 1 + 500 × 2.50) / 1,000,000 = $0.050551`

The [boundary tests](../tests/test_context_pricing.py) vary the 12-hour writes, cache reads and one-hour writes respectively.

| Input relative to threshold | GPT-6.3 Astra | GPT-5.4 | Claude Haiku 5.5 |
|---|---:|---:|---:|
| One below | $2.25158 | $0.69049975 | $0.0101098 |
| Exactly at | $2.2516 | $0.6905 | $0.01011 |
| One above | $4.48324 | $1.3735005 | $0.050551 |

## Verification and rollback

- Community suite on isolated PostgreSQL and Redis — 683 passed, zero skipped, 95.35% coverage. All three [financial bridge tests](../tests/test_financial_bridge.py) ran offline against the external checkout. Its working files stayed unchanged.
- The lock and environment checks, Ruff formatting and lint, mypy, Django system check, migration drift check, isolated migration and whitespace check passed. Python's bundled `msgfmt.py` compiled the Chinese catalog because GNU `msgfmt` was unavailable. The translation tests passed, the original 278 translations matched and all named placeholders were preserved.
- [Migration tests](../tests/test_pricing_migration.py) reversed `0004` to `0003` and reapplied it with a Phase 1 charge and an unspecified cache-write rate. The original prices, usage, run totals and audit rows matched throughout. Reversal stopped before data loss in seven independent cases covering an alias, scalar and write-only tiers, and each of the four base write durations, including zero prices.
- [Alias tests](../tests/test_pricing_aliases.py) checked exact-name precedence, company overrides, retargeting, interval boundaries, replay, missing targets, gaps, loops, chains and concurrent inserts. No mappings were seeded.
