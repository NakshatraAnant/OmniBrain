"""Initial connector catalogue (Phase 4): workspace docs, accounting read, ads read + paused drafts (Meta, Google),
CRM read/write-internal (HubSpot), email drafts + governed send (mock outbox only in v1).

Live clients call the vendors' documented REST endpoints and are IMPLEMENTED BUT UNVERIFIED until an OAuth app /
credentials are configured. Mock adapters operate on connector_mock_objects and label every result _mode='mock'."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from omnibrain.core.db import jdump, tenant_tx
from omnibrain.core.errors import ExternalDependencyMissing, NotFound, ValidationFailed
from sqlalchemy import text

from ..contracts import ANY_OBJ, B, I, N, S, ToolContext, ToolContract, obj
from ..registry import register
from .base import ProviderSpec, provider, request_with_retry, resolve

# ---- providers ------------------------------------------------------------------------------------------------
provider(ProviderSpec("google_workspace", "Google Workspace (Drive/Docs)", "workspace", "oauth2",
                      ["https://www.googleapis.com/auth/drive.readonly"], "https://accounts.google.com/o/oauth2/v2/auth",
                      "https://oauth2.googleapis.com/token", "https://oauth2.googleapis.com/revoke", "https://www.googleapis.com/drive/v3",
                      100, "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "https://developers.google.com/drive/api/reference/rest/v3"))
provider(ProviderSpec("zoho_books", "Zoho Books (accounting, read-only)", "accounting", "oauth2", ["ZohoBooks.reports.READ",
                      "ZohoBooks.invoices.READ"], "https://accounts.zoho.in/oauth/v2/auth", "https://accounts.zoho.in/oauth/v2/token",
                      None, "https://www.zohoapis.in/books/v3", 60, "ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET",
                      "https://www.zoho.com/books/api/v3/", notes="India data centre endpoints"))
provider(ProviderSpec("meta_ads", "Meta Ads (read + paused drafts)", "advertising", "oauth2", ["ads_read", "ads_management"],
                      "https://www.facebook.com/v21.0/dialog/oauth", "https://graph.facebook.com/v21.0/oauth/access_token", None,
                      "https://graph.facebook.com/v21.0", 30, "META_APP_ID", "META_APP_SECRET",
                      "https://developers.facebook.com/docs/marketing-apis", webhook_header="X-Hub-Signature-256",
                      notes="Drafts are created with status PAUSED; activation is C4 and requires approval"))
provider(ProviderSpec("google_ads", "Google Ads (read + paused drafts)", "advertising", "oauth2", ["https://www.googleapis.com/auth/adwords"],
                      "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token", None,
                      "https://googleads.googleapis.com/v18", 30, "GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET",
                      "https://developers.google.com/google-ads/api/rest/overview", notes="Also needs GOOGLE_ADS_DEVELOPER_TOKEN"))
provider(ProviderSpec("hubspot", "HubSpot CRM", "crm", "oauth2", ["crm.objects.contacts.read", "crm.objects.contacts.write",
                      "crm.objects.deals.read"], "https://app.hubspot.com/oauth/authorize", "https://api.hubapi.com/oauth/v1/token", None,
                      "https://api.hubapi.com", 100, "HUBSPOT_CLIENT_ID", "HUBSPOT_CLIENT_SECRET",
                      "https://developers.hubspot.com/docs/api/crm/understanding-the-crm", webhook_header="X-HubSpot-Signature-v3"))
provider(ProviderSpec("email", "Email (drafts; send gated, mock outbox in v1)", "communications", "none", [], notes=(
    "No live email provider is wired in v1: external messaging stays draft/approval-gated (17.25). Sends go to a mock outbox.")))


# ---- mock state helpers -------------------------------------------------------------------------------------
async def mock_list(ctx: ToolContext, prov: str, otype: str) -> list[dict[str, Any]]:
    async with tenant_tx(ctx.tenant_id) as conn:
        rows = (await conn.execute(text(
            "SELECT external_id, data, status, created_at FROM connector_mock_objects WHERE company_id IS NOT DISTINCT FROM :c "
            "AND provider = :p AND object_type = :o ORDER BY created_at"), {"c": ctx.company_id, "p": prov, "o": otype})).all()
    return [{"id": r.external_id, "status": r.status, **(r.data or {})} for r in rows]


async def mock_put(ctx: ToolContext, prov: str, otype: str, data: dict[str, Any], status: str, external_id: str | None = None) -> str:
    ext = external_id or f"mock_{otype}_{uuid.uuid4().hex[:10]}"
    async with tenant_tx(ctx.tenant_id) as conn:
        await conn.execute(text(
            "INSERT INTO connector_mock_objects (tenant_id, company_id, provider, object_type, external_id, data, status) "
            "VALUES (:t, :c, :p, :o, :e, CAST(:d AS jsonb), :s) ON CONFLICT (provider, object_type, external_id) DO UPDATE "
            "SET data = connector_mock_objects.data || EXCLUDED.data, status = EXCLUDED.status, updated_at = now()"),
            {"t": ctx.tenant_id, "c": ctx.company_id, "p": prov, "o": otype, "e": ext, "d": jdump(data), "s": status})
    return ext


async def mock_get(ctx: ToolContext, prov: str, otype: str, external_id: str) -> dict[str, Any]:
    async with tenant_tx(ctx.tenant_id) as conn:
        r = (await conn.execute(text(
            "SELECT external_id, data, status FROM connector_mock_objects WHERE provider = :p AND object_type = :o AND external_id = :e "
            "AND company_id IS NOT DISTINCT FROM :c"), {"p": prov, "o": otype, "e": external_id, "c": ctx.company_id})).first()
    if r is None:
        raise NotFound(f"{otype} {external_id} not found")
    return {"id": r.external_id, "status": r.status, **(r.data or {})}


def _bearer(cred: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {cred['credential']['access_token']}"}


# ---- workspace ------------------------------------------------------------------------------------------------
async def _drive_list(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    c = await resolve(ctx.tenant_id, ctx.company_id, "google_workspace")
    if c["mode"] == "mock":
        files = await mock_list(ctx, "google_workspace", "file")
        q = (args.get("query") or "").lower()
        return {"files": [f for f in files if q in f.get("name", "").lower()][:args.get("limit", 20)], "_mode": "mock"}
    r = await request_with_retry("GET", "https://www.googleapis.com/drive/v3/files", headers=_bearer(c),
                                 params={"q": f"name contains '{args.get('query', '')}'" if args.get("query") else None,
                                         "pageSize": args.get("limit", 20), "fields": "files(id,name,mimeType,modifiedTime)"})
    return {"files": r.json().get("files", []), "_mode": "live"}


# ---- accounting -----------------------------------------------------------------------------------------------
async def _accounting_read(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    c = await resolve(ctx.tenant_id, ctx.company_id, "zoho_books")
    report = args["report"]
    if c["mode"] == "mock":
        rows = [x for x in await mock_list(ctx, "zoho_books", "report") if x.get("report") == report]
        return {"report": report, "rows": rows[0]["rows"] if rows else [], "_mode": "mock", "_sample": True}
    org = args.get("organization_id")
    if not org:
        raise ValidationFailed("organization_id required for live Zoho Books")
    path = {"profit_and_loss": "reports/profitandloss", "balance_sheet": "reports/balancesheet", "invoices": "invoices"}[report]
    r = await request_with_retry("GET", f"https://www.zohoapis.in/books/v3/{path}", headers={
        "Authorization": f"Zoho-oauthtoken {c['credential']['access_token']}"}, params={"organization_id": org})
    return {"report": report, "data": r.json(), "_mode": "live"}


# ---- ads ------------------------------------------------------------------------------------------------------
async def _ads_read(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    if c["mode"] == "mock":
        return {"campaigns": await mock_list(ctx, prov, "campaign"), "_mode": "mock"}
    if prov == "meta_ads":
        r = await request_with_retry("GET", f"https://graph.facebook.com/v21.0/act_{args['account_id']}/campaigns", headers=_bearer(c),
                                     params={"fields": "id,name,status,objective,daily_budget,insights{spend,purchase_roas}"})
        return {"campaigns": r.json().get("data", []), "_mode": "live"}
    raise ExternalDependencyMissing("Google Ads live read requires GOOGLE_ADS_DEVELOPER_TOKEN and a customer id (not configured)")


async def _ads_create_draft(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    data = {"name": args["name"], "objective": args["objective"], "daily_budget_inr": args["daily_budget_inr"],
            "platform": args["platform"], "idempotency_key": ctx.idempotency_key, "created_by_task": ctx.task_id}
    if c["mode"] == "mock":
        ext = await mock_put(ctx, prov, "campaign", data, "PAUSED", external_id="mock_cmp_" + __import__("hashlib").sha256(ctx.idempotency_key.encode()).hexdigest()[:12])
        return {"draft_id": ext, "status": "PAUSED", "external_id": ext, "_mode": "mock"}
    if prov == "meta_ads":
        obj_map = {"sales": "OUTCOME_SALES", "leads": "OUTCOME_LEADS", "traffic": "OUTCOME_TRAFFIC", "awareness": "OUTCOME_AWARENESS"}
        r = await request_with_retry("POST", f"https://graph.facebook.com/v21.0/act_{args['account_id']}/campaigns", headers=_bearer(c),
                                     data={"name": args["name"], "objective": obj_map[args["objective"]], "status": "PAUSED",
                                           "special_ad_categories": "[]"})
        return {"draft_id": r.json()["id"], "status": "PAUSED", "external_id": r.json()["id"], "_mode": "live"}
    raise ExternalDependencyMissing("Google Ads live draft creation requires developer token configuration")


async def _ads_delete_draft(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    if c["mode"] == "mock":
        cur = await mock_get(ctx, prov, "campaign", args["draft_id"])
        if cur["status"] != "PAUSED":
            raise ValidationFailed("only paused drafts can be deleted by this tool")
        await mock_put(ctx, prov, "campaign", {}, "DELETED", external_id=args["draft_id"])
        return {"draft_id": args["draft_id"], "status": "DELETED", "_mode": "mock"}
    raise ExternalDependencyMissing("live draft deletion not configured")


async def _ads_activate(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    if c["mode"] == "mock":
        await mock_get(ctx, prov, "campaign", args["draft_id"])
        await mock_put(ctx, prov, "campaign", {"activated_at": datetime.now(UTC).isoformat()}, "ACTIVE", external_id=args["draft_id"])
        return {"campaign_id": args["draft_id"], "status": "ACTIVE", "_mode": "mock"}
    raise ExternalDependencyMissing("live campaign activation is not enabled in v1 configuration")


async def _ads_update_budget(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    if c["mode"] == "mock":
        cur = await mock_get(ctx, prov, "campaign", args["campaign_id"])
        before = cur.get("daily_budget_inr")
        await mock_put(ctx, prov, "campaign", {"daily_budget_inr": args["new_daily_budget_inr"]}, cur["status"], external_id=args["campaign_id"])
        return {"campaign_id": args["campaign_id"], "before": before, "after": args["new_daily_budget_inr"], "_mode": "mock"}
    raise ExternalDependencyMissing("live budget changes are not enabled in v1 configuration")


async def _ads_pause(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    prov = "meta_ads" if args["platform"] == "meta" else "google_ads"
    c = await resolve(ctx.tenant_id, ctx.company_id, prov)
    if c["mode"] == "mock":
        await mock_put(ctx, prov, "campaign", {}, "PAUSED", external_id=args["campaign_id"])
        return {"campaign_id": args["campaign_id"], "status": "PAUSED", "_mode": "mock"}
    raise ExternalDependencyMissing("live pause not configured")


# ---- CRM ------------------------------------------------------------------------------------------------------
async def _crm_read(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    c = await resolve(ctx.tenant_id, ctx.company_id, "hubspot")
    if c["mode"] == "mock":
        return {"records": (await mock_list(ctx, "hubspot", args["object"]))[: args.get("limit", 50)], "_mode": "mock"}
    r = await request_with_retry("GET", f"https://api.hubapi.com/crm/v3/objects/{args['object']}", headers=_bearer(c),
                                 params={"limit": args.get("limit", 50)})
    return {"records": r.json().get("results", []), "_mode": "live"}


INTERNAL_FIELDS = {"omnibrain_segment", "omnibrain_score", "omnibrain_next_step", "lead_status_internal", "internal_notes"}


async def _crm_update_internal(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    bad = set(args["properties"]) - INTERNAL_FIELDS
    if bad:
        raise ValidationFailed(f"only internal fields may be written (C2): {sorted(bad)} are external-visible or pricing fields")
    c = await resolve(ctx.tenant_id, ctx.company_id, "hubspot")
    if c["mode"] == "mock":
        cur = await mock_get(ctx, "hubspot", args["object"], args["record_id"])
        before = {k: cur.get(k) for k in args["properties"]}
        await mock_put(ctx, "hubspot", args["object"], args["properties"], cur["status"] or "active", external_id=args["record_id"])
        return {"record_id": args["record_id"], "before": before, "after": args["properties"], "_mode": "mock"}
    r = await request_with_retry("PATCH", f"https://api.hubapi.com/crm/v3/objects/{args['object']}/{args['record_id']}",
                                 headers=_bearer(c), json={"properties": args["properties"]})
    return {"record_id": args["record_id"], "after": r.json().get("properties", {}), "_mode": "live"}


async def _crm_note(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    c = await resolve(ctx.tenant_id, ctx.company_id, "hubspot")
    if c["mode"] == "mock":
        ext = await mock_put(ctx, "hubspot", "note", {"record_id": args["record_id"], "body": args["body"], "internal": True}, "active")
        return {"note_id": ext, "external_id": ext, "_mode": "mock"}
    r = await request_with_retry("POST", "https://api.hubapi.com/crm/v3/objects/notes", headers=_bearer(c),
                                 json={"properties": {"hs_note_body": args["body"], "hs_timestamp": datetime.now(UTC).isoformat()}})
    return {"note_id": r.json()["id"], "external_id": r.json()["id"], "_mode": "live"}


# ---- email ----------------------------------------------------------------------------------------------------
async def _email_send(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    # v1: no live provider. The governed path (policy → approval) is real; delivery lands in a labelled mock outbox.
    c = await resolve(ctx.tenant_id, ctx.company_id, "email")
    if c["mode"] != "mock":
        raise ExternalDependencyMissing("live email sending is out of scope for v1 (17.25)")
    ext = await mock_put(ctx, "email", "outbox", {"to": args["to"], "subject": args["subject"], "body": args["body"],
                                                  "template_id": args.get("template_id"), "sent_at": datetime.now(UTC).isoformat(),
                                                  "idempotency_key": ctx.idempotency_key}, "SENT_TO_MOCK_OUTBOX")
    return {"message_id": ext, "external_id": ext, "status": "SENT_TO_MOCK_OUTBOX", "_mode": "mock"}


PLATFORM = {"enum": ["meta", "google"]}
for c in [
    ToolContract("workspace.docs.list", "1.0.0", "List files in the connected Google Drive (read-only).", "C0",
                 obj({"query": S, "limit": I}), obj({"files": {"type": "array"}}, ["files"], True), _drive_list, "connector",
                 ["research", "strategy", "product", "legal", "delivery", "people"], 60, 30, connector="google_workspace",
                 untrusted_output=True),
    ToolContract("accounting.read", "1.0.0", "Read accounting reports (P&L, balance sheet, invoices). Read-only.", "C0",
                 obj({"report": {"enum": ["profit_and_loss", "balance_sheet", "invoices"]}, "organization_id": S}, ["report"]),
                 obj({"report": S}, ["report"], True), _accounting_read, "connector", ["finance", "analytics", "strategy"], 60, 30,
                 connector="zoho_books"),
    ToolContract("ads.read", "1.0.0", "Read ad campaigns and performance from Meta or Google Ads.", "C0",
                 obj({"platform": PLATFORM, "account_id": S}, ["platform"]), obj({"campaigns": {"type": "array"}}, ["campaigns"], True),
                 _ads_read, "connector", ["growth", "analytics", "finance"], 30, 30, connector="ads"),
    ToolContract("ads.create_campaign_draft", "1.2.0", "Create a PAUSED campaign draft on the ads platform. Never activates.", "C1",
                 obj({"company_id": S, "platform": PLATFORM, "objective": {"enum": ["sales", "leads", "traffic", "awareness"]},
                      "daily_budget_inr": {"type": "number", "minimum": 100, "maximum": 100000}, "name": {"type": "string", "maxLength": 120},
                      "account_id": S}, ["company_id", "platform", "objective", "daily_budget_inr", "name"]),
                 obj({"draft_id": S, "status": {"const": "PAUSED"}}, ["draft_id", "status"], True), _ads_create_draft, "connector",
                 ["growth"], 30, 30, "required", "ads.delete_campaign_draft", connector="ads", reversibility="Delete draft"),
    ToolContract("ads.delete_campaign_draft", "1.0.0", "Delete a PAUSED campaign draft (compensation for create).", "C1",
                 obj({"platform": PLATFORM, "draft_id": S}, ["platform", "draft_id"]), obj({"status": S}, ["status"], True),
                 _ads_delete_draft, "connector", ["growth"], 30, 30, "required", connector="ads"),
    ToolContract("ads.activate_campaign", "1.0.0", "Activate a paused campaign (spends money). Budget-affecting.", "C4",
                 obj({"platform": PLATFORM, "draft_id": S, "daily_budget_inr": N}, ["platform", "draft_id"]),
                 obj({"status": S}, ["status"], True), _ads_activate, "connector", ["growth"], 10, 30, "required", "ads.pause_campaign",
                 audit="full", connector="ads", reversibility="Pause campaign (spend already incurred is not recoverable)"),
    ToolContract("ads.pause_campaign", "1.0.0", "Pause an active campaign.", "C1",
                 obj({"platform": PLATFORM, "campaign_id": S}, ["platform", "campaign_id"]), obj({"status": S}, ["status"], True),
                 _ads_pause, "connector", ["growth"], 30, 30, "required", connector="ads"),
    ToolContract("ads.update_budget", "1.0.0", "Change a campaign's daily budget. Budget-affecting.", "C4",
                 obj({"platform": PLATFORM, "campaign_id": S, "new_daily_budget_inr": N, "delta_pct": N, "projected_inr": N},
                     ["platform", "campaign_id", "new_daily_budget_inr", "delta_pct"]),
                 obj({"before": {}, "after": {}}, [], True), _ads_update_budget, "connector", ["growth"], 10, 30, "required",
                 audit="full", connector="ads", reversibility="Revert to previous budget"),
    ToolContract("crm.read", "1.0.0", "Read CRM records (contacts, deals, companies).", "C0",
                 obj({"object": {"enum": ["contacts", "deals", "companies"]}, "limit": I}, ["object"]),
                 obj({"records": {"type": "array"}}, ["records"], True), _crm_read, "connector",
                 ["revenue", "growth", "analytics", "delivery"], 100, 30, connector="hubspot", untrusted_output=True),
    ToolContract("crm.add_internal_note", "1.0.0", "Add an internal note to a CRM record (not visible to the customer).", "C1",
                 obj({"record_id": S, "body": {"type": "string", "maxLength": 5000}}, ["record_id", "body"]),
                 obj({"note_id": S}, ["note_id"], True), _crm_note, "connector", ["revenue"], 60, 30, "required", connector="hubspot"),
    ToolContract("crm.update_internal_field", "1.0.0", "Update internal-only CRM fields (segment, score, next step).", "C2",
                 obj({"object": {"enum": ["contacts", "deals", "companies"]}, "record_id": S, "properties": ANY_OBJ},
                     ["object", "record_id", "properties"]), obj({"after": {}}, [], True), _crm_update_internal, "connector",
                 ["revenue"], 60, 30, "required", connector="hubspot", reversibility="Previous values recorded (before/after)"),
    ToolContract("email.send", "1.0.0", "Send an email to external recipients. External communication (irreversible).", "C3",
                 obj({"to": {"type": "array", "items": S, "minItems": 1, "maxItems": 50}, "subject": S, "body": S, "template_id": S,
                      "recipients_count": I}, ["to", "subject", "body"]), obj({"message_id": S}, ["message_id"], True), _email_send,
                 "connector", ["revenue", "growth", "negotiation", "people", "delivery", "operations"], 20, 30, "required", audit="full",
                 connector="email", channel="email", reversibility="Not reversible once sent"),
    ToolContract("payments.initiate", "0.0.0", "Initiate a payment. NOT AVAILABLE in v1 (money-moving connectors out of scope).",
                 "C5", obj({"amount_inr": N, "payee": S}, ["amount_inr", "payee"]), obj({}, [], True), None, "connector", [],
                 1, 30, "required", audit="full", implemented=False, reversibility="Usually irreversible"),
    ToolContract("deploy.production", "0.0.0", "Deploy to production. Requires change window + rollback plan. Not wired in v1.",
                 "C7", obj({"service": S, "version": S, "rollback_plan": S}, ["service", "version"]), obj({}, [], True), None,
                 "connector", ["engineering"], 1, 60, "required", audit="full", implemented=False, reversibility="Rollback plan"),
]:
    register(c)


B  # noqa: B018 - re-exported schema helper kept for connector authors
