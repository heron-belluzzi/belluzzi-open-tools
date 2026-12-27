import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("Data alias negotiates the browser language and preserves the query", async ({
  request,
}) => {
  const english = await request.get("/?format=json", {
    headers: {
      host: "data.belluzzi.dev",
      "accept-language": "en-US,en;q=0.9,pt-BR;q=0.7",
    },
    maxRedirects: 0,
  });
  expect(english.status()).toBe(307);
  expect(english.headers().location).toBe(
    "https://tools.belluzzi.dev/en/data?format=json",
  );
  expect(english.headers().vary).toContain("Accept-Language");

  const portuguese = await request.get("/", {
    headers: {
      host: "data.belluzzi.dev",
      "accept-language": "pt-BR,pt;q=0.9,en;q=0.8",
    },
    maxRedirects: 0,
  });
  expect(portuguese.status()).toBe(307);
  expect(portuguese.headers().location).toBe(
    "https://tools.belluzzi.dev/pt/data",
  );
});

test("formats JSON and converts it to YAML without network calls", async ({
  context,
  page,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/pt/data");

  const networkCalls: string[] = [];
  page.on("request", (request) => {
    if (["fetch", "xhr"].includes(request.resourceType())) {
      networkCalls.push(request.url());
    }
  });

  await expect(
    page.getByRole("heading", { name: "Dados estruturados, sem atrito." }),
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "Entrada" })
    .fill('{"name":"Belluzzi","active":true}');
  await page.getByRole("button", { name: "Processar localmente" }).click();
  await expect(page.getByLabel("Resultado")).toHaveValue(
    '{\n  "name": "Belluzzi",\n  "active": true\n}',
  );

  await page.getByRole("button", { name: "JSON para YAML" }).click();
  await page.getByRole("button", { name: "Processar localmente" }).click();
  await expect(page.getByLabel("Resultado")).toContainText("name: Belluzzi");
  await page.getByRole("button", { name: "Copiar" }).click();
  await expect(page.getByRole("button", { name: "Copiado" })).toBeVisible();
  expect(networkCalls).toEqual([]);
});

test("converts CSV, previews rows and reports validation errors", async ({
  page,
}) => {
  await page.goto("/en/data");
  await page.getByRole("tab", { name: "CSV" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "name" })).toBeVisible();
  await page.getByRole("button", { name: "Process locally" }).click();
  await expect(page.getByLabel("Result")).toContainText(
    '"name": "Belluzzi Open Tools"',
  );

  await page
    .getByRole("textbox", { name: "Input" })
    .fill("name,role\nBelluzzi");
  await page.getByRole("button", { name: "Process locally" }).click();
  await expect(
    page.getByText("The CSV is invalid or has rows with different column counts."),
  ).toBeVisible();
});

test("supports keyboard tabs, mobile layout and accessibility", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/pt/data");

  const jsonTab = page.getByRole("tab", { name: "JSON" });
  await jsonTab.focus();
  await jsonTab.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "YAML" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "Processar localmente" }).click();
  await expect(page.getByLabel("Resultado")).toContainText(
    '"project": "Belluzzi Open Tools"',
  );

  const seriousViolations = (await new AxeBuilder({ page }).analyze()).violations
    .filter(({ impact }) => impact === "critical" || impact === "serious")
    .map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }));
  expect(seriousViolations).toEqual([]);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    ),
  ).toBe(false);
  const selectedTab = page.getByRole("tab", { name: "YAML" });
  // A simultaneous foreground/background fade crosses a low-contrast midpoint.
  expect(await selectedTab.evaluate((tab) => getComputedStyle(tab).transitionProperty))
    .toBe("border-color");
  for (const colorScheme of ["dark", "light"] as const) {
    await page.emulateMedia({ colorScheme });
    await expect(page.locator("html")).toHaveClass(new RegExp(`\\b${colorScheme}\\b`));
    const ratio = await selectedTab.evaluate((tab) => {
      const style = getComputedStyle(tab);
      function luminance(rgb: string) {
        const channels = rgb.match(/\d+/g)!.map(Number).map((channel) => {
          const c = channel / 255;
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
      }
      const fg = luminance(style.color);
      const bg = luminance(style.backgroundColor);
      return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
    });
    expect(ratio).toBeGreaterThanOrEqual(4.5);
  }
});
