import { DashboardShell } from "@/components/dashboard-shell";
import "@xyflow/react/dist/style.css";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return <DashboardShell>{children}</DashboardShell>;
}
