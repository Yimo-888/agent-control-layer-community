"""Import USD token rates and preserve the scope of standard-only prices."""

import json
import re
from argparse import ArgumentParser
from decimal import Decimal, DecimalException
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from runtime.costs import CONTEXT_THRESHOLDS, rate_text
from runtime.models import PRICE_RATES, ModelPrice
from runtime.pricing import active_prices
from runtime.schema import LABEL_PATTERN, MODEL_PATTERN

FIELDS = {
    "input_cost_per_token": "input_price",
    "output_cost_per_token": "output_price",
    "cache_read_input_token_cost": "cache_read_price",
    "cache_creation_input_token_cost": "cache_write_price",
}
# Only these exact variants may be separated from standard token rates.
OPTIONAL_SERVICES = {
    f"{base}_{tier}" for base in FIELDS for tier in ("batches", "flex", "priority")
} | {
    "regional_endpoint_uplift_multiplier",
    "regional_processing_uplift_multiplier_eu",
    "regional_processing_uplift_multiplier_us",
    "fedramp_uplift_multiplier",
    "search_context_cost_per_query",
    "search_free_requests",
    "web_search_billing_unit",
    "file_search_cost_per_1k_calls",
    "file_search_cost_per_gb_per_day",
}
# Reviewed non-price fields. Fail closed on new keys, even without 'cost' in the name.
METADATA = {
    "anthropic_chat_model_config",
    "anthropic_provider_config",
    "audio_transcription_config",
    "bedrock_converse_supports_strict_tools",
    "bedrock_invoke_takes_openai_chat_body",
    "bedrock_output_config_effort_ceiling",
    "bedrock_provider_config",
    "bedrock_supports_native_structured_output_by_default_v2",
    "comment",
    "currency",
    "default_reasoning_effort",
    "deprecation_date",
    "deprecation_source",
    "elevenlabs_supports_realtime_dialogue",
    "gemini_audio_only_live",
    "gemini_chat_model_config",
    "gemini_max_image_size",
    "gemini_native_audio",
    "gemini_provider_config",
    "gemini_realtime_model_config",
    "gemini_requires_thought_signature",
    "gemini_supports_function_call_id",
    "gemini_supports_integer_enums",
    "gemini_supports_media_resolution",
    "gemini_supports_penalty_parameters",
    "gemini_supports_response_json_schema",
    "gemini_uses_thinking_level",
    "gemini_uses_v1alpha_api",
    "litellm_provider",
    "max_input_tokens",
    "max_output_tokens",
    "max_tokens",
    "metadata",
    "mode",
    "openai_chat_model_config",
    "openai_provider_config",
    "output_vector_size",
    "prompt_cache_min_tokens",
    "provider_specific_entry",
    "reasoning_contexts",
    "reasoning_effort_levels",
    "reasoning_modes",
    "rpm",
    "source",
    "successor_model",
    "supported_audio_formats",
    "supported_endpoints",
    "supported_modalities",
    "supported_output_modalities",
    "supported_regions",
    "supports_adaptive_thinking",
    "supports_all_json_schema_keywords",
    "supports_anthropic_compaction",
    "supports_anthropic_thinking_payload",
    "supports_assistant_prefill",
    "supports_audio_input",
    "supports_audio_output",
    "supports_bedrock_chat_completions_minimal_reasoning_effort",
    "supports_bedrock_converse_cache_point",
    "supports_bedrock_converse_reasoning_effort_block",
    "supports_bedrock_converse_tool_result_images",
    "supports_bedrock_invoke_messages",
    "supports_bedrock_invoke_prompt",
    "supports_bedrock_native_structured_output",
    "supports_bedrock_native_structured_output_by_default",
    "supports_bedrock_runtime_chat_completions_inline_reasoning",
    "supports_bedrock_runtime_chat_completions_response_format",
    "supports_bedrock_runtime_chat_completions_tools_with_reasoning",
    "supports_bedrock_tool_cache_point",
    "supports_between_tools_thinking",
    "supports_box_questions",
    "supports_computer_use",
    "supports_continuation",
    "supports_continuous_language_detection",
    "supports_embedding_dimensions",
    "supports_embedding_image_input",
    "supports_fast_mode",
    "supports_forced_tool_use",
    "supports_function_calling",
    "supports_image_input",
    "supports_image_size",
    "supports_legacy_thinking",
    "supports_logit_bias",
    "supports_logprobs",
    "supports_low_reasoning_effort",
    "supports_max_completion_tokens",
    "supports_max_reasoning_effort",
    "supports_media_in_tool_response",
    "supports_mid_conversation_system",
    "supports_minimal_reasoning_effort",
    "supports_multimodal",
    "supports_native_streaming",
    "supports_native_structured_output",
    "supports_none_reasoning_effort",
    "supports_openai_prompt_cache_breakpoint",
    "supports_output_config",
    "supports_parallel_function_calling",
    "supports_parallel_tool_use_config",
    "supports_part_media_resolution",
    "supports_pdf_input",
    "supports_per_turn_effort",
    "supports_persistent_reasoning",
    "supports_prompt_cache_breakpoint",
    "supports_prompt_caching",
    "supports_reasoning",
    "supports_regex_lookaround",
    "supports_response_schema",
    "supports_sampling_params",
    "supports_search_tools_with_functions",
    "supports_service_tier",
    "supports_speech_metadata",
    "supports_speed",
    "supports_stop_sequences",
    "supports_stream_options",
    "supports_system_messages",
    "supports_thinking_block_binding",
    "supports_thinking_cache_preservation",
    "supports_tool_choice",
    "supports_tool_schema_defs",
    "supports_tool_search",
    "supports_url_context",
    "supports_video_input",
    "supports_vision",
    "supports_web_search",
    "supports_xhigh_reasoning_effort",
    "thinking_always_on",
    "thinking_on_by_default",
    "token_count_framing",
    "token_count_model",
    "token_count_non_thinking_framing",
    "token_count_responses_framing",
    "token_count_responses_thinking_switches",
    "token_count_responses_tool_framing",
    "token_count_thinking_framing",
    "token_count_thinking_on_by_default",
    "token_count_thinking_switches",
    "token_count_tokenizer",
    "token_count_tool_framing",
    "token_count_tool_template",
    "tpm",
    "use_openai_responses_path",
    "uses_embed_content",
    "vertex_ai_audio_api",
    "vertex_ai_provider_config",
}
# Provider configuration objects can repeat top-level fields or use these shorter names.
NESTED_METADATA = METADATA | {
    "bedrock_invocation_schema",
    "invoke_takes_openai_chat_body",
    "model",
    "notes",
    "requires_thought_signature",
    "successor",
    "supports_chat_completions_minimal_reasoning_effort",
    "supports_converse_cache_point",
    "supports_converse_reasoning_effort_block",
    "supports_converse_tool_result_images",
    "supports_function_call_id",
    "supports_integer_enums",
    "supports_invoke_messages",
    "supports_invoke_prompt",
    "supports_penalty_parameters",
    "supports_response_json_schema",
    "supports_runtime_chat_completions_inline_reasoning",
    "supports_runtime_chat_completions_response_format",
    "supports_runtime_chat_completions_tools_with_reasoning",
    "supports_tool_cache_point",
    "uses_thinking_level",
    "uses_v1alpha_api",
}


WRITE = "cache_creation_input_token_cost"
# The generic field has a known lifetime only in a documented provider pair.
WRITE_FIELDS = {
    "anthropic": {WRITE: "5m", WRITE + "_above_1hr": "1h"},
    "openai": {WRITE: "30m", WRITE + "_above_12hr": "12h"},
}


def _rate_fields(provider: str, row: dict[str, Any]) -> dict[str, str]:
    """Recognize only the documented standard dimensions for each direct API."""
    fields = FIELDS.copy()
    durations = WRITE_FIELDS.get(provider, {})
    supplied = durations.keys() & row.keys()
    if supplied - {WRITE}:
        if WRITE not in supplied or any(row[key] is None for key in supplied):
            raise ValueError(f"incomplete {provider} cache-write pair")
        fields.update({key: "write." + durations[key] for key in supplied})
    if provider in CONTEXT_THRESHOLDS:
        suffix = f"_above_{CONTEXT_THRESHOLDS[provider] // 1000}k_tokens"
        fields.update(
            {
                key + suffix: "long_" + name
                for key, name in fields.items()
                if name != "cache_write_price"
            }
        )
    return fields


def _openai_options(row: dict[str, Any], fields: dict[str, str]) -> set[str]:
    """Separate named nonstandard services only. Never ignore scheduled base rates."""
    ultrafast = {key + "_ultrafast" for key in fields}
    options = ultrafast | {
        "background_completion_window_discount_multiplier_2h",
        "background_completion_window_discount_multiplier_8h",
    }
    options.update(key + "_decisions" for key in fields if "_12hr" not in key)
    if "scheduled_pricing" in row:
        schedule = row["scheduled_pricing"]
        if not isinstance(schedule, list) or not schedule:
            raise ValueError("unsupported scheduled_pricing")
        for entry in schedule:
            if not isinstance(entry, dict):
                raise ValueError("unsupported scheduled_pricing entry")
            keys = entry.keys() - {"source", "effective_at"}
            extra = keys - ultrafast
            if extra:
                raise ValueError(
                    "unsupported scheduled_pricing fields: " + ", ".join(sorted(extra))
                )
            if (
                not keys
                or not isinstance(entry.get("effective_at"), str)
                or not isinstance(entry.get("source"), str)
                or not all(isinstance(entry[k], Decimal) and k in row for k in keys)
            ):
                raise ValueError("expected an Ultrafast-only scheduled_pricing entry")
    return options


def _optional_fields(row: dict[str, Any], allowed: set[str]) -> set[str]:
    """Check the structure too, so an optional field cannot hide a new rate."""
    ignored = row.keys() & allowed
    for key in ignored:
        value = row[key]
        if key == "search_context_cost_per_query" and isinstance(value, dict):
            unknown = value.keys() - {
                "search_context_size_high",
                "search_context_size_medium",
                "search_context_size_low",
            }
            if unknown:
                raise ValueError("unsupported pricing fields: " + ", ".join(sorted(unknown)))
            if all(isinstance(item, Decimal) for item in value.values()):
                continue
        if isinstance(value, (dict, list)):
            raise ValueError(f"unsupported pricing structure: {key}")
    return ignored


def _ignored_fields(row: dict[str, Any], fields: dict[str, str]) -> list[str]:
    """Keep optional fee names once, even when repeated in provider settings."""
    provider = row["litellm_provider"]
    tiers = ("batches", "flex", "priority") if provider == "openai" else ("batches",)
    optional = OPTIONAL_SERVICES | {f"{key}_{tier}" for key in fields for tier in tiers}
    openai_writes = provider == "openai" and fields[WRITE].startswith("write.")
    if openai_writes:
        optional.update(_openai_options(row, fields))
    ignored = _optional_fields(row, optional)
    if openai_writes and "scheduled_pricing" in row:
        ignored.add("scheduled_pricing")
    extra = row.keys() - fields.keys() - METADATA - ignored
    pending = [(key, row[key]) for key in row.keys() & METADATA]
    while pending:
        parent, value = pending.pop()
        if isinstance(value, list):
            pending.extend((parent, item) for item in value)
            continue
        if not isinstance(value, dict):
            continue
        ignored.update(_optional_fields(value, optional))
        unknown = value.keys() - NESTED_METADATA - optional
        if parent == f"{provider}_chat_model_config" and provider in CONTEXT_THRESHOLDS:
            # Only accept repeated rates when the top-level value agrees.
            for key in unknown & fields.keys():
                if key not in row or value[key] != row[key]:
                    raise ValueError(f"missing or conflicting top-level rate: {key}")
                unknown.remove(key)
        if (
            provider == "anthropic"
            and parent == "anthropic_provider_config"
            and isinstance(value.get("supports_compaction"), bool)
        ):
            unknown.discard("supports_compaction")
        if provider == "anthropic" and parent == "provider_specific_entry":
            for key in unknown & {"fast", "us"}:
                if isinstance(value[key], Decimal):
                    ignored.add(f"{parent}.{key}")
                    unknown.remove(key)
        extra.update(unknown)
        pending.extend((key, value[key]) for key in value.keys() & NESTED_METADATA)
    if extra:
        raise ValueError("unsupported pricing fields: " + ", ".join(sorted(extra)))
    return sorted(ignored)


def _per_million(value: object) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("invalid rate")
    if value >= 1 or value != value.quantize(Decimal("1e-12")):
        raise ValueError("rate outside supported range or precision")
    return value * 1_000_000


def _parse(model: str, row: object) -> ModelPrice:
    if not isinstance(row, dict) or not re.fullmatch(MODEL_PATTERN, model):
        raise ValueError("invalid model")
    provider = row.get("litellm_provider")
    if not isinstance(provider, str) or not re.fullmatch(LABEL_PATTERN, provider):
        raise ValueError("missing or invalid provider")
    if row.get("currency", "USD") != "USD":
        raise ValueError("unsupported currency")
    fields = _rate_fields(provider, row)
    ignored_fields = _ignored_fields(row, fields)
    rates = {field: _per_million(row.get(key)) for key, field in fields.items()}
    if all(rate is None for rate in rates.values()):
        raise ValueError("no token prices")
    threshold = None
    if any(name.startswith("long_") and key in row for key, name in fields.items()):
        threshold = CONTEXT_THRESHOLDS[provider]
        for name, rate in rates.items():
            if name.startswith("long_") and (rate is None) != (rates[name[5:]] is None):
                raise ValueError(f"incomplete context rates: {name}")
        if not any(v is not None for k, v in rates.items() if k.startswith("long_")):
            raise ValueError("empty context rates")
    writes: dict[str, dict[str, str]] = {}
    for prefix in ("", "long_"):
        prices = {}
        for ttl in WRITE_FIELDS.get(provider, {}).values():
            amount = rates.pop(f"{prefix}write.{ttl}", None)
            if amount is not None:
                prices[ttl] = rate_text(amount)
        writes[prefix + "cache_write_prices"] = prices
    return ModelPrice(
        provider=provider,
        model=model,
        source=ModelPrice.Source.IMPORT,
        context_threshold=threshold,
        ignored_fields=ignored_fields,
        **writes,
        **rates,
    )


class Command(BaseCommand):
    """Version shared LiteLLM prices without touching company overrides."""

    help = "Import a local LiteLLM model_prices_and_context_window.json file"

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Dry runs do not insert, update or expire prices."""
        parser.add_argument("path", type=Path)
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        """Report unsupported price dimensions instead of silently flattening them."""
        try:
            rows = json.loads(
                Path(options["path"]).read_bytes(), parse_float=Decimal, parse_int=Decimal
            )
        except (OSError, ValueError, DecimalException) as exc:
            raise CommandError("Cannot read LiteLLM JSON") from exc
        if not isinstance(rows, dict):
            raise CommandError("Expected a JSON object keyed by model")
        dry_run = options["dry_run"]
        now = timezone.now()
        catalog = active_prices(now).filter(company__isnull=True)
        if not dry_run:
            catalog = catalog.select_for_update()
        current = {(p.provider, p.model): p for p in catalog}
        additions = []
        replaced = []
        skipped = unchanged = 0
        for model, row in rows.items():
            try:
                price = _parse(model, row)
            except (ValueError, DecimalException) as exc:
                self.stdout.write(f"Skipped {model!r}: {exc}")
                skipped += 1
                continue
            previous = current.get((price.provider, model))
            if previous:
                if previous.source != ModelPrice.Source.IMPORT:
                    self.stdout.write(f"Skipped {model!r}: protected override")
                    skipped += 1
                    continue
                if all(
                    getattr(previous, k) == getattr(price, k)
                    for k in (*PRICE_RATES, "context_threshold", "ignored_fields")
                ):
                    unchanged += 1
                    continue
                replaced.append(previous.pk)
            price.effective_from = now
            additions.append(price)
        if not dry_run:
            ModelPrice.objects.filter(pk__in=replaced).update(effective_to=now)
            ModelPrice.objects.bulk_create(additions, batch_size=500)
        label = "Dry run, would import" if dry_run else "Imported"
        self.stdout.write(f"{label} {len(additions)}, unchanged {unchanged}, skipped {skipped}")
