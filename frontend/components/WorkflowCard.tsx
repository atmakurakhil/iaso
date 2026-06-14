"use client";
import { formatDistanceToNow } from "date-fns";
import clsx from "clsx";

interface WorkflowCardProps {
  workflow: {
    id: string;
    name: string;
    status: string;
    health_score: number;
    is_active: boolean;
    errors_7d: number;
    fixes_7d: number;
    open_escalations: number;
    last_error_at: string | null;
    last_fixed_at: string | null;
    last_checked_at: string | null;
    avg_mttr_ms: number | null;
  };
}

function HealthBar({ score }: { score: number }) {
  const color =
    score >= 80 ? "bg-green-500" : score >= 50 ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="flex items-center gap-2">
      <div className="flex-1 h-1.5 bg-slate-800 rounded-full overflow-hidden">
        <div className={clsx("h-full rounded-full transition-all", color)} style={{ width: `${score}%` }} />
      </div>
      <span className="text-xs font-mono text-slate-400 w-8 text-right">{score}</span>
    </div>
  );
}

function StatusDot({ status }: { status: string }) {
  const classes: Record<string, string> = {
    healthy: "bg-green-500",
    degraded: "bg-amber-500",
    down: "bg-red-500 animate-pulse",
    "self-healed": "bg-indigo-500",
  };
  return (
    <span
      className={clsx("inline-block w-2 h-2 rounded-full", classes[status] ?? "bg-slate-500")}
    />
  );
}

function fmt(ts: string | null): string {
  if (!ts) return "never";
  try {
    return formatDistanceToNow(new Date(ts), { addSuffix: true });
  } catch {
    return "unknown";
  }
}

function mttr(ms: number | null): string {
  if (!ms) return "—";
  if (ms < 60000) return `${Math.round(ms / 1000)}s`;
  return `${Math.round(ms / 60000)}m`;
}

export function WorkflowCard({ workflow: w }: WorkflowCardProps) {
  return (
    <div className="card p-5 hover:border-[#3a3a5a] transition-colors">
      <div className="flex items-start justify-between mb-3">
        <div className="flex items-center gap-2 min-w-0">
          <StatusDot status={w.status} />
          <h3 className="font-medium text-white truncate">{w.name}</h3>
        </div>
        <div className="flex items-center gap-2 flex-shrink-0 ml-3">
          {w.open_escalations > 0 && (
            <span className="badge badge-down">
              {w.open_escalations} escalation{w.open_escalations > 1 ? "s" : ""}
            </span>
          )}
          <span className={clsx("badge", `badge-${w.status}`)}>
            {w.status.replace("-", " ")}
          </span>
        </div>
      </div>

      <HealthBar score={w.health_score} />

      <div className="mt-3 grid grid-cols-3 gap-3 text-center">
        <div>
          <p className="text-red-400 font-bold text-lg">{w.errors_7d ?? 0}</p>
          <p className="text-slate-500 text-xs">errors 7d</p>
        </div>
        <div>
          <p className="text-indigo-400 font-bold text-lg">{w.fixes_7d ?? 0}</p>
          <p className="text-slate-500 text-xs">auto-fixed 7d</p>
        </div>
        <div>
          <p className="text-emerald-400 font-bold text-lg">{mttr(w.avg_mttr_ms)}</p>
          <p className="text-slate-500 text-xs">avg MTTR</p>
        </div>
      </div>

      <div className="mt-3 pt-3 border-t border-[#2a2a3a] flex justify-between text-xs text-slate-500">
        <span>checked {fmt(w.last_checked_at)}</span>
        {w.last_fixed_at && <span>fixed {fmt(w.last_fixed_at)}</span>}
      </div>
    </div>
  );
}
