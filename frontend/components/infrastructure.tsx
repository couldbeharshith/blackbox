"use client";

import { Boxes, Cpu, HardDrive, Radio } from "lucide-react";
import { TimeChart } from "@/components/chart";
import { Empty, ErrorNotice, PageHeader, Panel, Status } from "@/components/panels";
import { useLive } from "@/lib/api";
import { names, readNumber, type Overview } from "@/lib/types";

function Resource({ value, limit, memory = false }: { value: number | null; limit: number | null; memory?: boolean }) {
  if (value == null) return <>—</>;
  const fraction = limit ? Math.min(1, value / limit) : null;
  return <div className="resource-cell"><span>{readNumber(memory ? value / 1048576 : value * 1000, 0)} {memory ? "MiB" : "mCPU"}</span>{fraction != null && <div className="resource-bar" title={`${Math.round(fraction * 100)}% of limit`}><i style={{ width: `${fraction * 100}%` }} /></div>}</div>;
}

export function InfrastructurePage() {
  const { data, error } = useLive<Overview>("overview?window=15m");
  const pipeline = useLive<{ targets: { name: string; ready: boolean }[] }>("pipeline", 12000);
  const infra = data?.infrastructure;
  return <>
    <PageHeader title="Infrastructure" description="Track readiness, process resources, and the telemetry pipeline." />
    <ErrorNotice message={error} />
    <div className="overview-charts">
      <Panel title="Process CPU" detail="CPU cores used by the FastAPI processes" action={<Cpu size={17} />}><TimeChart samples={data?.series.cpu} unit="cores" /></Panel>
      <Panel title="Process memory" detail="Resident memory per service" action={<HardDrive size={17} />}><TimeChart samples={data?.series.memory} unit="MiB" /></Panel>
    </div>
    <div className="overview-charts lower-charts">
      <Panel title="Service readiness" action={<Boxes size={17} />}>
        {infra?.services.length ? <dl className="measure-list">{infra.services.map((row) => <div key={row.name}><dt>{names[row.name]}</dt><dd><Status ready={row.ready} /></dd></div>)}</dl> : <Empty message="Waiting for service probes." />}
      </Panel>
      <Panel title="Telemetry targets" detail="Prometheus scrape health" action={<Radio size={17} />}>
        {pipeline.data?.targets.length ? <dl className="measure-list">{pipeline.data.targets.map((row) => <div key={row.name}><dt>{row.name}</dt><dd><Status ready={row.ready} /></dd></div>)}</dl> : <Empty message={pipeline.error ?? "Waiting for Prometheus scrape targets."} />}
      </Panel>
    </div>
    <Panel title="Kubernetes workloads" detail={infra?.mode === "kubernetes" ? "Readiness, restarts, and resource usage per pod" : "Pod metrics are available in kind mode."} className="lower-charts">
      {infra?.mode === "kubernetes" ? <>
        <div className="replica-summary">{infra.deployments.map((row) => <span key={row.name}>{row.name} <strong>{row.ready}/{row.desired}</strong></span>)}</div>
        {!infra.resource_metrics && <p className="panel-copy">Waiting for Metrics Server. Pod readiness and restarts are available.</p>}
        <div className="table-scroll"><table><thead><tr><th>Pod</th><th>Phase</th><th>Ready</th><th>Restarts</th><th>CPU</th><th>Memory</th></tr></thead><tbody>
          {infra.pods.map((pod) => <tr key={pod.name}><td><code>{pod.name}</code></td><td>{pod.phase}</td><td><Status ready={pod.ready} /></td><td>{pod.restarts}</td><td><Resource value={pod.cpu} limit={pod.cpu_limit} /></td><td><Resource value={pod.memory} limit={pod.memory_limit} memory /></td></tr>)}
        </tbody></table></div>
        {!infra.pods.length && <Empty message="Waiting for pods from the Kubernetes API." />}
      </> : <Empty message={infra ? "Start the kind deployment to inspect pods and replica counts." : "Connecting to the control API."} />}
    </Panel>
  </>;
}
