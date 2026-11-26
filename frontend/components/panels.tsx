import { Activity, CircleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { WINDOW_OPTIONS } from "@/lib/windows";
import type { Window } from "@/lib/types";

export function PageHeader({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1><p>{description}</p></div>{children}</div>;
}

export function Panel({ id, title, detail, children, action, className = "" }: { id?: string; title: string; detail?: string; children: ReactNode; action?: ReactNode; className?: string }) {
  return <section id={id} className={`panel ${className}`}><header className="panel-heading"><div><h2>{title}</h2>{detail && <p>{detail}</p>}</div>{action}</header>{children}</section>;
}

export function Empty({ message }: { message: string }) {
  return <div className="empty-state"><Activity size={18} /><p>{message}</p></div>;
}

export function ErrorNotice({ message }: { message?: string }) {
  return message ? <div className="error-notice" role="alert"><CircleAlert size={17} />{message}</div> : null;
}

export function Status({ ready }: { ready?: boolean }) {
  return <span className={`status ${ready === true ? "status-good" : ready === false ? "status-bad" : ""}`}><i />{ready === true ? "Ready" : ready === false ? "Unavailable" : "Pending"}</span>;
}

export function WindowSelect({ value, onChange }: { value: Window; onChange: (value: Window) => void }) {
  return <select aria-label="Time window" value={value} onChange={(event) => onChange(event.target.value as Window)}>
    {Object.entries(WINDOW_OPTIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
  </select>;
}
