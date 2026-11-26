import { Box } from "lucide-react";
import Link from "next/link";

export function Brand() {
  return <Link href="/" className="brand" aria-label="BLACKBOX home">
    <span className="brand-mark"><Box size={20} strokeWidth={1.8} /></span>
    <span>BLACKBOX</span>
  </Link>;
}
