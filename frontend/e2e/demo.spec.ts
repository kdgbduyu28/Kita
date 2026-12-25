import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(violations.map((v) => ({ rule: v.id, where: v.nodes.map((n) => n.target.join(" ")) }))).toEqual([]);
}

async function openDemo(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
}

async function openTab(page: Page, name: string) {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }).click();
  await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  // Keep the tests on this machine: no Turnstile script.
  await page.route("https://challenges.cloudflare.com/**", (route) => route.abort());
});

test("sign-in page is accessible", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Try the demo" })).toBeVisible();
  await expectAccessible(page);
});

test("the demo opens on an overview with sales", async ({ page }) => {
  await openDemo(page);
  await expect(page.getByText("Lakbay Bags", { exact: true })).toBeVisible();
  await expect(page.getByRole("img", { name: "Waterfall from gross sales to net" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Still owed to you" })).toBeVisible();
  await expectAccessible(page);
});

test("exceptions lists open problems and the weekly summary", async ({ page }) => {
  await openDemo(page);
  await openTab(page, "Exceptions");
  await expect(page.getByRole("button", { name: "Mark resolved" }).first()).toBeVisible();

  const week = page.getByRole("region", { name: "This week" });
  await expect(week.getByText("Still to recover")).toBeVisible();
  await expect(week.getByRole("button", { name: "Copy as text" })).toBeVisible();
  await expectAccessible(page);

  const resolved = page.getByRole("button", { name: "resolved", exact: true });
  await resolved.click();
  await expect(resolved).toHaveAttribute("aria-pressed", "true");
});

test("taxes shows withholding and certificates", async ({ page }) => {
  await openDemo(page);
  await openTab(page, "Taxes");
  const rows = page.getByRole("region", { name: "Withholding by quarter" }).getByRole("row");
  await expect(rows.nth(1)).toBeVisible();
  await expect(page.getByRole("cell", { name: "2307 missing" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Use the sample 2307" })).toBeVisible();
  await expectAccessible(page);
});

test("copilot loads with suggested questions", async ({ page }) => {
  await openDemo(page);
  await openTab(page, "Copilot");
  await expect(page.getByRole("textbox", { name: "Question" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Which problems should I fix first?" })).toBeVisible();
  await expectAccessible(page);
});

test("a sleeping server shows a waking page, then opens by itself", async ({ page }) => {
  let refused = false;
  await page.route("**/api/v1/auth/me", async (route) => {
    if (refused) return route.continue();
    refused = true;
    return route.fulfill({ status: 502, contentType: "text/html", body: "Bad Gateway" });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "The server is waking up" })).toBeVisible();
  await expectAccessible(page);
  await expect(page.getByRole("button", { name: "Try the demo" })).toBeVisible({ timeout: 15_000 });
});

test("a sample report is read, checked and imported", async ({ page }) => {
  await openDemo(page);
  await openTab(page, "Channels");
  const sample = page.getByRole("listitem").filter({ hasText: "Shopee income report, November" });
  await sample.getByRole("button", { name: "Use this file" }).click();
  const importRows = page.getByRole("button", { name: /^Import \d+ rows$/ });
  const done = page.getByText(/^Imported \d+ rows/);
  await expect(importRows.or(done)).toBeVisible({ timeout: 15_000 });
  // On a second run against the same database Kita knows the file and only shows its result.
  if (await importRows.isVisible()) {
    await importRows.click();
    // The demo's ledger already has November, so nothing may be counted twice.
    await expect(done).toContainText("already in your ledger", { timeout: 15_000 });
  }
  await expect(done).toBeVisible();
});

test("payouts with problems open to show the gap", async ({ page }) => {
  await openDemo(page);
  await openTab(page, "Payouts");
  await page.getByRole("checkbox", { name: "Only payouts with problems" }).check();
  await page.getByRole("row").filter({ hasText: "Payout doesn't add up" }).first().click();
  const drawer = page.getByRole("dialog", { name: "Payout details" });
  await expect(drawer.getByText("Short by")).toBeVisible();
  await expect(drawer.getByText("₱1,204.00")).toBeVisible();
});

test("a lender link opens the report and downloads it as a PDF", async ({ page }) => {
  await openDemo(page);
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Share" }).click();
  await page.getByRole("textbox", { name: "Who is it for?" }).fill("Browser test");
  await page.getByRole("button", { name: "Create link" }).click();
  await expect(page.getByText("Link created.")).toBeVisible();
  const url = await page.locator("code").innerText();

  await page.goto(url);
  await expect(page.getByRole("heading", { name: /Lakbay Bags/, level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verified monthly cash" })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download PDF" }).click();
  expect((await download).suggestedFilename()).toBe("kita-lender-report.pdf");
});
