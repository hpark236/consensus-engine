import type { ReactNode } from "react";
import ShinyText from "./reactbits/ShinyText";

export function Section({ id, kicker, title, intro, right, children }: { id: string; kicker: string; title: string; intro?: ReactNode; right?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="mx-auto w-full max-w-7xl px-4 py-16 sm:px-6 lg:py-20">
      <div className="mb-8 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-3xl">
          <div className="mb-2 font-mono text-[11px] uppercase tracking-[0.22em] text-engine">
            <ShinyText text={kicker} color="#3987e5" shineColor="#cfe3ff" speed={3} />
          </div>
          <h2 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">{title}</h2>
          {intro && <p className="mt-3 text-sm leading-relaxed text-ink-2 sm:text-[15px]">{intro}</p>}
        </div>
        {right}
      </div>
      {children}
    </section>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`min-w-0 rounded-2xl border border-line bg-surface p-5 sm:p-6 ${className}`}>{children}</div>;
}

export function CardTitle({ children, note }: { children: ReactNode; note?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
      <h3 className="text-sm font-semibold text-ink">{children}</h3>
      {note && <span className="text-xs text-muted">{note}</span>}
    </div>
  );
}

/** Banner for sections whose real data does not exist yet. Content below it is filler. */
export function Unavailable({ title, reason, filler = true }: { title: string; reason: ReactNode; filler?: boolean }) {
  return (
    <div className="mb-6 flex flex-col gap-2 rounded-xl border border-warn/40 bg-warn/[0.06] px-4 py-3 sm:flex-row sm:items-start sm:gap-4">
      <span className="shrink-0 rounded-md border border-warn/50 px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-warn">Unavailable</span>
      <div className="text-sm text-ink-2">
        <span className="font-semibold text-ink">{title}.</span> {reason}
        {filler && <span className="text-warn"> Everything shown below in this section is sample filler, not real results.</span>}
      </div>
    </div>
  );
}

/** Diagonal SAMPLE watermark over filler content. */
export function SampleWatermark({ children }: { children: ReactNode }) {
  return (
    <div className="relative min-w-0">
      <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center overflow-hidden rounded-2xl">
        <span className="-rotate-12 select-none font-mono text-5xl font-bold tracking-[0.3em] text-warn/15 sm:text-7xl">SAMPLE</span>
      </div>
      <div className="opacity-80">{children}</div>
    </div>
  );
}

export function Stat({ label, value, sub, accent }: { label: string; value: ReactNode; sub?: ReactNode; accent?: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface-2/60 px-4 py-3">
      <div className="text-[11px] uppercase tracking-wider text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold" style={{ color: accent ?? "var(--color-ink)" }}>
        {value}
      </div>
      {sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}
    </div>
  );
}

export function Tag({ children, tone = "muted" }: { children: ReactNode; tone?: "muted" | "warn" | "engine" | "critical" | "good" }) {
  const tones = {
    muted: "border-line text-ink-2",
    warn: "border-warn/50 text-warn",
    engine: "border-engine/50 text-engine",
    critical: "border-critical/60 text-critical",
    good: "border-good/60 text-good",
  };
  return <span className={`inline-flex items-center rounded-md border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${tones[tone]}`}>{children}</span>;
}

export function PageHeader({ kicker, title, intro, right }: { kicker: string; title: ReactNode; intro?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div className="max-w-3xl">
        <div className="mb-2 font-mono text-[11px] uppercase tracking-[0.22em] text-engine">
          <ShinyText text={kicker} color="#3987e5" shineColor="#cfe3ff" speed={3} />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">{title}</h1>
        {intro && <div className="mt-3 text-sm leading-relaxed text-ink-2 sm:text-[15px]">{intro}</div>}
      </div>
      {right}
    </div>
  );
}

export function Page({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return <div className={`mx-auto w-full px-4 py-10 sm:px-6 ${wide ? "max-w-[1600px]" : "max-w-7xl"}`}>{children}</div>;
}

/** Engine-site flag for something that has no real data yet. No filler is shown with it. */
export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-warn/40 bg-warn/[0.04] px-4 py-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
        <span className="shrink-0 self-start rounded-md border border-warn/50 px-2 py-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-warn">Empty</span>
        <div className="text-sm leading-relaxed text-ink-2">
          <span className="font-semibold text-ink">{title}.</span> {children}
        </div>
      </div>
    </div>
  );
}

/** Engine-site flag for a feature that is not built yet. */
export function NotBuilt({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-line bg-surface/60 px-4 py-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
        <span className="shrink-0 self-start rounded-md border border-line px-2 py-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-muted">Not built yet</span>
        <div className="text-sm leading-relaxed text-ink-2">
          <span className="font-semibold text-ink">{title}.</span> {children}
        </div>
      </div>
    </div>
  );
}
