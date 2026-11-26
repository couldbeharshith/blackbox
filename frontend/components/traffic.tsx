"use client";

import { ArrowUpRight, Radio, Send } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice, Panel } from "@/components/panels";
import { Button } from "@/components/ui/button";
import { api, useLive } from "@/lib/api";
import { readNumber, timeLabel } from "@/lib/types";

type RequestResult = { scenario: string; source: string; time: number; status: number | null; duration_ms: number; trace_id: string | null; error?: string };
type Traffic = { enabled: boolean; profile: string; profiles: Record<string, { label: string; description: string }>; events: RequestResult[] };

export function SendOrder({ compact = false }: { compact?: boolean }) {
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<RequestResult>();
  const [error, setError] = useState<string>();
  const [scenario, setScenario] = useState("valid");

  async function send() {
    setPending(true);
    setResult(undefined);
    setError(undefined);
    try {
      setResult(await api<RequestResult>("requests", { method: "POST", body: JSON.stringify({ scenario }) }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setPending(false);
    }
  }
  return <div className="send-order">
    <div className="heading-actions">
      {!compact && <select aria-label="Request scenario" value={scenario} onChange={(event) => setScenario(event.target.value)}><option value="valid">Valid order</option><option value="invalid_order">Invalid order</option><option value="invalid_token">Invalid token</option></select>}
      <Button onClick={send} disabled={pending}><Send size={15} />{pending ? "Sending order…" : "Send demo order"}</Button>
    </div>
    {result && <div className={`send-result ${compact ? "send-result-compact" : ""}`} role="status">
      <span>{result.status ? `HTTP ${result.status} · ${readNumber(result.duration_ms, 0)} ms` : result.error}</span>
      {result.trace_id && <Link href={`/dashboard/telemetry?tab=traces&trace=${result.trace_id}`}>Open request trace <ArrowUpRight size={14} /></Link>}
    </div>}
    {error && <div className={`send-result ${compact ? "send-result-compact" : ""}`} role="alert">{error}</div>}
  </div>;
}

export function TrafficPanel() {
  const { data, error } = useLive<Traffic>("traffic", 3000);
  const [change, setChange] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string>();
  const mode = change ?? data?.profile ?? "off";
  const profile = data?.profiles[mode];
  const newest = data?.events.at(0);

  async function setProfile(value: string) {
    setSaving(true);
    setSaveError(undefined);
    try {
      const result = await api<Traffic>("traffic", { method: "POST", body: JSON.stringify({ profile: value }) });
      setChange(result.profile);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return <Panel title="Traffic simulator" detail={data?.enabled ? "Send requests through the real gateway" : "Enable local demo mode for continuous traffic"} action={<Radio size={17} />} className="lower-charts">
    <ErrorNotice message={error ?? saveError} />
    <div className="traffic-grid">
      <div><label className="field-label" htmlFor="traffic-profile">Traffic profile</label><select id="traffic-profile" value={mode} disabled={!data?.enabled || saving} onChange={(event) => void setProfile(event.target.value)} aria-busy={saving}>
        {data ? Object.entries(data.profiles).map(([key, value]) => <option key={key} value={key}>{value.label}</option>) : <option value="off">Off</option>}
      </select>
      <p>{profile?.description ?? "Connecting to the control API."}</p></div>
      <div><div className="field-label">One-off request</div><SendOrder /></div>
    </div>
    {newest && <p className="traffic-last">Latest response at {timeLabel(newest.time, true)} <strong>{newest.status ? `HTTP ${newest.status}` : "Unavailable"}</strong></p>}
  </Panel>;
}
