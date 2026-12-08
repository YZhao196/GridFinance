import { signal } from "@preact/signals";
import { api } from "./api";
import { desktop } from "./desktop";
import { errorText } from "./state";

export interface UpdateInfo {
  available: boolean;
  current: string;
  latest: string;
  tag: string;
  url: string;
  download_url: string;
  published_at: string;
  reason: string;
}

export const update = signal<UpdateInfo | null>(null);
export const updateError = signal("");
export const checking = signal(false);

export async function checkForUpdate(): Promise<UpdateInfo | null> {
  checking.value = true;
  updateError.value = "";
  try {
    const info = await api.get<UpdateInfo>("/api/update");
    update.value = info;
    return info;
  } catch (e) {
    updateError.value = errorText(e);
    return null;
  } finally {
    checking.value = false;
  }
}

/** The release page in the user's browser; nothing is downloaded or run by the app. */
export function openUpdate(info: UpdateInfo): void {
  const url = info.url || info.download_url;
  if (!url) return;
  if (desktop.value) desktop.value.open_url(url);
  else window.open(url, "_blank", "noopener");
}
