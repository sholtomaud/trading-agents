/**
 * The main menu (docs/ui-audit.md): the fund, what trains it, the market around it, everything in detail and the
 * settings. The Fund page answers "how is it going"; the pages behind the answer sit together under Details, with
 * sub-tabs of their own. The seed trials' pages (their live floor and risk) sit under one of those.
 */
export interface MenuItem {
  label: string;
  href: string;
  /** Shown on hover: what the tab holds, in a sentence. */
  title: string;
  /** Other paths, and anything under them, that belong to this tab. */
  also?: string[];
}

export const MENU: MenuItem[] = [
  {
    label: 'Fund',
    href: '/',
    title: 'How the fund is going: what it is worth, what it spends, and each floor and agent',
    also: ['/ceo', '/floors', '/traders'],
  },
  {
    label: 'Training',
    href: '/trainees',
    title: 'The lab: agents searching for new strategies on real past prices, and simulations of the whole fund',
    also: ['/simulations'],
  },
  { label: 'Markets', href: '/markets', title: 'Top gainers and losers, sectors, regions and funds, each of which opens in its own window' },
  { label: 'Details', href: '/details', title: 'Every number behind the fund: the full report, strategies, the map, the seed trials and events' },
  { label: 'Settings', href: '/ceo/settings', title: 'Costs, your salary, risk limits, alerts, the assistant and the lab' },
];

export const DETAILS: MenuItem[] = [
  {
    label: 'Full report',
    href: '/details',
    title: 'Your money, tonight, the briefing, five numbers, alerts and directives, with the treasury and runway',
    also: ['/ceo/treasury', '/ceo/runway', '/ceo/directives'],
  },
  { label: 'Compare floors', href: '/floors', title: 'Both floors side by side, the top strategies, the lab and the gate settings' },
  { label: 'Strategies', href: '/strategies', title: 'The top 100 strategies on forward paper, every other strategy, and every lab candidate' },
  { label: 'Map', href: '/map', title: 'The fund as a drill-down map: open a headline number to see what drives it' },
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

function find(items: MenuItem[], p: string): string | null {
  return items.find((m) => under(p, m.href) || (m.also ?? []).some((a) => under(p, a)))?.href ?? null;
}

/** The Details sub-tab a path belongs to, or null outside Details. `/floors` compares them; `/floors/x` is the fund's. */
export function currentDetail(path: string): string | null {
  const p = clean(path);
  return p.startsWith('/floors/') ? null : find(DETAILS, p);
}

/** The href of the menu tab a path belongs to, or null (not found). */
export function currentTab(path: string): string | null {
  const p = clean(path);
  if (currentDetail(p)) return '/details';
  // Settings before Fund, which takes the rest of /ceo.
  return under(p, '/ceo/settings') ? '/ceo/settings' : find(MENU, p);
}

/** Whether the header shows the price tape and world clock: not on pages about the fund itself. */
export function showsMarketStrip(path: string): boolean {
  return !['/', '/trainees', '/ceo/settings'].includes(currentTab(path) ?? '');
}

/** The seed trials' sub-tab a path belongs to, or null outside the seed trials. */
export function currentSeedTab(path: string): string | null {
  const p = clean(path);
  return SEED_TABS.find((t) => under(p, t.href))?.href ?? null;
}
