import { describe, expect, it } from "vitest";
import { renderMarkdown } from "./markdown";

describe("markdown", () => {
  it("escapes html so output is safe", () => {
    expect(renderMarkdown("<script>alert(1)</script>")).not.toContain("<script>");
  });
  it("renders bold, italics, code, lists and links", () => {
    const html = renderMarkdown("**b** and *i* and `c`\n\n- one\n- two\n\n[x](https://a.test)");
    expect(html).toContain("<strong>b</strong>");
    expect(html).toContain("<em>i</em>");
    expect(html).toContain("<code>c</code>");
    expect(html).toContain("<li>two</li>");
    expect(html).toContain('href="https://a.test"');
  });
  it("refuses javascript: links", () => {
    expect(renderMarkdown("[x](javascript:alert(1))")).not.toContain("href");
  });
  it("keeps code fences literal", () => {
    expect(renderMarkdown("```\n**no**\n```")).toContain("**no**");
  });
});
