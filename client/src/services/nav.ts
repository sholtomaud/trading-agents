/**
 * The main menu, top down through the fund (docs/ui-audit.md): the CEO's headline and its drill-down map, the fund, its
 * floors, the strategy pool, the lab that feeds it, then the seed trials and the event log. The
 * seed trials' own pages (their live floor and risk) sit under one tab, so they no longer read as
 * the fund's trading floor.
 */
export interface MenuItem {
  label: string;
  href: string;
  /** Shown on hover: what the tab holds, in a sentence. */
  title: string;
  /** Paths (besides href and anything under it) that belong to this tab. */
  also?: string[];
}

export const MENU: MenuItem[] = [
  { label: 'CEO', href: '/ceo', title: "The CEO's headline: five numbers, alerts and directives, each one a click from its detail" },
  { label: 'Map', href: '/map', title: 'The fund as a drill-down map: open a headline number to see what drives it' },
  { label: 'Home', href: '/', title: 'The fund: both floors side by side, the top strategies, the lab and the gate settings' },
  { label: 'Directional', href: '/floors/directional', title: 'Directional floor: its strategy pool, its trader agents and their capital' },
  { label: 'Market-neutral', href: '/floors/market_neutral', title: 'Market-neutral floor: its strategy pool, its trader agents and their capital' },
  { label: 'Strategies', href: '/strategies', title: 'The top 100 strategies on forward paper, every other strategy, and every lab candidate' },
  {
    label: 'Trainees',
    href: '/trainees',
    title: 'The lab: rooms of trainee agents searching for new strategies on real data, and simulations of the whole fund',
    also: ['/simulations'],
  },
  {
    label: 'Seed trials',
    href: '/trials',
    title: 'The three velez-agent candidates the fund started from: their cards, live positions and risk',
    also: ['/floor', '/risk'],
  },
  { label: 'Events', href: '/events', title: 'Everything the fund logged: marks, trades, graduations, rebalances, alerts and directives' },
];

export const SEED_TABS: { label: string; href: string }[] = [
  { label: 'Overview', href: '/trials' },
  { label: 'Live positions', href: '/floor' },
  { label: 'Risk', href: '/risk' },
];

function under(path: string, href: string): boolean {
  return href === '/' ? path === '/' : path === href || path.startsWith(href + '/');
}

function clean(path: string): string {
  return path.split('?')[0].split('#')[0] || '/';
}

/** The href of the menu tab a path belongs to, or null (a trader page, not found). */
export function currentTab(path: string): string | null {
  const p = clean(path);
  const hit = MENU.find((m) => under(p, m.href) || (m.also ?? []).some((a) => under(p, a)));
  return hit ? hit.href : null;
}

/** The seed trials' sub-tab a path belongs to, or null outside the seed trials. */
export function currentSeedTab(path: string): string | null {
  const p = clean(path);
  return SEED_TABS.find((t) => under(p, t.href))?.href ?? null;
}
