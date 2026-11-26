"use client";

import { Activity, ArrowUpRight, CirclePause, FlaskConical, Timer } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { TimeChart } from "@/components/chart";
import { Empty, ErrorNotice, PageHeader, Panel } from "@/components/panels";
import { TrafficPanel } from "@/components/traffic";
import { Button } from "@/components/ui/button";
import { api, useLive } from "@/lib/api";
import { names, readNumber, timeLabel, type Overview, type Service } from "@/lib/types";

const descriptions = {
  latency: { name: "Latency injection", desc: "Add a fixed delay to each order or event.", axis: "latency", unit: "ms" },
  error: { name: "Error injection", desc: "Return HTTP 500 for a share of order requests.", axis: "errors", unit: "%" },
  cpu: { name: "CPU stress", desc: "Run short computation bursts in a bounded worker thread.", axis: "cpu", unit: "cores" },
  kafka_slowdown: { name: "Kafka slowdown", desc: "Delay each worker event and observe the backlog.", axis: "lag", unit: "messages" },
  service_failure: { name: "Service failure", desc: "Make a service temporarily unavailable and unready.", axis: "traffic", unit: "req/s" },
  pod_restart: { name: "Pod restart", desc: "Delete a selected kind pod and measure its replacement.", axis: "traffic", unit: "req/s" },
} as const;
type Kind = keyof typeof descriptions;
type Measure = { p95_ms: number | null; errors_pct: number | null; cpu: number | null; lag: number | null; ready: boolean | null; time: number };
type Experiment = {
  id: string; kind: Kind; target: Service; severity: number; duration: number; pod: string | null;
  started_at: number; expires: number; ended_at: number | null;
  status: "active" | "recovering" | "complete"; outcome: string | null; recovery_seconds: number | null;
  baseline: Measure; peak: Measure | null; after: Measure | null; events: { time: number; message: string }[];
};
type ExperimentState = { enabled: boolean; pod_restart: boolean; entries: Experiment[]; targets: Record<Kind, Service[]> };

const labels: Record<string, string> = { active: "Running", recovering: "Recovering", recovered: "Recovered", unmeasured: "Signal unavailable", recovery_timeout: "Recovery timed out", pod_request_failed: "Restart failed", complete: "Complete" };

function ExperimentStatus({ record }: { record: Experiment }) {
  const value = record.outcome ?? record.status;
  return <span className={`experiment-state experiment-${value}`}><i />{labels[value] ?? value}</span>;
}

function Timeline({ record }: { record?: Experiment }) {
  return record ? <ol className="timeline">{record.events.map((event, idx) => <li key={`${event.time}-${idx}`}><time>{timeLabel(event.time, true)}</time><span>{event.message}</span></li>)}</ol> : <Empty message="Start an experiment to record its timeline." />;
}

function Measurements({ record }: { record?: Experiment }) {
  const rows = [
    ["p95 latency", "p95_ms", "ms"], ["HTTP error rate", "errors_pct", "%"],
    ["CPU load", "cpu", "cores"], ["Kafka lag", "lag", "messages"],
  ] as const;
  const values = [record?.baseline, record?.peak, record?.after];
  return <div className="table-scroll"><table><thead><tr><th>Signal</th><th>Before</th><th>Peak</th><th>After</th></tr></thead><tbody>
    {rows.map(([title, key, unit]) => <tr key={key}><td>{title}</td>{values.map((value, i) => <td key={i}>{value?.[key] == null ? "—" : `${readNumber(value[key], key === "cpu" ? 3 : 1)} ${unit}`}</td>)}</tr>)}
    <tr><td>Readiness</td>{values.map((value, i) => <td key={i}>{value?.ready == null ? "—" : value.ready ? "Ready" : "Unavailable"}</td>)}</tr>
  </tbody></table></div>;
}

function severityText(kind: Kind, severity: number) {
  if (kind === "latency") return `${severity * 20} ms added per request`;
  if (kind === "error") return `${severity}% of valid requests`;
  if (kind === "cpu") return `Up to ${severity * 2} ms of CPU per operation`;
  if (kind === "kafka_slowdown") return `${severity * 25} ms per message`;
  return "";
}

export function ChaosLab() {
  const [kind, setKind] = useState<Kind>("latency");
  const [target, setTarget] = useState<Service>("orders");
  const [severity, setSeverity] = useState(50);
  const [duration, setDuration] = useState(30);
  const [pod, setPod] = useState("");
  const [revision, refresh] = useState(0);
  const [selectedId, select] = useState("");
  const [pending, setPending] = useState(false);
  const [submitError, setSubmitError] = useState<string>();
  const [now, setNow] = useState<number>();
  const { data, error } = useLive<ExperimentState>(`experiments?refresh=${revision}`, 2500);
  const overview = useLive<Overview>("overview?window=5m", 5000);
  const entries = data?.entries ?? [];
  const record = entries.find((entry) => entry.id === selectedId) ?? entries.find((entry) => entry.status !== "complete") ?? entries.at(0);
  const targets = data?.targets[kind] ?? ["gateway", "orders", "worker"];
  const pods = overview.data?.infrastructure.pods.filter((item) => item.service === target && item.ready) ?? [];
  const signal = descriptions[record?.kind ?? kind];
  const observed = record?.target ?? target;
  const disabled = !data?.enabled || pending || (kind === "pod_restart" && (!data.pod_restart || !pod));
  const active = entries.find((entry) => entry.target === target && entry.status !== "complete");

  useEffect(() => {
    setNow(Date.now() / 1000);
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);

  function changeKind(value: Kind) {
    setKind(value);
    const available = data?.targets[value] ?? (value === "kafka_slowdown" ? ["worker"] : ["orders"]);
    if (!available.includes(target)) setTarget(available[0] as Service);
    setPod("");
  }

  async function start(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setSubmitError(undefined);
    try {
      const created = await api<Experiment>("experiments", {
        method: "POST", body: JSON.stringify({ kind, target, severity, duration, pod: kind === "pod_restart" ? pod : null }),
      });
      select(created.id);
      refresh((value) => value + 1);
    } catch (err) {
      setSubmitError((err as Error).message);
    } finally {
      setPending(false);
    }
  }

  async function stop(id: string) {
    setPending(true);
    setSubmitError(undefined);
    try {
      await api<Experiment>(`experiments/${id}/stop`, { method: "POST", body: "{}" });
      select(id);
      refresh((value) => value + 1);
    } catch (err) {
      setSubmitError((err as Error).message);
    } finally {
      setPending(false);
    }
  }

  return <>
    <PageHeader title="Chaos Lab" description="Introduce a bounded fault and measure the service’s response." />
    <ErrorNotice message={error ?? submitError} />
    <div className="chaos-grid">
      <Panel title="Configure experiment" detail="Choose one fault and its target." action={<FlaskConical size={17} />}>
        <form className="experiment-form" onSubmit={start}>
          <label>Fault <select value={kind} onChange={(event) => changeKind(event.target.value as Kind)}>{Object.entries(descriptions).map(([value, item]) => <option key={value} value={value}>{item.name}</option>)}</select></label>
          <p className="field-help">{descriptions[kind].desc}</p>
          <label>Target service <select value={target} onChange={(event) => { setTarget(event.target.value as Service); setPod(""); }}>{targets.map((value) => <option key={value} value={value}>{names[value as Service]}</option>)}</select></label>
          {kind === "pod_restart" && <label>Pod <select value={pod} onChange={(event) => setPod(event.target.value)}><option value="">Select a ready pod</option>{pods.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</select></label>}
          {!!severityText(kind, severity) && <label>Severity <div className="range-label"><input type="range" min={1} max={100} value={severity} onChange={(event) => setSeverity(Number(event.target.value))} /><output>{severityText(kind, severity)}</output></div></label>}
          <label>{kind === "pod_restart" ? "Recovery limit (seconds)" : "Duration (seconds)"} <input type="number" min={5} max={180} required value={duration || ""} onChange={(event) => setDuration(Number(event.target.value))} /></label>
          {!data?.enabled && <p className="field-help">Set <code>BLACKBOX_DEMO=true</code> to enable local experiments.</p>}
          {kind === "pod_restart" && data?.enabled && !data.pod_restart && <p className="field-help">Pod restart requires kind and <code>BLACKBOX_POD_RESTART=true</code>.</p>}
          {active && <p className="field-help">{names[target]} already has an active or recovering experiment.</p>}
          <Button type="submit" disabled={disabled || !!active}><FlaskConical size={16} />{pending ? "Updating…" : "Start experiment"}</Button>
        </form>
      </Panel>
      <div className="chaos-stack">
        <Panel title="Live impact" detail={`${names[observed]} · Last 5 minutes`} action={<Activity size={17} />}>
          <TimeChart samples={overview.data?.series[signal.axis]} keys={[signal.axis === "lag" ? "value" : observed]} unit={signal.unit} height={199} label="Consumer lag" highlight={record ? [record.started_at, record.ended_at ?? Math.min(record.expires, now ?? record.started_at)] : undefined} />
        </Panel>
        <Panel title="Telemetry measurements" detail={record ? descriptions[record.kind].name : "Prometheus samples captured during an experiment"}>
          {record ? <Measurements record={record} /> : <Empty message="Run an experiment to capture its measurements." />}
        </Panel>
      </div>
    </div>
    <div className="overview-charts lower-charts">
      <Panel title="Recent experiments" detail="Select a run to inspect its measurements and events." action={<Timer size={17} />}>
        {entries.length ? <div className="experiment-list">{entries.slice(0, 8).map((item) => <button aria-pressed={item.id === record?.id} key={item.id} onClick={() => select(item.id)}><span><strong>{descriptions[item.kind].name}</strong><small>{names[item.target]} · {timeLabel(item.started_at)}</small></span><ExperimentStatus record={item} /></button>)}</div> : <Empty message="No experiments have run yet." />}
      </Panel>
      <Panel title="Experiment timeline" detail={record ? `${names[record.target]} · ${descriptions[record.kind].name}` : undefined}
        action={record?.status === "active" && <Button variant="outline" onClick={() => stop(record.id)} disabled={pending}><CirclePause size={15} /> Stop experiment</Button>}>
        {record?.status === "active" && now != null && <p className="panel-copy"><strong>{Math.max(0, Math.ceil(record.expires - now))} seconds remaining</strong></p>}
        <Timeline record={record} />
      </Panel>
    </div>
    <TrafficPanel />
  </>;
}

export function ExperimentHistory() {
  const { data, error } = useLive<ExperimentState>("experiments", 5000);
  const [selected, setSelected] = useState("");
  const entries = data?.entries ?? [];
  const record = entries.find((item) => item.id === selected) ?? entries.at(0);
  return <>
    <PageHeader title="Experiment History" description="Compare saved telemetry measurements and recovery outcomes."><Button asChild variant="outline"><Link href="/dashboard/chaos">Open Chaos Lab <ArrowUpRight size={16} /></Link></Button></PageHeader>
    <ErrorNotice message={error} />
    <Panel title="Recorded experiments">
      {entries.length ? <div className="table-scroll"><table className="history-table"><thead><tr><th>Scenario</th><th>Target</th><th>Duration</th><th>p95 before → after</th><th>5xx before → after</th><th>Recovery</th><th>Outcome</th></tr></thead><tbody>
        {entries.map((item) => <tr key={item.id}><td><button className="text-button" onClick={() => setSelected(item.id)}>{descriptions[item.kind].name}</button><small>{new Date(item.started_at * 1000).toLocaleString()}</small></td><td>{names[item.target]}</td>
          <td>{item.ended_at ? `${readNumber(item.ended_at - item.started_at, 0)} s` : `${item.duration} s`}</td>
          <td>{readNumber(item.baseline?.p95_ms, 0)} → {readNumber(item.after?.p95_ms, 0)} ms</td>
          <td>{readNumber(item.baseline?.errors_pct, 2)} → {readNumber(item.after?.errors_pct, 2)}%</td>
          <td>{item.recovery_seconds == null ? "—" : `${readNumber(item.recovery_seconds)} s`}</td><td><ExperimentStatus record={item} /></td></tr>)}
      </tbody></table></div> : <Empty message="Run an experiment in Chaos Lab to capture a baseline and recovery measurements." />}
    </Panel>
    {record && <div className="overview-charts lower-charts">
      <Panel title="Telemetry measurements" detail={descriptions[record.kind].name}><Measurements record={record} /></Panel>
      <Panel title="Experiment timeline" detail={names[record.target]}><Timeline record={record} /></Panel>
    </div>}
  </>;
}
