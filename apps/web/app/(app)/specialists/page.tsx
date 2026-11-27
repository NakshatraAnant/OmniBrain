"use client";
import Link from "next/link";
import { PageHeader } from "@/components/shell";
import { LevelBadge } from "@/components/level-badge";
import { Card, Loadable } from "@/components/ui";
import { useApi } from "@/lib/api";

export default function Specialists() {
  const s = useApi<any[]>("/v1/specialists");
  return (
    <div>
      <PageHeader title="Specialist Directory" sub="Fourteen versioned configurations of one runtime. Levels are shown only from evaluation evidence on the current config version — a config file existing is never evidence." />
      <Loadable state={s} rows={8} what="Specialists">
        {(list) => (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {list.map((x) => (
              <Link key={x.id} href={`/specialists/${x.id}`} className="block rounded-lg border border-line bg-panel p-3 hover:border-accent">
                <div className="flex items-start justify-between gap-2"><p className="font-medium">{x.catalogue_no}. {x.name}</p><span className="font-mono text-[11px] text-mute">{x.id}.{x.version}</span></div>
                <p className="mt-1 line-clamp-2 text-sm text-mute">{x.mission}</p>
                <div className="mt-2"><LevelBadge level={x.level} /></div>
                <p className="mt-2 text-xs text-mute">{x.level?.reason}</p>
                <p className="mt-2 text-xs">Domains {x.domains?.join(", ")} · {x.tools.length} tools · suites {x.evaluation_suites.join(", ")}</p>
              </Link>
            ))}
          </div>
        )}
      </Loadable>
      <Card title="How levels work" className="mt-4"><p className="text-sm text-mute">Each specialist owns Volume XVI suites. Numeric cases give L2 evidence, pipeline tasks L3, realistic tool-using cases L4. Judgement cases need a live model and a calibrated LLM judge with reviewer answer keys; until they run, the specialist stays “unverified” even if every executed case passes. Changing a config or prompt changes its hash and requires re-verification.</p></Card>
    </div>
  );
}
