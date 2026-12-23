import { beforeEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const get = vi.fn();
vi.mock("../api", () => ({ api: { post: (...a: unknown[]) => post(...a), get: (...a: unknown[]) => get(...a), del: vi.fn() } }));
vi.mock("../state", () => ({ boot: { value: null }, errorText: (e: Error) => e.message, refresh: async () => {}, toast: vi.fn() }));
vi.mock("../files", () => ({ readBase64: async () => "eA==" }));

import { failed, msgs, retryFailed, send } from "./store";

const TEXT = "Please look at the attached file.";
const file = (name: string) => ({ name, size: 1, file: {} as File });
const asked = { id: "m1", role: "user", content: TEXT, thinking: "", tool_calls: [], files: [{ id: "f_a", name: "a.pdf", size: 1, kept: false, available: true }] };

describe("retryFailed", () => {
  beforeEach(() => { post.mockReset(); get.mockReset(); msgs.value = []; });

  it("sends the files of a question that was refused, not those of an older one that reads the same", async () => {
    // a.pdf reached the server and went unanswered; b.pdf was refused before it was stored.
    get.mockResolvedValue({ total: 1, messages: [asked] });
    post.mockRejectedValueOnce(new Error("502"));
    await send("", undefined, [file("a.pdf")]); // total was 0, now 1: stored
    expect(failed.value?.saved).toBe("m1");
    post.mockRejectedValueOnce(new Error("busy"));
    await send("", undefined, [file("b.pdf")]); // total stays 1: not stored
    expect(failed.value?.saved).toBeUndefined();
    post.mockResolvedValue({ total: 2, messages: [] });
    await retryFailed();
    expect(post).not.toHaveBeenCalledWith("/api/chat/truncate", expect.anything());
    expect(post.mock.calls.at(-1)![1]).toMatchObject({ files: [{ name: "b.pdf" }], file_ids: [] });
  });
});
