// The frame around every screen (web.md 4.3): cell badge, cell switch, context band, demo
// banner, menu and person. The menu hides areas a person cannot use; that is presentation
// only, every call is checked by the platform.
//
// Branch 38 (Mantine): a top bar with the product, the cell badge, the menu, the light/dark
// switch and the person with their role and Sign out; the demo banner under it; the working
// context as a band with its barrier badge and "Change context". On a narrow screen the menu
// folds behind a menu button and opens in a drawer.
//
// Branch 56a: every word in English or French (web.md 4.4), with the EN/FR switch beside the
// light/dark switch, also on the sign-in screen.

import {
  ActionIcon,
  Anchor,
  Avatar,
  Badge,
  Burger,
  Button,
  Container,
  Drawer,
  Group,
  SegmentedControl,
  Stack,
  Text,
  Tooltip,
  useComputedColorScheme,
  useMantineColorScheme,
} from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router";
import type { Context, Me } from "../api/generated/model";
import { ApiError } from "../api/http";
import { signOut } from "../api/portal";
import { LANGS, messages, useLang, useT, type Lang } from "../i18n";
import { useMemory } from "../state/memory";
import { dropSession, useChosenContext } from "../state/queries";
import { IconMoon, IconSun, LogoMark } from "../theme/icons";
import { RefusalPanel } from "./RefusalPanel";

export function cellLabel(region: string, lang: Lang = "en"): string {
  return messages(lang).frame.cell(region);
}

export function barrierLabel(barrier: string, lang: Lang = "en"): string {
  return messages(lang).frame.barrier[barrier] ?? barrier;
}

const BARRIER_COLOURS: Record<string, string> = { mandate: "research", restricted_list: "risk", none: "gray" };

/** The barrier of a context as a small badge ("Mandate", "Restricted list", "No barrier"). */
export function BarrierBadge({ barrier }: { barrier: string }) {
  const { lang } = useLang();
  return (
    <Badge
      component="span"
      variant="light"
      radius="sm"
      color={BARRIER_COLOURS[barrier] ?? "gray"}
      className={`barrier barrier-${barrier}`}
    >
      {barrierLabel(barrier, lang)}
    </Badge>
  );
}

export function CellBadge({ me }: { me: Me }) {
  const { lang } = useLang();
  return (
    <Badge component="span" variant="light" radius="xl" className="cell-badge" data-cell={me.cell}>
      {cellLabel(me.region, lang)}
    </Badge>
  );
}

/** A plain link to the other cell's portal. Nothing is carried over. */
export function CellSwitch({ me }: { me: Me }) {
  const t = useT();
  const others = me.cells.filter((c) => !c.current && c.cell !== me.cell && /^https?:\/\/[^/]/.test(c.url));
  if (others.length === 0) return null;
  return (
    <span className="cell-switch">
      {others.map((c) => (
        <Anchor key={c.cell} href={c.url} size="sm">
          {t.frame.goToCell(c.region)}
        </Anchor>
      ))}
    </span>
  );
}

export function ContextBand({ me, context }: { me: Me; context: Context | null }) {
  const t = useT();
  const { lang } = useLang();
  return (
    <div className="context-band" aria-label={t.frame.workingContext}>
      {context ? (
        <>
          <span className="context-label">{context.label}</span> <BarrierBadge barrier={context.barrier} />{" "}
          <span className="context-cell">- {cellLabel(me.region, lang)}</span>
        </>
      ) : (
        <span>{t.frame.noContext}</span>
      )}
    </div>
  );
}

/** The first agent of a job role (policy/role_agents.yaml): the colour of the person's initials. */
const ROLE_AGENT: Record<string, string> = {
  "research-analyst": "research",
  "risk-analyst": "risk",
  "client-manager": "client",
  trader: "trading",
  "ops-analyst": "ops",
  "data-steward": "ops",
  "compliance-officer": "ops",
};

function initials(name: string): string {
  const parts = name.split(/[\s.]+/).filter(Boolean);
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

function Person({ me, onDone }: { me: Me; onDone?: () => void }) {
  const queryClient = useQueryClient();
  const { forgetAll } = useMemory();
  const navigate = useNavigate();
  const t = useT();
  const [error, setError] = useState<ApiError | null>(null);
  if (!me.user) return null;
  const name = me.user.display_name ?? me.user.username ?? me.user.sub;
  const colour = ROLE_AGENT[me.user.job_roles[0] ?? ""] ?? "blue";

  const onSignOut = async () => {
    setError(null);
    try {
      await signOut();
    } catch (e) {
      if (e instanceof ApiError && e.code !== "unauthenticated") {
        setError(e);
        return;
      }
    }
    onDone?.();
    forgetAll();
    dropSession(queryClient);
    navigate("/signin", { replace: true });
  };

  return (
    <div className="person">
      <Avatar color={colour} variant="light" radius="xl" size={34} aria-hidden="true">
        {initials(name)}
      </Avatar>
      <span className="person-text">
        <span className="person-name">{name}</span>
        {me.user.job_roles.length > 0 && <span className="person-roles">{me.user.job_roles.join(", ")}</span>}
      </span>
      <Button variant="default" size="xs" onClick={() => void onSignOut()}>
        {t.frame.signOut}
      </Button>
      {error && <RefusalPanel code={error.code} message={error.message} auditRef={error.auditRef} />}
    </div>
  );
}

function Menu({ me, vertical = false, onNavigate }: { me: Me; vertical?: boolean; onNavigate?: () => void }) {
  const t = useT();
  const entries: [string, string][] = [
    ["/ask", t.frame.menuAsk],
    ["/history", t.frame.menuHistory],
    ["/library", t.frame.menuLibrary],
    ["/help", t.frame.menuHelp],
  ];
  if (me.areas.steward) entries.push(["/steward", t.frame.menuSteward]);
  if (me.areas.oversight) entries.push(["/oversight", t.frame.menuOversight]);
  return (
    <nav className={vertical ? "menu menu-vertical" : "menu"} aria-label={t.frame.menu}>
      {entries.map(([to, title]) => (
        <NavLink key={to} to={to} className="menu-link" onClick={onNavigate}>
          {title}
        </NavLink>
      ))}
    </nav>
  );
}

/** Light or dark, kept in memory only; it starts as the system's. */
export function SchemeSwitch() {
  const { setColorScheme } = useMantineColorScheme();
  const dark = useComputedColorScheme("light") === "dark";
  const t = useT();
  const label = dark ? t.frame.useLight : t.frame.useDark;
  return (
    <Tooltip label={label} withArrow>
      <ActionIcon
        variant="default"
        size={34}
        radius="md"
        aria-label={label}
        className="scheme-switch"
        onClick={() => setColorScheme(dark ? "light" : "dark")}
      >
        {dark ? <IconSun size={18} /> : <IconMoon size={18} />}
      </ActionIcon>
    </Tooltip>
  );
}

/** EN / FR (web.md 4.4): the choice is kept in the browser and carried to the sign-in page. */
export function LangSwitch() {
  const { lang, setLang } = useLang();
  const t = useT();
  return (
    <SegmentedControl
      size="xs"
      radius="md"
      className="lang-switch"
      aria-label={t.lang.switchLabel}
      value={lang}
      onChange={(value) => setLang(value as Lang)}
      data={LANGS.map((l) => ({ value: l, label: <span lang={l} title={messages(l).lang[l]}>{l.toUpperCase()}</span> }))}
    />
  );
}

function ContextBar({ me }: { me: Me }) {
  const { context } = useChosenContext();
  const t = useT();
  return (
    <div className="context-bar">
      <Container size={1280} className="context-bar-inner">
        <Text span size="sm" c="dimmed">
          {t.frame.workingContext}
        </Text>
        <ContextBand me={me} context={context} />
        <Anchor component={Link} to="/contexts" size="sm" className="change-context">
          {t.frame.changeContext}
        </Anchor>
      </Container>
    </div>
  );
}

export function Frame({ me, children }: { me: Me; children: ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const signedIn = me.signed_in;
  const t = useT();
  return (
    <div className="frame">
      <header className="frame-header">
        <Container size={1280} className="frame-bar">
          {signedIn && (
            <Burger
              hiddenFrom="md"
              size="sm"
              opened={menuOpen}
              onClick={() => setMenuOpen((o) => !o)}
              aria-label={menuOpen ? t.frame.closeMenu : t.frame.openMenu}
            />
          )}
          <span className="product-mark">
            <LogoMark />
            <span className="product">{t.frame.product}</span>
          </span>
          <CellBadge me={me} />
          {signedIn && (
            <div className="menu-wide">
              <Menu me={me} />
            </div>
          )}
          <span className="frame-spacer" />
          <CellSwitch me={me} />
          <LangSwitch />
          <SchemeSwitch />
          {signedIn && (
            <div className="person-wide">
              <Person me={me} />
            </div>
          )}
        </Container>
        <p className="demo-banner">{t.frame.demoBanner}</p>
      </header>
      {signedIn && <ContextBar me={me} />}
      {signedIn && (
        <Drawer
          opened={menuOpen}
          onClose={() => setMenuOpen(false)}
          title={t.frame.menu}
          size="xs"
          hiddenFrom="md"
          closeButtonProps={{ "aria-label": t.frame.closeMenu }}
        >
          <Stack gap="lg">
            <Menu me={me} vertical onNavigate={() => setMenuOpen(false)} />
            <Group>
              <Person me={me} onDone={() => setMenuOpen(false)} />
            </Group>
          </Stack>
        </Drawer>
      )}
      <main className="frame-main">
        <Container size={1280}>{children}</Container>
      </main>
    </div>
  );
}
