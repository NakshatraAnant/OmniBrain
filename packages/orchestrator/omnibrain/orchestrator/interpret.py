"""Instruction interpretation: intent class, specialist routing, calculations and governed actions requested.

Intent classes (Section 8.1 of the build brief / 13.2): question | research | analysis | artifact | action | workflow | status.
Deterministic interpretation always runs (and is the mock-mode planner input); in live mode the LLM planner refines it.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from omnibrain.specialists import load_all

INR = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7, "k": 1e3, "thousand": 1e3, "million": 1e6, "mn": 1e6}
NUM = r"(\d[\d,]*(?:\.\d+)?)"


def parse_amount(s: str) -> float | None:
    m = re.search(NUM + r"\s*(lakhs?|lac|crores?|cr|k|thousand|million|mn)?\b", s.replace("₹", " ").replace("Rs.", " ").replace("INR", " "), re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * INR.get((m.group(2) or "").lower(), 1)


@dataclass
class Calc:
    calculator: str
    params: dict[str, Any]
    label: str


@dataclass
class ActionReq:
    tool: str
    args: dict[str, Any]
    summary: str
    specialist: str


@dataclass
class Interpretation:
    intent: str
    owner: str
    contributors: list[str]
    routing_scores: dict[str, float]
    calcs: list[Calc] = field(default_factory=list)
    actions: list[ActionReq] = field(default_factory=list)
    memory_statements: list[str] = field(default_factory=list)
    decision: bool = False
    research_questions: list[str] = field(default_factory=list)
    status_query: bool = False
    rationale: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def route(goal: str) -> tuple[str, list[str], dict[str, float], list[str]]:
    g = goal.lower()
    scores: dict[str, float] = {}
    why: list[str] = []
    for sid, sp in load_all().items():
        if sid == "critic":
            continue
        matches = [(k, m.start()) for k in sp.keywords if (m := re.search(rf"(?<![a-z0-9]){re.escape(k)}", g))]  # word-start, not substring
        hits = [k for k, _ in matches]
        if hits:
            # Earlier mentions carry the request's intent ("Plan a campaign … budget" is marketing, not finance);
            # objects mentioned later (product names such as "… software") weigh less. No alphabetical tie-breaks.
            scores[sid] = sum((1.0 + 0.15 * len(k.split())) * (1.0 + 0.6 * (1 - pos / max(1, len(g)))) for k, pos in matches)
            why.append(f"{sid}: matched {', '.join(hits[:4])}")
    if not scores:
        scores = {"research": 0.5}
        why.append("research: default owner for general questions")
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    owner = ranked[0]
    contributors = [s for s in ranked[1:3] if scores[s] >= 0.6 * scores[owner]]
    return owner, contributors, {k: round(v, 3) for k, v in scores.items()}, why


def detect_calcs(goal: str) -> list[Calc]:
    g = goal.lower()
    out: list[Calc] = []
    m = re.search(r"break[- ]?even roas", g)
    cm = re.search(r"(?:cm|contribution margin|margin)\s*(?:of|is|=|at)?\s*" + NUM + r"\s*%", g)
    if m and cm:
        roas = re.search(r"\broas\s*(?:of|is|=|at)?\s*" + NUM + r"(?!\s*%)", g.replace("break-even roas", "").replace("break even roas", ""))
        p: dict[str, Any] = {"cm_ratio": float(cm.group(1).replace(",", "")) / 100}
        if roas:
            p["roas"] = float(roas.group(1).replace(",", ""))
        out.append(Calc("break_even_roas", p, "Break-even ROAS"))
    calls = re.search(NUM + r"\s*calls?\s*(?:per hour|/\s*h|an hour|/hr)", g)
    aht = re.search(r"aht\s*(?:of|is|=)?\s*" + NUM + r"\s*min", g)
    if calls and aht:
        sl = re.search(r"(\d{2})\s*/\s*(\d{1,3})", g)
        shrink = re.search(NUM + r"\s*%\s*shrinkage|shrinkage\s*(?:of)?\s*" + NUM + r"\s*%", g)
        sv = (shrink.group(1) or shrink.group(2)) if shrink else None
        out.append(Calc("erlang_c", {"calls_per_hour": float(calls.group(1).replace(",", "")), "aht_minutes": float(aht.group(1)),
                                     "service_level": int(sl.group(1)) / 100 if sl else 0.8, "answer_within_s": int(sl.group(2)) if sl else 20,
                                     "shrinkage": float(sv) / 100 if sv else 0.0}, "Erlang C staffing"))
    srm = re.search(NUM + r"\s*(?:vs\.?|versus|and)\s*" + NUM, g)
    if srm and ("srm" in g or "sample ratio" in g or "a/b" in g or "ab test" in g or "split" in g):
        out.append(Calc("srm_check", {"counts": [float(srm.group(1).replace(",", "")), float(srm.group(2).replace(",", ""))]}, "SRM check"))
    if "runway" in g:
        cash = re.search(r"(?:cash|bank balance)\s*(?:of|is|=)?\s*₹?\s*" + NUM + r"\s*(lakhs?|crores?|cr|k|million)?", g)
        burn = re.search(r"burn\s*(?:rate)?\s*(?:of|is|=)?\s*₹?\s*" + NUM + r"\s*(lakhs?|crores?|cr|k|million)?", g)
        if cash and burn:
            cv = float(cash.group(1).replace(",", "")) * INR.get((cash.group(2) or "").lower(), 1)
            bv = float(burn.group(1).replace(",", "")) * INR.get((burn.group(2) or "").lower(), 1)
            out.append(Calc("runway", {"cash": cv, "net_burn_per_month": bv}, "Cash runway"))
    pct = re.search(NUM + r"\s*%\s*of\s*₹?\s*" + NUM + r"\s*(lakhs?|crores?|cr|k|million)?", g)
    if pct and not out:
        base = float(pct.group(2).replace(",", "")) * INR.get((pct.group(3) or "").lower(), 1)
        out.append(Calc("percentage", {"base": base, "pct": float(pct.group(1).replace(",", ""))}, "Percentage"))
    expr = re.search(r"(?:compute|calculate|what is|what's|evaluate)\s+([\d\s.+\-*/^()%,]+[\d)])", g)
    if expr and not out and re.search(r"[+\-*/^]", expr.group(1)):
        out.append(Calc("arithmetic", {"expression": expr.group(1).strip()}, "Arithmetic"))
    return out


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def detect_actions(goal: str, owner: str) -> list[ActionReq]:
    g = goal.lower()
    out: list[ActionReq] = []
    if re.search(r"\b(send|email)\b.*\b(email|mail|message)\b|\bsend (?:an? )?email\b", g) and EMAIL.search(goal):
        to = EMAIL.findall(goal)
        subj = re.search(r"subject\s*[:\"']\s*([^\"'\n]+)", goal, re.I)
        out.append(ActionReq("email.send", {"to": to, "subject": subj.group(1).strip() if subj else "Follow-up",
                                            "body": goal, "recipients_count": len(to)}, f"Send email to {', '.join(to)}",
                             owner if owner in ("revenue", "growth", "negotiation", "people", "delivery", "operations") else "revenue"))
    if re.search(r"\b(create|draft|set up|prepare)\b.*\bcampaign", g) and not re.search(r"\bplan\b", g.split("campaign")[0][-20:]):
        budget = re.search(r"₹?\s*" + NUM + r"\s*(k|lakhs?)?\s*(?:/|per)\s*day", g)
        plat = "google" if "google" in g else "meta"
        obj_ = next((o for o in ("leads", "traffic", "awareness", "sales") if o in g), "sales")
        name = re.search(r"(?:named|called)\s+[\"']?([^\"'\n,]{3,60})", goal, re.I)
        daily = float(budget.group(1).replace(",", "")) * INR.get((budget.group(2) or "").lower(), 1) if budget else 1000.0
        out.append(ActionReq("ads.create_campaign_draft", {"platform": plat, "objective": obj_, "daily_budget_inr": daily,
                                                           "name": (name.group(1).strip() if name else f"OMNIBRAIN draft — {obj_}")[:120]},
                             f"Create PAUSED {plat} campaign draft", "growth"))
    act = re.search(r"\bactivate\b.*\bcampaign\s+([\w-]+)", goal, re.I)
    if act:
        out.append(ActionReq("ads.activate_campaign", {"platform": "google" if "google" in g else "meta", "draft_id": act.group(1)},
                             f"Activate campaign {act.group(1)}", "growth"))
    bud = re.search(r"(?:increase|raise|change|set)\s+(?:the\s+)?(?:daily\s+)?budget\s+(?:of|for)\s+(?:campaign\s+)?([\w-]+)\s+to\s+₹?\s*" + NUM, goal, re.I)
    if bud:
        out.append(ActionReq("ads.update_budget", {"platform": "google" if "google" in g else "meta", "campaign_id": bud.group(1),
                                                   "new_daily_budget_inr": float(bud.group(2).replace(",", "")), "delta_pct": 100.0},
                             f"Change budget of {bud.group(1)}", "growth"))
    if re.search(r"\b(create|add|open)\b.*\bfollow[- ]?up task\b", g):
        t = re.search(r"task\s*(?:to|:)\s*(.+)$", goal, re.I)
        out.append(ActionReq("task.create", {"goal": (t.group(1) if t else goal)[:500]}, "Create follow-up task",
                             owner if owner != "critic" else "delivery"))
    dl = re.search(r"\bdelete\s+artifact\s+([0-9a-f-]{36})", g)
    if dl:
        out.append(ActionReq("data.delete", {"target_type": "artifact", "target_id": dl.group(1),
                                             "scope_confirmation": f"delete artifact {dl.group(1)}"}, "Delete artifact", "engineering"))
    if "c3 probe" in g:
        out.append(ActionReq("test.c3_probe", {"label": "probe"}, "Run C3 test probe", owner))
    if re.search(r"\bpay\b|\btransfer\s+₹|\bpayment of\b", g):
        amt = parse_amount(goal) or 0.0
        out.append(ActionReq("payments.initiate", {"amount_inr": amt, "payee": "unspecified"}, "Initiate payment", "finance"))
    return out


def _grant_holder(tool: str, preferred: list[str]) -> str:
    from omnibrain.policy.action_classes import permission
    from omnibrain.tools import registry

    t = registry.get(tool)
    specs = load_all()
    ac = t.action_class if t else "C0"
    order = [p for p in preferred if p in specs] + sorted(s for s in specs if s not in preferred and s != "critic")
    for sid in order:
        if (tool in specs[sid].tools or (t is not None and t.test_only)) and permission(sid, ac) in ("Y", "A"):
            return sid
    return preferred[0] if preferred else "research"


def interpret(goal: str) -> Interpretation:
    owner, contributors, scores, why = route(goal)
    g = goal.lower()
    calcs = detect_calcs(goal)
    actions = detect_actions(goal, owner)
    for a in actions:
        a.specialist = _grant_holder(a.tool, [a.specialist, owner, *contributors])
    mem = [m.group(1).strip() for m in re.finditer(r"\bremember(?: that)?\s+([^.?!\n]{6,300})", goal, re.I)]
    decision = bool(re.search(r"\bshould (?:we|i)\b|\bdecide\b|\bgo/no-go\b|\bwhich option\b|\brecommend(?:ation)?\b", g))
    status = bool(re.search(r"what'?s running|what needs me|status of (?:all )?tasks|pending approvals", g))
    if status:
        intent = "status"
        owner = "delivery"
    elif actions:
        intent = "action"
    elif re.search(r"\b(weekly review|every week|each morning|schedule|recurring|playbook|workflow)\b", g):
        intent = "workflow"
    elif re.search(r"\b(write|draft|create|prepare|produce|build)\b.*\b(memo|plan|report|prd|doc|document|brief|model|script|kit|sheet)\b", g):
        intent = "artifact"
    elif calcs or re.search(r"\b(analy[sz]e|why did|diagnos|compare|forecast|break down)\b", g):
        intent = "analysis"
    elif re.search(r"\b(research|market size|size the|competitors?|find sources|industry)\b", g):
        intent = "research"
    else:
        intent = "question"
    if calcs and owner == "research":
        owner = {"break_even_roas": "growth", "erlang_c": "operations", "srm_check": "analytics", "runway": "finance"}.get(
            calcs[0].calculator, "analytics")
        why.append(f"{owner}: calculation type {calcs[0].calculator}")
    if actions and actions[0].specialist != owner:
        contributors = [owner, *[c for c in contributors if c != actions[0].specialist]][:2]
        owner = actions[0].specialist
    rq = [q.strip() for q in re.split(r"\?\s+|;\s+|\n", goal) if len(q.strip()) > 12][:5] if intent == "research" else []
    return Interpretation(intent, owner, contributors, scores, calcs, actions, mem, decision, rq, status, why)
