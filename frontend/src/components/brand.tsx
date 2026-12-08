import { Activity } from "lucide-react";
import { Link } from "react-router";

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <Link to="/" className="brand" aria-label="NeuroRoute home">
      <span className="brand-mark"><Activity size={22} strokeWidth={2.1} /></span>
      {!compact && <span>Neuro<span className="brand-accent">Route</span></span>}
    </Link>
  );
}
