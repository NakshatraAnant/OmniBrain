"use client";
import { useEffect } from "react";

/** Registers the PWA service worker (offline read-only shell + Web Push for approvals). */
export function SWRegister() {
  useEffect(() => {
    if ("serviceWorker" in navigator && location.protocol !== "file:") {
      navigator.serviceWorker.register("/sw.js").catch(() => { /* PWA optional; app works without it */ });
    }
  }, []);
  return null;
}

export async function enablePush(vapidKey: string): Promise<PushSubscription> {
  const reg = await navigator.serviceWorker.ready;
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Notification permission was not granted");
  const pad = "=".repeat((4 - (vapidKey.length % 4)) % 4);
  const raw = atob((vapidKey + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const key = Uint8Array.from(raw, (c) => c.charCodeAt(0));
  return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
}
