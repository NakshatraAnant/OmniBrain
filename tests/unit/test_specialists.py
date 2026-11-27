"""Specialist configurations (13.3/13.4/13.6): fourteen versioned configs, each with all 27 blueprint fields, valid
tool grants and a permission-matrix row."""

from __future__ import annotations

from omnibrain.policy.action_classes import PERMISSION_MATRIX
from omnibrain.specialists import load_all
from omnibrain.specialists.loader import REQUIRED

EXPECTED = {"analytics", "critic", "delivery", "engineering", "finance", "growth", "legal", "negotiation", "operations", "people",
            "product", "research", "revenue", "strategy"}


def test_fourteen_specialists_with_27_blueprint_fields() -> None:
    specs = load_all()
    assert set(specs) == EXPECTED
    for sid, s in specs.items():
        assert all(k in s.config for k in REQUIRED), sid
        assert len(s.config["blueprint_fields"]) == 27, sid
        assert s.config["tools"], f"{sid} has no tool grants"


def test_every_specialist_has_a_permission_matrix_row() -> None:
    assert EXPECTED <= set(PERMISSION_MATRIX)
