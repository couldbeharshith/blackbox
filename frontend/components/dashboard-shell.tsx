"use client";

import { Activity, ArrowUpRight, Boxes, FlaskConical, GitBranch, History, ListFilter, Radio } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Brand } from "@/components/brand";
import { useLive } from "@/lib/api";
import type { Infrastructure } from "@/lib/types";

export const sections = [
  { href: "/dashboard", title: "Overview", icon: Activity },
  { href: "/dashboard/topology", title: "Service Topology", icon: GitBranch },
  { href: "/dashboard/chaos", title: "Chaos Lab", icon: FlaskConical },
  { href: "/dashboard/infrastructure", title: "Infrastructure", icon: Boxes },
  { href: "/dashboard/telemetry", title: "Telemetry Explorer", icon: ListFilter },
  { href: "/dashboard/history", title: "Experiment History", icon: History },
];

export function DashboardShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const active = sections.find((section) => section.href === pathname) ?? sections[0];
  const state = useLive<Infrastructure>("infrastructure", 12000);
  const mode = state.data?.mode === "kubernetes" ? "kind cluster" : "Local services";
  return <div className="dash-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="sidebar">
      <div className="sidebar-brand"><Brand /><span>Observability lab</span></div>
      <nav aria-label="Dashboard navigation">{sections.map(({ href, title, icon: Icon }) => <Link href={href} key={href} aria-current={active.href === href ? "page" : undefined}><Icon size={18} /><span>{title}</span></Link>)}</nav>
      <div className="sidebar-bottom"><Link href="/dashboard/telemetry#provisioned-dashboards"><Radio size={17} /> Grafana views <ArrowUpRight size={14} /></Link></div>
    </aside>
    <div className="dash-content">
      <header className="dash-top"><span><Link href="/dashboard">Workspace</Link> <i>/</i> {active.title}</span><span className={`environment-state ${state.data ? "environment-online" : ""}`}><i />{state.error ? "Disconnected" : state.data ? mode : "Connecting"}</span></header>
      <main id="main-content" className="dash-main">{children}</main>
    </div>
  </div>;
}
