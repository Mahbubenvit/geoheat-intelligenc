import { FlaskConical } from "lucide-react";

export default function SampleBadge({ className = "" }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-amber-800 ${className}`}
      title="Synthetic development data – not real measurements"
    >
      <FlaskConical className="h-3 w-3" aria-hidden /> Sample data
    </span>
  );
}
