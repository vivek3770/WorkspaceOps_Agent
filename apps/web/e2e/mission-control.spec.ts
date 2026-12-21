import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("approve, edit, and reject flows work in demo mode", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: /try demo/i }).click();
  await expect(page).toHaveURL(/\/workspace/);

  // Approve the Acme email proposal.
  const emailCard = page.getByRole("article", { name: "Follow-up email to Acme" });
  await emailCard.getByRole("button", { name: /^approve$/i }).click();
  await expect(emailCard.getByText("Approved")).toBeVisible();

  // Edit the sheet update proposal and verify its hash updates.
  const sheetCard = page.getByRole("article", { name: "Update Leads!C2 status" });
  const hashBefore = await sheetCard.getByText(/Hash:/).textContent();
  await sheetCard.getByRole("button", { name: /^edit$/i }).click();
  await sheetCard.getByLabel("New value").fill("Replied");
  await sheetCard.getByRole("button", { name: /save changes/i }).click();
  await expect(sheetCard.getByText("Replied")).toBeVisible();
  const hashAfter = await sheetCard.getByText(/Hash:/).textContent();
  expect(hashAfter).not.toBe(hashBefore);

  // Reject the IST calendar event proposal.
  const eventCard = page.getByRole("article", { name: /Book 30-min Lead Review/i });
  await eventCard.getByRole("button", { name: /^reject$/i }).click();
  await expect(eventCard.getByText("Rejected")).toBeVisible();
});

for (const width of [360, 768, 1440]) {
  test(`no horizontal overflow at ${width}px width`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/workspace");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
  });
}

test("landing and workspace pass axe accessibility scan without serious issues", async ({
  page,
}) => {
  for (const route of ["/", "/workspace"]) {
    await page.goto(route);
    const results = await new AxeBuilder({ page }).analyze();
    const serious = results.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(serious, `${route} axe violations: ${JSON.stringify(serious)}`).toEqual([]);
  }
});
