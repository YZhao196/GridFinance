// Files the user attaches or keeps: the limits, and getting one ready to upload.
// The server enforces the same limits (finance_tool/store/documents.py).

export const ACCEPT = ".pdf,.png,.jpg,.jpeg,.gif,.webp,.heic,.txt,.md,.csv,.ofx,.qif,.docx,.xlsx,.odt,.ods";
export const CATEGORIES = ["Tax", "Insurance", "Receipts", "Statements", "Contracts", "Identity", "Warranty", "Other"];
export const MAX_BYTES = 20 * 1024 * 1024;
export const MAX_FILES = 5;

export interface DocFile {
  id: string; name: string; size: number; kept: boolean; category: string;
  doc_date: string | null; expires: string | null; note: string;
  deleted_at: string | null; available: boolean; days_left: number | null;
}

export const sizeText = (n: number) =>
  n < 1024 ? `${n}\u00a0B` : n < 1024 * 1024 ? `${Math.round(n / 1024)}\u00a0KB` : `${(n / 1024 / 1024).toFixed(1)}\u00a0MB`;

/** Why these files cannot be taken, or null. */
export function refusal(files: { name: string; size: number }[]): string | null {
  const allowed = ACCEPT.split(",");
  for (const f of files) {
    const dot = f.name.lastIndexOf(".");
    if (dot < 0 || !allowed.includes(f.name.slice(dot).toLowerCase())) return `${f.name}: that file type is not supported`;
    if (!f.size) return `${f.name} is empty`;
    if (f.size > MAX_BYTES) return `${f.name} is larger than 20 MB`;
  }
  return null;
}

export const readBase64 = (file: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] ?? "");
    reader.onerror = () => reject(new Error("That file could not be read"));
    reader.readAsDataURL(file);
  });

/** A phone photo is often over what a model takes, so the chat sends a smaller copy. */
export async function shrink(file: File): Promise<File> {
  if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size <= 3_500_000) return file;
  try {
    const image = await createImageBitmap(file);
    const scale = Math.min(1, 2200 / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    return blob ? new File([blob], file.name.replace(/\.[^.]+$/, ".jpg"), { type: "image/jpeg" }) : file;
  } catch {
    return file; // not a picture the browser can draw; the server has the last word
  }
}
