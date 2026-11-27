"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Button, ErrorCard, inputCls } from "@/components/ui";
import { passkeysSupported, registerPasskey } from "@/lib/webauthn";

function Setup() {
  const token = useSearchParams().get("token") || "";
  const router = useRouter();
  const [name, setName] = useState("My laptop");
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <div className="w-full max-w-sm rounded-lg border border-line bg-panel p-6">
        <h1 className="font-semibold">Register your passkey</h1>
        <p className="mt-1 text-sm text-mute">This one-time enrolment link binds a passkey (Touch ID, Windows Hello, a security key or your phone) to the owner account.</p>
        {!token && <p className="mt-3 text-sm text-bad">Missing enrolment token. Run <code>python scripts/seed.py --link</code> to create a new link.</p>}
        <label className="mt-4 block text-xs text-mute" htmlFor="pk-name">Passkey name</label>
        <input id="pk-name" className={`${inputCls} mt-1`} value={name} onChange={(e) => setName(e.target.value)} />
        <Button variant="primary" className="mt-3 w-full" busy={busy} disabled={!token || !passkeysSupported()}
          onClick={async () => { setBusy(true); setErr(undefined); try { await registerPasskey(token, name); router.replace("/"); } catch (e) { setErr(e as Error); } finally { setBusy(false); } }}>
          Create passkey
        </Button>
        <div className="mt-3"><ErrorCard error={err} what="Registration failed" /></div>
      </div>
    </main>
  );
}
export default function Page() { return <Suspense><Setup /></Suspense>; }
