import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";
import "@/formatted-answer.css";

export interface AnswerCitation {
  chunk_id: string;
  doc_id?: string;
  source_name?: string;
  source_url?: string;
}

function escapeMarkdown(value: string) {
  return value.replace(/[\\`*_{}[\]()#+!|<>]/g, "\\$&");
}

function sourceLabel(citation: AnswerCitation) {
  if (citation.source_name?.trim()) return citation.source_name.trim();
  if (citation.source_url) {
    try { return new URL(citation.source_url).hostname; } catch { /* use a generic label */ }
  }
  return "Source";
}

export function readableAnswer(text: string, citations: AnswerCitation[] = []) {
  const byId = new Map(citations.map((item) => [item.chunk_id, item]));
  return text
    .replace(/(?:【|\[)([A-Za-z0-9_-]+:[0-9]+)(?:】|\])/g, (_match, id: string) => {
      const citation = byId.get(id);
      return citation ? ` (${escapeMarkdown(sourceLabel(citation))})` : "";
    })
    .replace(/\\\[\s*([\s\S]*?)\s*\\\]/g, (_match, formula: string) => `\n\n$$\n${formula}\n$$\n\n`)
    .replace(/\\\(\s*([\s\S]*?)\s*\\\)/g, (_match, formula: string) => `$${formula}$`)
    .trim();
}

export function FormattedAnswer({ text, citations = [] }: { text: string; citations?: AnswerCitation[] }) {
  return <div className="formatted-answer"><ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={{ table: ({ children }) => <div className="answer-table-scroll" role="region" aria-label="Answer table" tabIndex={0}><table>{children}</table></div> }}>{readableAnswer(text, citations)}</ReactMarkdown></div>;
}
