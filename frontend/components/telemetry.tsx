"use client";

import { ArrowUpRight, Radio } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { TimeChart } from "@/components/chart";
import { Empty, ErrorNotice, PageHeader, Panel, WindowSelect } from "@/components/panels";
import { Button } from "@/components/ui/button";
import { TraceWaterfall } from "@/components/waterfall";
import { useLive } from "@/lib/api";
import { names, readNumber, timeLabel, type LogEntry, type MetricKey, type Sample, type Trace, type TraceResult, type Window } from "@/lib/types";

const metricOptions = { traffic: "Request rate", latency: "p95 latency", errors: "HTTP 5xx rate", cpu: "CPU usage", memory: "Memory usage", lag: "Kafka consumer lag", worker: "Worker throughput" };
export type Tab = "metrics" | "logs" | "traces";
const tabs: Record<Tab, string> = { metrics: "Metrics", logs: "Logs", traces: "Traces" };
const types: Record<Tab, string> = { metrics: "prometheus", logs: "loki", traces: "tempo" };
const dashboardLinks = [
  ["services", "Service Overview"], ["infrastructure", "Kubernetes Infrastructure"],
  ["kafka", "Kafka & Worker Performance"], ["chaos", "Chaos Experiment Monitoring"],
];

function exploreUrl(base: string, tab: Tab, query: string, window: Window, trace?: string) {
  const uid = types[tab];
  const datasource = { uid, type: uid };
  const format = tab === "traces" ? { query: trace ?? query, queryType: trace ? "traceId" : "traceql" } : { expr: query };
  const panes = { main: { datasource: uid, queries: [{ refId: "A", datasource, ...format }], range: { from: `now-${window}`, to: "now" } } };
  return `${base}/explore?${new URLSearchParams({ schemaVersion: "1", panes: JSON.stringify(panes), orgId: "1" })}`;
}

type Options = { tab: Tab; service: string; level: string; trace: string; base: string };

export function TelemetryExplorer({ initial }: { initial: Options }) {
  const [tab, selectTab] = useState<Tab>(initial.tab);
  const [metric, selectMetric] = useState<MetricKey>("traffic");
  const [window, setWindow] = useState<Window>("15m");
  const [service, selectService] = useState(initial.service);
  const [level, selectLevel] = useState(initial.level);
  const [trace, selectTrace] = useState(initial.trace);
  const [traceInput, setTraceInput] = useState(initial.trace);
  const [logTrace, setLogTrace] = useState(initial.tab === "logs" ? initial.trace : "");
  const metrics = useLive<{ label: string; unit: string; query: string; series: Sample[] }>(tab === "metrics" ? `metrics?key=${metric}&window=${window}` : null);
  const logs = useLive<{ entries: LogEntry[]; query: string }>(tab === "logs" ? `logs?service=${service}&level=${level}&trace_id=${logTrace}` : null);
  const traces = useLive<{ entries: TraceResult[]; query: string }>(tab === "traces" ? `traces?service=${service}` : null);
  const traceDetail = useLive<Trace>(tab === "traces" && trace ? `traces/${trace}` : null, 3500);
  const query = tab === "metrics" ? metrics.data?.query : tab === "logs" ? logs.data?.query : traces.data?.query;
  const view = query || (tab === "traces" && trace) ? exploreUrl(initial.base, tab, query ?? "", window, tab === "traces" ? trace || undefined : undefined) : initial.base;
  const showTrace = (id: string) => {
    selectTrace(id);
    setTraceInput(id);
    selectTab("traces");
  };
  return <>
    <PageHeader title="Telemetry Explorer" description="Query live metrics, structured logs, and distributed traces."><Button asChild variant="outline"><a href={view} target="_blank" rel="noreferrer">Open in Grafana <ArrowUpRight size={16} /></a></Button></PageHeader>
    <div className="tab-row" aria-label="Telemetry signal">{(Object.keys(tabs) as Tab[]).map((key) => <button key={key} aria-pressed={tab === key} onClick={() => selectTab(key)}>{tabs[key]}</button>)}</div>
    <div className="filter-bar">
      {tab === "metrics" ? <><label>Metric <select value={metric} onChange={(event) => selectMetric(event.target.value as MetricKey)}>{Object.entries(metricOptions).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></label><WindowSelect value={window} onChange={setWindow} /></> :
        <label>Service <select value={service} onChange={(event) => selectService(event.target.value)}><option value="">All services</option>{(["gateway", "orders", "worker", "control"] as const).map((key) => <option value={key} key={key}>{names[key]}</option>)}</select></label>}
      {tab === "logs" && <label>Level <select value={level} onChange={(event) => selectLevel(event.target.value)}><option value="">All levels</option><option value="ERROR">Error</option><option value="WARNING">Warning</option><option value="INFO">Info</option></select></label>}
      {tab === "logs" && logTrace && <Button variant="outline" onClick={() => setLogTrace("")}>Clear trace filter</Button>}
      {tab === "traces" && <form className="filter-form" onSubmit={(event) => { event.preventDefault(); showTrace(traceInput.trim()); }}><input aria-label="Trace ID" placeholder="Paste a 32-character trace ID" value={traceInput} onChange={(event) => setTraceInput(event.target.value)} pattern="[a-f0-9]{32}" required /><Button type="submit" variant="outline">Find trace</Button></form>}
    </div>
    {tab === "metrics" && <><ErrorNotice message={metrics.error} /><Panel title={metricOptions[metric]} detail="Prometheus time series">
      <TimeChart samples={metrics.data?.series} unit={metrics.data?.unit ?? ""} label={metricOptions[metric]} height={315} />
      {query && <pre className="query-code">{query}</pre>}
    </Panel></>}
    {tab === "logs" && <><ErrorNotice message={logs.error} /><Panel title="Log stream" detail={logTrace ? `Trace ${logTrace}` : "The latest structured events from Loki"}>
      {logs.data?.entries.length ? <div className="table-scroll"><table className="log-table"><thead><tr><th>Time</th><th>Level</th><th>Service</th><th>Message</th><th>Trace</th></tr></thead><tbody>{logs.data.entries.map((item, index) =>
        <tr key={`${item.time}-${index}`}><td>{timeLabel(item.time, true)}</td><td><span className={`log-level log-${item.level.toLowerCase()}`}>{item.level.toLowerCase()}</span></td><td>{names[item.service as keyof typeof names] ?? item.service}</td><td>{item.message}{item.error && <small>{item.error}</small>}</td>
        <td>{item.trace_id && <button className="text-button" onClick={() => showTrace(item.trace_id!)}>{item.trace_id.slice(0, 10)}…</button>}</td></tr>)}</tbody></table></div> :
        <Empty message="No logs match your filters." />}
    </Panel></>}
    {tab === "traces" && <>
      <ErrorNotice message={traces.error} />
      {trace && <Panel title="Trace waterfall" detail={trace} action={<Button variant="outline" onClick={() => { setLogTrace(trace); selectTab("logs"); }}>View correlated logs</Button>} className="trace-detail">
        <ErrorNotice message={traceDetail.error} />
        {traceDetail.data ? <TraceWaterfall trace={traceDetail.data} /> : !traceDetail.error && <Empty message="Loading spans from Tempo." />}
      </Panel>}
      <Panel title="Recent traces" detail="Select a request to inspect the spans.">
        {traces.data?.entries.length ? <div className="table-scroll"><table><thead><tr><th>Operation</th><th>Root service</th><th>Duration</th><th>Time</th></tr></thead><tbody>{traces.data.entries.map((item) => <tr key={item.trace_id}>
          <td><button className="text-button" onClick={() => showTrace(item.trace_id)}>{item.operation ?? item.trace_id.slice(0, 12)}</button></td><td>{names[item.service as keyof typeof names] ?? item.service ?? "Pending"}</td><td>{readNumber(item.duration_ms, 0)} ms</td><td>{timeLabel(item.time, true)}</td>
        </tr>)}</tbody></table></div> : <Empty message="No traces match this service." />}
      </Panel>
    </>}
    <Panel id="provisioned-dashboards" title="Grafana dashboards" detail="Open the provisioned dashboards for deeper analysis." className="lower-charts" action={<Radio size={17} />}>
      <dl className="measure-list">{dashboardLinks.map(([uid, name]) => <div key={uid}><dt><Link href={`${initial.base}/d/blackbox-${uid}`} target="_blank" rel="noreferrer">{name}</Link></dt><dd><ArrowUpRight size={15} /></dd></div>)}</dl>
    </Panel>
  </>;
}
