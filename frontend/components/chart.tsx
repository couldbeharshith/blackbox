"use client";

import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty } from "@/components/panels";
import { names, readNumber, timeLabel, type Sample } from "@/lib/types";

const seriesColors: Record<string, string> = { gateway: "#5B8CFF", orders: "#39C5D8", worker: "#A992F5", control: "#F3B879", value: "#5B8CFF" };

export function TimeChart({ samples, unit, keys, height = 218, label = "Value", highlight }: { samples?: Sample[]; unit: string; keys?: string[]; height?: number; label?: string; highlight?: [number, number] }) {
  const visible = (keys ?? ["gateway", "orders", "worker", "control", "value"]).filter((name) => samples?.some((row) => row[name] != null));
  if (!samples?.length || !visible.length) return <Empty message="Waiting for samples in this time window." />;
  const series = (name: string) => names[name as keyof typeof names] ?? label;
  return <div className="data-chart">
    <div className="chart-legend">{visible.map((name) => <span key={name}><i style={{ background: seriesColors[name] }} />{series(name)}</span>)}</div>
    <div className="chart-drawing" style={{ height }}><ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <LineChart data={samples} margin={{ top: 8, right: 18, left: -12, bottom: 0 }} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#223047" strokeDasharray="3 5" />
        <XAxis dataKey="time" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={(v) => timeLabel(Number(v))} tick={{ fill: "#9aaac1", fontSize: 12 }} minTickGap={38} axisLine={false} tickLine={false} />
        <YAxis domain={[0, "auto"]} tickFormatter={(v) => readNumber(Number(v), 2)} tick={{ fill: "#9aaac1", fontSize: 12 }} axisLine={false} tickLine={false} />
        <Tooltip labelFormatter={(v) => timeLabel(Number(v), true)}
          formatter={(v, key) => [`${readNumber(Number(v), 3)} ${unit}`, series(String(key))]}
          contentStyle={{ background: "#151e31", borderColor: "#30405c", borderRadius: 5, color: "#e5e7eb" }}
          cursor={{ stroke: "#425375" }} />
        {highlight && <ReferenceArea x1={highlight[0]} x2={highlight[1]} fill="#5b8cff" fillOpacity={.16} ifOverflow="hidden" />}
        {visible.map((name) => <Line key={name} type="monotone" dataKey={name} stroke={seriesColors[name]} strokeWidth={2} dot={samples.length === 1} activeDot={{ r: 4 }} isAnimationActive={false} />)}
      </LineChart>
    </ResponsiveContainer></div>
  </div>;
}
