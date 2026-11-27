"use client";
import { useRouter } from "next/navigation";
import { use } from "react";
import { PageHeader } from "@/components/shell";
import { TaskView } from "@/components/task-view";

export default function TaskPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  return (
    <div>
      <PageHeader title="Task" sub="Lifecycle, plan, approvals, deliverable, verification and execution trace" />
      <TaskView taskId={id} onRetried={(n) => router.push(`/tasks/${n}`)} />
    </div>
  );
}
