"use client";
import { useState } from "react";
import clsx from "clsx";

interface FixDiffProps {
  fix: {
    id: string;
    fix_description: string;
    fix_type: string;
    confidence_score: number;
    status: string;
    patch_diff?: { changes_made?: string[] };
    original_workflow_json?: Record<string, unknown>;
    patched_workflow_json?: Record<string, unknown>;
    errors?: {
      error_message?: string;
      classification?: string;
      node_name?: string;
    };
  };
}

export function FixDiff({ fix }: FixDiffProps) {
  const [showJson, setShowJson] = useState(false);

  const changes = fix.patch_diff?.changes_made ?? [];
  const confidence = Math.round((fix.confidence_score ?? 0) * 100);
  const statusColor: Record<string, string> = {
    verified: "text-green-400",
    deployed: "text-blue-400",
    rolled_back: "text-red-400",
    pending: "text-yellow-400",
    failed: "text-red-500",
  };

  return (
    <div className="card p-5">
      <div className="flex items-start justify-between gap-4 mb-4">
        <div className="min-w-0">
          <p className="font-medium text-white mb-1">{fix.fix_description ?? "Fix applied"}</p>
          <div className="flex flex-wrap gap-2">
            <span className={clsx("badge", `badge-${fix.status}`)}>
              {fix.status}
            </span>
            <span className="badge badge-unknown">{fix.fix_type}</span>
            {fix.errors?.classification && (
              <span className="badge badge-degraded">{fix.errors.classification}</span>
            )}
          </div>
        </div>
        <div className="flex-shrink-0 text-right">
          <p className="text-sm font-bold text-white">{confidence}%</p>
          <p className="text-xs text-slate-500">confidence</p>
        </div>
      </div>

      {fix.errors && (
        <div className="mb-3 p-3 bg-red-500/5 border border-red-500/20 rounded-lg">
          <p className="text-xs text-slate-400 mb-1">
            Error: <span className="text-slate-300">{fix.errors.node_name ?? "unknown node"}</span>
          </p>
          <p className="text-xs text-red-400/80 truncate">{fix.errors.error_message}</p>
        </div>
      )}

      {changes.length > 0 && (
        <div className="mb-3">
          <p className="text-xs text-slate-500 uppercase tracking-wider mb-2">Changes Made</p>
          <ul className="space-y-1">
            {changes.map((change, i) => (
              <li key={i} className="flex gap-2 text-xs text-slate-300">
                <span className="text-green-400 flex-shrink-0">+</span>
                {change}
              </li>
            ))}
          </ul>
        </div>
      )}

      <button
        onClick={() => setShowJson((v) => !v)}
        className="text-xs text-indigo-400 hover:text-indigo-300 transition-colors"
      >
        {showJson ? "Hide JSON diff ↑" : "Show JSON diff ↓"}
      </button>

      {showJson && (
        <div className="mt-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div>
            <p className="text-xs text-red-400 mb-1">Before</p>
            <pre className="text-xs bg-black/30 p-3 rounded-lg overflow-auto max-h-64 text-slate-400 border border-red-500/20">
              {JSON.stringify(fix.original_workflow_json, null, 2)}
            </pre>
          </div>
          <div>
            <p className="text-xs text-green-400 mb-1">After</p>
            <pre className="text-xs bg-black/30 p-3 rounded-lg overflow-auto max-h-64 text-slate-400 border border-green-500/20">
              {JSON.stringify(fix.patched_workflow_json, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
