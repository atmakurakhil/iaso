"use client";
import useSWR from "swr";
import { WorkflowCard } from "@/components/WorkflowCard";
import { ErrorFeed } from "@/components/ErrorFeed";
import { StatsBar } from "@/components/StatsBar";

const fetcher = (url: string) =>
  fetch(`${process.env.NEXT_PUBLIC_API_URL}${url}`).then((r) => r.json());

function TriggerButton() {
  const handleTrigger = async () => {
    await fetch(`${process.env.NEXT_PUBLIC_API_URL}/api/trigger-cycle`, { method: "POST" });
    alert("Healing cycle triggered — check the error feed in ~30s");
  };
  return (
    <button
      onClick={handleTrigger}
      className="px-3 py-1.5 text-xs rounded-lg bg-indigo-500/20 text-indigo-300 hover:bg-indigo-500/30 transition-colors border border-indigo-500/30"
    >
      Run cycle now
    </button>
  );
}

export default function HealthBoard() {
  const { data, isLoading } = useSWR("/api/workflows", fetcher, {
    refreshInterval: 30000,
  });

  const workflows = data?.workflows ?? [];

  const byStatus = {
    down: workflows.filter((w: any) => w.status === "down"),
    degraded: workflows.filter((w: any) => w.status === "degraded"),
    "self-healed": workflows.filter((w: any) => w.status === "self-healed"),
    healthy: workflows.filter((w: any) => w.status === "healthy"),
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-white">Health Board</h1>
          <p className="text-slate-500 text-sm mt-1">
            Monitoring {workflows.length} registered workflows
          </p>
        </div>
        <TriggerButton />
      </div>

      <StatsBar />

      <div className="grid lg:grid-cols-3 gap-6">
        {/* Left: workflow grid */}
        <div className="lg:col-span-2 space-y-6">
          {byStatus.down.length > 0 && (
            <section>
              <h2 className="text-sm font-medium text-red-400 uppercase tracking-wider mb-3">
                🔴 Down ({byStatus.down.length})
              </h2>
              <div className="grid sm:grid-cols-2 gap-3">
                {byStatus.down.map((w: any) => <WorkflowCard key={w.id} workflow={w} />)}
              </div>
            </section>
          )}

          {byStatus.degraded.length > 0 && (
            <section>
              <h2 className="text-sm font-medium text-amber-400 uppercase tracking-wider mb-3">
                🟡 Degraded ({byStatus.degraded.length})
              </h2>
              <div className="grid sm:grid-cols-2 gap-3">
                {byStatus.degraded.map((w: any) => <WorkflowCard key={w.id} workflow={w} />)}
              </div>
            </section>
          )}

          {byStatus["self-healed"].length > 0 && (
            <section>
              <h2 className="text-sm font-medium text-indigo-400 uppercase tracking-wider mb-3">
                ✨ Self-Healed ({byStatus["self-healed"].length})
              </h2>
              <div className="grid sm:grid-cols-2 gap-3">
                {byStatus["self-healed"].map((w: any) => <WorkflowCard key={w.id} workflow={w} />)}
              </div>
            </section>
          )}

          <section>
            <h2 className="text-sm font-medium text-green-400 uppercase tracking-wider mb-3">
              ✅ Healthy ({byStatus.healthy.length})
            </h2>
            {isLoading ? (
              <div className="grid sm:grid-cols-2 gap-3">
                {[...Array(4)].map((_, i) => (
                  <div key={i} className="card p-5 h-32 animate-pulse" />
                ))}
              </div>
            ) : byStatus.healthy.length === 0 ? (
              <div className="card p-6 text-center text-slate-500">
                No healthy workflows registered yet.
              </div>
            ) : (
              <div className="grid sm:grid-cols-2 gap-3">
                {byStatus.healthy.map((w: any) => <WorkflowCard key={w.id} workflow={w} />)}
              </div>
            )}
          </section>
        </div>

        {/* Right: live error feed */}
        <div className="space-y-4">
          <ErrorFeed />
        </div>
      </div>
    </div>
  );
}
