"""Calculator templates: each returns Python source that runs in the sandbox and sets RESULT.
Numbers in deliverables come from these executions (AT-3), never from model arithmetic.
Test vectors live in tests/unit/test_calculators.py and the Volume XVI numeric benchmarks."""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from typing import Any

_HEADER = "import math, json, statistics\nP = json.loads({params!r})\n"


def _wrap(params: dict[str, Any], body: str) -> str:
    return _HEADER.format(params=json.dumps(params)) + body


_ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
                  ast.FloorDiv, ast.USub, ast.UAdd, ast.Call, ast.Name, ast.Load)
_ALLOWED_FUNCS = {"sqrt", "log", "exp", "round", "abs", "min", "max"}


def arithmetic(params: dict[str, Any]) -> str:
    expr = str(params["expression"]).replace("^", "**").replace(",", "")
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"disallowed expression element {type(node).__name__}")
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS):
            raise ValueError("disallowed function")
        if isinstance(node, ast.Name) and node.id not in _ALLOWED_FUNCS:
            raise ValueError("names not allowed")
    return _wrap({"expression": expr}, (
        "from math import sqrt, log, exp\n"
        "value = eval(compile(P['expression'], 'expr', 'eval'), {'__builtins__': {}}, "
        "{'sqrt': sqrt, 'log': log, 'exp': exp, 'round': round, 'abs': abs, 'min': min, 'max': max})\n"
        "RESULT = {'expression': P['expression'], 'value': value}\n"))


def percentage(params: dict[str, Any]) -> str:
    return _wrap(params, "RESULT = {'base': P['base'], 'pct': P['pct'], 'value': P['base'] * P['pct'] / 100.0}\n")


def break_even_roas(params: dict[str, Any]) -> str:
    # Break-even ROAS = 1 / contribution margin ratio (Vol III). Optional ROAS comparison.
    return _wrap(params, (
        "cm = P['cm_ratio']\nbe = 1.0 / cm\nr = {'cm_ratio': cm, 'break_even_roas': round(be, 4)}\n"
        "if P.get('roas') is not None:\n    r['roas'] = P['roas']\n    r['profitable_first_order'] = P['roas'] >= be\n"
        "    r['contribution_per_100_spend'] = round(100 * (P['roas'] * cm - 1), 2)\nRESULT = r\n"))


def erlang_c(params: dict[str, Any]) -> str:
    # OPS-002: calls/h, AHT minutes, service level target (fraction answered within T seconds), shrinkage.
    return _wrap(params, (
        "lam = P['calls_per_hour'] / 3600.0\naht = P['aht_minutes'] * 60.0\nA = lam * aht\n"
        "target, T, shrink = P['service_level'], P['answer_within_s'], P.get('shrinkage', 0.0)\n"
        "def ec(N, A):\n    s = sum(A**k / math.factorial(k) for k in range(N))\n"
        "    top = A**N / math.factorial(N) * N / (N - A)\n    return top / (s + top)\n"
        "N = int(math.floor(A)) + 1\nwhile True:\n    pw = ec(N, A)\n    sl = 1 - pw * math.exp(-(N - A) * T / aht)\n"
        "    if sl >= target:\n        break\n    N += 1\n"
        "scheduled = math.ceil(N / (1 - shrink))\n"
        "RESULT = {'traffic_erlangs': round(A, 3), 'agents_on_phones': N, 'service_level': round(sl, 4), "
        "'prob_wait': round(pw, 4), 'agents_scheduled': scheduled, 'occupancy': round(A / N, 4)}\n"))


def srm_check(params: dict[str, Any]) -> str:
    # ANA-001: chi-square goodness of fit against intended split.
    return _wrap(params, (
        "obs = P['counts']\nratio = P.get('expected_ratio') or [1/len(obs)] * len(obs)\ntot = sum(obs)\n"
        "exp_ = [tot * r for r in ratio]\nchi2 = sum((o - e)**2 / e for o, e in zip(obs, exp_))\n"
        "from scipy import stats\np = float(stats.chi2.sf(chi2, df=len(obs) - 1))\n"
        "RESULT = {'chi2': round(chi2, 4), 'p_value': p, 'srm_detected': p < P.get('alpha', 0.001), "
        "'recommendation': 'Do not interpret the experiment; investigate assignment' if p < P.get('alpha', 0.001) else 'No SRM'}\n"))


def critical_path(params: dict[str, Any]) -> str:
    # DEL-001: activities [{id, duration, deps}] + optional EVM {pv, ev, ac}.
    return _wrap(params, (
        "acts = {a['id']: a for a in P['activities']}\nES, EF = {}, {}\n"
        "def ef(i):\n    if i in EF: return EF[i]\n    a = acts[i]\n    ES[i] = max([ef(d) for d in a.get('deps', [])] or [0])\n"
        "    EF[i] = ES[i] + a['duration']\n    return EF[i]\n"
        "dur = max(ef(i) for i in acts)\nLF, LS = {}, {}\nsucc = {i: [j for j in acts if i in acts[j].get('deps', [])] for i in acts}\n"
        "def lf(i):\n    if i in LF: return LF[i]\n    LF[i] = min([lf(s) - acts[s]['duration'] for s in succ[i]] or [dur])\n"
        "    LS[i] = LF[i] - acts[i]['duration']\n    return LF[i]\n"
        "for i in acts: lf(i)\ncp = [i for i in sorted(acts, key=lambda k: ES[k]) if LS[i] - ES[i] == 0]\n"
        "r = {'project_duration': dur, 'critical_path': cp, 'slack': {i: LS[i] - ES[i] for i in acts}}\n"
        "e = P.get('evm')\nif e:\n    r['spi'] = round(e['ev'] / e['pv'], 4)\n    r['cpi'] = round(e['ev'] / e['ac'], 4)\n"
        "    r['sv'] = e['ev'] - e['pv']\n    r['cv'] = e['ev'] - e['ac']\nRESULT = r\n"))


def cap_table(params: dict[str, Any]) -> str:
    # FIN-007: pre-money, investment, option pool target (post-money %) created pre-money ("pool shuffle").
    return _wrap(params, (
        "pre, inv, pool_post = P['pre_money'], P['investment'], P.get('pool_post_pct', 0.0)\nfounders = P['founder_shares']\n"
        "post = pre + inv\ninv_pct = inv / post\npool_pct = pool_post\nfounder_pct = 1 - inv_pct - pool_pct\n"
        "price_shares_total = founders / founder_pct\npps = post / price_shares_total\n"
        "RESULT = {'post_money': post, 'investor_pct': round(inv_pct * 100, 4), 'pool_pct': round(pool_pct * 100, 4), "
        "'founder_pct': round(founder_pct * 100, 4), 'price_per_share': round(pps, 6), "
        "'new_investor_shares': round(inv / pps), 'pool_shares': round(pool_pct * price_shares_total), "
        "'fully_diluted_shares': round(price_shares_total)}\n"))


def dcf(params: dict[str, Any]) -> str:
    # FIN-003 style: explicit FCFs, WACC, terminal growth (Gordon) and/or exit multiple, net debt bridge, sensitivity.
    return _wrap(params, (
        "f, w, g = P['fcf'], P['wacc'], P['terminal_growth']\n"
        "if g >= w: raise ValueError('terminal growth must be below WACC')\n"
        "def ev(w, g):\n    pv = sum(c / (1 + w)**(t + 1) for t, c in enumerate(f))\n"
        "    tv = f[-1] * (1 + g) / (w - g)\n    pvtv = tv / (1 + w)**len(f)\n    return pv + pvtv, pvtv\n"
        "e, pvtv = ev(w, g)\nnet_debt = P.get('net_debt', 0.0)\n"
        "sens = {f'{ww:.3f}|{gg:.3f}': round(ev(ww, gg)[0], 2) for ww in (w - 0.01, w, w + 0.01) for gg in (g - 0.005, g, g + 0.005) if gg < ww}\n"
        "vals = list(sens.values())\n"
        "RESULT = {'enterprise_value': round(e, 2), 'tv_share': round(pvtv / e, 4), 'equity_value': round(e - net_debt, 2), "
        "'range_low': round(min(vals), 2), 'range_high': round(max(vals), 2), 'sensitivity': sens}\n"))


def reverse_funnel(params: dict[str, Any]) -> str:
    # REV-002: revenue target, ACV and stage conversion rates → required counts (no early rounding).
    return _wrap(params, (
        "deals = P['revenue_target'] / P['acv']\nstages = P['stages']\nreq = {'closed_won': math.ceil(deals)}\ncur = deals\n"
        "for s in reversed(stages):\n    cur = cur / s['rate']\n    req[s['name']] = math.ceil(cur - 1e-9)\n"
        "cov = P.get('pipeline_coverage')\nr = {'deals_needed': math.ceil(deals), 'required': req}\n"
        "if cov: r['pipeline_value_needed'] = P['revenue_target'] * cov\nRESULT = r\n"))


def runway(params: dict[str, Any]) -> str:
    return _wrap(params, (
        "m = P['cash'] / P['net_burn_per_month']\nr = {'runway_months': round(m, 2)}\n"
        "if P.get('cac_payback_months') is not None:\n    r['payback_exceeds_runway'] = P['cac_payback_months'] > m\nRESULT = r\n"))


def payback_monte_carlo(params: dict[str, Any]) -> str:
    # STR-001 / Vol I 1.10.1: ramp 40 (month 1) → steady (month 6), AOV, food+packaging, commission range, fixed costs.
    return _wrap(params, (
        "import random\nrandom.seed(P.get('seed', 7))\ncap = P['capex']\n"
        "def profit(month, steady, comm):\n    orders = 40 + (steady - 40) * min(month - 1, 5) / 5\n"
        "    rev = orders * 30 * P['aov']\n    var = rev * (P['food_cost'] + P['packaging'] + comm)\n"
        "    return rev - var - P['fixed_costs']\n"
        "def payback(steady, comm, horizon=120):\n    cum = -cap\n    for m in range(1, horizon + 1):\n"
        "        cum += profit(m, steady, comm)\n        if cum >= 0: return m\n    return None\n"
        "base = payback(P['base_orders'], P['base_commission'])\nlow = payback(P['low_orders'], P['low_commission'])\n"
        "sims = []\nfor _ in range(P.get('n', 5000)):\n    s = random.triangular(P['low_orders'], P['high_orders'], P['base_orders'])\n"
        "    c = random.uniform(P['commission_low'], P['commission_high'])\n    pb = payback(s, c)\n    sims.append(pb if pb else 999)\n"
        "sims.sort()\np50 = sims[len(sims) // 2]\nwithin = sum(1 for x in sims if x <= P.get('target_months', 18)) / len(sims)\n"
        "RESULT = {'base_payback_months': base, 'low_case_payback_months': low, 'p50_payback_months': p50, "
        "'prob_within_target': round(within, 3), 'steady_profit_low_case': round(profit(12, P['low_orders'], P['low_commission']), 0)}\n"))


def effective_rent(params: dict[str, Any]) -> str:
    # NEG-001: effective cost per sq ft per month for each option (rent, escalation, fit-out, deposits' opportunity cost).
    return _wrap(params, (
        "out = []\nfor o in P['options']:\n    months = o['term_months']\n    rent = 0.0\n    r = o['rent_per_sqft']\n"
        "    for m in range(months):\n        if m and m % 12 == 0: r *= 1 + o.get('escalation', 0.0)\n        rent += r * o['area_sqft']\n"
        "    if o.get('rent_free_months'): rent -= o['rent_per_sqft'] * o['area_sqft'] * o['rent_free_months']\n"
        "    total = rent + o.get('extra_monthly', 0.0) * months + o.get('fitout', 0.0) + o.get('deposit', 0.0) * o.get('cost_of_capital', 0.0) * months / 12\n"
        "    out.append({'name': o['name'], 'effective_per_sqft_month': round(total / o['area_sqft'] / months, 2)})\n"
        "best = min(out, key=lambda x: x['effective_per_sqft_month'])\nRESULT = {'options': out, 'batna': best}\n"))


def descriptive_stats(params: dict[str, Any]) -> str:
    return _wrap(params, (
        "xs = [float(x) for x in P['values']]\nxs_s = sorted(xs)\n"
        "RESULT = {'n': len(xs), 'mean': statistics.fmean(xs), 'median': statistics.median(xs), "
        "'stdev': statistics.stdev(xs) if len(xs) > 1 else 0.0, 'min': xs_s[0], 'max': xs_s[-1], 'sum': sum(xs)}\n"))


def linear_forecast(params: dict[str, Any]) -> str:
    return _wrap(params, (
        "import numpy as np\ny = np.array(P['series'], dtype=float)\nx = np.arange(len(y))\nb, a = np.polyfit(x, y, 1)\n"
        "resid = y - (a + b * x)\nsd = float(np.std(resid, ddof=2)) if len(y) > 2 else 0.0\nh = P.get('horizon', 3)\n"
        "fc = [{'t': int(len(y) + i), 'p50': float(a + b * (len(y) + i)), 'p10': float(a + b * (len(y) + i) - 1.2816 * sd), "
        "'p90': float(a + b * (len(y) + i) + 1.2816 * sd)} for i in range(h)]\n"
        "RESULT = {'slope': float(b), 'intercept': float(a), 'residual_sd': sd, 'forecast': fc, 'method': 'OLS linear trend, 80% PI'}\n"))


def three_statement(params: dict[str, Any]) -> str:
    # FIN-001 (simplified driver model): revenue growth, margins, DSO/DIO/DPO, capex, depreciation; balance check each year.
    return _wrap(params, (
        "years = P['years']\nbs = dict(P['opening'])\nrev = P['revenue0']\nrows = []\n"
        "for y in range(1, years + 1):\n    rev *= 1 + P['growth']\n    cogs = rev * P['cogs_pct']\n    opex = rev * P['opex_pct']\n"
        "    dep = bs['ppe'] * P['dep_rate']\n    ebit = rev - cogs - opex - dep\n    tax = max(0.0, ebit * P['tax_rate'])\n    ni = ebit - tax\n"
        "    ar = rev * P['dso'] / 365\n    inv = cogs * P['dio'] / 365\n    ap = cogs * P['dpo'] / 365\n"
        "    d_nwc = (ar - bs['ar']) + (inv - bs['inventory']) - (ap - bs['ap'])\n    capex = rev * P['capex_pct']\n"
        "    cfo = ni + dep - d_nwc\n    cash = bs['cash'] + cfo - capex\n"
        "    bs = {'cash': cash, 'ar': ar, 'inventory': inv, 'ppe': bs['ppe'] + capex - dep, 'ap': ap, 'debt': bs['debt'],\n"
        "          'equity': bs['equity'] + ni}\n"
        "    assets = bs['cash'] + bs['ar'] + bs['inventory'] + bs['ppe']\n    le = bs['ap'] + bs['debt'] + bs['equity']\n"
        "    rows.append({'year': y, 'revenue': round(rev, 2), 'net_income': round(ni, 2), 'cfo': round(cfo, 2), 'cash': round(cash, 2),\n"
        "                 'assets': round(assets, 2), 'liabilities_equity': round(le, 2), 'balances': abs(assets - le) < 0.01})\n"
        "RESULT = {'years': rows, 'all_checks_pass': all(r['balances'] for r in rows)}\n"))


CALCULATORS: dict[str, Callable[[dict[str, Any]], str]] = {
    "arithmetic": arithmetic, "percentage": percentage, "break_even_roas": break_even_roas, "erlang_c": erlang_c,
    "srm_check": srm_check, "critical_path": critical_path, "cap_table": cap_table, "dcf": dcf, "reverse_funnel": reverse_funnel,
    "runway": runway, "payback_monte_carlo": payback_monte_carlo, "effective_rent": effective_rent,
    "descriptive_stats": descriptive_stats, "linear_forecast": linear_forecast, "three_statement": three_statement,
}


def build(calculator: str, params: dict[str, Any]) -> str:
    if calculator not in CALCULATORS:
        raise ValueError(f"unknown calculator {calculator}")
    return CALCULATORS[calculator](params)
