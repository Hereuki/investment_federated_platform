// The slice in a real browser (Chromium, Playwright), through the running front door:
// rob.risk signs in on http://localhost:8080, picks "Mandate M-EU-001 (EU)", asks the slice
// question and reads the cited answer with its receipt. It also watches what the browser keeps
// and calls. Run by checks/slice_browser.sh in a throw-away container that shares the network
// of `edge`, so localhost:8080 and :8082 are the front door, as for a person on the host.
//
// This is the author's smoke check of branch 23, not the e2e suite: the browser tests WEB-07 to
// WEB-10 belong to branch 24 (first browser test) and tests/e2e to branch 36.
//
// One line "ok" or "FAIL" per check; exit code 0 only when all are ok.

import { chromium } from "playwright";

const EU = "http://localhost:8080";
const US = "http://localhost:8081";
const USER = process.env.SLICE_USER ?? "rob.risk";
const PASSWORD = process.env.SLICE_PASSWORD ?? `demo-${USER}`;
const CONTEXT = "Mandate M-EU-001 (EU)";
const QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?";

let failures = 0;
const check = (name, holds, detail = "") => {
  if (!holds) failures += 1;
  console.log(`${holds ? "ok   " : "FAIL "} ${name}${detail ? ` - ${detail}` : ""}`);
};

const browser = await chromium.launch();
const context = await browser.newContext();
const page = await context.newPage();

// Every request the page makes, and every JSON body it receives.
const requests = [];
const bodies = [];
page.on("request", (r) => requests.push(r.url()));
page.on("response", async (r) => {
  const type = r.headers()["content-type"] ?? "";
  if (type.includes("application/json")) {
    try {
      bodies.push(await r.text());
    } catch {
      // a body the browser no longer holds
    }
  }
});

// WEB-10: from the first script on, watch the page: no answer text while progress is shown.
await context.addInitScript(() => {
  window.__ifpWatch = { overlap: 0, progress: [] };
  new MutationObserver(() => {
    const progress = document.querySelector(".progress p");
    const answer = document.querySelector(".answer-text");
    if (progress && answer) window.__ifpWatch.overlap += 1;
    const line = progress?.textContent;
    if (line && window.__ifpWatch.progress.at(-1) !== line) window.__ifpWatch.progress.push(line);
  }).observe(document, { subtree: true, childList: true, characterData: true });
});

try {
  // ---- sign-in (WEB-07)
  await page.goto(`${EU}/`);
  await page.getByRole("link", { name: "Sign in" }).waitFor();
  check("an unknown visitor lands on the sign-in screen", page.url().startsWith(`${EU}/signin`), page.url());
  check("the sign-in screen names the EU cell", (await page.locator(".cell-badge").textContent()) === "EU cell");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.waitForURL(/localhost:8082\/realms\/ifp\//);
  await page.fill("#username", USER);
  await page.fill("#password", PASSWORD);
  await page.click("#kc-login");
  await page.waitForURL(new RegExp(`^${EU}/(contexts|ask)`));
  if (page.url().endsWith("/ask")) await page.goto(`${EU}/contexts`);
  await page.getByRole("heading", { name: "Where are you working?" }).waitFor();
  const cards = await page.locator(".card-title").allTextContents();
  check(`${USER} sees the context picker with his contexts`, cards.includes(CONTEXT), cards.join(" | "));
  check("the person is named in the frame", (await page.locator(".person-name").textContent())?.length > 0);

  // ---- Ask (WEB-08)
  await page.locator(".card", { hasText: CONTEXT }).click();
  await page.waitForURL(`${EU}/ask`);
  await page.getByRole("textbox", { name: "Your question" }).waitFor();
  const band = await page.getByLabel("Working context").textContent();
  check("the context band names the context and the cell", band?.includes(CONTEXT) && band.includes("EU cell"), band);
  const agent = await page.getByRole("combobox", { name: "Agent" }).locator("option:checked").textContent();
  check('the agent chip says "Automatic"', agent === "Automatic", agent);
  const time = await page.getByRole("combobox", { name: "Time" }).locator("option:checked").textContent();
  check('the time chip says "Latest"', time === "Latest", time);
  const route = await page.locator(".model-route").textContent();
  check("the model route line is shown before typing: inside the EU cell", /inside the EU cell/.test(route ?? ""), route);

  // ---- the question (WEB-09, WEB-10)
  await page.getByRole("textbox", { name: "Your question" }).fill(QUESTION);
  const started = Date.now();
  await page.getByRole("button", { name: "Send" }).click();
  await page.waitForURL(/\/c\/cnv_[0-9a-f]{32}$/);
  check("the address of the answer holds no question text", !page.url().includes("factor"), page.url());
  const verified = page.getByText(/^Evidence (verified|incomplete)/);
  const refused = page.locator(".refusal");
  await Promise.race([verified.waitFor({ timeout: 240_000 }), refused.first().waitFor({ timeout: 240_000 })]);
  const seconds = ((Date.now() - started) / 1000).toFixed(1);
  if (await refused.count()) {
    check("the slice question is answered", false, `refusal: ${await refused.first().textContent()}`);
  } else {
    const banner = await verified.textContent();
    check(`the slice question is answered in ${seconds} s`, true, banner);
    const watch = await page.evaluate(() => window.__ifpWatch);
    check("status lines were shown while the turn ran", watch.progress.length >= 2, watch.progress.join(" / "));
    check("no answer text was on the page while progress was shown (WEB-10)", watch.overlap === 0, `overlaps: ${watch.overlap}`);
    const markers = await page.locator(".answer-text .marker").count();
    check("the answer carries citation markers", markers > 0, `${markers} markers`);
    const rows = await page.locator("table.facts tbody tr").count();
    const verifiedRows = await page.locator("table.facts tbody tr .mark.verified").count();
    check("the Facts tab lists verified rows", rows > 0 && verifiedRows > 0, `${rows} rows, ${verifiedRows} verified`);
    await page.getByRole("tab", { name: "Time" }).click();
    const timeTab = await page.locator(".time-tab").textContent();
    check("the Time tab writes the time pair in words", /True as of \d{1,2} \w{3} \d{4}, as known on/.test(timeTab ?? ""), timeTab);
    await page.getByRole("tab", { name: "Withheld" }).click();
    const withheld = await page.locator(".withheld-tab").textContent();
    check("the Withheld tab gives the count of the view", /outside your view/.test(withheld ?? ""), withheld);
    await page.getByRole("tab", { name: "Receipt" }).click();
    const receipt = await page.locator(".receipt").textContent();
    check("the Receipt has an audit reference", /evt_[0-9a-f]{32}/.test(receipt ?? ""));
    check("the Receipt names the model and where it ran", /(Local model .+, ran in the|Hosted model .+, ran outside)/.test(receipt ?? ""), receipt?.match(/(Local|Hosted) model[^A-Z]*/)?.[0]);
  }

  // ---- what the browser keeps and calls (WB3 to WB6)
  const storage = await page.evaluate(() => [localStorage.length, sessionStorage.length]);
  check("localStorage and sessionStorage are empty", storage[0] === 0 && storage[1] === 0, JSON.stringify(storage));
  // all cookies of localhost: the session cookie has Path=/api, so it is not listed for "/"
  const cookies = (await context.cookies())
    .filter((c) => c.domain === "localhost" && c.name.startsWith("ifp_"))
    .map((c) => `${c.name}${c.httpOnly ? "(HttpOnly)" : ""}${c.path === "/" ? "" : ` path=${c.path}`}`);
  check(
    "the EU origin holds only its session cookie (HttpOnly) and its CSRF cookie",
    cookies.includes("ifp_eu_session(HttpOnly) path=/api") && cookies.includes("ifp_eu_csrf") && cookies.filter((c) => c.startsWith("ifp_eu")).length === 2,
    cookies.join(", "),
  );
  const foreign = requests.filter((u) => !u.startsWith(`${EU}/`) && !u.startsWith("http://localhost:8082/"));
  check("every request went to the page's origin, or to 8082 during sign-in", foreign.length === 0, foreign.slice(0, 3).join(" "));
  const tokens = bodies.filter((b) => /eyJ[\w-]+\.[\w-]+\.[\w-]+/.test(b));
  check("no JSON body the browser received holds a signed token", tokens.length === 0, `${bodies.length} bodies`);

  // ---- the same files on the US port
  const us = await context.newPage();
  await us.goto(`${US}/`);
  await us.locator(".cell-badge").waitFor();
  check("the same build on 8081 names the US cell", (await us.locator(".cell-badge").textContent()) === "US cell");

  // ---- sign-out
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("link", { name: "Sign in" }).waitFor();
  const after = await page.evaluate(() => fetch("/api/v1/me").then((r) => r.json()));
  check("after sign-out the EU portal says signed_in false", after.signed_in === false);
} catch (error) {
  check("the browser walk finished", false, String(error).split("\n")[0]);
} finally {
  await browser.close();
}

console.log(failures === 0 ? "web slice in the browser: all ok" : `web slice in the browser: ${failures} FAIL`);
process.exit(failures === 0 ? 0 : 1);
