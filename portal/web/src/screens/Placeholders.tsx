// Screens beyond the slice (web.md 5.8, 5.9). They are listed in the menu, so they exist,
// but they make no call and hold no data in this build. Each names the branch that builds it.
// History and Library are screens of their own (History.tsx, Library.tsx; branch 32); Help is
// the fixed page below.

import { Link } from "react-router";

function NotYet({ title, branch }: { title: string; branch: string }) {
  return (
    <section>
      <h1>{title}</h1>
      <p>This screen is not part of this build yet. It arrives with {branch}.</p>
      <p>
        <Link to="/ask">Ask a question</Link>
      </p>
    </section>
  );
}

export const Steward = () => <NotYet title="Steward area" branch="the steward and oversight branch (31)" />;
export const Oversight = () => <NotYet title="Oversight area" branch="the steward and oversight branch (31)" />;

export function NotFound() {
  return (
    <section>
      <h1>There is no such page</h1>
      <p>
        <Link to="/ask">Go to Ask</Link>
      </p>
    </section>
  );
}

/** Help (web.md 5.7): a fixed page. It names no data and makes no call. */
export function Help() {
  return (
    <section className="help">
      <h1>How to read an answer</h1>
      <h2>True as of, and as known on</h2>
      <p>
        Every answer is read from a view of the data for two dates. &quot;True as of&quot; is the business date the
        facts describe. &quot;As known on&quot; is the date of the knowledge used: what had been recorded by then.
        Walls and restrictions in a view of an earlier date are today&apos;s.
      </p>
      <h2>Verified</h2>
      <p>
        A fact marked &quot;verified&quot; came from the platform with a signature that was checked. A sentence of
        the answer that no verified fact backs is shaded &quot;not backed by a cited fact&quot;.
      </p>
      <h2>Withheld</h2>
      <p>
        Some items sit behind information barriers you are not on the inside of. You see how many items of the whole
        view are outside your view, never what they are, and never a number for one answer.
      </p>
      <h2>Live</h2>
      <p>A value labelled &quot;live&quot; is the latest price from the feed, not a value of the view.</p>
      <h2>Which model answered, and where</h2>
      <p>
        Before you send a question, the line above the Send button says which language model would answer: the local
        model inside this cell, or the hosted model outside it. The Receipt tab says which model did answer.
      </p>
      <h2>Working context</h2>
      <p>
        A working context is the place you work in, for example one mandate. You choose it first; the platform
        confirms on every question that you may hold it.
      </p>
      <h2>Why a question can be refused</h2>
      <p>
        A question is refused when you may not use the context or the agent, when no view exists for the dates you
        chose, when no language model is permitted for the data, or when a part of the platform cannot check it. The
        refusal says why in one sentence and gives a reference you can quote.
      </p>
      <h2>Old answers, follow-up questions and feedback</h2>
      <p>
        History lists your conversations by a title the platform makes from the agent, the context and the date.
        Opening an old answer checks your access again under today&apos;s rules: if information it relied on has since
        been restricted, only the question is shown, and if you no longer hold the context, the answer does not open.
        A follow-up question keeps the conversation&apos;s context, agent and dates. Feedback is a rating and a reason
        from a list; nothing you type is kept.
      </p>
    </section>
  );
}
