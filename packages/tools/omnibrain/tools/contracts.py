"""Typed tool contracts (17.17). Every tool declares name, version, model-facing description, action class,
typed input/output schemas, permissions, rate limit, timeout, idempotency, compensation, untrusted-output flag
and audit level."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import jsonschema
from omnibrain.core.errors import ValidationFailed


@dataclass
class ToolContext:
    tenant_id: str
    company_id: str | None
    project_id: str | None
    task_id: str | None
    step_id: str | None
    specialist_id: str
    idempotency_key: str
    user_id: str | None = None
    run_id: str | None = None
    origin: str = "user"
    dry_run: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


ToolImpl = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class ToolContract:
    name: str
    version: str
    description: str
    action_class: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    impl: ToolImpl | None
    category: str = "internal"
    permissions: list[str] = field(default_factory=list)  # specialist ids granted by default ("*" = any granted in config)
    rate_limit_per_min: int = 60
    timeout_s: float = 60.0
    idempotency: Literal["required", "optional", "none"] = "none"
    compensation: str | None = None
    untrusted_output: bool = False
    audit: Literal["standard", "full"] = "standard"
    connector: str | None = None
    cost_usd_per_call: float = 0.0
    reversibility: str = "n/a"
    channel: str | None = None
    test_only: bool = False
    implemented: bool = True

    def validate_input(self, args: dict[str, Any]) -> None:
        try:
            jsonschema.validate(args, self.input_schema)
        except jsonschema.ValidationError as e:
            raise ValidationFailed(f"invalid arguments for {self.name}: {e.message}", {"path": list(e.path)}) from e

    def validate_output(self, out: dict[str, Any]) -> list[str]:
        v = jsonschema.Draft202012Validator(self.output_schema)
        return [e.message for e in v.iter_errors(out)][:5]

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name, "version": self.version, "description": self.description, "action_class": self.action_class,
            "input_schema": self.input_schema, "output_schema": self.output_schema, "category": self.category,
            "permissions": self.permissions, "rate_limit": f"{self.rate_limit_per_min}/min", "timeout_s": self.timeout_s,
            "idempotency": self.idempotency, "compensation": self.compensation, "untrusted_output": self.untrusted_output,
            "audit": self.audit, "connector": self.connector, "reversibility": self.reversibility, "implemented": self.implemented,
            "test_only": self.test_only,
        }


def obj(props: dict[str, Any], required: list[str] | None = None, extra: bool = False) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": extra}


S = {"type": "string"}
N = {"type": "number"}
I = {"type": "integer"}  # noqa: E741
B = {"type": "boolean"}
UUIDS = {"type": "string", "pattern": "^[0-9a-fA-F-]{36}$"}
ANY_OBJ = {"type": "object"}
