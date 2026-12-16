/** Client-side checks for fast feedback only; the server re-validates everything. */

export function normalizePhone(v: string): string {
  return v.replace(/[\s\-()]/g, "");
}

export function validatePhone(v: string, required: boolean): string | null {
  const s = normalizePhone(v ?? "");
  if (!s) return required ? "Required" : null;
  return /^\+[1-9]\d{7,14}$/.test(s) ? null : "Use international format, e.g. +919876543210";
}

export function validateEmail(v: string, required: boolean): string | null {
  if (!v) return required ? "Required" : null;
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? null : "Enter a valid email";
}
