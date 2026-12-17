// Local stack defaults; set E2E_ADMIN_PASSWORD (never committed) to run against a hosted demo.
export const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@alcovia.test";
export const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "admin123";
