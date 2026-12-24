// The few line icons of the portal, drawn here (the paths of the approved mock-ups): no icon
// font and no icon file is fetched. Every icon is decoration (aria-hidden); a control that shows
// only an icon carries its own label.

import type { AgentId } from "./palette";

interface IconProps {
  size?: number;
  stroke?: number;
  className?: string;
}

function Icon({ d, size = 20, stroke = 2, className }: IconProps & { d: string }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={stroke}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={d} />
    </svg>
  );
}

const make = (d: string) => (props: IconProps) => <Icon d={d} {...props} />;

export const AGENT_ICON_PATHS: Record<AgentId, string> = {
  automatic: "M12 3v4 M12 17v4 M3 12h4 M17 12h4 M6 6l2.5 2.5 M15.5 15.5L18 18 M6 18l2.5-2.5 M15.5 8.5L18 6",
  risk: "M3 17l5-5 4 4 8-8 M14 8h6v6",
  research: "M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14 M21 21l-5-5",
  client: "M12 4a4 4 0 1 0 0 8a4 4 0 1 0 0-8 M4 21c0-4 3.6-7 8-7s8 3 8 7",
  trading: "M4 8h13l-3-3 M20 16H7l3 3",
  ops: "M4 6h16 M4 12h16 M4 18h16 M8 4v4 M16 10v4 M10 16v4",
};

export function AgentIcon({ agent, ...props }: IconProps & { agent: AgentId }) {
  return <Icon d={AGENT_ICON_PATHS[agent]} {...props} />;
}

export const IconPeople = make("M9 5a3 3 0 1 0 0 6a3 3 0 1 0 0-6 M17 6.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5 M3 19c0-3 2.7-5 6-5s6 2 6 5 M15 14.5c2.8 0 5 1.6 5 4.5");
export const IconReceipt = make("M6 3h12v18l-3-2-3 2-3-2-3 2z M9 8h6 M9 12h6");
export const IconShieldCheck = make("M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z M9 12l2 2 4-4");
export const IconGlobe = make("M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18 M3 12h18 M12 3c3 3.5 3 14.5 0 18 M12 3c-3 3.5-3 14.5 0 18");
export const IconLock = make("M7 11h10a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2z M8 11V8a4 4 0 0 1 8 0v3");
export const IconCloud = make("M7 18a4 4 0 0 1-.6-7.95A6 6 0 0 1 18 9a4.5 4.5 0 0 1-.5 9z");
export const IconBlock = make("M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18 M5.6 5.6l12.8 12.8");
export const IconAlert = make("M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18 M12 8v5 M12 16.5v.5");
export const IconChat = make("M4 5h16v11H9l-5 4z");
export const IconSun = make("M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8 M12 2v2 M12 20v2 M4.9 4.9l1.4 1.4 M17.7 17.7l1.4 1.4 M2 12h2 M20 12h2 M4.9 19.1l1.4-1.4 M17.7 6.3l1.4-1.4");
export const IconMoon = make("M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z");
export const IconCopy = make("M9 9h10v12H9z M5 15V3h10");
export const IconCheck = make("M5 12l5 5 9-10");
export const IconClock = make("M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18 M12 7v5l3 2");
export const IconPin = make("M9 4h6l-1 6 4 3H6l4-3z M12 13v7");
export const IconBook = make("M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z M4 19V5 M8 7h7");
export const IconFacts = make("M4 6h16 M4 12h16 M4 18h10");

/** The product's mark: three linked points on the action blue. */
export function LogoMark({ size = 28, inverted = false }: { size?: number; inverted?: boolean }) {
  const tile = inverted ? "#ffffff" : "#1971c2";
  const ink = inverted ? "#1971c2" : "#ffffff";
  return (
    <svg width={size} height={size} viewBox="0 0 30 30" aria-hidden="true" focusable="false">
      <rect width="30" height="30" rx="8" fill={tile} />
      <circle cx="9" cy="10" r="3" fill={ink} />
      <circle cx="21" cy="10" r="3" fill={ink} />
      <circle cx="15" cy="21" r="3" fill={ink} />
      <path d="M9 10 L21 10 L15 21 Z" fill="none" stroke={ink} strokeWidth="1.6" />
    </svg>
  );
}
