// Sign-in (web.md 5.1). The button is a plain link to /api/v1/auth/login?next=<next>: the
// browser leaves the application, signs in on the sign-in service's page and comes back.
// The page never sees a token.
//
// Branch 38: a landing page in the approved look: what the platform does on the left, the
// sign-in card on the right (the sentence, the cell, the error of a failed sign-in, the button).

import { Anchor, Button, Paper, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import type { ReactNode } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { safeNext, signInUrl } from "../api/base";
import type { Me } from "../api/generated/model";
import { cellLabel } from "../components/Frame";
import { IconAlert, IconGlobe, IconPeople, IconReceipt, IconShieldCheck } from "../theme/icons";

export const SIGN_IN_ERRORS: Readonly<Record<string, string>> = {
  sign_in_expired: "Signing in took too long. Start again.",
  sign_in_failed: "Sign-in did not succeed. Start again.",
  sign_in_not_configured: "This portal is not registered with the sign-in service. Tell the administrator.",
  identity_unavailable: "The sign-in service cannot be reached. Try again in a moment.",
};

function Feature({ icon, title, text }: { icon: ReactNode; title: string; text: string }) {
  return (
    <Paper withBorder radius="lg" p="md" className="feature">
      <Stack gap={8}>
        <ThemeIcon variant="transparent" size={28} aria-hidden="true" className="feature-icon">
          {icon}
        </ThemeIcon>
        <Title order={2} className="feature-title">
          {title}
        </Title>
        <Text size="sm" c="dimmed" lh={1.5}>
          {text}
        </Text>
      </Stack>
    </Paper>
  );
}

export function SignIn({ me }: { me: Me }) {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const error = params.get("error");

  if (me.signed_in) return <Navigate to={next} replace />;

  const sentence = error ? (Object.hasOwn(SIGN_IN_ERRORS, error) ? SIGN_IN_ERRORS[error] : null) : null;
  const others = me.cells.filter((c) => c.cell !== me.cell).map((c) => cellLabel(c.region));
  return (
    <div className="signin-page">
      <section className="signin-intro" aria-label="About the platform">
        <Text className="eyebrow">Knowledge platform for investment teams</Text>
        <Text className="signin-headline">Ask the agents. See where every answer came from.</Text>
        <Text className="signin-lead" c="dimmed">
          Each desk has its own agent. Answers are built only from the data your role and your information barrier
          allow, and each one comes with its facts, its graph and a receipt.
        </Text>
        <div className="features">
          <Feature
            icon={<IconPeople size={28} stroke={1.8} />}
            title="Five agents"
            text="Research, risk, client, trading and operations"
          />
          <Feature
            icon={<IconReceipt size={28} stroke={1.8} />}
            title="A receipt each time"
            text="Sources, dates and the model that answered"
          />
          <Feature
            icon={<IconShieldCheck size={28} stroke={1.8} />}
            title="Barriers kept"
            text="Mandate walls and restricted lists, checked on every call"
          />
        </div>
      </section>

      <Paper component="section" withBorder radius="lg" shadow="md" className="signin">
        <Stack gap="lg">
          <Title order={1} className="signin-title">
            Sign in
          </Title>
          <Text c="dimmed">You are about to sign in to the {cellLabel(me.region)}.</Text>
          <div className="signin-cell-note">
            <IconGlobe size={20} stroke={1.8} />
            <Text size="sm" component="span">
              Your data stays in the {me.region} cell.
              {others.length > 0 && ` The ${others.join(" and the ")} has its own sign-in.`}
            </Text>
          </div>
          {sentence && (
            <div className="refusal signin-error" role="alert">
              <IconAlert size={20} />
              <p className="refusal-sentence">{sentence}</p>
            </div>
          )}
          <Button component="a" href={signInUrl(next)} size="lg" radius="md" fullWidth className="signin-button">
            Sign in
          </Button>
          <Text size="sm" c="dimmed">
            You sign in on the platform&apos;s sign-in page and come straight back here.
          </Text>
        </Stack>
      </Paper>

      <footer className="signin-footer">
        <Anchor component={Link} to="/help" size="sm">
          Help
        </Anchor>
        <Text span size="sm" c="dimmed">
          {cellLabel(me.region)} · plain HTTP demo settings
        </Text>
      </footer>
    </div>
  );
}
