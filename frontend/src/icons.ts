import add from "./icons/add.svg";
import analytics from "./icons/analytics.svg";
import attach from "./icons/attach.svg";
import line from "./icons/chart--line.svg";
import chat from "./icons/chat.svg?no-inline";
import check from "./icons/checkmark.svg";
import down from "./icons/chevron--down.svg";
import left from "./icons/chevron--left.svg";
import right from "./icons/chevron--right.svg";
import up from "./icons/chevron--up.svg";
import close from "./icons/close.svg";
import dashboard from "./icons/dashboard.svg";
import document_ from "./icons/document.svg";
import download from "./icons/download.svg";
import draggable from "./icons/draggable.svg";
import help from "./icons/help.svg";
import maximize from "./icons/maximize.svg?no-inline";
import minimize from "./icons/minimize.svg?no-inline";
import bell from "./icons/notification.svg";
import more from "./icons/overflow-menu--horizontal.svg";
import receipt from "./icons/receipt.svg";
import renew from "./icons/renew.svg";
import restore from "./icons/restore.svg?no-inline";
import search from "./icons/search.svg";
import send from "./icons/send.svg";
import settings from "./icons/settings.svg";
import table from "./icons/table--split.svg";
import tiles from "./icons/tiles.svg?no-inline";
import time from "./icons/time.svg";

export const ICONS = { add, analytics, attach, document: document_, line, chat, check, down, left, right, up, close, dashboard, download, draggable, help, bell, maximize, minimize, more, receipt, renew, restore, search, send, settings, table, tiles, time } as const;
export type IconName = keyof typeof ICONS;

/** The rail icon for a canvas is chosen from its name by keyword (§2.1). */
export function iconForName(name: string): IconName {
  const n = name.toLowerCase();
  if (/bill|receipt|subscri|renew/.test(n)) return "receipt";
  if (/runway|trend|forecast|net|growth|save|saving|goal/.test(n)) return "line";
  if (/analy|insight|report|spend|budget/.test(n)) return "analytics";
  if (/dash|home|overview|main/.test(n)) return "dashboard";
  return "tiles";
}
