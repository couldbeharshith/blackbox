"use client";

import { Background, BackgroundVariant, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { ArrowUpRight, Boxes, Database, Network, Workflow } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { TimeChart } from "@/components/chart";
import { ErrorNotice, PageHeader, Panel, Status } from "@/components/panels";
import { useLive } from "@/lib/api";
import { names, readNumber, services, type Overview, type Service } from "@/lib/types";

type ServiceNode = Node<{ name: Service; ready?: boolean; subtitle: string; severity?: boolean; inspect: (service: Service) => void }, "service">;
const icons = { gateway: Network, orders: Boxes, kafka: Database, worker: Workflow };
const operations = { gateway: "HTTP ingress", orders: "Order API", kafka: "KRaft broker", worker: "Consumer group" };
const nodeTypes = { service: TopologyNode };

function TopologyNode({ data, selected }: NodeProps<ServiceNode>) {
  const Icon = icons[data.name];
  return <div className={`topology-node ${selected ? "topology-node-selected" : ""}`}>
    {data.name !== "gateway" && <Handle type="target" position={Position.Left} />}
    <button type="button" className="topology-node-body nodrag" aria-label={`Inspect ${names[data.name]}`} onClick={() => data.inspect(data.name)}>
    <span className="topology-icon"><Icon size={20} /></span><span className={`topology-dot ${data.ready === true ? "topology-dot-good" : data.ready === false ? "topology-dot-bad" : ""}`} title={data.ready === true ? "Ready" : data.ready === false ? "Unavailable" : "Pending"} />
    <strong>{names[data.name]}</strong><small>{data.subtitle}</small>
    {data.severity && <span className="node-error">HTTP 5xx</span>}
    </button>
    {data.name !== "worker" && <Handle type="source" position={Position.Right} />}
  </div>;
}

export function Topology() {
  const [selected, setSelected] = useState<Service>("gateway");
  const { data, error } = useLive<Overview>("overview?window=5m");
  const metric = data?.service_metrics ?? {};
  const nodes: ServiceNode[] = services.map((name, index) => ({
    id: name, type: "service", position: { x: index * 235, y: index % 2 ? 45 : 0 },
    data: {
      name, ready: data?.infrastructure.services.find((item) => item.name === name)?.ready,
      subtitle: operations[name], inspect: setSelected, severity: (metric.errors?.[name] ?? 0) > 0,
    },
    selected: selected === name,
  }));
  const edgeData = [
    { source: "gateway", target: "orders", label: "HTTP", rate: metric.rate?.orders },
    { source: "orders", target: "kafka", label: "Publish", rate: data?.summary.published_rate },
    { source: "kafka", target: "worker", label: "Consume", rate: data?.summary.worker_rate },
  ];
  const edges: Edge[] = edgeData.map(({ source, target, label, rate }) => ({
    id: `${source}-${target}`, source, target, label, animated: (rate ?? 0) > 0,
    style: { stroke: (rate ?? 0) > 0 ? "#5b8cff" : "#354560", strokeWidth: 1.5 },
    labelStyle: { fill: "#b3bfd1", fontSize: 12, fontWeight: 600 }, labelBgStyle: { fill: "#101828" },
  }));
  return <>
    <PageHeader title="Service Topology" description="Inspect request and event flow across the four local components." />
    <ErrorNotice message={error} />
    <Panel title="Request path" detail="Select a node to inspect its live measurements.">
      <div className="flow-container"><ReactFlow
        colorMode="dark" fitView fitViewOptions={{ padding: .18 }} minZoom={.24} maxZoom={2}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} nodesDraggable={false} nodesConnectable={false} nodesFocusable={false}
        proOptions={{ hideAttribution: true }}>
        <Background variant={BackgroundVariant.Dots} gap={19} color="#273753" /><Controls showInteractive={false} />
      </ReactFlow></div>
      <div className="node-pickers" aria-label="Inspect a service">{services.map((name) => <button aria-pressed={name === selected} key={name} onClick={() => setSelected(name)}>{names[name]}</button>)}</div>
    </Panel>
    <div className="overview-charts lower-charts">
      <Panel title={names[selected]} detail={operations[selected]} action={<Status ready={nodes.find((node) => node.id === selected)?.data.ready} />}>
        <dl className="measure-list">
          {selected === "kafka" ? <><div><dt>Consumer lag</dt><dd>{readNumber(data?.summary.lag, 0)} messages</dd></div><div><dt>Worker throughput</dt><dd>{readNumber(data?.summary.worker_rate)} events/s</dd></div></> :
            <>{selected !== "worker" && <div><dt>Request rate</dt><dd>{readNumber(metric.rate?.[selected])} req/s</dd></div>}<div><dt>p95 latency</dt><dd>{readNumber(metric.p95?.[selected], 0)} ms</dd></div><div><dt>p99 latency</dt><dd>{readNumber(metric.p99?.[selected], 0)} ms</dd></div><div><dt>{selected === "worker" ? "Processing rate" : "HTTP 5xx rate"}</dt><dd>{selected === "worker" ? `${readNumber(data?.summary.worker_rate)} events/s` : `${readNumber(metric.errors?.[selected], 2)}%`}</dd></div></>}
        </dl>
        <Link className="panel-link" href={`/dashboard/telemetry?tab=traces&service=${selected === "kafka" ? "orders" : selected}`}>Inspect traces <ArrowUpRight size={15} /></Link>
      </Panel>
      <Panel title={selected === "kafka" ? "Consumer lag" : "p95 latency"} detail="Last 5 minutes">
        <TimeChart keys={[selected === "kafka" ? "value" : selected]} samples={data?.series[selected === "kafka" ? "lag" : "latency"]} unit={selected === "kafka" ? "messages" : "ms"} height={180} />
      </Panel>
    </div>
  </>;
}
