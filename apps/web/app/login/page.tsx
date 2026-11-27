"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Button, ErrorCard, inputCls } from "@/components/ui";
import { api } from "@/lib/api";
import { loginWithPasskey, passkeysSupported } from "@/lib/webauthn";

function Login() {
  const router = useRouter();
  const next = useSearchParams().get("next") || "/";
  const [cfg, setCfg] = useState<any>();
  const [email, setEmail] = useState("owner@omnibrain.local");
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  useEffect(() => { api("/v1/auth/config").then(setCfg).catch(setErr); }, []);
  const go = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(undefined);
    try { await fn(); router.replace(next); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <div className="w-full max-w-sm rounded-lg border border-line bg-panel p-6">
        <div className="mb-5 flex items-center gap-2">
          <span className="grid h-8 w-8 place-items-center rounded bg-accent font-mono font-bold text-white" aria-hidden>Ω</span>
          <div><h1 className="font-semibold">Sign in to OMNIBRAIN</h1><p className="text-xs text-mute">Passkey (WebAuthn) — phishing-resistant</p></div>
        </div>
        <label className="block text-xs text-mute" htmlFor="email">Email (optional for discoverable passkeys)</label>
        <input id="email" className={`${inputCls} mt-1`} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username webauthn" />
        <Button variant="primary" className="mt-3 w-full" busy={busy} disabled={!passkeysSupported()} onClick={() => go(() => loginWithPasskey(email))}>
          Sign in with passkey
        </Button>
        {!passkeysSupported() && <p className="mt-2 text-xs text-bad">This browser does not support passkeys.</p>}
        {cfg?.oidc_configured && <Button className="mt-2 w-full" onClick={() => go(async () => { const r = await api<any>("/v1/auth/oidc/start"); location.href = r.authorize_url; })}>Sign in with identity provider</Button>}
        {cfg?.dev_login_enabled && (
          <div className="mt-4 rounded border border-warn/40 bg-warn/5 p-2">
            <p className="text-xs text-warn">Development login is enabled (OMNIBRAIN_ENV={cfg.env}). Never enable in production.</p>
            <Button className="mt-2 w-full" busy={busy} onClick={() => go(() => api("/v1/auth/dev-login", { json: { email } }))}>Dev login (no passkey)</Button>
          </div>
        )}
        <p className="mt-4 text-xs text-mute">First time? Use the enrolment link printed by <code>scripts/seed.py</code> to register your passkey.</p>
        <div className="mt-3"><ErrorCard error={err} what="Sign-in failed" /></div>
        {cfg && <p className="mt-3 text-[11px] text-mute">Sessions expire after {cfg.session_idle_minutes} min idle / {cfg.session_absolute_hours} h absolute.</p>}
      </div>
    </main>
  );
}
export default function Page() { return <Suspense><Login /></Suspense>; }
