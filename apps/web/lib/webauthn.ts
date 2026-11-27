"use client";
// WebAuthn (passkey) ceremonies against the OMNIBRAIN API. Converts the JSON options produced by py_webauthn into
// browser credential requests and serialises the authenticator response back to JSON.
import { api } from "./api";

const b64uToBuf = (s: string): ArrayBuffer => {
  const pad = "=".repeat((4 - (s.length % 4)) % 4);
  const bin = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
};
const bufToB64u = (b: ArrayBuffer | null): string | null => {
  if (!b) return null;
  let s = "";
  new Uint8Array(b).forEach((x) => (s += String.fromCharCode(x)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

export const passkeysSupported = (): boolean => typeof window !== "undefined" && !!window.PublicKeyCredential;

function credToJSON(c: PublicKeyCredential): Record<string, unknown> {
  const r = c.response as AuthenticatorAttestationResponse & AuthenticatorAssertionResponse;
  const response: Record<string, unknown> = { clientDataJSON: bufToB64u(r.clientDataJSON) };
  if ("attestationObject" in r && r.attestationObject) {
    response.attestationObject = bufToB64u(r.attestationObject);
    response.transports = typeof r.getTransports === "function" ? r.getTransports() : [];
  }
  if ("authenticatorData" in r && r.authenticatorData) {
    response.authenticatorData = bufToB64u(r.authenticatorData);
    response.signature = bufToB64u(r.signature);
    response.userHandle = bufToB64u(r.userHandle);
  }
  return { id: c.id, rawId: bufToB64u(c.rawId), type: c.type, response, clientExtensionResults: c.getClientExtensionResults(),
    authenticatorAttachment: (c as any).authenticatorAttachment ?? null };
}

export async function registerPasskey(enrollmentToken?: string, name = "Passkey"): Promise<void> {
  const { challenge_id, options } = await api<any>("/v1/auth/register/options", { json: { enrollment_token: enrollmentToken } });
  const publicKey: PublicKeyCredentialCreationOptions = {
    ...options, challenge: b64uToBuf(options.challenge), user: { ...options.user, id: b64uToBuf(options.user.id) },
    excludeCredentials: (options.excludeCredentials || []).map((c: any) => ({ ...c, id: b64uToBuf(c.id) })),
  };
  const cred = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential;
  await api("/v1/auth/register/verify", { json: { challenge_id, credential: credToJSON(cred), enrollment_token: enrollmentToken, name } });
}

async function assertion(path: string, verify: string, body: unknown): Promise<void> {
  const { challenge_id, options } = await api<any>(path, { json: body });
  const publicKey: PublicKeyCredentialRequestOptions = {
    ...options, challenge: b64uToBuf(options.challenge),
    allowCredentials: (options.allowCredentials || []).map((c: any) => ({ ...c, id: b64uToBuf(c.id) })),
  };
  const cred = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential;
  await api(verify, { json: { challenge_id, credential: credToJSON(cred) } });
}

export const loginWithPasskey = (email?: string) => assertion("/v1/auth/login/options", "/v1/auth/login/verify", { email: email || null });
export const stepUp = () => assertion("/v1/auth/step-up/options", "/v1/auth/step-up/verify", {});
