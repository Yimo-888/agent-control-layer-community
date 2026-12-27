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

from runtime.models import ModelPrice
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


def _ignored_fields(row: dict[str, Any]) -> list[str]:
    """Keep optional fee names once, even when repeated in provider settings."""
    ignored = row.keys() & OPTIONAL_SERVICES
    extra = row.keys() - FIELDS.keys() - METADATA - ignored
    pending = [row[key] for key in row.keys() & METADATA]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            ignored.update(value.keys() & OPTIONAL_SERVICES)
            extra.update(value.keys() - NESTED_METADATA - OPTIONAL_SERVICES)
            pending.extend(value[key] for key in value.keys() & NESTED_METADATA)
        elif isinstance(value, list):
            pending.extend(value)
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
    ignored_fields = _ignored_fields(row)
    rates = {field: _per_million(row.get(key)) for key, field in FIELDS.items()}
    if all(rate is None for rate in rates.values()):
        raise ValueError("no token prices")
    return ModelPrice(
        provider=provider,
        model=model,
        source=ModelPrice.Source.IMPORT,
        ignored_fields=ignored_fields,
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
                if previous.ignored_fields == price.ignored_fields and all(
                    getattr(previous, k) == getattr(price, k) for k in FIELDS.values()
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
