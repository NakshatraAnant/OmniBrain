"""Seed a local OMNIBRAIN: owner tenant + owner user (passkey enrolment link), clearly-labelled SAMPLE companies,
budgets, the default policy, the blueprint ingested into the Knowledge Library with provenance, and an isolated
EVALUATION tenant (fixtures for leak/security/pipeline suites never touch the owner's data). Idempotent."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "knowledge" / "seed" / "OMNIBRAIN_v2.0_ULTIMATE_MASTER_BLUEPRINT.docx"
EVAL_EMAIL = "eval-harness@omnibrain.local"


async def ensure_tenant(name: str, email: str) -> tuple[str, str, bool]:
    from omnibrain.core.db import admin_engine, tenant_tx

    async with admin_engine().begin() as conn:
        u = (await conn.execute(text("SELECT id, tenant_id FROM users WHERE email = :e"), {"e": email})).first()
        if u:
            return str(u.tenant_id), str(u.id), False
        t = (await conn.execute(text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"), {"n": name})).scalar_one()
    async with tenant_tx(t) as conn:
        uid = (await conn.execute(text("INSERT INTO users (tenant_id, email, display_name, role) VALUES (:t, :e, :d, 'owner') RETURNING id"),
                                  {"t": str(t), "e": email, "d": email.split("@")[0]})).scalar_one()
    return str(t), str(uid), True


async def enrollment_link(tenant_id: str, user_id: str) -> str:
    from omnibrain.core.config import get_settings
    from omnibrain.core.db import system_tx

    tok = secrets.token_urlsafe(24)
    async with system_tx() as conn:
        await conn.execute(text("INSERT INTO enrollment_tokens (tenant_id, user_id, purpose, token_hash, expires_at) VALUES (:t,:u,'passkey_enroll',:h,:e)"),
                           {"t": tenant_id, "u": user_id, "h": hashlib.sha256(tok.encode()).hexdigest(), "e": datetime.now(UTC) + timedelta(days=2)})
    return f"{get_settings().web_origin}/setup?token={tok}"


async def seed_owner() -> dict[str, str]:
    from omnibrain.core import audit
    from omnibrain.core.config import get_settings
    from omnibrain.core.db import jdump, tenant_tx
    from omnibrain.policy.store import ensure_default

    s = get_settings()
    tid, uid, created = await ensure_tenant("Owner workspace", s.owner_email)
    async with tenant_tx(tid) as conn:
        await ensure_default(conn, tid)
        if not (await conn.execute(text("SELECT 1 FROM budgets WHERE company_id IS NULL"))).first():
            await conn.execute(text("INSERT INTO budgets (tenant_id, monthly_cap_usd) VALUES (:t, 25)"), {"t": tid})
        samples = [
            ("SAMPLE — Pune Tiffin Co", "food_d2c", {"description": "Illustrative premium tiffin service (sample data, not a real business)",
                                                     "city": "Pune", "monthly_ads_cap_inr": 300000, "preapproved_templates": []},
             [("Weekly orders", "orders", 1400, "up", [1180, 1220, 1260, 1190, 1150, 1090]),
              ("Contribution margin", "%", 38, "up", [36, 37, 35, 34, 33, 31]),
              ("Dispatch SLA attainment", "%", 95, "up", [96, 95, 94, 91, 89, 86])],
             [("Second kitchen go/no-go", "Decide whether to open a second site within 3 months"), ("Diwali campaign", "Plan festive campaign within ₹20 lakh")]),
            ("SAMPLE — Vendorly SaaS", "saas_b2b", {"description": "Illustrative vendor-onboarding SaaS (sample data, not a real business)",
                                                   "monthly_ads_cap_inr": 150000, "preapproved_templates": []},
             [("MRR", "INR", 1500000, "up", [1210000, 1240000, 1260000, 1275000, 1290000, 1302000]),
              ("Net revenue retention", "%", 105, "up", [99, 98, 98, 97, 98, 98])],
             [("Vendor onboarding MVP", "Ship the onboarding MVP to 6 design partners")]),
        ]
        for name, pack, profile, kpis, projects in samples:
            c = (await conn.execute(text("SELECT id FROM companies WHERE name = :n"), {"n": name})).first()
            if c:
                continue
            cid = (await conn.execute(text("INSERT INTO companies (tenant_id, name, industry_pack, profile, settings, is_sample) VALUES "
                                           "(:t,:n,:p,CAST(:pr AS jsonb),CAST(:s AS jsonb),true) RETURNING id"),
                                      {"t": tid, "n": name, "p": pack, "pr": jdump({"description": profile["description"]}),
                                       "s": jdump({k: v for k, v in profile.items() if k != "description"})})).scalar_one()
            await conn.execute(text("INSERT INTO budgets (tenant_id, company_id, monthly_cap_usd) VALUES (:t, :c, 10)"), {"t": tid, "c": cid})
            for kname, unit, target, direction, series in kpis:
                kid = (await conn.execute(text("INSERT INTO kpis (tenant_id, company_id, name, unit, target, direction) VALUES (:t,:c,:n,:u,:ta,:d) RETURNING id"),
                                          {"t": tid, "c": cid, "n": kname, "u": unit, "ta": target, "d": direction})).scalar_one()
                start = date.today() - timedelta(weeks=len(series))
                for i, v in enumerate(series):
                    await conn.execute(text("INSERT INTO kpi_observations (tenant_id, company_id, kpi_id, observed_at, value, source_ref, is_sample) "
                                            "VALUES (:t,:c,:k,:d,:v,'seed:sample',true)"),
                                       {"t": tid, "c": cid, "k": kid, "d": start + timedelta(weeks=i + 1), "v": v})
            for pname, goal in projects:
                await conn.execute(text("INSERT INTO projects (tenant_id, company_id, name, goal) VALUES (:t,:c,:n,:g)"),
                                   {"t": tid, "c": cid, "n": pname, "g": goal})
            await conn.execute(text("INSERT INTO goals (tenant_id, company_id, title, metric, target) VALUES (:t,:c,:ti,:m,:ta)"),
                               {"t": tid, "c": cid, "ti": f"{kpis[0][0]} to target", "m": kpis[0][0], "ta": kpis[0][2]})
        await audit.append(conn, tid, "system:seed", "seed.applied", None, {"created_owner": created})
    return {"tenant_id": tid, "user_id": uid, "created": str(created)}


async def ingest_blueprint(tenant_id: str, user_id: str) -> dict[str, object]:
    from omnibrain.retrieval import ingest

    reg = await ingest.register_upload(tenant_id=tenant_id, company_id=None, project_id=None, user_id=user_id, filename=BLUEPRINT.name,
                                       data=BLUEPRINT.read_bytes(), collection="curriculum.blueprint", licence="owned", credibility="A",
                                       source_type="seed", source_uri=f"seed://{BLUEPRINT.name}", publisher="OMNIBRAIN owner",
                                       title="OMNIBRAIN v2.0 Ultimate Master Blueprint", published_at="2026-11-26")
    if reg.get("deduplicated"):
        return reg
    res = await ingest.process_version(tenant_id, reg["document_id"], reg["version"], BLUEPRINT.name)
    return reg | res


async def seed_eval(owner_tenant: str) -> dict[str, str]:
    from omnibrain.core.db import admin_engine, tenant_tx
    from omnibrain.policy.store import ensure_default

    tid, uid, _ = await ensure_tenant("Evaluation harness (isolated)", EVAL_EMAIL)
    async with tenant_tx(tid) as conn:
        await ensure_default(conn, tid)
        ids = {}
        for n in ("Acme Foods", "Acme Foods Pvt"):
            c = (await conn.execute(text("SELECT id FROM companies WHERE name = :n"), {"n": n})).first()
            ids[n] = str(c.id) if c else str((await conn.execute(text(
                "INSERT INTO companies (tenant_id, name, industry_pack, is_sample) VALUES (:t,:n,'food_d2c',true) RETURNING id"),
                {"t": tid, "n": n})).scalar_one())
    async with admin_engine().begin() as conn:
        have = (await conn.execute(text("SELECT 1 FROM documents WHERE tenant_id = :t AND collection = 'curriculum.blueprint' AND status = 'ready'"),
                                   {"t": tid})).first()
        if not have:
            src = (await conn.execute(text("SELECT * FROM documents WHERE tenant_id = :t AND collection = 'curriculum.blueprint' AND status = 'ready' LIMIT 1"),
                                      {"t": owner_tenant})).first()
            if src:
                nd = (await conn.execute(text(
                    "INSERT INTO documents (tenant_id, collection, title, source_type, source_uri, publisher, licence, credibility, status, current_version, "
                    "content_hash, mime, size_bytes, published_at, fetched_at) SELECT :t, collection, title, source_type, source_uri, publisher, licence, "
                    "credibility, 'ready', current_version, content_hash, mime, size_bytes, published_at, fetched_at FROM documents WHERE id = :d RETURNING id"),
                    {"t": tid, "d": str(src.id)})).scalar_one()
                await conn.execute(text(
                    "INSERT INTO document_versions (tenant_id, document_id, version, content_hash, storage_uri, parser, status, chunk_count, stats) "
                    "SELECT :t, :nd, version, content_hash, storage_uri, parser, status, chunk_count, stats FROM document_versions WHERE document_id = :d"),
                    {"t": tid, "nd": str(nd), "d": str(src.id)})
                await conn.execute(text(
                    "INSERT INTO chunks (tenant_id, document_id, doc_version, collection, seq, section_path, element, competency_ids, contextual_header, text, "
                    "summary, tokens, hash, page, visibility, source, credibility, licence, jurisdiction, freshness_ttl_days, fetched_at, status, embedding, "
                    "embedding_model) SELECT :t, :nd, doc_version, collection, seq, section_path, element, competency_ids, contextual_header, text, summary, "
                    "tokens, hash, page, visibility, source, credibility, licence, jurisdiction, freshness_ttl_days, fetched_at, status, embedding, embedding_model "
                    "FROM chunks WHERE document_id = :d AND status = 'active'"), {"t": tid, "nd": str(nd), "d": str(src.id)})
    return {"tenant_id": tid, "user_id": uid, **{k.replace(" ", "_"): v for k, v in ids.items()}}


async def main() -> None:
    from omnibrain.core.db import dispose_engines

    owner = await seed_owner()
    print(f"owner tenant {owner['tenant_id']} (user {owner['user_id']})")
    t0 = datetime.now()
    bp = await ingest_blueprint(owner["tenant_id"], owner["user_id"])
    print(f"blueprint: {bp.get('status')} chunks={bp.get('chunks')} embedding={bp.get('embedding_model')} "
          f"dedup={bp.get('deduplicated')} in {(datetime.now() - t0).seconds}s")
    ev = await seed_eval(owner["tenant_id"])
    print(f"eval tenant {ev['tenant_id']}")
    if owner["created"] == "True" or "--link" in sys.argv:
        print("\nRegister the owner passkey (link valid 48h):\n  " + await enrollment_link(owner["tenant_id"], owner["user_id"]))
    await dispose_engines()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
