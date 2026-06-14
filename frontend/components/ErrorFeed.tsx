"use client";
import useSWR from "swr";
import { formatDistanceToNow } from "date-fns";
import clsx from "clsx";

const fetcher = (url: string) =>
  fetch(`${process.env.NEXT_PUBLIC_API_URL}${url}`).then((r) => r.json());

const CLASS_LABELS: Record<string, string> = {
  api_schema_change: "API Schema",
  auth_expired: "Auth Expired",
  rate_limit: "Rate Limit",
  network_timeout: "Timeout",
  data_format_error: "Data Format",
  logic_error: "Logic Error",
  unknown: "Unknown",
};

const STATUS_COLORS: Record<string, string> = {
  detected: "text-red-400",
  classified: "text-amber-400",
  diagnosed: "text-blue-400",
  fixing: "text-indigo-400",
  fixed: "text-green-400",
  escalated: "text-orange-400",
  failed: "text-red-500",
};

function fmt(ts: string): string {
  try {
    return formatDistanceToNow(new Date(ts), { addSuffix: true });
  } catch {
    return "—";
  }
}

export function ErrorFeed() {
  const { data, isLoading } = useSWR("/api/errors?limit=30", fetcher, {
    refreshInterval: 15000,
  });

  if (isLoading) {
    return (
      <div className="card p-6 animate-pulse">
        <div className="h-4 bg-slate-800 rounded w-1/3 mb-4" />
        {[...Array(5)].map((_, i) => (
          <div key={i} className="h-12 bg-slate-800/50 rounded mb-2" />
        ))}
      </div>
    );
  }

  const errors = data?.errors ?? [];

  return (
    <div className="card overflow-hidden">
      <div className="px-5 py-4 border-b border-[#2a2a3a] flex items-center justify-between">
        <h2 className="font-semibold text-white">Live Error Feed</h2>
        <span className="text-xs text-slate-500">auto-refreshes every 15s</span>
      </div>

      {errors.length === 0 ? (
        <div className="px-5 py-12 text-center text-slate-500">
          <p className="text-3xl mb-2">✅</p>
          <p>No errors detected. All workflows healthy.</p>
        </div>
      ) : (
        <div className="divide-y divide-[#2a2a3a]">
          {errors.map((err: any) => (
            <div key={err.id} className="px-5 py-3 hover:bg-white/[0.02] transition-colors">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-sm font-medium text-white">
                      {err.workflows?.name ?? err.n8n_workflow_id}
                    </span>
                    {err.node_name && (
                      <span className="text-xs text-slate-500">→ {err.node_name}</span>
                    )}
                    {err.classification && (
                      <span className="badge badge-degraded">
                        {CLASS_LABELS[err.classification] ?? err.classification}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-400 mt-0.5 truncate">
                    {err.error_message}
                  </p>
                </div>
                <div className="flex-shrink-0 text-right">
                  <span
                    className={clsx("text-xs font-medium", STATUS_COLORS[err.status] ?? "text-slate-400")}
                  >
                    {err.status}
                  </span>
                  <p className="text-xs text-slate-600 mt-0.5">{fmt(err.created_at)}</p>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
