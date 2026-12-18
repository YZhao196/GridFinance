import { describe, expect, it } from "vitest";
import { DRAFT, withDraft } from "./notes";

describe("withDraft", () => {
  it("shows one blank in-memory tab for an empty notepad, so viewing never writes", () => {
    const rows = withDraft([]);
    expect(rows).toHaveLength(1);
    expect(rows[0].id).toBe(DRAFT);
  });
  it("leaves saved notes alone", () => {
    const saved = [{ id: "n1", title: "A", body: "x", order: 0 }];
    expect(withDraft(saved)).toBe(saved);
  });
});
