import type { ReactNode } from "react";
import "@/result-details.css";

function title(name: string) { return name.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()); }
function readable(value: unknown): ReactNode {
  if (value == null) return <span className="result-empty">Not recorded</span>;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  if (typeof value === "string") return value.replaceAll("_", " ");
  if (Array.isArray(value)) return value.length ? <ol className="result-list">{value.map((item, index) => <li key={index}>{readable(item)}</li>)}</ol> : <span className="result-empty">No items</span>;
  if (typeof value === "object") return <ResultDetails value={value as Record<string, unknown>} />;
  return String(value);
}
export function ResultDetails({ value }: { value: unknown }) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return <div className="result-details">{readable(value)}</div>;
  return <dl className="result-details">{Object.entries(value).map(([name, item]) => <div key={name}><dt>{title(name)}</dt><dd>{readable(item)}</dd></div>)}</dl>;
}
