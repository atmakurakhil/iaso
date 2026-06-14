"use client";
import useSWR from "swr";
import { FixDiff } from "@/components/FixDiff";
import { formatDistanceToNow } from "date-fns";
import clsx from "clsx";

const fetcher = (url: string) =>
  fetch(`${process.env.NEXT_PUBLIC_API_URL}${url}`).then((r) => r.json());

const STATUS_TABS = ["all", "verified", "deployed", "rolled_back", "pending"];

function useSearchParam(key: string): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get(key);
}

export default function HistoryPage() {
  const { data, isLoading, mutate } = useSWR("/api/fixes?limit=50", fetcher, {
    refreshInterval: 20000,
  });

  const fixes = data?.fixes ?? [];

  const pendingFixes = fixes.filter((f: any) => f.status === "pending");

  const handleApprove = async (fixId: string) => {
    await fetch(`${process.env.NEXT_PUBLIC_API_URL}/api/fixes/${fixId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved_by: "dashboard-user" }),
    });
    mutate();
    alert("Fix approved and deploying...");
  };

  return (
    <div>
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-white">Fix History</h1>
        <p className="text-slate-500 text-sm mt-1">
          Every fix Claude has applied — with before/after JSON diff
        </p>
      </div>

      {pendingFixes.length > 0 && (
        <div className="mb-6 p-4 bg-yellow-500/10 border border-yellow-500/30 rounded-xl">
          <p className="text-yellow-300 font-medium mb-2">
            ⏳ {pendingFixes.length} fix{pendingFixes.length > 1 ? "es" : ""} awaiting approval
          </p>
          <p className="text-yellow-400/70 text-sm">
            These fixes were generated but confidence was below the auto-deploy threshold.
            Review and approve from the cards below.
          </p>
        </div>
      )}

      {isLoading ? (
        <div className="space-y-4">
          {[...Array(5)].map((_, i) => (
            <div key={i} className="card p-5 h-32 animate-pulse" />
          ))}
        </div>
      ) : fixes.length === 0 ? (
        <div className="card p-12 text-center text-slate-500">
          <p className="text-4xl mb-3">🔧</p>
          <p>No fixes yet. Errors will appear here once the system detects and fixes them.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {fixes.map((fix: any) => (
            <div key={fix.id}>
              <div className="flex items-center justify-between mb-1">
                <p className="text-xs text-slate-500">
                  {fix.workflows?.name ?? fix.n8n_workflow_id} ·{" "}
                  {formatDistanceToNow(new Date(fix.created_at), { addSuffix: true })}
                </p>
                {fix.status === "pending" && (
                  <button
                    onClick={() => handleApprove(fix.id)}
                    className="px-3 py-1 text-xs rounded-lg bg-green-500/20 text-green-400 hover:bg-green-500/30 transition-colors border border-green-500/30"
                  >
                    Approve & Deploy
                  </button>
                )}
              </div>
              <FixDiff fix={fix} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
