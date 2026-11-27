"""Web Push (VAPID) delivery for approval notifications. Payloads carry no sensitive data — only a title and deep link."""

from __future__ import annotations

import json
from typing import Any

from omnibrain.core.config import get_settings
from omnibrain.core.db import tenant_tx
from sqlalchemy import text


async def send_push(tenant_id: str, user_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    if not (s.vapid_private_key and s.vapid_public_key):
        return {"sent": 0, "status": "vapid_not_configured"}
    from pywebpush import WebPushException, webpush

    async with tenant_tx(tenant_id) as conn:
        subs = (await conn.execute(text("SELECT id, endpoint, p256dh, auth FROM push_subscriptions WHERE (CAST(:u AS uuid) IS NULL OR user_id = CAST(:u AS uuid))"),
                                   {"u": user_id})).all()
    sent, failed = 0, 0
    for sub in subs:
        try:
            webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}, json.dumps(payload),
                    vapid_private_key=s.vapid_private_key, vapid_claims={"sub": s.vapid_subject}, ttl=3600)
            sent += 1
        except WebPushException as e:
            failed += 1
            if e.response is not None and e.response.status_code in (404, 410):
                async with tenant_tx(tenant_id) as conn:
                    await conn.execute(text("DELETE FROM push_subscriptions WHERE id = :i"), {"i": str(sub.id)})
    return {"sent": sent, "failed": failed, "status": "ok"}
