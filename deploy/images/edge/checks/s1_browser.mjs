// Milestone S1 in a real browser (Chromium, Playwright), through the running front door, as a
// person does it after the one command: open http://localhost:8080, sign in with the login of
// the EU risk analyst exactly as welcome printed it, pick "Mandate M-EU-001 (EU)", ask the slice
// question, read the cited answer with its receipt. Cases WEB-07 to WEB-10 of
// docs/test-plans/web-app.md, and what the front door adds on the way (pages, sign-in on 8082,
// the event stream, the content security policy, the icon).
//
// Run by checks/s1_browser.sh in a throw-away container that shares the network of `edge`, so
// localhost:8080, :8081 and :8082 are the front door, as for a person on the host. The script
// takes the printed login from the environment:
//   S1_USER, S1_PASSWORD   the row of the welcome banner
//   S1_CONTEXTS            the working contexts of that row, separated by ";"
//
// This is the first browser test of the platform (branch 24); the e2e suite is branch 36.
// One line "ok" or "FAIL" per check; exit code 0 only when all are ok.

import { chromium } from "playwright";

const EU = "http://localhost:8080";
const US = "http://localhost:8081";
const SIGN_IN = "http://localhost:8082";
const USER = process.env.S1_USER;
const PASSWORD = process.env.S1_PASSWORD;
const PRINTED = (process.env.S1_CONTEXTS ?? "").split(";").map((c) => c.trim()).filter(Boolean);
const CONTEXT = "Mandate M-EU-001 (EU)";
const QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?";

let failures = 0;
const check = (name, holds, detail = "") => {
  if (!holds) failures += 1;
  console.log(`${holds ? "ok   " : "FAIL "} ${name}${detail ? ` - ${detail}` : ""}`);
};
const same = (a, b) => a.length === b.length && [...a].sort().every((x, i) => x === [...b].sort()[i]);

check(`the printed login is given: ${USER} / ${PASSWORD}, ${PRINTED.length} contexts`, USER && PASSWORD && PRINTED.length > 0);

const browser = await chromium.launch();
const context = await browser.newContext();
const page = await context.newPage();

// Every request and response of the page, and what the browser itself refuses.
const requests = [];
const responses = [];
const refusedByPolicy = [];
page.on("request", (r) => requests.push(r.url()));
page.on("response", (r) => responses.push({ url: r.url(), status: r.status(), headers: r.headers() }));
page.on("console", (m) => {
  if (/Content Security Policy|Refused to/i.test(m.text())) refusedByPolicy.push(m.text());
});

// WEB-10: from the first script on, watch the page. No answer text may be on the page while
// progress is shown, and none before the receipt exists.
await context.addInitScript(() => {
  window.__s1 = { overlap: 0, answerWithoutReceipt: 0, progress: [], firstProgressAt: 0, answerAt: 0, policy: 0 };
  document.addEventListener("securitypolicyviolation", () => (window.__s1.policy += 1));
  new MutationObserver(() => {
    const progress = document.querySelector(".progress p");
    const answer = document.querySelector(".answer-text");
    // The answer is drawn with its Evidence tabs, the Receipt among them (web.md: text and
    // receipt together, or nothing).
    const receipt = document.querySelector(".receipt") ||
      [...document.querySelectorAll("[role='tab']")].some((tab) => /Receipt/.test(tab.textContent ?? ""));
    if (progress && answer) window.__s1.overlap += 1;
    if (answer && !receipt) window.__s1.answerWithoutReceipt += 1;
    if (answer && !window.__s1.answerAt) window.__s1.answerAt = performance.now();
    const line = progress?.textContent;
    if (line && window.__s1.progress.at(-1) !== line) {
      if (!window.__s1.firstProgressAt) window.__s1.firstProgressAt = performance.now();
      window.__s1.progress.push(line);
    }
  }).observe(document, { subtree: true, childList: true, characterData: true });
});

try {
  // ---- the person opens http://localhost:8080
  const first = await page.goto(`${EU}/`);
  check("http://localhost:8080 answers the page", first?.status() === 200, `${first?.status()}`);
  await page.getByRole("link", { name: "Sign in" }).waitFor();
  check("an unknown visitor lands on the sign-in screen", page.url().startsWith(`${EU}/signin`), page.url());
  check("the sign-in screen names the EU cell", (await page.locator(".cell-badge").textContent()) === "EU cell");

  // ---- sign-in on 8082 with the printed login (WEB-07)
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.waitForURL(/localhost:8082\/realms\/ifp\//);
  check("the sign-in page is Keycloak's page of realm ifp, on port 8082", page.url().startsWith(`${SIGN_IN}/realms/ifp/`), page.url().split("?")[0]);
  await page.fill("#username", USER);
  await page.fill("#password", PASSWORD);
  await page.click("#kc-login");
  await page.waitForURL(new RegExp(`^${EU}/(contexts|ask)`));
  check("after the password the browser is back on http://localhost:8080", page.url().startsWith(`${EU}/`), page.url());
  if (page.url().endsWith("/ask")) await page.goto(`${EU}/contexts`);
  await page.getByRole("heading", { name: "Where are you working?" }).waitFor();
  const cards = await page.locator(".card-title").allTextContents();
  check("WEB-07: the context picker lists exactly the contexts welcome printed for this person", same(cards, PRINTED),
    `picker: ${cards.join(" | ")}; printed: ${PRINTED.join(" | ")}`);
  check("WEB-07: the cell badge says EU", (await page.locator(".cell-badge").textContent()) === "EU cell");
  check("the person is named in the frame", ((await page.locator(".person-name").textContent()) ?? "").length > 0);

  // ---- Ask, before typing (WEB-08)
  await page.locator(".card", { hasText: CONTEXT }).click();
  await page.waitForURL(`${EU}/ask`);
  await page.getByRole("textbox", { name: "Your question" }).waitFor();
  const band = await page.getByLabel("Working context").textContent();
  check("WEB-08: the context band names the context and the cell", band?.includes(CONTEXT) && band.includes("EU cell"), band);
  const agent = await page.getByRole("combobox", { name: "Agent" }).locator("option:checked").textContent();
  check('WEB-08: the agent chip says "Automatic"', agent === "Automatic", agent);
  const time = await page.getByRole("combobox", { name: "Time" }).locator("option:checked").textContent();
  check('WEB-08: the time chip says "Latest"', time === "Latest", time);
  const route = await page.locator(".model-route").textContent();
  check("WEB-08: the model route is shown before typing: local, inside the EU cell", /local model, inside the EU cell|stand-in model, inside the EU cell/.test(route ?? ""), route);

  // ---- the slice question (WEB-09, WEB-10)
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
    check("WEB-09: the slice question is answered", false, `refusal: ${await refused.first().textContent()}`);
  } else {
    const banner = await verified.textContent();
    check(`WEB-09: the slice question is answered in ${seconds} s`, /^Evidence verified/.test(banner ?? ""), banner);
    const watch = await page.evaluate(() => window.__s1);
    check("WEB-09: status lines appeared while the turn ran", watch.progress.length >= 2, watch.progress.join(" / "));
    check("WEB-09: the status lines came before the answer (the stream was not held back by the door)",
      watch.firstProgressAt > 0 && watch.answerAt > watch.firstProgressAt,
      `first status line ${(watch.answerAt - watch.firstProgressAt).toFixed(0)} ms before the answer`);
    check("WEB-10: no answer text was on the page while progress was shown", watch.overlap === 0, `overlaps: ${watch.overlap}`);
    check("WEB-10: no answer text was on the page before its receipt existed", watch.answerWithoutReceipt === 0, `times: ${watch.answerWithoutReceipt}`);
    const markers = await page.locator(".answer-text .marker").count();
    check("WEB-09: the answer carries citations", markers > 0, `${markers} markers`);
    const rows = await page.locator("table.facts tbody tr").count();
    const verifiedRows = await page.locator("table.facts tbody tr .mark.verified").count();
    check("WEB-09: the Facts tab lists verified rows", rows > 0 && verifiedRows === rows, `${rows} rows, ${verifiedRows} verified`);
    await page.getByRole("tab", { name: "Receipt" }).click();
    const receipt = await page.locator(".receipt").textContent();
    const ref = receipt?.match(/evt_[0-9a-f]{32}/)?.[0];
    check("WEB-09: the Receipt has an audit reference", Boolean(ref), ref);
    check("WEB-09: the Receipt names the model that answered and where it ran",
      /(Local model .+, ran in the|Hosted model .+, ran outside)/.test(receipt ?? ""), receipt?.match(/(Local|Hosted) model[^A-Z]*/)?.[0]);
    if (ref) console.log(`RECEIPT ${ref}`);
  }

  // ---- what the front door did on the way
  const stream = responses.find((r) => /\/api\/v1\/turns\/trn_[0-9a-f]{32}\/events/.test(r.url));
  check("the event stream came through the door unchanged: text/event-stream, not compressed",
    stream?.status === 200 && /text\/event-stream/.test(stream.headers["content-type"] ?? "") && !stream.headers["content-encoding"],
    stream ? `${stream.headers["content-type"]}, encoding ${stream.headers["content-encoding"] ?? "none"}` : "no stream seen");
  const pageResponse = responses.find((r) => r.url === `${EU}/` || r.url === `${EU}/signin`);
  check("the page came with the content security policy of edge.md 5.3",
    (pageResponse?.headers["content-security-policy"] ?? "").startsWith("default-src 'self'; script-src 'self'"));
  const asset = responses.find((r) => /\/assets\/[\w-]+\.[\w-]{8,}\.js$/.test(r.url));
  check("the script came from /assets/ with the immutable cache header",
    asset?.headers["cache-control"] === "public, max-age=31536000, immutable", asset?.headers["cache-control"]);
  const icon = await page.evaluate(() => fetch("/favicon.svg").then(async (r) => [r.status, r.headers.get("content-type"), (await r.text()).slice(0, 4)]));
  check("the icon is the SVG file, not the page", icon[0] === 200 && /image\/svg\+xml/.test(icon[1] ?? "") && icon[2] === "<svg", JSON.stringify(icon));
  const watch = await page.evaluate(() => window.__s1);
  check("the browser refused nothing under the content security policy", watch.policy === 0 && refusedByPolicy.length === 0,
    refusedByPolicy.slice(0, 2).join(" | "));
  const foreign = requests.filter((u) => !u.startsWith(`${EU}/`) && !u.startsWith(`${SIGN_IN}/`));
  check("every request went to http://localhost:8080, or to :8082 during sign-in", foreign.length === 0, foreign.slice(0, 3).join(" "));
  const cookies = (await context.cookies())
    .filter((c) => c.domain === "localhost" && c.name.startsWith("ifp_"))
    .map((c) => `${c.name}${c.httpOnly ? "(HttpOnly)" : ""}${c.secure ? "(Secure)" : ""} ${c.sameSite} path=${c.path}`);
  check("the browser holds the EU session cookie (HttpOnly, Lax, Path=/api, not Secure in the demo) and the CSRF cookie only",
    cookies.includes("ifp_eu_session(HttpOnly) Lax path=/api") && cookies.some((c) => c.startsWith("ifp_eu_csrf ")) && cookies.length === 2,
    cookies.join(", "));
  const storage = await page.evaluate(() => [localStorage.length, sessionStorage.length]);
  check("nothing is kept in localStorage or sessionStorage", storage[0] === 0 && storage[1] === 0, JSON.stringify(storage));

  // ---- the same build on 8081 names the US cell
  const us = await context.newPage();
  await us.goto(`${US}/`);
  await us.locator(".cell-badge").waitFor();
  check("http://localhost:8081 serves the same build, which names the US cell", (await us.locator(".cell-badge").textContent()) === "US cell");
  const usMe = await us.evaluate(() => fetch("/api/v1/me").then((r) => r.json()));
  check("the US portal does not see the EU sign-in (the door keeps the EU cookies from it)", usMe.signed_in === false && usMe.cell === "us");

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

console.log(failures === 0 ? "S1 in the browser: all ok" : `S1 in the browser: ${failures} FAIL`);
process.exit(failures === 0 ? 0 : 1);
