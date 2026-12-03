import { describe, expect, it } from "vitest";
import { buildXlsx } from "./xlsx";

describe("xlsx", () => {
  it("writes a readable single-sheet workbook", async () => {
    const blob = buildXlsx(
      "Transactions",
      [["Date", "date"], ["Description", "text"], ["Amount", "money"]],
      [["2026-10-01", "Rent", -520]],
      [12, 40, 14],
    );
    const bytes = new Uint8Array(await blob.arrayBuffer());
    // ZIP local-file header
    expect([bytes[0], bytes[1]]).toEqual([0x50, 0x4b]);
    const text = new TextDecoder().decode(bytes);
    expect(text).toContain("xl/worksheets/sheet1.xml");
    expect(text).toContain("Transactions");
    expect(text).toContain('t="inlineStr"');
    expect(text).toContain("<v>-520</v>");
  });
});
