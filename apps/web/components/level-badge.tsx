"use client";
import { Badge, Status } from "./ui";

/** Evidence-backed specialist level: status from latest eval runs on the CURRENT config hash, never from config alone. */
export function LevelBadge({ level }: { level?: any }) {
  if (!level) return <Status value="unverified" />;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <Status value={level.status} />
      {level.evidence_level && <Badge tone="accent" title="Highest level with passing evidence on the current config">evidence {level.evidence_level}</Badge>}
      <Badge title="Required before autonomous output">needs {level.required_level}</Badge>
    </span>
  );
}
