"""The wire format is closed. A tool contract describes flat, typed arguments."""

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

LABEL_PATTERN = r"^[a-zA-Z0-9_.-]{1,80}$"
MODEL_PATTERN = r"^[a-zA-Z0-9_.:/-]{1,255}$"
Label = Annotated[str, Field(pattern=LABEL_PATTERN)]
ModelName = Annotated[str, Field(pattern=MODEL_PATTERN)]
Count = Annotated[int, Field(ge=0, le=100_000_000)]
Rate = Annotated[str, Field(pattern=r"^[0-9]{1,6}(\.[0-9]{1,6})?$")]


class Schema(BaseModel):
    """Reject unexpected keys and implicit conversions, including bool to int."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Argument(Schema):
    """Supported JSON Schema subset, with explicit bounds for strings and integers."""

    type: Literal["string", "integer", "boolean"]
    required: bool = True
    enum: list[str] | None = None
    minimum: int | None = None
    maximum: int | None = None
    maxLength: int = Field(default=512, ge=1, le=4096)

    def accepts(self, value: object) -> bool:
        """Validate a value without ever including its contents in diagnostics."""
        if self.type == "string":
            return (
                isinstance(value, str)
                and bool(value.strip())
                and len(value) <= self.maxLength
                and (self.enum is None or value in self.enum)
            )
        if self.type == "boolean":
            return type(value) is bool
        return (
            type(value) is int
            and (self.minimum is None or value >= self.minimum)
            and (self.maximum is None or value <= self.maximum)
        )

    @model_validator(mode="after")
    def check_bounds(self) -> "Argument":
        """Reject ineffective constraints on the wrong type."""
        if self.type != "string" and self.enum is not None:
            raise ValueError("enum needs a string field")
        if self.type != "integer" and (self.minimum is not None or self.maximum is not None):
            raise ValueError("bounds need an integer field")
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("inverted bounds")
        return self


class Policy(Schema):
    """Only registered reads and the optional reviewed ticket operation exist."""

    reads: dict[Label, dict[Label, Argument]] = Field(default_factory=dict, max_length=64)
    tickets: bool = False
    max_calls: int = Field(default=10, ge=1, le=1000)
    max_tokens: int = Field(default=100000, ge=1, le=100000000)
    # Read pre-migration policies and accept empty prices from existing policy exporters.
    prices: dict[Label, tuple[Rate, Rate]] = Field(default_factory=dict, exclude=True)

    def check(self, name: str, args: dict[str, Any]) -> str:
        """Return a stable decision code suitable for audit and model correction."""
        fields = self.reads.get(name)
        if fields is None or name == "create_ticket":
            return "not_allowed"
        if args.keys() - fields.keys():
            return "unexpected_field"
        for key, rule in fields.items():
            if key not in args:
                if rule.required:
                    return f"missing.{key}"
            elif not rule.accepts(args[key]):
                return f"invalid.{key}"
        for start, end in [("from_year", "to_year"), ("start_year", "end_year")]:
            if (
                start in args
                and end in args
                and (
                    type(args[start]) is not int
                    or type(args[end]) is not int
                    or args[start] > args[end]
                )
            ):
                return "year_order"
        if name in {"get_financials", "compare_filings", "search_filing"}:
            for key, value in args.items():
                if key.endswith("year") and (type(value) is not int or value > date.today().year):
                    return "invalid_period"
            if name == "compare_filings" and args.get("from_year") == args.get("to_year"):
                return "same_period"
        return "allow"


class Start(Schema):
    """Public identifiers only. No free text prompt or credentials."""

    goal: Label
    version: Label
    environment: Label


class Event(Schema):
    """Each key identifies a logical step, including across transport retries."""

    key: Label


class Read(Event):
    """Request a read before entering the trusted tool dispatcher."""

    kind: Literal["read"]
    tool: Label
    arguments: dict[str, Any]


class Usage(Event):
    """Report one completed model call."""

    kind: Literal["usage"]
    model: ModelName
    provider: Label | None = None
    inputs: Count
    outputs: Count
    ms: Count


class Progress(Event):
    """Observable decisions, outcomes and bounded diagnostic codes."""

    kind: Literal["decision", "result", "blocked", "finish"]
    code: Label
    tool: Label | None = None
    ms: Count = 0
    attempts: int = Field(default=1, ge=1, le=10)
    sources: list[Label] = Field(default_factory=list, max_length=20)


class CreateTicket(Event):
    """An incident reference is supplied by the host application, never by the LLM."""

    kind: Literal["create_ticket"]
    reference: UUID
    category: Literal["access", "timeout", "quality", "bug"]


EVENT = TypeAdapter(Annotated[Read | Usage | Progress | CreateTicket, Field(discriminator="kind")])
