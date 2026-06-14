"use client";
import useSWR from "swr";
import { formatDistanceToNow } from "date-fns";
import clsx from "clsx";

const fetcher = (url: string) =>
  fetch(`${process.env.NEXT_PUBLIC_API_URL}${url}`).then((r) => r.json());

const CLASS_LABELS: Record<string, string> = {
  api_schema_change: "API Schema Changed",
  auth_expired: "Auth Expired",
  rate_limit: "Rate Limited",
  network_timeout: "Network Timeout",
  data_format_error: "Data Format Error",
  logic_error: "Logic Error",
  unknown: "Unknown",
};

function EscalationCard({ esc, onAck }: { esc: any; onAck: (id: string, status: string) => void }) {
  const diagnosis = esc.diagnosis ?? {};
  const manualSteps: string[] = esc.manual_steps ?? diagnosis.manual_steps ?? [];
  const proposedFix = esc.proposed_fix ?? diagnosis.proposed_fix?.description;

  return (
    <div className="card p-5">
      <div className="flex items-start justify-between gap-4 mb-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <h3 className="font-medium text-white">{esc.workflows?.name ?? esc.n8n_workflow_id}</h3>
            <span className={clsx("badge", `badge-${esc.status}`)}>
              {esc.status}
            </span>
          </div>
          <div className="flex gap-2 flex-wrap">
            {esc.errors?.classification && (
              <span className="badge badge-degraded">
                {CLASS_LABELS[esc.errors.classification] ?? esc.errors.classification}
              </span>
            )}
            {esc.errors?.node_name && (
              <span className="text-xs text-slate-500">node: {esc.errors.node_name}</span>
            )}
          </div>
        </div>
        <p className="text-xs text-slate-500 flex-shrink-0">
          {formatDistanceToNow(new Date(esc.created_at), { addSuffix: true })}
        </p>
      </div>

      {/* Why it was escalated */}
      <div className="mb-3 p-3 bg-red-500/5 border border-red-500/10 rounded-lg">
        <p className="text-xs text-slate-500 mb-1 uppercase tracking-wider">Reason</p>
        <p className="text-sm text-slate-300">{esc.reason}</p>
      </div>

      {/* Error message */}
      {esc.errors?.error_message && (
        <div className="mb-3">
          <p className="text-xs text-slate-500 mb-1 uppercase tracking-wider">Error</p>
          <p className="text-xs text-red-400/80 bg-black/20 p-2 rounded">{esc.errors.error_message}</p>
        </div>
      )}

      {/* Root cause */}
      {diagnosis.cause && (
        <div className="mb-3">
          <p className="text-xs text-slate-500 mb-1 uppercase tracking-wider">Root Cause (Claude)</p>
          <p className="text-sm text-slate-300">{diagnosis.cause}</p>
        </div>
      )}

      {/* Manual steps */}
      {manualSteps.length > 0 && (
        <div className="mb-3">
          <p className="text-xs text-slate-500 mb-2 uppercase tracking-wider">Recommended Steps</p>
          <ol className="space-y-1">
            {manualSteps.map((step: string, i: number) => (
              <li key={i} className="flex gap-2 text-sm text-slate-300">
                <span className="text-indigo-400 font-mono text-xs flex-shrink-0 mt-0.5">
                  {i + 1}.
                </span>
                {step}
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* Proposed fix (if any) */}
      {proposedFix && (
        <div className="mb-4 p-3 bg-indigo-500/5 border border-indigo-500/20 rounded-lg">
          <p className="text-xs text-slate-500 mb-1 uppercase tracking-wider">
            Claude&apos;s Proposed Fix
          </p>
          <p className="text-sm text-indigo-300 italic">{proposedFix}</p>
        </div>
      )}

      {/* Actions */}
      {esc.status === "open" && (
        <div className="flex gap-2 pt-3 border-t border-[#2a2a3a]">
          <button
            onClick={() => onAck(esc.id, "acknowledged")}
            className="px-3 py-1.5 text-xs rounded-lg bg-yellow-500/20 text-yellow-400 hover:bg-yellow-500/30 transition-colors border border-yellow-500/30"
          >
            Acknowledge
          </button>
          <button
            onClick={() => onAck(esc.id, "resolved")}
            className="px-3 py-1.5 text-xs rounded-lg bg-green-500/20 text-green-400 hover:bg-green-500/30 transition-colors border border-green-500/30"
          >
            Mark Resolved
          </button>
          <button
            onClick={() => onAck(esc.id, "dismissed")}
            className="px-3 py-1.5 text-xs rounded-lg bg-slate-500/20 text-slate-400 hover:bg-slate-500/30 transition-colors border border-slate-500/30"
          >
            Dismiss
          </button>
        </div>
      )}

      {esc.acknowledged_by && (
        <p className="text-xs text-slate-500 mt-2">
          Handled by {esc.acknowledged_by}
          {esc.acknowledged_at
            ? ` · ${formatDistanceToNow(new Date(esc.acknowledged_at), { addSuffix: true })}`
            : ""}
        </p>
      )}
    </div>
  );
}

export default function EscalationsPage() {
  const { data, isLoading, mutate } = useSWR("/api/escalations?status=open&limit=50", fetcher, {
    refreshInterval: 20000,
  });

  const escalations = data?.escalations ?? [];

  const handleAck = async (id: string, status: string) => {
    await fetch(`${process.env.NEXT_PUBLIC_API_URL}/api/escalations/${id}/acknowledge`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ acknowledged_by: "dashboard-user", status }),
    });
    mutate();
  };

  return (
    <div>
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-white">Escalation Queue</h1>
        <p className="text-slate-500 text-sm mt-1">
          Errors that require human intervention — with Claude&apos;s diagnosis and recommended steps
        </p>
      </div>

      {isLoading ? (
        <div className="space-y-4">
          {[...Array(3)].map((_, i) => (
            <div key={i} className="card p-5 h-48 animate-pulse" />
          ))}
        </div>
      ) : escalations.length === 0 ? (
        <div className="card p-12 text-center text-slate-500">
          <p className="text-4xl mb-3">🎉</p>
          <p>No open escalations. The system is handling everything automatically.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {escalations.map((esc: any) => (
            <EscalationCard key={esc.id} esc={esc} onAck={handleAck} />
          ))}
        </div>
      )}
    </div>
  );
}
