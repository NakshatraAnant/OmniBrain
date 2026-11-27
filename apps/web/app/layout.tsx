import type { Metadata, Viewport } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import { SWRegister } from "@/components/sw-register";

export const metadata: Metadata = {
  title: { default: "OMNIBRAIN", template: "%s · OMNIBRAIN" },
  description: "Governed business-intelligence runtime",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg" },
};
export const viewport: Viewport = {
  themeColor: [{ media: "(prefers-color-scheme: light)", color: "#f5f6fa" }, { media: "(prefers-color-scheme: dark)", color: "#090b14" }],
  width: "device-width",
  initialScale: 1,
};

// Applied before first paint so a dark-theme viewer never sees a light flash.
const THEME_BOOT = `try{var t=localStorage.getItem("ob-theme")||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");if(t==="dark")document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_BOOT }} /></head>
      <body className="app-backdrop min-h-screen text-[14.5px]">
        {children}
        <SWRegister />
      </body>
    </html>
  );
}
