import { test } from "@playwright/test";
test("harness route without env", async ({ page }) => {
  await page.goto("/palette-harness");
  console.log("BODYTEXT", JSON.stringify((await page.locator("body").innerText()).slice(0, 200)));
});
