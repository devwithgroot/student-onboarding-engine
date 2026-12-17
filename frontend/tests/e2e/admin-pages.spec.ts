import { expect, test, type Page } from "@playwright/test";
import { ADMIN_EMAIL, ADMIN_PASSWORD } from "./credentials";

let pageErrors: string[];

test.beforeEach(async ({ page, request }) => {
  const login = await request.post("/api/auth/login", { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  const { token } = await login.json();
  expect((await request.post("/api/demo/reset", { headers: { Authorization: `Bearer ${token}` } })).ok()).toBe(true);

  pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));
  await page.goto("/login");
  await page.getByLabel("Email").fill(ADMIN_EMAIL);
  await page.getByLabel("Password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
});

test.afterEach(() => expect(pageErrors).toEqual([]));

const openPage = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Main" }).getByRole("link", { name, exact: true }).click();

test("every sidebar page renders, and back navigation works", async ({ page }) => {
  const pages: [string, string][] = [
    ["Dashboard", "Dashboard"],
    ["Students", "Students"],
    ["Needs attention", "Needs attention"],
    ["Notifications", "Notifications"],
    ["Scheduled jobs", "Scheduled jobs"],
    ["Automation settings", "Automation settings"],
    ["Message templates", "Message templates"],
    ["Questionnaire", "Onboarding questionnaire"],
    ["Demo controls", "Demo controls"],
  ];
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(pages.length);
  for (const [link, heading] of pages) {
    await openPage(page, link);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  }
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "Onboarding questionnaire" })).toBeVisible();
});

test("admin drafts, edits, validates and publishes a questionnaire", async ({ page }) => {
  await openPage(page, "Questionnaire");
  await expect(page.locator("fieldset")).toHaveCount(7);
  await page.getByRole("button", { name: "Edit (create draft)" }).click();
  await expect(page.getByText("Draft v2")).toBeVisible();

  const card = page.locator("fieldset").filter({ has: page.locator("legend code", { hasText: /^which_exam$/ }) });
  const target = card.getByLabel("Rule 1 target", { exact: true });
  const publish = page.getByRole("button", { name: "Publish", exact: true });
  await card.getByRole("button", { name: "+ Add rule" }).click();
  await card.getByLabel("Rule 1 value", { exact: true }).selectOption("jee");

  // A rule pointing backwards is a loop: the server's validator blocks publishing.
  await target.selectOption("competitive_exam");
  await expect(page.getByText(/Circular branch/).first()).toBeVisible();
  await expect(publish).toBeDisabled();

  await target.selectOption("coaching");
  await expect(page.getByText(/^Valid: no broken references/)).toBeVisible();
  await expect(publish).toBeEnabled();

  const saved = page.waitForResponse((r) => r.request().method() === "PUT" && r.url().includes("/questionnaires/"));
  await page.getByRole("button", { name: "Save draft" }).click();
  expect((await saved).ok()).toBe(true);
  await page.reload();
  await expect(target).toHaveValue("coaching");

  await publish.click();
  await page.getByRole("dialog").getByRole("button", { name: "Publish" }).click();
  await expect(page.getByRole("button", { name: "v2 published" })).toBeVisible();
  await expect(page.getByRole("button", { name: "v1 archived" })).toBeVisible();
  await expect(target).toHaveValue("coaching");
});
