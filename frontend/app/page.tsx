import { ArrowRight, ArrowUpRight, Gauge, GitBranch, Github, Radio, Zap } from "lucide-react";
import Link from "next/link";
import { Brand } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { LandingTrace } from "@/components/waterfall";

const repo = "https://github.com/couldbeharshith/blackbox";
const capabilities = [
  { href: "/dashboard/topology", name: "Follow a request", desc: "See how HTTP requests cross the gateway, become Kafka events, and reach the worker.", Icon: GitBranch },
  { href: "/dashboard/chaos", name: "Introduce a fault", desc: "Add latency, errors, or backpressure and measure the effect on running services.", Icon: Zap },
  { href: "/dashboard/history", name: "Measure recovery", desc: "Compare before, during, and after in experiment history backed by live measurements.", Icon: Gauge },
];

export default function Home() {
  return <div className="landing">
    <header className="landing-header"><div className="site-frame landing-nav">
      <Brand />
      <nav aria-label="Main navigation"><Link href="/dashboard">Overview</Link><Link href="/dashboard/chaos">Chaos Lab</Link><a href={repo}><Github size={16} /> Source</a></nav>
      <Button asChild variant="outline"><Link href="/dashboard">Open dashboard <ArrowUpRight size={16} /></Link></Button>
    </div></header>
    <main className="site-frame" id="main">
      <div className="landing-hero">
        <div className="landing-copy">
          <p className="project-kind"><Radio size={17} /> Distributed systems lab</p>
          <h1>See where<br />systems break.</h1>
          <p>Follow one order through HTTP and Kafka. Introduce a controlled failure, then watch the system recover in live telemetry.</p>
          <div className="hero-actions">
            <Button asChild><Link href="/dashboard">Open dashboard <ArrowRight size={18} /></Link></Button>
            <Button asChild variant="ghost"><Link href="/dashboard/topology">Explore the topology</Link></Button>
          </div>
        </div>
        <LandingTrace />
      </div>
      <section className="landing-capabilities" aria-label="What you can do">
        {capabilities.map(({ href, name, desc, Icon }) => <Link href={href} className="capability" key={href}>
          <span className="capability-icon"><Icon size={20} /></span>
          <span><strong>{name}</strong><span>{desc}</span></span><ArrowUpRight size={16} className="capability-arrow" />
        </Link>)}
      </section>
    </main>
    <footer className="site-frame landing-footer"><span>BLACKBOX is an open-source project for local Kubernetes and Docker.</span><a href={repo}>View on GitHub <ArrowUpRight size={14} /></a></footer>
  </div>;
}
