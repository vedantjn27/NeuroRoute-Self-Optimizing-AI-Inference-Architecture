import { describe, expect, it } from "vitest";
import { csvCell } from "@/lib/download";

describe("CSV export safety", () => {
  it("quotes commas and neutralizes spreadsheet formulas in external data", () => {
    expect(csvCell('a,"b"')).toBe('"a,""b"""');
    expect(csvCell("=SUM(1,2)")).toBe('"\'=SUM(1,2)"');
    expect(csvCell(-0.4)).toBe('"-0.4"');
    expect(csvCell(null)).toBe('""');
  });
});
