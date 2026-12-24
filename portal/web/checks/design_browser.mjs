// Branch 38 in a real browser (Chromium, Playwright), through the running front door: the screens
// in the new look, light and dark, saved as screenshots for the owner to look at (not committed),
// and every request the page makes listed: nothing may go to another site (fonts included).
//
// rob.risk signs in on http://localhost:8080 (the portal's sign-in page and Keycloak's form in the
// "ifp" theme), picks "Mandate M-EU-001 (EU)", chooses the Risk agent on Ask, asks a suggested
// question, opens the Facts and Graph tabs (a node chosen), pins the answer and opens History and
// Library; then carl.compliance opens a steward and an oversight table. Each screen is taken in
// light and in dark (the browser's colour scheme; the portal follows it). Run by
// checks/design_browser.sh, which mounts the folder the screenshots go to at /out.
//
// One line "ok" or "FAIL" per check; exit code 0 only when all are ok.

import { chromium } from "playwright";

const EU = "http://localhost:8080";
const SIGNIN = "http://localhost:8082";
const CONTEXT = "Mandate M-EU-001 (EU)";
const OUT = process.env.OUT ?? "/out";

let failures = 0;
const check = (name, holds, detail = "") => {
  if (!holds) failures += 1;
  console.log(`${holds ? "ok   " : "FAIL "} ${name}${detail ? ` - ${detail}` : ""}`);
};

const requests = [];
const shots = [];

async function signIn(page, user) {
  await page.goto(`${EU}/signin`);
  await page.getByRole("link", { name: "Sign in" }).waitFor();
  await shot(page, "1-signin-portal");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.href.startsWith(SIGNIN) || url.href.startsWith(EU));
  if (page.url().startsWith(SIGNIN)) {
    await page.locator("#username").waitFor();
    await shot(page, "2-signin-keycloak");
    const hint = (await page.locator("#ifp-demo-hint").textContent()) ?? "";
    check("Keycloak's form carries the demo password hint (theme ifp)", hint.includes("Each password is demo- followed by the username."));
    const cell = (await page.locator(".ifp-cell").textContent().catch(() => "")) ?? "";
    check("Keycloak's form names the cell of the calling portal", cell.trim() === "EU cell", cell);
    await page.fill("#username", user);
    await page.fill("#password", `demo-${user}`);
    await page.click("#kc-login");
  }
  await page.waitForURL((url) => url.href.startsWith(EU) && !url.pathname.startsWith("/signin"));
}

async function shot(page, name) {
  const scheme = await page.evaluate(() => (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const file = `${OUT}/${name}-${scheme}.png`;
  await page.waitForTimeout(400); // fonts and transitions settle
  await page.screenshot({ path: file, fullPage: true });
  shots.push(file);
}

async function walk(scheme) {
  const browser = await chromium.launch();
  const open = async () => {
    // A context of its own per person: the sign-in service's session of one is never the other's.
    const context = await browser.newContext({ colorScheme: scheme, viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    page.on("request", (r) => requests.push(r.url()));
    return page;
  };
  let page = await open();
  try {
    await signIn(page, "rob.risk");
    await page.goto(`${EU}/contexts`);
    await page.locator(".card", { hasText: CONTEXT }).first().click();
    await page.getByRole("textbox", { name: "Your question" }).waitFor();
    await page.getByRole("complementary", { name: "Agents" }).getByRole("button", { name: /^Risk agent/ }).click();
    const fontOk = await page.evaluate(() => document.fonts.check("16px Inter"));
    check(`Inter is loaded from the page's own files (${scheme})`, fontOk);
    await shot(page, "3-ask-risk");

    const question = (await page.getByRole("region", { name: "Suggested questions" }).getByRole("button").first().textContent()) ?? "";
    await page.getByRole("region", { name: "Suggested questions" }).getByRole("button").first().click();
    check(`a suggested question fills the box (${scheme})`, (await page.getByRole("textbox", { name: "Your question" }).inputValue()) === question.trim());
    await page.getByRole("button", { name: "Send" }).click();
    await page.waitForFunction(
      () => document.querySelector(".banner-verified, .banner-incomplete") || document.querySelector(".conversation .refusal"),
      null,
      { timeout: 120_000 },
    );
    const answered = (await page.locator(".banner-verified, .banner-incomplete").count()) > 0;
    check(`the question is answered (${scheme})`, answered);
    if (answered) {
      await shot(page, "4-answer-facts");
      await page.getByRole("tab", { name: "Graph" }).last().click();
      await page.locator("figure.graph [data-node-id]").first().waitFor();
      await page.locator("figure.graph .react-flow__node").first().click();
      await page.getByRole("complementary", { name: "Selected node" }).getByRole("heading").waitFor();
      await shot(page, "5-answer-graph");
      const pin = page.getByRole("button", { name: "Pin", exact: true }).last();
      if (await pin.count()) await pin.click();
    }
    await page.getByRole("link", { name: "History", exact: true }).click();
    await page.getByRole("heading", { name: "History" }).waitFor();
    await page.getByText("Loading your conversations...").waitFor({ state: "hidden" });
    await shot(page, "6-history");
    await page.getByRole("link", { name: "Library", exact: true }).click();
    await page.getByRole("heading", { name: "Library" }).waitFor();
    await page.getByText("Loading your pinned answers...").waitFor({ state: "hidden" });
    await shot(page, "7-library");
    // narrow screen: the menu folds into its drawer
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "Open the menu" }).click();
    await page.getByRole("dialog").waitFor();
    await shot(page, "8-narrow-menu");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.getByRole("link", { name: "Sign in" }).waitFor();

    page = await open();
    await signIn(page, "carl.compliance");
    await page.goto(`${EU}/steward/data-products`);
    await page.getByRole("table", { name: "Data products" }).waitFor();
    await shot(page, "9-steward-data-products");
    await page.goto(`${EU}/oversight/approvals`);
    await page.getByRole("heading", { name: "Approval requests" }).waitFor();
    await page.getByText("Loading...").waitFor({ state: "hidden" });
    await shot(page, "10-oversight-approvals");
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.getByRole("link", { name: "Sign in" }).waitFor();
  } catch (error) {
    check(`the walk in ${scheme} finished`, false, String(error).split("\n")[0]);
  } finally {
    await browser.close();
  }
}

await walk("light");
await walk("dark");

// Every request of both walks: the portal's origin, or the sign-in pages during sign-in.
const origins = new Map();
for (const url of requests) {
  const origin = new URL(url).origin;
  origins.set(origin, (origins.get(origin) ?? 0) + 1);
}
for (const [origin, n] of [...origins].sort()) console.log(`      ${n} requests to ${origin}`);
const foreign = requests.filter((u) => !u.startsWith(`${EU}/`) && !u.startsWith(`${SIGNIN}/`));
check("every request went to the portal or to the sign-in pages (no font, script or style from elsewhere)", foreign.length === 0, foreign.slice(0, 3).join(" "));
const fonts = requests.filter((u) => /\.woff2?(\?|$)/.test(u));
check("the fonts came from the page's own files", fonts.length > 0 && fonts.every((u) => u.startsWith(`${EU}/assets/`) || u.startsWith(`${SIGNIN}/resources/`)), `${fonts.length} font requests`);
console.log(`      ${shots.length} screenshots in the mounted folder`);

console.log(failures === 0 ? "design in the browser: all ok" : `design in the browser: ${failures} FAIL`);
process.exit(failures === 0 ? 0 : 1);
