import { expect, test } from "@playwright/test";

test.describe("Phase 5 Audit Fixes & Judge Demo Login E2E Flows", () => {
  test("Judge demo login cards autofill all three roles, eye icon toggles password visibility, and Login routes properly", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("http://127.0.0.1:3001/login");
    await expect(page.getByText(/Local Demo Mode/i)).toBeVisible({ timeout: 10000 });

    const usernameInput = page.getByLabel("Username");
    const passwordInput = page.getByLabel("Password");
    const loginBtn = page.getByRole("button", { name: "Login", exact: true });

    // 1. Supervisor card autofills credentials, stays masked, eye toggle reveals, stays on /login until Login clicked
    const supCard = page.getByTestId("role-card-supervisor");
    await supCard.click();
    await expect(supCard).toHaveAttribute("aria-pressed", "true");
    await expect(usernameInput).toHaveValue("supervisor");
    await expect(passwordInput).toHaveAttribute("type", "password");
    const supPass = await passwordInput.inputValue();
    expect(supPass.length).toBeGreaterThan(5);
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    // Eye toggle reveals and masks password
    await page.getByTestId("toggle-password-visibility").click();
    await expect(passwordInput).toHaveAttribute("type", "text");
    await expect(passwordInput).toHaveValue(supPass);
    await page.getByTestId("toggle-password-visibility").click();
    await expect(passwordInput).toHaveAttribute("type", "password");

    // Wrong password error check (editable input + clear invalid error)
    await passwordInput.fill("wrong-demo-password");
    await loginBtn.click();
    await expect(
      page.getByRole("alert").filter({ hasText: /Invalid username or password/i }),
    ).toBeVisible();

    // Re-click Supervisor card -> re-autofills valid credentials -> Login -> Supervisor Dashboard (/)
    await supCard.click();
    await expect(passwordInput).toHaveValue(supPass);
    await loginBtn.click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/$/);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    // 2. Receptionist card autofills credentials -> Login -> /reception
    const recCard = page.getByTestId("role-card-receptionist");
    await recCard.click();
    await expect(recCard).toHaveAttribute("aria-pressed", "true");
    await expect(usernameInput).toHaveValue("receptionist");
    expect((await passwordInput.inputValue()).length).toBeGreaterThan(5);
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);
    await loginBtn.click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/reception$/);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    // 3. Nurse card autofills credentials -> Login -> /nurse
    const nurseCard = page.getByTestId("role-card-nurse");
    await nurseCard.click();
    await expect(nurseCard).toHaveAttribute("aria-pressed", "true");
    await expect(usernameInput).toHaveValue("nurse");
    expect((await passwordInput.inputValue()).length).toBeGreaterThan(5);
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);
    await loginBtn.click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/nurse$/);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    expect(pageErrors).toEqual([]);
  });

  test("Middleware preserves 127.0.0.1 host on unauthorized, cross-role redirects, and logout", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("http://127.0.0.1:3001/nurse");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    await page.getByTestId("role-card-receptionist").click();
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/reception$/);

    // Cross-role redirects (/nurse and /) MUST stay on 127.0.0.1:3001 without losing session cookie
    await page.goto("http://127.0.0.1:3001/nurse");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/reception$/);
    await page.goto("http://127.0.0.1:3001/");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/reception$/);

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);

    await page.getByTestId("role-card-nurse").click();
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/nurse$/);

    await page.goto("http://127.0.0.1:3001/reception");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/nurse$/);
    await page.goto("http://127.0.0.1:3001/");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/nurse$/);

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);
    await page.goto("http://127.0.0.1:3001/");
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/login/);
    expect(pageErrors).toEqual([]);
  });

  test("Receptionist registers synthetic patient, keeps confirmation banner visible, Book Another, Reschedule & Cancel", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    const uniqueSuffix = String(Date.now()).slice(-6);
    const uniquePhone = `+919877${uniqueSuffix}`;
    const patientName = `Asha E2E ${uniqueSuffix}`;

    await page.goto("http://127.0.0.1:3001/login");
    await page.getByTestId("role-card-receptionist").click();
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/reception$/);

    await page.getByRole("button", { name: "New Patient Registration" }).click();
    await page.getByPlaceholder("e.g. Ananya Sharma").fill(patientName);
    await page.getByPlaceholder("+919876543210").fill(uniquePhone);
    await page.locator('form input[type="date"]').fill("1992-05-14");
    await page.locator('form button[type="submit"]').click();

    await expect(page.getByText(new RegExp(`Patient registered: ${patientName}`, "i"))).toBeVisible({
      timeout: 10000,
    });

    await page.getByRole("button", { name: "Select slot" }).first().click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Confirm booking" }).click();

    // BUG 2 verification: confirmation remains visible even after selectedSlot resets
    await expect(page.getByText(/Appointment booked successfully/i)).toBeVisible({ timeout: 10000 });
    await page.waitForTimeout(1000);
    await expect(page.getByText(/Appointment booked successfully/i)).toBeVisible();
    await expect(page.getByText(new RegExp(`Patient: ${patientName}`, "i"))).toBeVisible();
    await expect(page.getByRole("button", { name: "Book Another" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Close" }).first()).toBeVisible();

    await page.getByRole("button", { name: "Book Another" }).click();
    await expect(page.getByRole("button", { name: "New Patient Registration" })).toBeVisible();

    // Reschedule the synthetic patient's appointment, then cancel it cleanly
    await page.getByPlaceholder("Filter patient, MRN, doctor...").fill(patientName);
    await expect(page.getByRole("button", { name: "Reschedule appointment" }).first()).toBeVisible({
      timeout: 10000,
    });
    await page.getByRole("button", { name: "Reschedule appointment" }).first().click();
    await expect(page.getByText(new RegExp(`Reschedule · ${patientName}`, "i"))).toBeVisible();
    await page.locator('div[role="dialog"] button').filter({ hasText: /UTC/i }).first().click();
    await page.getByRole("button", { name: "Confirm Reschedule" }).click();
    await expect(page.getByText(/Appointment rescheduled cleanly/i)).toBeVisible({ timeout: 10000 });

    await page.getByRole("button", { name: "Cancel booking" }).first().click();
    await page.getByRole("button", { name: "Confirm Cancel" }).click();
    await expect(page.getByText(/Cancelled appointment/i)).toBeVisible({ timeout: 10000 });
    expect(pageErrors).toEqual([]);
  });

  test("Supervisor Operations Postgres telemetry, Refresh, Settings modal, and WebSocket call update", async ({
    page,
    context,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("http://127.0.0.1:3001/login");
    await page.getByTestId("role-card-supervisor").click();
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/$/);

    const opsSection = page.locator('[aria-label="Hospital Operations Telemetry"]');
    if (!(await opsSection.isVisible())) {
      await page.getByRole("button", { name: "Operations" }).click();
    }
    await expect(opsSection).toBeVisible({ timeout: 10000 });
    await expect(opsSection.getByText("Cardiology (Dr. S. Rao)")).toBeVisible();
    await expect(opsSection.getByText("Orthopedics (Dr. K. Verma)")).toBeVisible();
    await expect(opsSection.getByText("Radiology (Dr. A. Menon)")).toBeVisible();
    await expect(opsSection.getByText("General Medicine (Dr. M. Iyer)")).toBeVisible();

    await page.getByRole("button", { name: "Refresh" }).click();
    await page.getByRole("button", { name: "Settings" }).click();
    const settingsModal = page.locator('[aria-label="Supervisor Operational Settings"]');
    await expect(settingsModal).toBeVisible();
    await expect(settingsModal.getByText(/LLM: gpt-6-luna/i)).toBeVisible();
    await expect(settingsModal.getByText(/Embeddings: text-embedding-3-small/i)).toBeVisible();
    await settingsModal.getByRole("button", { name: "Close" }).first().click();
    await expect(settingsModal).toBeHidden();

    // Open /call in a second tab and start a call -> Supervisor Console receives WebSocket push update
    const liveCallsHeading = page.getByRole("heading", { name: /LIVE CALLS \(/i });
    const headingTextBefore = (await liveCallsHeading.textContent()) || "";
    const countMatch = headingTextBefore.match(/LIVE CALLS \((\d+)\)/i);
    const countBefore = countMatch ? Number(countMatch[1]) : 0;

    const callPage = await context.newPage();
    await callPage.goto("http://127.0.0.1:3001/call");
    await callPage.getByRole("button", { name: "Start Call" }).click();
    await expect(callPage.getByText(/Call ID:/i)).toBeVisible({ timeout: 10000 });
    await expect(
      page.getByRole("heading", { name: new RegExp(`LIVE CALLS \\(${countBefore + 1}\\)`, "i") }),
    ).toBeVisible({ timeout: 10000 });
    await callPage.getByRole("button", { name: "End Call" }).click();
    await callPage.close();
    expect(pageErrors).toEqual([]);
  });

  test("Audit calibrated RAG accepts Cardiology/MRI/Orthopedics and safely blocks CEO address", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("http://127.0.0.1:3001/login");
    await page.getByTestId("role-card-supervisor").click();
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3001\/$/);

    await page.goto("http://127.0.0.1:3001/audit");
    await page.getByRole("button", { name: /RAG Knowledge Base/i }).click();

    await page.getByRole("button", { name: "Cardiology Directions" }).click();
    await expect(page.getByText(/Grounded Answer/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole("button", { name: "MRI Prep Query" }).click();
    await expect(page.getByText(/Grounded Answer/i)).toBeVisible({ timeout: 15000 });

    const ragInput = page.locator('input[type="text"]').first();
    await page.getByLabel("RAG Department Filter").selectOption("");
    await ragInput.fill("Where is the Orthopedics Department?");
    await page.getByRole("button", { name: "Query", exact: true }).click();
    await expect(page.getByText(/Grounded Answer/i)).toBeVisible({ timeout: 15000 });

    await page.getByRole("button", { name: "Out-of-Scope Safety Fallback" }).click();
    await expect(page.getByText(/No Approved Document \(Handoff Required\)/i)).toBeVisible({
      timeout: 15000,
    });
    expect(pageErrors).toEqual([]);
  });
});
