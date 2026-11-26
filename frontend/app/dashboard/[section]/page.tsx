import { notFound } from "next/navigation";
import { InfrastructurePage } from "@/components/infrastructure";
import { Empty, PageHeader, Panel } from "@/components/panels";
import { TelemetryExplorer, type Tab } from "@/components/telemetry";
import { Topology } from "@/components/topology";

const titles: Record<string, string> = {
  topology: "Service Topology", infrastructure: "Infrastructure", telemetry: "Telemetry Explorer",
  chaos: "Chaos Lab", history: "Experiment History",
};
type Props = { params: Promise<{ section: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> };

export async function generateMetadata({ params }: Props) {
  return { title: titles[(await params).section] };
}

export default async function DashboardSection({ params, searchParams }: Props) {
  const { section } = await params;
  if (section === "topology") return <Topology />;
  if (section === "infrastructure") return <InfrastructurePage />;
  if (section === "telemetry") {
    const query = await searchParams;
    const valid = (value: unknown, list: string[]) => typeof value === "string" && list.includes(value) ? value : "";
    const trace = typeof query.trace === "string" && /^[a-f0-9]{32}$/.test(query.trace) ? query.trace : "";
    const initial = {
      tab: (valid(query.tab, ["metrics", "logs", "traces"]) || "metrics") as Tab,
      service: valid(query.service, ["gateway", "orders", "worker", "control"]),
      level: valid(query.level, ["ERROR", "INFO", "WARNING"]), trace, grafana: query.grafana === "1",
      base: (process.env.BLACKBOX_GRAFANA_PUBLIC_URL ?? "http://localhost:3001").replace(/\/$/, ""),
    };
    return <TelemetryExplorer key={JSON.stringify(initial)} initial={initial} />;
  }
  if (section === "chaos" || section === "history") return <>
    <PageHeader title={titles[section]} description="Inspect controlled failures and their impact on the running services." />
    <Panel title="Experiments"><Empty message="Waiting for the experiment controller." /></Panel>
  </>;
  notFound();
}
