import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FormattedAnswer, readableAnswer } from "@/components/formatted-answer";

describe("formatted answer", () => {
  it("renders emphasis and removes internal citation markers without injecting HTML", () => {
    const html = renderToStaticMarkup(<FormattedAnswer text="**Sachin Tendulkar** leads [web:4]. <script>alert(1)</script>" />);
    expect(html).toContain("<strong>Sachin Tendulkar</strong>");
    expect(html).not.toContain("[web:4]");
    expect(html).toContain("&lt;script&gt;");
  });
  it("renders displayed and inline math and replaces verified citation IDs with source names", () => {
    const text = "The window is **Tuesday**【dc3d04870d2a4d28af7ecc053f51ded8:0】.\n\n\\[x \\times x + 3 \\times x\\] and \\(x^2\\).";
    const citations = [{ chunk_id: "dc3d04870d2a4d28af7ecc053f51ded8:0", source_name: "knowledge-source.pdf" }];
    const html = renderToStaticMarkup(<FormattedAnswer text={text} citations={citations} />);
    expect(html).toContain("knowledge-source.pdf");
    expect(html).not.toContain("dc3d04870d2a4d28af7ecc053f51ded8");
    expect(html).toContain("katex");
    expect(readableAnswer(text, citations)).toContain("$$");
  });
  it("keeps answer tables in a labeled, scrollable region", () => {
    const html = renderToStaticMarkup(<FormattedAnswer text={"| Inventor | Contribution |\n|---|---|\n| Swan | Early lamp |"} />);
    expect(html).toContain('class="answer-table-scroll"');
    expect(html).toContain('aria-label="Answer table"');
    expect(html).toContain("<table>");
  });
});
