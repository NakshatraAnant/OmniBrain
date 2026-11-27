"""Specialist configuration loader (ADR-006). One runtime loads versioned YAML configs; specialists are not separate
agents. Config + prompt hashes identify the exact version that evaluation evidence is stored against."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from omnibrain.policy.action_classes import PERMISSION_MATRIX

BASE = Path(__file__).resolve().parents[2]
CONFIGS = BASE / "configs"
PROMPTS = BASE / "prompts"
REQUIRED = ["id", "version", "name", "blueprint_fields", "tools", "verifiers", "evaluation", "routing", "min_level_for_autonomous_output"]


@dataclass
class Specialist:
    id: str
    version: str
    name: str
    config: dict[str, Any]
    prompt: str
    config_hash: str
    prompt_hash: str
    tools: list[str] = field(default_factory=list)

    @property
    def mission(self) -> str:
        return self.config["blueprint_fields"]["mission"]

    @property
    def keywords(self) -> list[str]:
        return self.config.get("routing", {}).get("keywords", [])

    @property
    def action_limits(self) -> dict[str, str]:
        return PERMISSION_MATRIX[self.id]

    def summary(self) -> dict[str, Any]:
        f = self.config["blueprint_fields"]
        return {"id": self.id, "version": self.version, "name": self.name, "catalogue_no": self.config.get("catalogue_no"),
                "mission": f["mission"], "business_purpose": f["business_purpose"], "domains": self.config.get("domains"),
                "competencies": self.config.get("competencies"), "tools": self.tools, "forbidden_tools": self.config.get("forbidden_tools"),
                "action_limits": self.action_limits, "dependencies": f.get("cross_functional_dependencies"),
                "evaluation_suites": self.config["evaluation"]["suite_ids"], "blueprint_suite": self.config["evaluation"].get("blueprint_suite"),
                "min_level": self.config["min_level_for_autonomous_output"], "threshold": f.get("minimum_competency_threshold"),
                "config_hash": self.config_hash, "prompt_hash": self.prompt_hash}


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


@lru_cache
def load_all() -> dict[str, Specialist]:
    out: dict[str, Specialist] = {}
    for p in sorted(CONFIGS.glob("*/v*.yaml")):
        cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
        missing = [k for k in REQUIRED if k not in cfg]
        if missing:
            raise ValueError(f"{p}: missing fields {missing}")
        if len(cfg["blueprint_fields"]) != 27:
            raise ValueError(f"{p}: expected 27 blueprint fields, found {len(cfg['blueprint_fields'])}")
        prompt = (PROMPTS / cfg["id"] / f"{cfg['version']}.md").read_text(encoding="utf-8")
        sid = cfg["id"]
        if sid in out and out[sid].version >= cfg["version"]:
            continue
        out[sid] = Specialist(sid, cfg["version"], cfg["name"], cfg, prompt, _hash(cfg), _hash(prompt), cfg["tools"])
    if len(out) != 14:
        raise ValueError(f"expected 14 specialists, loaded {len(out)}")
    return out


def get(sid: str) -> Specialist:
    return load_all()[sid]
