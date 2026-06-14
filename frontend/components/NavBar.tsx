"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";

const links = [
  { href: "/", label: "Health Board" },
  { href: "/history", label: "Fix History" },
  { href: "/escalations", label: "Escalations" },
];

export function NavBar() {
  const pathname = usePathname();
  return (
    <nav className="border-b border-[#2a2a3a] bg-[#111118]">
      <div className="max-w-7xl mx-auto px-4 flex items-center gap-8 h-14">
        <span className="font-bold text-white flex items-center gap-2">
          <span className="text-indigo-400">⚡</span>
          Self-Healing Automations
        </span>
        <div className="flex items-center gap-1 ml-4">
          {links.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className={clsx(
                "px-3 py-1.5 rounded-lg text-sm font-medium transition-colors",
                pathname === link.href
                  ? "bg-indigo-500/20 text-indigo-300"
                  : "text-slate-400 hover:text-white hover:bg-white/5"
              )}
            >
              {link.label}
            </Link>
          ))}
        </div>
      </div>
    </nav>
  );
}
