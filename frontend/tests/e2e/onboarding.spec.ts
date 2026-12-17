import { expect, test } from "@playwright/test";
import { ADMIN_EMAIL, ADMIN_PASSWORD } from "./credentials";

test("admin triggers a payment and the parent completes registration", async ({ page, request }) => {
  // Start from known demo data.
  const login = await request.post("/api/auth/login", { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  const { token } = await login.json();
  await request.post("/api/demo/reset", { headers: { Authorization: `Bearer ${token}` } });
  await request.post("/api/demo/clock/advance", { headers: { Authorization: `Bearer ${token}` }, data: { to_local_time: "11:00" } });

  await page.goto("/login");
  await page.getByLabel("Email").fill(ADMIN_EMAIL);
  await page.getByLabel("Password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();

  await page.getByRole("link", { name: "Demo controls" }).click();
  await page.locator("#enr").selectOption("ENR-DEMO01");
  await page.getByRole("button", { name: "Simulate successful payment" }).click();
  await expect(page.getByText('"outcome": "onboarding_started"')).toBeVisible();

  // The worker delivers the WhatsApp message containing the parent's link.
  const inbox = page.getByText(/\/onboard\/[A-Za-z0-9_-]+/).first();
  await expect(inbox).toBeVisible({ timeout: 20_000 });
  const link = (await inbox.textContent())!.match(/\/onboard\/[A-Za-z0-9_-]+/)![0];

  await page.goto("/students");
  await page.getByRole("link", { name: "Aarav Mehta" }).click();
  await expect(page.getByText("Parent registration").first()).toBeVisible();

  // Parent opens the link (no admin session involved) and submits.
  const parent = await page.context().browser()!.newPage();
  await parent.goto(link);
  await parent.getByLabel("Your mobile (WhatsApp)").fill("+919822222201");
  await parent.getByLabel("Your email").fill("neha.mehta@example.com");
  await parent.getByRole("checkbox").check();
  await parent.getByRole("button", { name: "Complete registration" }).click();
  await expect(parent.getByRole("heading", { name: "Thank you!" })).toBeVisible();

  // Single-use: the same link now reports completion instead of a second form.
  await parent.reload();
  await expect(parent.getByRole("heading", { name: "Already completed" })).toBeVisible();

  await page.reload();
  await expect(page.getByText("App install").first()).toBeVisible();
});
