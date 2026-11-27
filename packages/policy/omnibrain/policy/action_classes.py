"""C0–C8 autonomy classification (14.8) and the specialist × action-class permission matrix (14.9)."""

from __future__ import annotations

from enum import StrEnum


class ActionClass(StrEnum):
    C0 = "C0"  # read-only
    C1 = "C1"  # reversible internal (drafts, paused campaigns)
    C2 = "C2"  # low-impact internal writes
    C3 = "C3"  # external communications
    C4 = "C4"  # budget-affecting
    C5 = "C5"  # financial transactions
    C6 = "C6"  # legal commitments
    C7 = "C7"  # production infrastructure
    C8 = "C8"  # destructive operations

    @property
    def rank(self) -> int:
        return int(self.value[1])


DESCRIPTIONS = {
    "C0": ("Read-only", "Autonomous", "n/a"),
    "C1": ("Reversible internal", "Autonomous", "Undo available"),
    "C2": ("Low-impact writes", "Autonomous within daily limits", "Undo or versioning"),
    "C3": ("External communications", "Approval per message by default", "Not reversible once sent"),
    "C4": ("Budget-affecting", "Approval above threshold; hard monthly cap", "Pause/revert where possible"),
    "C5": ("Financial transactions", "Always approval (no money-moving connectors in v1)", "Usually irreversible"),
    "C6": ("Legal commitments", "Always approval; human executes", "Irreversible"),
    "C7": ("Production infrastructure", "Approval + change window + rollback plan", "Rollback plan mandatory"),
    "C8": ("Destructive operations", "Approval + explicit scope confirmation; soft delete", "Soft delete + retention"),
}

# Legend: Y autonomous within limits · D draft only · A approval required · N forbidden   (Table 204)
_M = {
    #               C0   C1   C2   C3   C4   C5   C6   C7   C8
    "strategy":    ["Y", "Y", "Y", "D", "N", "N", "N", "N", "N"],
    "growth":      ["Y", "Y", "Y", "A", "A", "N", "N", "N", "N"],
    "revenue":     ["Y", "Y", "Y", "A", "N", "N", "A", "N", "N"],
    "finance":     ["Y", "Y", "Y", "D", "N", "N", "N", "N", "N"],
    "operations":  ["Y", "Y", "Y", "A", "A", "N", "A", "N", "N"],
    "engineering": ["Y", "Y", "Y", "D", "N", "N", "N", "A", "A"],
    "product":     ["Y", "Y", "Y", "D", "N", "N", "N", "N", "N"],
    "analytics":   ["Y", "Y", "Y", "N", "N", "N", "N", "N", "N"],
    "people":      ["Y", "Y", "Y", "A", "N", "N", "A", "N", "N"],
    "negotiation": ["Y", "Y", "Y", "A", "N", "N", "N", "N", "N"],
    "research":    ["Y", "Y", "Y", "N", "N", "N", "N", "N", "N"],
    "legal":       ["Y", "Y", "Y", "D", "N", "N", "N", "N", "N"],
    "delivery":    ["Y", "Y", "Y", "A", "N", "N", "N", "N", "N"],
    "critic":      ["Y", "N", "N", "N", "N", "N", "N", "N", "N"],
    # The orchestrator itself acts only through C0 reads and C1 internal drafts (memory proposals, decision drafts).
    "orchestrator": ["Y", "Y", "Y", "N", "N", "N", "N", "N", "N"],
}

PERMISSION_MATRIX: dict[str, dict[str, str]] = {
    sid: {f"C{i}": v for i, v in enumerate(row)} for sid, row in _M.items()
}


def permission(specialist_id: str, action_class: str) -> str:
    return PERMISSION_MATRIX.get(specialist_id, PERMISSION_MATRIX["critic"]).get(action_class, "N")


def rank(ac: str) -> int:
    return int(ac[1])
