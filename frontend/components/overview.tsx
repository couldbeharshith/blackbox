"use client";

import { Activity, ArrowUpRight, CircleGauge, Cpu, FlaskConical, HeartPulse, Radio, Timer, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { TimeChart } from "@/components/chart";
import { SendOrder, TrafficPanel } from "@/components/traffic";
import { Empty, ErrorNotice, PageHeader, Panel, Status, WindowSelect } from "@/components/panels";
import { useLive } from "@/lib/api";
import { names, readNumber, timeLabel, type LogEntry, type Overview as OverviewData, type Window } from "@/lib/types";

export function FailureStream({ entries }: { entries?: LogEntry[] }) {
  return entries?.length ? <div className="event-stream">{entries.map((item, index) => <div className="event-row" key={`${item.time}-${index}`}>
    <span className="event-icon"><TriangleAlert size={15} /></span><div><strong>{item.message}</strong><small>{names[item.service as keyof typeof names] ?? item.service}{item.route ? ` · ${item.route}` : ""}</small></div>
    <time>{timeLabel(item.time, true)}</time>
    {item.trace_id && <Link href={`/dashboard/telemetry?tab=traces&trace=${item.trace_id}`} aria-label="Inspect failure trace"><ArrowUpRight size={17} /></Link>}
  </div>)}</div> : <Empty message="No recent error logs." />;
}

export function Overview() {
  const [window, setWindow] = useState<Window>("15m");
  const { data, error } = useLive<OverviewData>(`overview?window=${window}`, 8000);
  const health = data?.infrastructure?.services ?? [];
  const summary = data?.summary ?? {};
  const cards = [
    { label: "Total requests", value: readNumber(summary.requests, 0), unit: "", icon: Activity },
    { label: "Request rate", value: readNumber(summary.rate), unit: "req/s", icon: CircleGauge },
    { label: "HTTP 5xx rate", value: readNumber(summary.errors, 2), unit: "%", icon: TriangleAlert },
    { label: "p95 latency", value: readNumber(summary.p95, 0), unit: "ms", icon: Timer },
    { label: "Ready services", value: health.length ? `${health.filter((item) => item.ready).length}/${health.length}` : "—", unit: "", icon: HeartPulse },
    { label: "Active experiments", value: readNumber(data?.active_experiments, 0), unit: "", icon: FlaskConical },
  ];
  return <>
    <PageHeader title="Overview" description="Watch requests, service health, and live signals across BLACKBOX.">
      <div className="heading-actions"><WindowSelect value={window} onChange={setWindow} /><SendOrder compact /></div>
    </PageHeader>
    <ErrorNotice message={error ?? (data && !data.metrics_available ? "Prometheus is unavailable. Service probes update independently." : undefined)} />
    <section className="metric-strip" aria-label="Key metrics">{cards.map(({ label, value, unit, icon: Icon }) => <div className="kpi" key={label}><span><Icon size={15} />{label}</span><strong>{value} {unit && value !== "—" && <small>{unit}</small>}</strong></div>)}</section>
    <div className="signal-heading"><h2>Service performance</h2>{data && <span><Radio size={15} /> Updated {timeLabel(data.generated_at, true)}</span>}</div>
    <div className="overview-charts">
      <Panel title="Request rate" detail="HTTP requests per second" action={<Activity size={17} />}><TimeChart samples={data?.series?.traffic} unit="req/s" /></Panel>
      <Panel title="p95 latency" detail="Orders and worker processing" action={<Timer size={17} />}><TimeChart samples={data?.series?.latency} unit="ms" /></Panel>
    </div>
    <div className="overview-secondary">
      <Panel title="Service health" detail="Readiness probes and process resources" action={<Link href="/dashboard/infrastructure" className="icon-link" aria-label="Open infrastructure"><ArrowUpRight size={18} /></Link>}>
        <div className="table-scroll"><table><thead><tr><th>Service</th><th>State</th><th>CPU</th><th>Memory</th></tr></thead><tbody>
          {(["gateway", "orders", "kafka", "worker"] as const).map((name) => <tr key={name}><td>{names[name]}</td><td><Status ready={health.find((item) => item.name === name)?.ready} /></td><td>{data?.service_metrics.cpu?.[name] == null ? "—" : `${readNumber(data.service_metrics.cpu[name], 3)} cores`}</td><td>{data?.service_metrics.memory?.[name] == null ? "—" : `${readNumber(data.service_metrics.memory[name])} MiB`}</td></tr>)}
        </tbody></table></div>
      </Panel>
      <Panel title="Recent failures" detail="Latest error logs from Loki" action={<Link href="/dashboard/telemetry?tab=logs&level=ERROR" className="icon-link" aria-label="Open error logs"><ArrowUpRight size={18} /></Link>}><FailureStream entries={data?.failures} /></Panel>
    </div>
    <div className="overview-charts lower-charts">
      <Panel title="HTTP error rate" detail="5xx responses as a share of requests" action={<TriangleAlert size={17} />}><TimeChart samples={data?.series?.errors} unit="%" height={160} /></Panel>
      <Panel title="Kafka backlog" detail="Offsets behind the worker group" action={<Cpu size={17} />}><TimeChart samples={data?.series?.lag} unit="messages" height={160} label="Consumer lag" /></Panel>
    </div>
    <TrafficPanel />
  </>;
}
