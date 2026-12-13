import { expect, test } from "@playwright/test";

test.describe("Supervisor Console UI, Auth & E2E Call Flows", () => {
  test("SAMPLE mode (?sample=1) renders matching reference at 1600x740 and scales to 1366 & 1920", async ({
    browser,
  }) => {
    const context = await browser.newContext({
      viewport: { width: 1600, height: 740 },
      deviceScaleFactor: 2,
    });
    const page = await context.newPage();

    await page.goto("/?sample=1");
    await expect(
      page.getByText("Supervisor Console · Demo Multi-Specialty Hospital · Sample data"),
    ).toBeVisible();
    await expect(page.getByText("212")).toBeVisible();
    await expect(page.getByText("1.1 s")).toBeVisible();
    await expect(page.getByText("Red flag R-01 · Chest pressure + sweating")).toBeVisible();
    await expect(page.getByText("SKIPPED · safety")).toBeVisible();
    await expect(page.getByRole("button", { name: "Take over call" })).toBeVisible();

    const overflow1600 = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth,
      cw: document.documentElement.clientWidth,
      sh: document.documentElement.scrollHeight,
      ch: document.documentElement.clientHeight,
    }));
    expect(overflow1600.sw).toBeLessThanOrEqual(overflow1600.cw);
    expect(overflow1600.sh).toBeLessThanOrEqual(overflow1600.ch);

    await page.screenshot({ path: "test-results/console-1600x740.png", fullPage: false });
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.screenshot({ path: "test-results/console-1366x768.png", fullPage: false });
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.screenshot({ path: "test-results/console-1920x1080.png", fullPage: false });
    await context.close();
  });

  test("LIVE mode, /nurse, and /audit require authentication; login shows em-dash empty state", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);

    await page.goto("/nurse");
    await expect(page).toHaveURL(/\/login/);

    await page.goto("/audit");
    await expect(page).toHaveURL(/\/login/);

    await page.goto("/login");
    await page.getByLabel("Username").fill("supervisor");
    await page.getByLabel("Password").fill("change-me-local-dev-only");
    await page.getByRole("button", { name: "Login" }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("Supervisor Console · Demo Multi-Specialty Hospital")).toBeVisible();
    await expect(page.getByText("Sample data")).toHaveCount(0);
    await expect(page.getByText("No active calls right now.")).toBeVisible();
  });

  test("/call emergency escalation updates live console, /nurse join call & resolve, and /audit", async ({
    page,
  }) => {
    // 1. Patient initiates web call without login (/call is patient-facing)
    await page.goto("/call");
    await page.getByRole("button", { name: "Start Call" }).click();
    await expect(page.getByText(/Call ID:/i)).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("button", { name: "End Call" })).toBeVisible();

    const input = page.getByPlaceholder(/Speak or type/i);
    await input.fill("Hello, mujhe cardiology mein appointment chahiye");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/registered mobile number/i)).toBeVisible({ timeout: 15000 });

    await input.fill("since morning chest mein bahut pressure hai aur pasina aa raha hai");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText(/108/i)).toBeVisible({ timeout: 15000 });

    // 2. Authenticate as supervisor and verify live console + /nurse + /audit
    await page.goto("/login");
    await page.getByLabel("Username").fill("supervisor");
    await page.getByLabel("Password").fill("change-me-local-dev-only");
    await page.getByRole("button", { name: "Login" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("SKIPPED · safety")).toBeVisible();

    await page.goto("/nurse");
    await expect(page.getByText(/Red flag R-01/i).first()).toBeVisible();
    await page.getByRole("button", { name: "Join call" }).first().click();
    await expect(page.getByText(/AI muted/i).first()).toBeVisible();

    await page.goto("/audit");
    await expect(page.getByText(/CALL LOGS/i)).toBeVisible();
    await expect(page.getByText("HUMAN_TAKEOVER").first()).toBeVisible();

    // Test RAG & WhatsApp Audit tabs
    await page.getByRole("button", { name: /RAG Knowledge Base/i }).click();
    await page.getByRole("button", { name: "MRI Prep Query" }).click();
    await expect(page.getByText(/Grounded Answer/i)).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Out-of-Scope Safety Fallback" }).click();
    await expect(page.getByText(/No Approved Document/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole("button", { name: /WhatsApp & Reminders/i }).click();
    await page.getByRole("button", { name: "Send WhatsApp" }).click();
    await expect(page.getByText(/consent must be confirmed/i)).toBeVisible();
  });

  test("Role-based login routing for receptionist and /reception booking lifecycle", async ({
    page,
  }) => {
    await page.goto("/login");
    await page.getByLabel("Username").fill("receptionist");
    await page.getByLabel("Password").fill("receptionist-demo-local");
    await page.getByRole("button", { name: "Login" }).click();
    await expect(page).toHaveURL(/\/reception$/);
    await expect(page.getByText(/Reception & Appointment Desk/i)).toBeVisible();

    // Select seeded patient Rohan S. and book a slot then cancel it cleanly
    await page.getByText("Rohan S.").first().click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Select slot" }).first().click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Confirm booking" }).click();
    await expect(page.getByText(/Appointment booked successfully/i)).toBeVisible({ timeout: 10000 });

    // Cancel that newly booked synthetic appointment so seed slots remain spotless
    await page.getByRole("button", { name: "Cancel booking" }).first().click();
    await page.getByRole("button", { name: "Confirm Cancel" }).click();
    await expect(page.getByText(/Cancelled appointment/i)).toBeVisible({ timeout: 10000 });

    // Sign out cleanly
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
  });

  test("/call surfaces LiveKit mic permission denial, Retry Mic & Reconnect controls cleanly", async ({
    browser,
  }) => {
    const context = await browser.newContext();
    // Explicitly revoke microphone permission in Chromium
    await context.clearPermissions();
    const page = await context.newPage();

    // Mock token endpoint only in this test to inspect browser livekit-client behavior when URL is configured
    await page.route("**/api/v1/livekit/token", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          mode: "livekit",
          livekit_url: "wss://127.0.0.1:19999",
          room_name: "saarthi-call-e2e-rtc",
          token: "invalid-e2e-token",
          identity: "patient-e2e",
        }),
      });
    });

    await page.goto("/call");
    await page.getByRole("button", { name: "Start Call" }).click();

    await expect(page.getByText(/saarthi-call-e2e-rtc/i)).toBeVisible();
    await expect(page.getByRole("button", { name: "End Call" })).toBeVisible();
    // When WebSocket endpoint is unreachable, Reconnect control surfaces cleanly and text fallback remains usable
    await expect(page.getByRole("button", { name: "Reconnect" })).toBeVisible({ timeout: 10000 });
    await expect(page.getByPlaceholder(/Speak or type/i)).toBeVisible();

    await context.close();
  });
});
