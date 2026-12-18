export interface Note { id: string; title: string; body: string; order: number }
export const DRAFT = "__draft";

/** An empty notepad shows one blank in-memory tab; it is only written to the store once edited (§8). */
export const withDraft = (rows: Note[]): Note[] => (rows.length ? rows : [{ id: DRAFT, title: "Untitled", body: "", order: 0 }]);
