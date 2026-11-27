"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BrandMark, Icon, type IconName } from "@/components/icons";
import { Button, ErrorCard, inputCls } from "@/components/ui";
import { api } from "@/lib/api";
import { loginWithPasskey, passkeysSupported } from "@/lib/webauthn";

const PILLARS: { icon: IconName; title: string; body: string }[] = [
  { icon: "brain", title: "14 specialists, one brain", body: "Plans, routes and verifies work across finance, growth, operations and more." },
  { icon: "shield", title: "Governed by policy", body: "Every action is classed C0–C8; anything consequential waits for your approval." },
  { icon: "scroll", title: "Evidence, not vibes", body: "Answers cite their sources; every step lands in a hash-chained audit log." },
];

function Login() {
  const router = useRouter();
  const next = useSearchParams().get("next") || "/";
  const [cfg, setCfg] = useState<any>();
  const [email, setEmail] = useState("owner@omnibrain.local");
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const [supported, setSupported] = useState(true);
  useEffect(() => { setSupported(passkeysSupported()); api("/v1/auth/config").then(setCfg).catch(setErr); }, []);
  const go = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(undefined);
    try { await fn(); router.replace(next); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  return (
    <main className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section aria-label="About OMNIBRAIN" className="relative hidden overflow-hidden bg-[rgb(10_11_24)] p-12 text-white lg:flex lg:flex-col">
        <div aria-hidden className="pointer-events-none absolute inset-0">
          <div className="absolute -left-24 -top-24 h-[28rem] w-[28rem] rounded-full bg-[rgb(99_102_241/.45)] blur-[110px]" />
          <div className="absolute -bottom-32 right-0 h-[26rem] w-[26rem] rounded-full bg-[rgb(168_85_247/.35)] blur-[120px]" />
          <div className="absolute inset-0 opacity-[.18] [background-image:radial-gradient(rgb(255_255_255/.5)_1px,transparent_1px)] [background-size:22px_22px]" />
        </div>
        <div className="relative flex items-center gap-3">
          <BrandMark size={38} />
          <div><p className="text-[15px] font-semibold tracking-[.04em]">OMNIBRAIN</p><p className="text-xs text-white/60">v2.0 · governed intelligence</p></div>
        </div>
        <div className="relative mt-auto max-w-xl">
          <p className="text-[42px] font-semibold leading-[1.08] tracking-[-0.03em]">
            Your business,<br /><span className="bg-gradient-to-r from-indigo-300 via-violet-300 to-fuchsia-300 bg-clip-text text-transparent">thinking out loud.</span>
          </p>
          <p className="mt-4 max-w-md text-[15px] leading-relaxed text-white/70">A governed intelligence runtime that researches, analyses and acts under your policies — and shows its work every step of the way.</p>
          <ul className="mt-10 grid gap-4">
            {PILLARS.map((p) => (
              <li key={p.title} className="flex gap-3.5 rounded-2xl border border-white/10 bg-white/[.04] p-4 backdrop-blur">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white/10 text-indigo-200"><Icon name={p.icon} size={18} /></span>
                <span><span className="block text-sm font-semibold">{p.title}</span><span className="block text-[13px] text-white/60">{p.body}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-10 text-xs text-white/40">Passkey sign-in · CSRF-protected sessions · per-tenant row-level security</p>
      </section>

      <section className="flex items-center justify-center p-5 sm:p-10">
        <div className="animate-in w-full max-w-[400px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><BrandMark size={36} /><p className="text-[15px] font-semibold tracking-[.04em]">OMNIBRAIN</p></div>
          <h1 className="text-[26px] font-semibold tracking-[-0.02em]">Sign in to OMNIBRAIN</h1>
          <p className="mt-1.5 text-sm text-mute">Use your passkey (WebAuthn): phishing-resistant, and there&apos;s no password to leak.</p>

          <div className="surface mt-7 p-5">
            <label className="block text-[12px] font-medium text-mute" htmlFor="email">Email (optional for discoverable passkeys)</label>
            <input id="email" className={`${inputCls} mt-1.5`} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username webauthn" />
            <Button variant="primary" className="mt-4 h-10 w-full text-sm" busy={busy} disabled={!supported} onClick={() => go(() => loginWithPasskey(email))}>
              <Icon name="key" /> Sign in with passkey
            </Button>
            {!supported && <p className="mt-2 text-xs text-bad">This browser does not support passkeys.</p>}
            {cfg?.oidc_configured && <Button className="mt-2 h-10 w-full" onClick={() => go(async () => { const r = await api<any>("/v1/auth/oidc/start"); location.href = r.authorize_url; })}>Sign in with identity provider</Button>}
            {cfg?.dev_login_enabled && (
              <div className="mt-5 rounded-xl border border-warn/30 bg-warn/[.07] p-3">
                <p className="flex items-start gap-2 text-xs text-warn"><Icon name="alert" size={14} className="mt-px shrink-0" />Development login is enabled (OMNIBRAIN_ENV={cfg.env}). Never enable it in production.</p>
                <Button className="mt-2.5 w-full" busy={busy} onClick={() => go(() => api("/v1/auth/dev-login", { json: { email } }))}>Dev login (no passkey)</Button>
              </div>
            )}
            <div className="mt-3"><ErrorCard error={err} what="Sign-in failed" /></div>
          </div>
          <p className="mt-5 text-xs text-mute">First time? Use the enrolment link printed by <code className="rounded bg-bg-2 px-1 font-mono">scripts/seed.py</code> to register your passkey.</p>
          {cfg && <p className="mt-2 text-[11px] text-mute">Sessions expire after {cfg.session_idle_minutes} min idle / {cfg.session_absolute_hours} h absolute.</p>}
        </div>
      </section>
    </main>
  );
}
export default function Page() { return <Suspense><Login /></Suspense>; }
