import { test, expect } from "@playwright/test";

const ROUTES = [
  { name: "overview", path: "/" },
  { name: "activity", path: "/activity" },
  { name: "explorer", path: "/explorer" },
  { name: "costs", path: "/costs" },
  { name: "simulator", path: "/simulator" },
  { name: "local", path: "/local" },
  { name: "agents", path: "/agents" },
  { name: "sessions", path: "/sessions" },
  { name: "projects", path: "/projects" },
  { name: "models", path: "/models" },
  { name: "context", path: "/context" },
  { name: "research", path: "/research" },
  { name: "notebooks", path: "/notebooks" },
  { name: "reports", path: "/reports" },
  { name: "wrapped", path: "/wrapped" },
  { name: "data-sources", path: "/data-sources" },
  { name: "data-quality", path: "/data-quality" },
  { name: "settings", path: "/settings" },
  { name: "onboarding", path: "/onboarding" },
];

test.describe("AgentScope Live Observatory Verification", () => {
  test("desktop walkthrough, session inspection, and screenshots", async ({ page }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await page.setViewportSize({ width: 1440, height: 900 });

    for (const r of ROUTES) {
      await page.goto(r.path, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(1000);
      if (r.name === "overview") {
        await expect(page.getByText("Loading your AI coding observatory...")).toBeHidden({ timeout: 10000 });
        await page.waitForTimeout(400);
      }
      await expect(page.locator("body")).toBeVisible();
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 2
      );
      expect(overflow, `Horizontal overflow on ${r.path}`).toBe(false);
      await page.screenshot({
        path: testInfo.outputPath(`desktop-${r.name}.png`),
        fullPage: false,
      });
    }

    // Click into first real session in Sessions Explorer to verify Session Profiler
    await page.goto("/sessions", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(700);
    const firstSessionLink = page.locator("table tbody tr a").first();
    if ((await firstSessionLink.count()) > 0) {
      await firstSessionLink.click();
      await page.waitForTimeout(800);
      await expect(page.getByText("Event Inspector")).toBeVisible();
      await page.screenshot({
        path: testInfo.outputPath("desktop-session-profiler.png"),
        fullPage: false,
      });
    }

    // Test Command Palette
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(700);
    await page.keyboard.press("Control+k");
    await expect(page.getByPlaceholder("Jump to view, session ID, project, or model...")).toBeVisible();
    await page.keyboard.press("Escape");

    // Test Theme Picker (dark default -> light -> dark)
    const themeSelect = page.getByLabel("Choose color theme").first();
    if (await themeSelect.isVisible()) {
      await themeSelect.selectOption("dark");
      await page.waitForTimeout(450);
      await page.screenshot({
        path: testInfo.outputPath("desktop-overview-dark.png"),
        fullPage: false,
      });
      await themeSelect.selectOption("current");
      await page.waitForTimeout(300);
      await page.screenshot({
        path: testInfo.outputPath("desktop-overview-light.png"),
        fullPage: false,
      });
      await themeSelect.selectOption("dark");
    }

    // Verify Wrapped PNG export control & Data Quality reconciliation table
    await page.goto("/wrapped", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(500);
    await expect(page.getByRole("button", { name: /Export PNG/i })).toBeVisible();

    await page.goto("/data-quality", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(500);
    await expect(page.getByText("Historical Session Reconciliation")).toBeVisible();

    expect(errors, `Console/page errors: ${errors.join("; ")}`).toEqual([]);
  });

  test("laptop, tablet, and mobile responsive layout checks", async ({ page }, testInfo) => {
    for (const vp of [
      { name: "laptop", width: 1280, height: 800 },
      { name: "tablet", width: 768, height: 1024 },
      { name: "mobile", width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const r of [
        { name: "overview", path: "/" },
        { name: "sessions", path: "/sessions" },
        { name: "simulator", path: "/simulator" },
      ]) {
        await page.goto(r.path, { waitUntil: "domcontentloaded" });
        await page.waitForTimeout(1000);
        if (r.name === "overview") {
          await expect(page.getByText("Loading your AI coding observatory...")).toBeHidden({ timeout: 10000 });
          await page.waitForTimeout(300);
        }
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > window.innerWidth + 2
        );
        expect(overflow, `Overflow at ${vp.name} on ${r.path}`).toBe(false);
        await page.screenshot({
          path: testInfo.outputPath(`${vp.name}-${r.name}.png`),
          fullPage: false,
        });
      }
    }
  });
});
