import { describe, expect, it } from "vitest";
import { fold, noteTitle, stepState, type ChatMsg } from "./parts";

const msg = (id: string, role: ChatMsg["role"], content = "", tool_calls: any[] = []): ChatMsg => ({ id, role, content, thinking: "", tool_calls });

describe("fold", () => {
  it("gathers tool rounds and the answer into one turn", () => {
    const turns = fold([
      msg("1", "user", "hi"),
      msg("2", "assistant", "", [{ id: "a", name: "search_transactions", label: "Searched transactions" }]),
      msg("3", "tool", '{"total": 4, "items": []}', [{ tool_call_id: "a" }]),
      msg("4", "assistant", "Four."),
      msg("5", "assistant", "Stopped."),
    ]);
    expect(turns.map((t) => t.role)).toEqual(["user", "assistant", "assistant"]);
    const first = turns[1] as Extract<(typeof turns)[number], { role: "assistant" }>;
    expect(first.ids).toEqual(["2", "3", "4"]);
    expect(first.text).toBe("Four.");
    expect(first.steps[0]).toMatchObject({ label: "Searched transactions", state: "ok", note: "4 found" });
  });

  it("leaves a step running until its answer is saved", () => {
    const turns = fold([msg("1", "assistant", "", [{ id: "a", name: "x" }])]);
    expect((turns[0] as any).steps[0].state).toBe("running");
  });
});

describe("stepState", () => {
  it("reads approvals, errors and plain text", () => {
    expect(stepState('{"pending_approval": true}', false).state).toBe("wait");
    expect(stepState('{"error": "no such bill"}', false)).toEqual({ state: "fail", note: "no such bill" });
    expect(stepState("(empty)", false)).toEqual({ state: "ok", note: "" });
  });
});

it("titles a note from the first line", () => {
  expect(noteTitle("\n## **Monthly** check-up\nrest")).toBe("Monthly check-up");
});
