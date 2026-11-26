export type Service = "gateway" | "orders" | "worker" | "kafka";
export const services: Service[] = ["gateway", "orders", "kafka", "worker"];
export const names = { gateway: "API Gateway", orders: "Order Service", kafka: "Kafka", worker: "Worker", control: "Control API" };
export type Window = "5m" | "15m" | "1h";
export type Sample = { time: number } & Record<string, number | null>;
export type MetricKey = "traffic" | "latency" | "errors" | "cpu" | "memory" | "lag" | "worker";
export type Pod = { name: string; service: string; phase: string; ready: boolean; restarts: number; cpu: number | null; memory: number | null; cpu_limit: number | null; memory_limit: number | null };
export type Infrastructure = {
  mode: "compose" | "kubernetes";
  services: { name: Service; ready: boolean }[];
  pods: Pod[];
  deployments: { name: string; desired: number; ready: number }[];
  resource_metrics: boolean;
};
export type LogEntry = { time: number; message: string; service: string; level: string; trace_id: string | null; span_id: string | null; order_id?: string; route?: string; error?: string };
export type TraceResult = { trace_id: string; service?: string; operation?: string; duration_ms?: number; time: number };
export type Span = { id: string; parent_id: string | null; service: string; name: string; status: string; offset_ms: number; duration_ms: number; attributes: Record<string, string | number | boolean> };
export type Trace = { trace_id: string; spans: Span[] };
export type Overview = {
  generated_at: number;
  metrics_available: boolean;
  active_experiments: number;
  summary: Record<string, number | null>;
  series: Record<MetricKey, Sample[]>;
  service_metrics: Record<string, Record<string, number | null>>;
  infrastructure: Infrastructure;
  failures: LogEntry[];
};

export function readNumber(value?: number | null, digits = 1) {
  return value == null ? "—" : new Intl.NumberFormat("en", { maximumFractionDigits: digits }).format(value);
}

export function timeLabel(value: number, seconds = false) {
  return new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}), hourCycle: "h23" }).format(value * 1000);
}
