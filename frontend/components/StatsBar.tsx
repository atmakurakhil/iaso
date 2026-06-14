"use client";
import useSWR from "swr";

const fetcher = (url: string) =>
  fetch(`${process.env.NEXT_PUBLIC_API_URL}${url}`).then((r) => r.json());

function StatCard({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="card p-5">
      <p className="text-slate-400 text-xs uppercase tracking-wider mb-1">{label}</p>
      <p className="text-3xl font-bold text-white">{value ?? "—"}</p>
      {sub && <p className="text-slate-500 text-xs mt-1">{sub}</p>}
    </div>
  );
}

function formatMttr(ms: number | null): string {
  if (!ms) return "—";
  if (ms < 60000) return `${Math.round(ms / 1000)}s`;
  return `${Math.round(ms / 60000)}m`;
}

export function StatsBar() {
  const { data } = useSWR("/api/stats", fetcher, { refreshInterval: 30000 });
  const s = data?.summary ?? {};

  const autoFixRate =
    s.total_errors > 0
      ? Math.round((s.total_auto_fixed / s.total_errors) * 100)
      : 0;

  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4 mb-8">
      <StatCard label="Total Errors" value={s.total_errors ?? 0} />
      <StatCard label="Auto-Fixed" value={s.total_auto_fixed ?? 0} />
      <StatCard label="Escalated" value={s.total_escalated ?? 0} />
      <StatCard label="Fix Rate" value={`${autoFixRate}%`} sub="last all-time" />
      <StatCard label="MTTR" value={formatMttr(s.avg_mttr_ms)} sub="mean time to recovery" />
      <StatCard label="Last 24h" value={s.errors_24h ?? 0} sub={`${s.fixes_24h ?? 0} fixed`} />
    </div>
  );
}
