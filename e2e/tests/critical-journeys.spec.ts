import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const sellerEmail = process.env.E2E_SELLER_EMAIL ?? "seller.e2e@example.test";
const sellerPassword = process.env.E2E_SELLER_PASSWORD ?? "TrevYqo-E2E-Seller-Password-91!";
const mobileSellerEmail = process.env.E2E_MOBILE_SELLER_EMAIL ?? "seller.mobile.e2e@example.test";
const mobileSellerPassword = process.env.E2E_MOBILE_SELLER_PASSWORD ?? "TrevYqo-E2E-Mobile-Seller-Password-91!";
const buyerEmail = process.env.E2E_BUYER_EMAIL ?? "buyer.e2e@example.test";
const buyerPassword = process.env.E2E_BUYER_PASSWORD ?? "TrevYqo-E2E-Buyer-Password-91!";
const mobileBuyerEmail = process.env.E2E_MOBILE_BUYER_EMAIL ?? "buyer.mobile.e2e@example.test";
const mobileBuyerPassword = process.env.E2E_MOBILE_BUYER_PASSWORD ?? "TrevYqo-E2E-Mobile-Buyer-Password-91!";
const productTitle = "E2E Acceptance Product";

function uniqueEmail(workerIndex: number) {
  return `qa-${Date.now()}-${workerIndex}-${crypto.randomUUID().slice(0, 8)}@example.test`;
}

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.locator(".auth-card").getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

async function register(page: Page, email: string, name: string) {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: /Create an account/ }).click();
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(`TrevYqo-${crypto.randomUUID()}-Aa9!`);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

test("public marketplace renders a published listing and opens its detail", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Explore the marketplace" })).toBeVisible();
  await expect(page.getByRole("button", { name: `View ${productTitle}` })).toBeVisible();
  await page.getByRole("button", { name: `View ${productTitle}` }).click();
  await expect(page.getByRole("heading", { name: productTitle })).toBeVisible();
  await expect(page.getByText("Payment is confirmed by the provider webhook", { exact: false })).toBeVisible();
});

test("browser CORS preflight permits Idempotency-Key for authenticated order mutations", async ({ page, request }, testInfo) => {
  await page.goto("/");
  const origin = "http://127.0.0.1:4173";
  const paths = [
    "/api/v1/orders/",
    "/api/v1/orders/00000000-0000-4000-8000-000000000001/payments/",
    "/api/v1/orders/00000000-0000-4000-8000-000000000001/refunds/",
  ];
  const preflights = [];
  for (const path of paths) {
    const response = await request.fetch(`http://127.0.0.1:8000${path}`, {
      method: "OPTIONS",
      headers: {
        Origin: origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
      },
    });
    const headers = response.headers();
    preflights.push({
      path,
      status: response.status(),
      allowOrigin: headers["access-control-allow-origin"] ?? null,
      allowMethods: headers["access-control-allow-methods"] ?? null,
      allowHeaders: headers["access-control-allow-headers"] ?? null,
      vary: headers.vary ?? null,
    });
  }
  // Aggregate every endpoint's result before asserting. A failure on the first
  // path must not hide whether payment and refund preflights are also broken.
  const preflightFailures: string[] = [];
  for (const preflight of preflights) {
    const allowedHeaders = (preflight.allowHeaders ?? "")
      .toLowerCase()
      .split(",")
      .map((header) => header.trim());
    if (preflight.status !== 200) {
      preflightFailures.push(`Unexpected OPTIONS status for ${preflight.path}: ${JSON.stringify(preflight)}`);
    }
    if (preflight.allowOrigin !== origin) {
      preflightFailures.push(`CORS origin rejected for ${preflight.path}: ${JSON.stringify(preflight)}`);
    }
    if (!allowedHeaders.includes("idempotency-key")) {
      preflightFailures.push(`CORS did not allow Idempotency-Key for ${preflight.path}: ${JSON.stringify(preflight)}`);
    }
    if (!(preflight.allowMethods ?? "").toUpperCase().includes("POST")) {
      preflightFailures.push(`CORS did not allow POST for ${preflight.path}: ${JSON.stringify(preflight)}`);
    }
  }
  await testInfo.attach("idempotency-key-cors-preflights.json", {
    body: Buffer.from(JSON.stringify({ preflights, failures: preflightFailures }, null, 2)),
    contentType: "application/json",
  });
  expect(preflightFailures, "One or more order/payment/refund CORS preflights failed").toEqual([]);

  const result = await page.evaluate(async () => {
    try {
      const response = await fetch("http://127.0.0.1:8000/api/v1/orders/", {
        method: "POST",
        headers: {
          Authorization: "Bearer invalid-qa-token",
          "Content-Type": "application/json",
          "Idempotency-Key": "qa-cors-preflight-probe",
        },
        body: JSON.stringify({ listing: "invalid-qa-listing", quantity: 1 }),
      });
      return { reachable: true, status: response.status };
    } catch (error) {
      return { reachable: false, error: error instanceof Error ? error.message : String(error) };
    }
  });
  expect(
    result.reachable,
    `The browser could not pass the CORS preflight for Idempotency-Key: ${"error" in result ? result.error : "unknown error"}`,
  ).toBe(true);
  if (result.reachable) {
    expect(result.status).toBe(401);
  }
});

test("buyer checkout fails closed without HesabPay credentials and order remains unpaid", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: `View ${productTitle}` }).click();
  await page.getByRole("button", { name: "Sign in to purchase" }).click();
  await page.getByRole("button", { name: /Create an account/ }).click();
  await page.getByLabel("Display name").fill("E2E Browser Buyer");
  await page.getByLabel("Email address").fill(uniqueEmail(0));
  await page.getByLabel("Password").fill(`TrevYqo-${crypto.randomUUID()}-Aa9!`);
  await page.getByRole("button", { name: "Create account", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await page.getByRole("button", { name: "Continue to secure checkout" }).click();
  await expect(page.getByRole("alert")).toContainText("HesabPay merchant credentials are not configured.");
  await page.getByRole("button", { name: "Orders", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Your orders" })).toBeVisible();
  await expect(page.getByText(productTitle, { exact: false })).toBeVisible();
  await expect(page.getByText("Awaiting payment", { exact: false }).first()).toBeVisible();
});

test("buyer can request refund and download an authorized digital asset", async ({ page, browser }, testInfo) => {
  const isMobileProject = testInfo.project.name === "mobile-chromium";
  const paidOrderTitle = isMobileProject ? "E2E Paid Download Mobile" : "E2E Paid Download";
  await signIn(page, isMobileProject ? mobileBuyerEmail : buyerEmail, isMobileProject ? mobileBuyerPassword : buyerPassword);
  await page.getByRole("button", { name: "Orders", exact: true }).click();

  const paidOrder = page.locator("article").filter({ hasText: paidOrderTitle });
  await expect(paidOrder).toBeVisible();
  await paidOrder.getByLabel("Reason for refund").fill("The test fixture refund request is for acceptance verification.");

  // Capture the application-owned refund API outcome without changing its behavior.
  // This distinguishes a rejected browser request from a backend validation/server response.
  const refundRequestFailures: Array<{ method: string; url: string; error: string }> = [];
  const refundPreflights: Array<{
    status: number;
    origin: string | null;
    requestHeaders: string | null;
    allowOrigin: string | null;
    allowMethods: string | null;
    allowHeaders: string | null;
    vary: string | null;
  }> = [];
  const refundApiResponses: Array<{
    method: string;
    url: string;
    status: number;
    contentType: string | null;
  }> = [];
  const isRefundEndpoint = (url: string) => new URL(url).pathname.split("/").includes("refunds");
  const onRequestFailed = (request: import("@playwright/test").Request) => {
    if (isRefundEndpoint(request.url())) {
      refundRequestFailures.push({
        method: request.method(),
        url: request.url(),
        error: request.failure()?.errorText ?? "request failed without browser error text",
      });
    }
  };
  const onResponse = (response: import("@playwright/test").Response) => {
    const request = response.request();
    if (isRefundEndpoint(response.url())) {
      const headers = response.headers();
      refundApiResponses.push({
        method: request.method(),
        url: response.url(),
        status: response.status(),
        contentType: headers["content-type"] ?? null,
      });
      if (request.method() === "OPTIONS") {
        refundPreflights.push({
          status: response.status(),
          origin: request.headers()["origin"] ?? null,
          requestHeaders: request.headers()["access-control-request-headers"] ?? null,
          allowOrigin: headers["access-control-allow-origin"] ?? null,
          allowMethods: headers["access-control-allow-methods"] ?? null,
          allowHeaders: headers["access-control-allow-headers"] ?? null,
          vary: headers.vary ?? null,
        });
      }
    }
  };
  page.on("requestfailed", onRequestFailed);
  page.on("response", onResponse);
  const refundResponsePromise = page.waitForResponse(
    (response) => response.request().method() === "POST" && /\/refunds\/?(?:\?|$)/.test(response.url()),
    { timeout: 8_000 },
  ).catch(() => null);

  await paidOrder.getByRole("button", { name: "Submit refund request" }).click();
  const refundResponse = await refundResponsePromise;
  page.off("requestfailed", onRequestFailed);
  page.off("response", onResponse);
  const refundEvidence = {
    responseStatus: refundResponse?.status() ?? null,
    responseBody: refundResponse ? (await refundResponse.text()).slice(0, 2_000) : null,
    refundPreflights,
    apiResponses: refundApiResponses,
    requestFailures: refundRequestFailures,
  };
  await testInfo.attach("refund-request-diagnostics.json", {
    body: Buffer.from(JSON.stringify(refundEvidence, null, 2)),
    contentType: "application/json",
  });
  console.log("QA_REFUND_REQUEST_DIAGNOSTICS", JSON.stringify(refundEvidence));

  await expect(paidOrder).toContainText("Refund request: requested");
  await expect(paidOrder).toContainText("No money has been returned");

  await page.getByRole("button", { name: "My library", exact: true }).click();
  await expect(page.getByRole("heading", { name: "My library" })).toBeVisible();
  const libraryCard = page.locator("article").filter({ hasText: "E2E Paid Download" });
  await expect(libraryCard.getByRole("button", { name: "Download" })).toBeEnabled();
  const download = page.waitForEvent("download");
  await libraryCard.getByRole("button", { name: "Download" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("e2e-acceptance.txt");

  const purchase = await page.evaluate(async (title: string) => {
    const token = localStorage.getItem("trevyqo_access");
    const headers = { Authorization: `Bearer ${token}` };
    const ordersResponse = await fetch("http://127.0.0.1:8000/api/v1/orders/?role=buyer", { headers });
    const orders = await ordersResponse.json();
    const order = orders.results.find((item: { item_title: string }) => item.item_title === title);
    const assetsResponse = await fetch(`http://127.0.0.1:8000/api/v1/orders/${order.id}/assets/`, { headers });
    const assets = await assetsResponse.json();
    return { orderId: order.id, assetId: assets[0].id };
  }, paidOrderTitle);

  const outsiderContext = await browser.newContext();
  const outsiderPage = await outsiderContext.newPage();
  await register(outsiderPage, `download-outsider-${Date.now()}@example.test`, "Unrelated Download User");
  const denied = await outsiderPage.evaluate(async ({ orderId, assetId }) => {
    const token = localStorage.getItem("trevyqo_access");
    const response = await fetch(
      `http://127.0.0.1:8000/api/v1/orders/${orderId}/assets/${assetId}/download/`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    return response.status;
  }, purchase);
  expect(denied).toBe(404);
  await outsiderContext.close();
});

test("seller can manage received orders and submit a product draft for review", async ({ page }, testInfo) => {
  const isMobileProject = testInfo.project.name === "mobile-chromium";
  const pendingOrderTitle = isMobileProject ? "E2E Pending Order Mobile" : "E2E Pending Order";
  await signIn(page, isMobileProject ? mobileSellerEmail : sellerEmail, isMobileProject ? mobileSellerPassword : sellerPassword);
  await page.getByRole("button", { name: "Seller studio", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Seller studio" })).toBeVisible();

  const subscription = await page.evaluate(async () => {
    const token = localStorage.getItem("trevyqo_access");
    const headers = { Authorization: `Bearer ${token}` };
    const base = "http://127.0.0.1:8000/api/v1";
    const organizations = await (await fetch(`${base}/organizations/`, { headers })).json();
    const organization = organizations.results.find((item: { slug: string }) => item.slug === "e2e-subscription-tenant");
    const plans = await (await fetch(`${base}/plans/`, { headers })).json();
    const current = await (await fetch(`${base}/organizations/${organization.id}/subscription/`, { headers })).json();
    const events = await (await fetch(`${base}/organizations/${organization.id}/subscription/events/`, { headers })).json();
    return { organizationId: organization.id, plans, current, events };
  });
  expect(subscription.plans.results.some((plan: { code: string; entitlements: { private_workspaces?: boolean } }) => plan.code === "e2e-pro" && plan.entitlements.private_workspaces)).toBe(true);
  expect(subscription.current).toMatchObject({ status: "active", plan_code: "e2e-pro" });
  expect(subscription.events.results.some((event: { event_type: string }) => event.event_type === "subscription.activated")).toBe(true);

  await expect(page.getByText("Orders received")).toBeVisible();
  await expect(page.getByText(pendingOrderTitle, { exact: false })).toBeVisible();

  const title = `Browser-created product ${crypto.randomUUID().slice(0, 6)}`;
  await page.getByLabel("Title", { exact: true }).fill(title);
  await page.getByLabel("Short summary", { exact: true }).fill("A browser-created draft for QA acceptance.");
  await page.getByLabel("Description", { exact: true }).fill("This product draft is created by a real browser test in a disposable database.");
  await page.getByLabel("Offer type").selectOption("professional_service");
  await page.getByLabel("Currency").selectOption("AFN");
  await page.getByLabel("Price in minor units").fill("15000");
  await page.getByLabel("Category").selectOption({ label: "E2E Acceptance" });
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText(`Draft created: ${title}`, { exact: false })).toBeVisible();
  const draft = page.locator("article").filter({ hasText: title });
  await expect(draft.getByRole("button", { name: "Submit for review" })).toBeEnabled();
  await draft.getByRole("button", { name: "Submit for review" }).click();
  await expect(draft).toContainText("pending review");

  const unsafeTitle = `Rejected upload fixture ${crypto.randomUUID().slice(0, 6)}`;
  await page.getByLabel("Title", { exact: true }).fill(unsafeTitle);
  await page.getByLabel("Short summary", { exact: true }).fill("Disposable file validation test.");
  await page.getByLabel("Description", { exact: true }).fill("The backend must reject executable file extensions before storage.");
  await page.getByLabel("Offer type").selectOption("digital_product");
  await page.getByLabel("Currency").selectOption("AFN");
  await page.getByLabel("Price in minor units").fill("1000");
  await page.getByLabel("Category").selectOption({ label: "E2E Acceptance" });
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText(`Draft created: ${unsafeTitle}`, { exact: false })).toBeVisible();
  const unsafeDraft = page.locator("article").filter({ hasText: unsafeTitle });
  await unsafeDraft.locator('input[type="file"]').setInputFiles({
    name: "unexpected-executable.exe",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("MZ-disposable-test-payload"),
  });
  await expect(page.getByRole("alert")).toContainText("This file type is not allowed for digital delivery.");
});

test("organization owner creates a workspace and unrelated tenant is denied membership access", async ({ browser, page }, testInfo) => {
  const ownerEmail = uniqueEmail(testInfo.workerIndex);
  await register(page, ownerEmail, "E2E Organization Owner");
  await page.getByRole("button", { name: "Organizations", exact: true }).click();
  await page.getByPlaceholder("Your team or company").fill("E2E Tenant Boundary");
  await page.getByPlaceholder("Optional; generated when empty").fill(`e2e-tenant-${crypto.randomUUID().slice(0, 6)}`);
  await page.getByRole("button", { name: "Create organization" }).click();

  const organizationSwitcher = page.getByRole("combobox", { name: "Active organization" });
  await expect(organizationSwitcher).toBeVisible();
  const organizationId = await organizationSwitcher.inputValue();
  expect(organizationId).not.toBe("");

  const workspaceName = "Isolated QA Workspace";
  await page.getByPlaceholder("Team, product, or project").fill(workspaceName);
  await page.getByPlaceholder("Generated from name when empty").fill("isolated-qa-workspace");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: workspaceName })).toBeVisible();

  await page.getByPlaceholder("Your team or company").fill("E2E Secondary Organization");
  await page.getByPlaceholder("Optional; generated when empty").fill(`e2e-secondary-${crypto.randomUUID().slice(0, 6)}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(organizationSwitcher.locator("option")).toHaveCount(2);
  await organizationSwitcher.selectOption({ label: "E2E Secondary Organization · owner" });
  await expect(page.getByRole("heading", { name: "E2E Secondary Organization workspaces" })).toBeVisible();
  await organizationSwitcher.selectOption({ label: "E2E Tenant Boundary · owner" });
  await expect(page.getByRole("heading", { name: workspaceName })).toBeVisible();

  const outsiderContext = await browser.newContext();
  const outsiderPage = await outsiderContext.newPage();
  await register(outsiderPage, uniqueEmail(testInfo.workerIndex + 100), "Unrelated Tenant User");
  const status = await outsiderPage.evaluate(async (id) => {
    const token = localStorage.getItem("trevyqo_access");
    const response = await fetch(`http://127.0.0.1:8000/api/v1/organizations/${id}/memberships/`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    return response.status;
  }, organizationId);
  expect(status).toBe(404);
  await outsiderContext.close();
});

test("a browser payment-success query never upgrades an unpaid server-side order", async ({ page }) => {
  await signIn(page, buyerEmail, buyerPassword);
  await page.goto("/?payment_status=success");
  await expect(page.getByRole("heading", { name: "Your orders" })).toBeVisible();
  await expect(page.getByText("not proof of payment", { exact: false }).first()).toBeVisible();
  const pending = page.locator("article").filter({ hasText: "E2E Pending Order" });
  await expect(pending).toContainText("awaiting payment");
});

test("public app has no serious or critical axe violations", async ({ page }) => {
  await page.goto("/");
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const blocking = result.violations.filter((v) => v.impact === "critical" || v.impact === "serious");
  expect(blocking.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.map((n) => n.target) }))).toEqual([]);
});

test("public app does not overflow a narrow mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(overflow).toBe(false);
});


test("API exposes baseline security headers and enforces the configured CORS origin", async ({ page }) => {
  await page.goto("/");
  const response = await page.request.get("http://127.0.0.1:8000/api/v1/health/");
  expect(response.status()).toBe(200);
  const headers = response.headers();
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["referrer-policy"]).toBe("strict-origin-when-cross-origin");
  expect(headers["content-security-policy"]).toContain("default-src 'none'");

  const allowedOriginStatus = await page.evaluate(async () => {
    const result = await fetch("http://127.0.0.1:8000/api/v1/health/");
    return result.status;
  });
  expect(allowedOriginStatus).toBe(200);

  await page.goto("data:text/html,<html><body>opaque-origin</body></html>");
  const blocked = await page.evaluate(async () => {
    try {
      await fetch("http://127.0.0.1:8000/api/v1/health/");
      return false;
    } catch {
      return true;
    }
  });
  expect(blocked).toBe(true);
});


test("records browser navigation, asset transfer, and API latency baselines", async ({ page }, testInfo) => {
  const started = Date.now();
  await page.goto("/");

  // Use repeated same-endpoint samples so the report contains a useful distribution,
  // not a single noisy observation. This is diagnostic evidence, not a production SLO.
  const apiLatencySamplesMs: number[] = [];
  for (let sample = 0; sample < 7; sample += 1) {
    const apiStart = Date.now();
    const apiResponse = await page.request.get("http://127.0.0.1:8000/api/v1/health/");
    apiLatencySamplesMs.push(Date.now() - apiStart);
    expect(apiResponse.status(), `Health endpoint failed on sample ${sample + 1}`).toBe(200);
  }
  const sortedApiLatency = [...apiLatencySamplesMs].sort((a, b) => a - b);
  const percentile = (values: number[], p: number) =>
    values[Math.max(0, Math.ceil((p / 100) * values.length) - 1)] ?? 0;
  const apiLatency = {
    samples: apiLatencySamplesMs,
    sampleCount: apiLatencySamplesMs.length,
    minMs: sortedApiLatency[0],
    medianMs: percentile(sortedApiLatency, 50),
    p95Ms: percentile(sortedApiLatency, 95),
    maxMs: sortedApiLatency[sortedApiLatency.length - 1],
  };

  const navigation = await page.evaluate(() => {
    const entry = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
    const resources = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
    const scripts = resources.filter((item) => item.initiatorType === "script");
    const styles = resources.filter((item) => item.initiatorType === "css" || item.name.includes(".css"));
    return {
      responseStartMs: Math.round(entry.responseStart - entry.startTime),
      domContentLoadedMs: Math.round(entry.domContentLoadedEventEnd - entry.startTime),
      loadEventMs: Math.round(entry.loadEventEnd - entry.startTime),
      scriptTransferBytes: scripts.reduce((sum, item) => sum + item.transferSize, 0),
      stylesheetTransferBytes: styles.reduce((sum, item) => sum + item.transferSize, 0),
    };
  });
  const metrics = {
    measuredAt: new Date().toISOString(),
    project: testInfo.project.name,
    apiLatency,
    browserNavigation: navigation,
    totalElapsedMs: Date.now() - started,
    interpretation: "Disposable CI baseline only; not a production SLO or load-test result.",
  };
  await testInfo.attach("browser-performance-baseline.json", {
    body: Buffer.from(JSON.stringify(metrics, null, 2)),
    contentType: "application/json",
  });
  console.log("QA_PERFORMANCE_BASELINE", JSON.stringify(metrics));
  expect(navigation.loadEventMs).toBeLessThan(15_000);
});
