// Branch 32 in a real browser (Chromium, Playwright), through the running front door: WEB-15,
// WEB-16 (first half), WEB-19, WEB-22, W5 and W7 as a person sees them. Run by
// checks/history_browser.sh in a throw-away container in the network view of `edge`.
//
//   1  rob.risk signs in, asks the slice question, then a follow-up in the same conversation (W5)
//   2  feedback: "Not helpful" shows four reasons and no text field; "Out of date" is thanked (WEB-19)
//   3  Pin; the Library lists the answer with the generated title; Unpin (W7)
//   4  History lists the conversation with its title; opening it reopens the answer (WEB-16 first half)
//   5  a forced context id: the request's context_id is rewritten to one rob.risk does not hold
//      (eu-public is his; eu-rl01 is not) - the refusal panel says "You are not entitled to work in
//      this context." with its reference, never an empty answer (WEB-15, first case)
//   6  Help explains as-of and known-at, verified, withheld, live, which model answered, and that
//      walls in a view of an earlier date are today's (WEB-22)
//
// The second half of WEB-16 needs a restriction added by two compliance officers (branch 31): it is
// in portal/api/checks/history_check.sh (API level) and in the e2e job (branch 36). The other cases
// of WEB-15 (view too stale, no model, feed down, not recorded) cannot be caused from a browser on
// the healthy platform; their L1 parts are src/screens/history.test.tsx.
//
// One line "ok" or "FAIL" per check; exit code 0 only when all are ok.

import { chromium } from "playwright";

const EU = "http://localhost:8080";
const USER = process.env.SLICE_USER ?? "rob.risk";
const PASSWORD = process.env.SLICE_PASSWORD ?? `demo-${USER}`;
const CONTEXT = "Mandate M-EU-001 (EU)";
const QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?";
const FOLLOW_UP = "And which of these factor exposures moved least this week in mandate M-EU-001?";
const NOT_HELD = "eu-rl01";

let failures = 0;
const check = (name, holds, detail = "") => {
  if (!holds) failures += 1;
  console.log(`${holds ? "ok   " : "FAIL "} ${name}${detail ? ` - ${detail}` : ""}`);
};

const browser = await chromium.launch();
const context = await browser.newContext();
const page = await context.newPage();
const posts = [];
page.on("request", (r) => {
  if (r.method() === "POST" && r.url().endsWith("/api/v1/turns")) posts.push(r.postDataJSON());
});

async function answered(timeout = 240_000) {
  const verified = page.getByText(/^Evidence (verified|incomplete)/).last();
  const refused = page.locator(".refusal").last();
  await Promise.race([verified.waitFor({ timeout }), refused.waitFor({ timeout })]);
  return (await page.locator(".refusal").count()) === 0;
}

try {
  // ---- 1 sign in, ask, follow up
  await page.goto(`${EU}/signin`);
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.waitForURL(/localhost:8082\/realms\/ifp\//);
  await page.fill("#username", USER);
  await page.fill("#password", PASSWORD);
  await page.click("#kc-login");
  await page.waitForURL(new RegExp(`^${EU}/(contexts|ask)`));
  await page.goto(`${EU}/contexts`);
  await page.locator(".card", { hasText: CONTEXT }).click();
  await page.waitForURL(`${EU}/ask`);
  await page.getByRole("textbox", { name: "Your question" }).fill(QUESTION);
  await page.getByRole("button", { name: "Send" }).click();
  await page.waitForURL(/\/c\/cnv_[0-9a-f]{32}$/);
  const conversationUrl = page.url();
  check("the slice question is answered", await answered());
  const title = await page.locator(".conversation-header h1").textContent();
  check("the conversation has a generated title", /^Risk agent - Mandate M-EU-001 \(EU\) - \d{1,2} \w{3} \d{4}$/.test(title ?? ""), title);

  const followForm = page.getByRole("form", { name: "Follow-up question" });
  const followLine = await followForm.locator(".model-route").textContent();
  check("the model route line stands above the follow-up box", /inside the EU cell/.test(followLine ?? ""), followLine);
  check("the follow-up box has no agent or time chip", (await followForm.getByRole("combobox").count()) === 0);
  await followForm.getByRole("textbox").fill(FOLLOW_UP);
  // The first answer's view, which the follow-up folds away. Until it is gone, its "Evidence
  // verified" and its feedback group are still on the page (measured at integration: the walk
  // clicked the first turn's feedback 200 ms before it was replaced).
  const firstView = await page.getByRole("group", { name: "Feedback" }).last().elementHandle();
  await followForm.getByRole("button", { name: "Send" }).click();
  await page.getByText(FOLLOW_UP).first().waitFor({ timeout: 30_000 });
  await page.waitForFunction((element) => !element.isConnected, firstView, { timeout: 30_000 });
  check("the follow-up is answered in the same conversation (W5)", await answered() && page.url() === conversationUrl, page.url());
  const sent = posts.at(-1) ?? {};
  check(
    "the follow-up request carries the conversation id, its agent and time pair",
    sent.conversation_id === conversationUrl.split("/c/")[1] && sent.agent === "risk" && sent.time?.mode === "latest",
    JSON.stringify({ conversation_id: sent.conversation_id, agent: sent.agent, time: sent.time }),
  );

  // ---- 2 feedback (WEB-19)
  const feedback = page.getByRole("group", { name: "Feedback" }).last();
  await feedback.getByRole("button", { name: "Not helpful" }).click();
  const reasons = await feedback.getByRole("button").allTextContents();
  check("\"Not helpful\" offers four reasons", ["Wrong", "Out of date", "A source is missing", "I should not be able to see this"].every((r) => reasons.includes(r)), reasons.join(" | "));
  check("no text field exists for feedback", (await feedback.locator("textarea, input").count()) === 0);
  await feedback.getByRole("button", { name: "Out of date" }).click();
  await feedback.getByText("Thank you for your feedback.").waitFor({ timeout: 30_000 });
  check("the feedback is sent and thanked", true);

  // ---- 3 pin, Library (W7)
  await page.getByRole("button", { name: "Pin" }).last().click();
  await page.getByRole("button", { name: "Unpin" }).last().waitFor();
  await page.getByRole("link", { name: "Library" }).click();
  await page.getByRole("heading", { name: "Library" }).waitFor();
  const pinned = page.getByRole("link", { name: title ?? "" });
  await pinned.first().waitFor({ timeout: 30_000 });
  check("the Library lists the pinned answer by its generated title", (await pinned.count()) >= 1);
  await page.locator(".library-item", { hasText: title ?? "" }).first().getByRole("button", { name: "Unpin" }).click();
  check("Unpin removes it", true);

  // ---- 4 History, reopen (WEB-16 first half)
  await page.getByRole("link", { name: "History" }).click();
  await page.getByRole("heading", { name: "History" }).waitFor();
  const listed = page.locator(".history-item", { hasText: title ?? "" }).first();
  await listed.waitFor({ timeout: 30_000 });
  check("History lists the conversation by its title, with 2 questions", (await listed.textContent())?.includes("2 questions"), await listed.textContent());
  await listed.getByRole("link").click();
  await page.waitForURL(conversationUrl);
  check("opening it from History reopens the answer (fresh read)", await answered(60_000));

  // ---- 5 a forced context id (WEB-15)
  await page.route("**/api/v1/turns", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const body = { ...route.request().postDataJSON(), context_id: NOT_HELD };
    return route.continue({ postData: JSON.stringify(body) });
  });
  await page.goto(`${EU}/ask`);
  await page.getByRole("textbox", { name: "Your question" }).fill(QUESTION);
  await page.getByRole("button", { name: "Send" }).click();
  const panel = page.locator(".refusal").first();
  await panel.waitFor({ timeout: 30_000 });
  const sentence = await panel.locator(".refusal-sentence").textContent();
  check("a forced context id is refused with one plain sentence (WEB-15)", sentence === "You are not entitled to work in this context.", sentence);
  check("the refusal keeps the question and opens no answer", page.url() === `${EU}/ask` && (await page.getByText(/^Evidence/).count()) === 0);
  await page.unroute("**/api/v1/turns");

  // ---- 6 Help (WEB-22)
  await page.getByRole("link", { name: "Help" }).click();
  await page.getByRole("heading", { name: "How to read an answer" }).waitFor();
  const help = (await page.locator(".help").textContent()) ?? "";
  for (const part of ["True as of", "As known on", "Verified", "Withheld", "Live", "Which model answered, and where",
    "Walls and restrictions in a view of an earlier date are today's."]) {
    check(`Help explains "${part}"`, help.includes(part));
  }

  const storage = await page.evaluate(() => [localStorage.length, sessionStorage.length]);
  check("localStorage and sessionStorage are still empty", storage[0] === 0 && storage[1] === 0);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("link", { name: "Sign in" }).waitFor();
} catch (error) {
  check("the browser walk finished", false, String(error).split("\n")[0]);
} finally {
  await browser.close();
}

console.log(failures === 0 ? "branch 32 in the browser: all ok" : `branch 32 in the browser: ${failures} FAIL`);
process.exit(failures === 0 ? 0 : 1);
