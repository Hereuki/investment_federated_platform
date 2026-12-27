// Sign-in (web.md 5.1). The button is a plain link to /api/v1/auth/login?next=<next>: the
// browser leaves the application, signs in on the sign-in service's page and comes back.
// The page never sees a token.
//
// Branch 38: a landing page in the approved look: what the platform does on the left, the
// sign-in card on the right (the sentence, the cell, the error of a failed sign-in, the button).
// Branch 56a: in English or French (web.md 4.4); the link carries the language to Keycloak.

import { Anchor, Button, Paper, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import type { ReactNode } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { safeNext, signInUrl } from "../api/base";
import type { Me } from "../api/generated/model";
import { cellLabel } from "../components/Frame";
import { messages, useLang } from "../i18n";
import { IconAlert, IconGlobe, IconPeople, IconReceipt, IconShieldCheck } from "../theme/icons";

/** The sentences of a failed sign-in, in English (web.md 5.1); French in i18n/messages/core.ts. */
export const SIGN_IN_ERRORS: Readonly<Record<string, string>> = messages("en").signin.errors;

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
  const { lang } = useLang();
  const t = messages(lang).signin;
  const errors = t.errors;

  if (me.signed_in) return <Navigate to={next} replace />;

  const sentence = error ? (Object.hasOwn(errors, error) ? errors[error] : null) : null;
  const others = me.cells.filter((c) => c.cell !== me.cell).map((c) => cellLabel(c.region, lang));
  return (
    <div className="signin-page">
      <section className="signin-intro" aria-label={t.about}>
        <Text className="eyebrow">{t.eyebrow}</Text>
        <Text className="signin-headline">{t.headline}</Text>
        <Text className="signin-lead" c="dimmed">
          {t.lead}
        </Text>
        <div className="features">
          <Feature
            icon={<IconPeople size={28} stroke={1.8} />}
            title={t.featureAgents}
            text={t.featureAgentsText}
          />
          <Feature
            icon={<IconReceipt size={28} stroke={1.8} />}
            title={t.featureReceipt}
            text={t.featureReceiptText}
          />
          <Feature
            icon={<IconShieldCheck size={28} stroke={1.8} />}
            title={t.featureBarriers}
            text={t.featureBarriersText}
          />
        </div>
      </section>

      <Paper component="section" withBorder radius="lg" shadow="md" className="signin">
        <Stack gap="lg">
          <Title order={1} className="signin-title">
            {t.title}
          </Title>
          <Text c="dimmed">{t.aboutToSignIn(cellLabel(me.region, lang))}</Text>
          <div className="signin-cell-note">
            <IconGlobe size={20} stroke={1.8} />
            <Text size="sm" component="span">
              {t.dataStays(me.region)}
              {others.length > 0 && t.othersOwnSignIn(others)}
            </Text>
          </div>
          {sentence && (
            <div className="refusal signin-error" role="alert">
              <IconAlert size={20} />
              <p className="refusal-sentence">{sentence}</p>
            </div>
          )}
          <Button component="a" href={signInUrl(next, false, lang)} size="lg" radius="md" fullWidth className="signin-button">
            {t.button}
          </Button>
          <Text size="sm" c="dimmed">
            {t.comeBack}
          </Text>
        </Stack>
      </Paper>

      <footer className="signin-footer">
        <Anchor component={Link} to="/help" size="sm">
          {t.help}
        </Anchor>
        <Text span size="sm" c="dimmed">
          {cellLabel(me.region, lang)} · {t.demoSettings}
        </Text>
      </footer>
    </div>
  );
}
