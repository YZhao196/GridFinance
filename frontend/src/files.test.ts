import { describe, expect, it } from "vitest";
import { MAX_BYTES, refusal, sizeText } from "./files";

describe("refusal", () => {
  it("takes allowed files, whatever the case of the extension", () => {
    expect(refusal([{ name: "Policy.PDF", size: 10 }, { name: "a.csv", size: 1 }])).toBeNull();
  });
  it("says why not", () => {
    expect(refusal([{ name: "run.exe", size: 10 }])).toContain("not supported");
    expect(refusal([{ name: "noext", size: 10 }])).toContain("not supported");
    expect(refusal([{ name: "a.pdf", size: 0 }])).toContain("empty");
    expect(refusal([{ name: "a.pdf", size: MAX_BYTES + 1 }])).toContain("larger than 20 MB");
  });
});

describe("sizeText", () => {
  it("reads at a glance", () => {
    expect([sizeText(12), sizeText(4096), sizeText(3 * 1024 * 1024)]).toEqual(["12\u00a0B", "4\u00a0KB", "3.0\u00a0MB"]);
  });
});
