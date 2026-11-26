"use client";

import { ArrowDownRight, ArrowUpRight, Braces, Database, Network, Radio, Workflow } from "lucide-react";
import Link from "next/link";
import { useLive } from "@/lib/api";
import { names, readNumber, type Span, type Trace } from "@/lib/types";

const path = [
  { key: "gateway", title: "API Gateway", note: "Accept and route", icon: Network, span: "gateway.route_order" },
  { key: "orders", title: "Order Service", note: "Validate and prepare", icon: Braces, span: "orders.prepare" },
  { key: "kafka", title: "Kafka", note: "Publish order event", icon: Database, span: "kafka.publish" },
  { key: "worker", title: "Worker", note: "Consume and fulfill", icon: Workflow, span: "worker.process" },
] as const;

export function LandingTrace() {
  const { data } = useLive<Trace>("hero-trace", 12000);
  const spans = data?.spans ?? [];
  const total = Math.max(...spans.map((span) => span.offset_ms + span.duration_ms), 0);
  const live = !!data?.trace_id && total > 0;
  const axis = live ? Math.ceil(total / 40) * 40 : 0;
  return <section className="hero-trace" aria-label="Order trace">
    <div className="trace-panel-head">
      <div className="trace-panel-title"><span className="trace-radio"><Radio size={17} /></span><div><h2>Request waterfall</h2><p>{live ? "Latest completed order" : "Order request path"}</p></div></div>
      <span className={`trace-state ${live ? "trace-state-live" : ""}`}><i />{live ? "Recorded trace" : "Waiting for telemetry"}</span>
    </div>
    <div className="hero-trace-body">
      <div className="trace-axis"><span>Operation</span><div className="trace-ticks">
        {live ? [0, .25, .5, .75, 1].map((step) => <span key={step}>{axis * step}<small> ms</small></span>) : <span>Request flow</span>}
      </div></div>
      <div className="hero-trace-rows">
        {path.map(({ key, title, note, icon: Icon, span }, index) => {
          const record = spans.find((row) => row.name === span);
          return <div key={key} className="hero-trace-row">
            <div className="trace-service"><span className="trace-service-icon"><Icon size={17} /></span><div><strong>{title}</strong><small>{note}</small></div></div>
            {live ? <div className="hero-track"><div className={`trace-bar trace-bar-${key}`} style={{ left: `${record ? record.offset_ms / axis * 100 : 0}%`, width: `${record ? Math.max(1.5, record.duration_ms / axis * 100) : 0}%` }} title={record ? `${record.name} took ${record.duration_ms} ms` : undefined} /></div>
              : <div className="track-waiting" style={{ paddingLeft: `${index * 18}%` }}><span /><i />{index < 3 && <ArrowDownRight size={13} />}</div>}
          </div>;
        })}
      </div>
    </div>
    <div className="hero-trace-foot">
      {live ? <><code>{data.trace_id.slice(0, 16)}…</code><Link href={`/dashboard/telemetry?tab=traces&trace=${data.trace_id}`}>Inspect trace <ArrowUpRight size={14} /></Link></> : <span>A completed request will populate this timeline.</span>}
    </div>
  </section>;
}

export function TraceWaterfall({ trace }: { trace: Trace }) {
  const total = Math.max(...trace.spans.map((span) => span.offset_ms + span.duration_ms), 1);
  const byId = new Map(trace.spans.map((span) => [span.id, span]));
  function depth(span: Span) {
    let count = 0;
    let parent = span.parent_id;
    while (parent && count < 12) {
      const value = byId.get(parent);
      if (!value) break;
      count += 1;
      parent = value.parent_id;
    }
    return count;
  }
  return <div className="waterfall">
    <div className="waterfall-axis"><span>Span</span><span>0 to {readNumber(total)} ms</span><span>Duration</span></div>
    {trace.spans.map((span) => <details className="waterfall-item" key={span.id}>
      <summary>
        <span className="span-name" style={{ paddingInlineStart: `${depth(span) * 0.5}rem` }}><strong>{span.name}</strong><small>{names[span.service as keyof typeof names] ?? span.service}</small></span>
        <span className="span-track"><i className={`trace-bar trace-bar-${span.service} ${span.status === "STATUS_CODE_ERROR" ? "trace-bar-error" : ""}`} style={{ left: `${span.offset_ms / total * 100}%`, width: `${Math.max(1, span.duration_ms / total * 100)}%` }} /></span>
        <span className="span-duration">{readNumber(span.duration_ms, 2)} ms</span>
      </summary>
      <dl className="span-attributes">{Object.entries(span.attributes).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{String(value)}</dd></div>)}</dl>
    </details>)}
  </div>;
}
