// The two fixed pages beyond the slice: Help (web.md 5.7) and the page of an unknown address.
// History and Library are screens of their own (History.tsx, Library.tsx; branch 32); the steward
// and oversight areas of 5.8 and 5.9 are in screens/stewardship/ (branch 31).

import { Button, Paper, Text, Title } from "@mantine/core";
import { Link } from "react-router";

export function NotFound() {
  return (
    <Paper component="section" withBorder radius="lg" p="xl" className="not-found">
      <Title order={1} className="page-title">
        There is no such page
      </Title>
      <Text c="dimmed" mb="md">
        The address does not name a screen of this portal.
      </Text>
      <Button component={Link} to="/ask">
        Go to Ask
      </Button>
    </Paper>
  );
}

/** Help (web.md 5.7): a fixed page. It names no data and makes no call. */
export function Help() {
  return (
    <section className="help">
      <h1 className="page-title">How to read an answer</h1>
      <p className="page-lead help-lead">
        What each part of an answer means, and why a question can be refused.
      </p>
      <div className="help-grid">
        <div className="help-item">
          <h2>True as of, and as known on</h2>
          <p>
            Every answer is read from a view of the data for two dates. &quot;True as of&quot; is the business date the
            facts describe. &quot;As known on&quot; is the date of the knowledge used: what had been recorded by then.
            Walls and restrictions in a view of an earlier date are today&apos;s.
          </p>
        </div>
        <div className="help-item">
          <h2>Verified</h2>
          <p>
            A fact marked &quot;verified&quot; came from the platform with a signature that was checked. A sentence of
            the answer that no verified fact backs is shaded &quot;not backed by a cited fact&quot;.
          </p>
        </div>
        <div className="help-item">
          <h2>Withheld</h2>
          <p>
            Some items sit behind information barriers you are not on the inside of. You see how many items of the whole
            view are outside your view, never what they are, and never a number for one answer.
          </p>
        </div>
        <div className="help-item">
          <h2>Live</h2>
          <p>A value labelled &quot;live&quot; is the latest price from the feed, not a value of the view.</p>
        </div>
        <div className="help-item">
          <h2>Which model answered, and where</h2>
          <p>
            Before you send a question, the line above the Send button says which language model would answer: the local
            model inside this cell, or the hosted model outside it. The Receipt tab says which model did answer.
          </p>
        </div>
        <div className="help-item">
          <h2>Working context</h2>
          <p>
            A working context is the place you work in, for example one mandate. You choose it first; the platform
            confirms on every question that you may hold it.
          </p>
        </div>
        <div className="help-item">
          <h2>Why a question can be refused</h2>
          <p>
            A question is refused when you may not use the context or the agent, when no view exists for the dates you
            chose, when no language model is permitted for the data, or when a part of the platform cannot check it. The
            refusal says why in one sentence and gives a reference you can quote.
          </p>
        </div>
        <div className="help-item">
          <h2>Old answers, follow-up questions and feedback</h2>
          <p>
            History lists your conversations by a title the platform makes from the agent, the context and the date.
            Opening an old answer checks your access again under today&apos;s rules: if information it relied on has since
            been restricted, only the question is shown, and if you no longer hold the context, the answer does not open.
            A follow-up question keeps the conversation&apos;s context, agent and dates. Feedback is a rating and a reason
            from a list; nothing you type is kept.
          </p>
        </div>
      </div>
    </section>
  );
}
