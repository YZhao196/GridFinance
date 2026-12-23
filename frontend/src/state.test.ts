import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { confirmation, dismissToast, openPop, pauseToast, popouts, requestClose, resumeToast, toast, toasts } from "./state";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.runAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  popouts.value = [];
  confirmation.value = null;
});

/** Stands in for the DOM: says whether a popout currently renders `data-dirty`. */
const dirty = (on: boolean) => vi.stubGlobal("document", { querySelector: () => (on ? {} : null), activeElement: null });

describe("popout discard guard", () => {
  it("closes a clean popout at once", () => {
    dirty(false);
    openPop("sql");
    requestClose();
    expect(confirmation.value).toBeNull();
    vi.advanceTimersByTime(110);
    expect(popouts.value).toHaveLength(0);
  });
  it("asks before closing or replacing a dirty one, and closes only on Discard", () => {
    dirty(false);
    openPop("editor", { n: 1 });
    dirty(true);
    openPop("editor", { n: 2 });
    expect(popouts.value[0].props.n).toBe(1);
    confirmation.value = null;
    requestClose();
    expect(confirmation.value!.title).toBe("Discard changes?");
    vi.advanceTimersByTime(200);
    expect(popouts.value).toHaveLength(1);
    confirmation.value!.run();
    vi.advanceTimersByTime(110);
    expect(popouts.value).toHaveLength(0);
  });
});

describe("toasts", () => {
  it("holds while paused and keeps the time it had left", () => {
    toast("Saved", () => {});
    const { id } = toasts.value[0];
    vi.advanceTimersByTime(8000);
    pauseToast(id);
    vi.advanceTimersByTime(60_000);
    expect(toasts.value).toHaveLength(1);
    resumeToast(id);
    vi.advanceTimersByTime(999);
    expect(toasts.value).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(toasts.value).toHaveLength(0);
  });
  it("dismisses at once", () => {
    toast("No", undefined, true);
    expect(toasts.value[0].error).toBe(true);
    dismissToast(toasts.value[0].id);
    expect(toasts.value).toHaveLength(0);
  });
});
