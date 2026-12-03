import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  // Exercise the storefront's bundled Northwind catalog without a backend or payment account.
  await page.route("**/api/catalog", route => route.fulfill({ status: 503, body: "" }));
  await page.route("https://images.unsplash.com/**", route => route.abort());
  await page.goto("/");
});

test("Catalog displays the offline Northwind assortment", async ({ page }) => {
  for (const product of ["Chai Tea Master Case", "Ikura Cold Chain Pack", "Tarte au Sucre Tray"]) {
    await expect(page.getByRole("heading", { name: product })).toBeVisible();
  }
});

test("Cart recalculates case totals and prevents empty orders", async ({ page }) => {
  const quantity = page.getByRole("article").filter({ hasText: "Chai Tea Master Case" }).getByRole("spinbutton");
  const checkout = page.getByRole("complementary", { name: "Checkout" });
  await quantity.fill("3");
  await expect(checkout.getByText("$567", { exact: true })).toBeVisible();
  await quantity.fill("0");
  await expect(checkout.getByText("No cases selected.")).toBeVisible();
  await expect(checkout.getByRole("button")).toBeDisabled();
});

test("Checkout submits the selected cases and shows the risk decision", async ({ page }) => {
  await page.route("**/api/checkout", route => route.fulfill({
    json: { checkoutId: "co-browser", paymentIntentId: "pi-browser", clientSecret: "", riskScore: 12, status: "stubbed" },
  }));
  const submitted = page.waitForRequest(request => request.url().endsWith("/api/checkout"));
  await page.getByRole("button", { name: "Create payment intent" }).click();
  expect((await submitted).postDataJSON().lines).toEqual([{ productId: "chai-001", quantity: 2 }]);
  await expect(page.getByText("Payment intent pi-browser is stubbed.")).toBeVisible();
  await expect(page.getByText("12", { exact: true })).toBeVisible();
});

test("Checkout keeps the cart editable after an API failure", async ({ page }) => {
  await page.route("**/api/checkout", route => route.fulfill({ status: 503, body: "" }));
  await page.getByRole("button", { name: "Create payment intent" }).click();
  await expect(page.getByText("Checkout failed with 503")).toBeVisible();
  await page.getByRole("article").filter({ hasText: "Chai Tea Master Case" }).getByRole("spinbutton").fill("1");
  await expect(page.getByText("Checkout failed with 503")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Create payment intent" })).toBeEnabled();
});
