import { signal } from "@preact/signals";

/** The subset of the pywebview JS bridge the custom window chrome uses. */
export interface DesktopApi {
  state(): Promise<{ available: boolean; maximized: boolean; resizable: boolean }>;
  minimize(): Promise<void>;
  toggle_maximize(): Promise<boolean>;
  close(): Promise<void>;
  position(): Promise<{ x: number; y: number }>;
  move_to(x: number, y: number): Promise<void>;
  begin_resize(edge: string): Promise<void>;
  open_url(url: string): Promise<boolean>;
}

export const desktop = signal<DesktopApi | null>(null);
export const maximized = signal(false);
export const resizable = signal(false);

/**
 * Adopt the bridge once pywebview has injected it. In a plain browser this never
 * resolves, so the page keeps the browser's own titlebar and shows no window buttons.
 */
export function initDesktop(): () => void {
  let stopped = false;
  let timer = 0;

  const sync = () => {
    desktop.value?.state()
      .then((s) => { maximized.value = s.maximized; })
      .catch(() => { /* the window is going away */ });
  };

  const adopt = () => {
    if (stopped || desktop.value) return true;
    const api = (window as unknown as { pywebview?: { api?: DesktopApi } }).pywebview?.api;
    if (!api) return false;
    desktop.value = api;
    api.state()
      .then((s) => { maximized.value = s.maximized; resizable.value = s.resizable; })
      .catch(() => {});
    window.addEventListener("resize", sync);
    return true;
  };

  const stop = () => {
    stopped = true;
    if (timer) clearInterval(timer);
    window.removeEventListener("pywebviewready", adopt);
    window.removeEventListener("resize", sync);
  };

  window.addEventListener("pywebviewready", adopt);
  if (!adopt()) timer = window.setInterval(() => { if (adopt()) clearInterval(timer); }, 120);
  return stop;
}
