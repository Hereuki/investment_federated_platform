// The two fixed pages beyond the slice: Help (web.md 5.7) and the page of an unknown address.
// History and Library are screens of their own (History.tsx, Library.tsx; branch 32); the steward
// and oversight areas of 5.8 and 5.9 are in screens/stewardship/ (branch 31).

import { Button, Paper, Text, Title } from "@mantine/core";
import { Link } from "react-router";
import { useT } from "../i18n";

export function NotFound() {
  const t = useT();
  return (
    <Paper component="section" withBorder radius="lg" p="xl" className="not-found">
      <Title order={1} className="page-title">
        {t.screens.notFound.title}
      </Title>
      <Text c="dimmed" mb="md">
        {t.screens.notFound.text}
      </Text>
      <Button component={Link} to="/ask">
        {t.screens.notFound.goToAsk}
      </Button>
    </Paper>
  );
}

/** Help (web.md 5.7): a fixed page. It names no data and makes no call. */
export function Help() {
  const t = useT();
  const help = t.screens.help;
  return (
    <section className="help">
      <h1 className="page-title">{help.title}</h1>
      <p className="page-lead help-lead">{help.lead}</p>
      <div className="help-grid">
        {help.items.map((item) => (
          <div key={item.title} className="help-item">
            <h2>{item.title}</h2>
            <p>{item.text}</p>
          </div>
        ))}
      </div>
    </section>
  );
}
