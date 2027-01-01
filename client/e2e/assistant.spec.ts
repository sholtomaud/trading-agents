import { test, expect, type Page, type Route } from '@playwright/test';
import type { AssistantReply, AssistantRequest, AssistantStatus, Directive } from '../../contract/types.ts';
import { open } from './page-helpers.ts';

// The assistant side panel (docs/ceo-plan.md, work package 23). On the e2e servers the assistant is
// off (no API key), so the panel only says why; the enabled tests answer /api/assistant here. The
// clock is frozen by open(); the ticker and clock are masked in the screenshot.

const panel = (page: Page) => page.getByRole('complementary', { name: 'Assistant' });
const askButton = (page: Page) => page.locator('app-header').getByRole('button', { name: 'Ask' });

const STATUS: AssistantStatus = {
  enabled: true,
  reason: null,
  model: 'claude-test-model',
  budget_monthly_usd: 20,
  spent_30d_usd: 1.5,
  within_budget: true,
};

const usage = { input_tokens: 1200, output_tokens: 340, cache_read_tokens: 0, cost_usd: 0.0123 };

const reply = (over: Partial<AssistantReply>): AssistantReply => ({
  text: 'The fund is **solvent**.\n\n- Runway is long\n- Costs are covered',
  tool_calls: [
    { name: 'get_headline', summary: 'the CEO headline', ok: true },
    { name: 'get_treasury', summary: 'costs and income', ok: true },
  ],
  proposals: [],
  usage,
  model: 'claude-test-model',
  stop: 'answered',
  ...over,
});

/** Answers GET and POST /api/assistant; returns the POST bodies. */
async function mockAssistant(page: Page, replies: AssistantReply[]) {
  const asked: AssistantRequest[] = [];
  await page.route('**/api/assistant', async (route: Route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: STATUS });
    asked.push(route.request().postDataJSON() as AssistantRequest);
    return route.fulfill({ json: replies[Math.min(asked.length - 1, replies.length - 1)] });
  });
  return asked;
}

test.beforeEach(async ({ page }) => {
  // Each test starts with an empty conversation; a reload within the test keeps it.
  await page.addInitScript(() => {
    if (sessionStorage.getItem('e2e-started')) return;
    sessionStorage.setItem('e2e-started', '1');
    sessionStorage.removeItem('assistant-conversation');
  });
});

test.describe('panel', () => {
  test('closed by default; Ask opens it, the close button and Escape close it', async ({ page }) => {
    await open(page, '/details');
    const ask = askButton(page);
    await expect(ask).toHaveAttribute('aria-expanded', 'false');
    await expect(panel(page)).toBeHidden();

    await ask.click();
    await expect(panel(page)).toBeVisible();
    await expect(ask).toHaveAttribute('aria-expanded', 'true');

    await page.keyboard.press('Escape');
    await expect(panel(page)).toBeHidden();
    await expect(ask).toHaveAttribute('aria-expanded', 'false');
    await expect(ask).toBeFocused();

    await ask.click();
    await panel(page).getByRole('button', { name: 'Close the assistant' }).click();
    await expect(panel(page)).toBeHidden();
  });

  test('on the e2e server the assistant is off and the panel says why, and nothing else', async ({ page }) => {
    await open(page, '/');
    await askButton(page).click();
    const reason = page.getByTestId('assistant-reason');
    await expect(reason).toBeVisible();
    expect((await reason.innerText()).trim().length).toBeGreaterThan(0);
    await expect(panel(page).getByRole('textbox')).toBeHidden();
    await expect(panel(page).getByRole('button', { name: 'Send' })).toBeHidden();
  });

  test('a 503 is shown as off with its reason', async ({ page }) => {
    await page.route('**/api/assistant', (route) => route.fulfill({ status: 503, json: { detail: 'the assistant is not running' } }));
    await open(page, '/');
    await askButton(page).click();
    await expect(page.getByTestId('assistant-reason')).toHaveText('The assistant is not running on this server.');
  });
});

test.describe('enabled (mocked)', () => {
  test('shows the model and the budget', async ({ page }) => {
    await mockAssistant(page, [reply({})]);
    await open(page, '/details');
    await askButton(page).click();
    await expect(page.getByTestId('assistant-model')).toHaveText('claude-test-model');
    await expect(page.getByTestId('assistant-budget')).toHaveText('$1.50 spent of $20.00 a month (last 30 days)');
    await expect(panel(page).getByRole('button', { name: 'What does this page tell me?' })).toBeVisible();
  });

  test('"What does this page tell me?" sends the page context; the answer shows its tool calls and cost', async ({ page }) => {
    const asked = await mockAssistant(page, [reply({})]);
    await open(page, '/ceo/treasury');
    await askButton(page).click();
    await panel(page).getByRole('button', { name: 'What does this page tell me?' }).click();

    const log = panel(page).getByRole('list', { name: 'Conversation' });
    await expect(log.locator('li.assistant strong')).toHaveText('solvent');
    await expect(log.locator('li.assistant ul li')).toHaveText(['Runway is long', 'Costs are covered']);
    await expect(page.getByTestId('tool-calls')).toHaveText('Looked up: headline, treasury');
    await expect(page.getByTestId('reply-cost')).toHaveText('$0.0123 · 1,200 in / 340 out tokens');
    await expect(page.getByTestId('stop-marker')).toHaveCount(0);

    expect(asked).toHaveLength(1);
    expect(asked[0].question).toBe('What does this page tell me?');
    expect(asked[0].page?.path).toBe('/ceo/treasury');
    expect(asked[0].page?.title).toBe('Treasury');
    expect(asked[0].history).toEqual([]);
  });

  test('a typed question carries the history and the context of the page now shown', async ({ page }) => {
    const asked = await mockAssistant(page, [reply({ text: 'First.' }), reply({ text: 'Second.' })]);
    await open(page, '/details');
    await askButton(page).click();
    const box = panel(page).getByRole('textbox', { name: 'Your question' });
    await box.fill('How is the fund?');
    await panel(page).getByRole('button', { name: 'Send' }).click();
    await expect(panel(page).getByText('First.')).toBeVisible();

    await page.getByRole('navigation').getByRole('link', { name: 'Strategies' }).click();
    await expect(page.locator('strategies-page')).toBeVisible();
    await box.fill('And the strategies?');
    await box.press('Enter');
    await expect(panel(page).getByText('Second.')).toBeVisible();

    expect(asked[1].page?.path).toBe('/strategies');
    expect(asked[1].history).toEqual([
      { role: 'user', text: 'How is the fund?' },
      { role: 'assistant', text: 'First.' },
    ]);
  });

  test('a refused reply is marked', async ({ page }) => {
    await mockAssistant(page, [reply({ text: 'I cannot help with that.', stop: 'refused', tool_calls: [] })]);
    await open(page, '/details');
    await askButton(page).click();
    await panel(page).getByRole('textbox', { name: 'Your question' }).fill('Something odd');
    await panel(page).getByRole('button', { name: 'Send' }).click();
    await expect(page.getByTestId('stop-marker')).toHaveText('The assistant declined to answer this.');
    await expect(page.getByTestId('tool-calls')).toHaveCount(0);
  });

  test('a proposal is issued only on click, and shows the new directive', async ({ page }) => {
    const proposal = {
      directive: { type: 'solvency' as const, scope_kind: 'fund' as const, scope_id: null, params: { months: 6 }, reason: 'Keep paying the bills', expires_at: null },
      explanation: 'Runway is under a year, so keep six months of costs liquid.',
    };
    await mockAssistant(page, [reply({ text: 'I suggest a solvency reserve.', proposals: [proposal] })]);
    const issued: unknown[] = [];
    await page.route('**/api/directives', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      issued.push(route.request().postDataJSON());
      const d: Directive = { ...proposal.directive, id: 42, issued_at: '2026-12-16T09:30:00Z', revoked_at: null, active: true, enforced: true, summary: 'Keep 6 months of costs liquid' };
      return route.fulfill({ status: 201, json: d });
    });
    await open(page, '/details');
    await askButton(page).click();
    await panel(page).getByRole('textbox', { name: 'Your question' }).fill('What should I do?');
    await panel(page).getByRole('button', { name: 'Send' }).click();

    const card = panel(page).getByRole('region', { name: 'Proposed directive: Solvency' });
    await expect(card).toContainText('The whole fund');
    await expect(card).toContainText('months: 6');
    await expect(card).toContainText('Keep paying the bills');
    await expect(card).toContainText('Runway is under a year');
    expect(issued).toHaveLength(0);

    await card.getByRole('button', { name: 'Issue directive' }).click();
    await expect(card.getByTestId('proposal-result')).toHaveText('Issued directive #42: Keep 6 months of costs liquid');
    expect(issued).toEqual([proposal.directive]);
    await expect(card.getByRole('button', { name: 'Issue directive' })).toHaveCount(0);
  });

  test('a refused proposal shows the 422 reason; Dismiss issues nothing', async ({ page }) => {
    const p = (reason: string) => ({
      directive: { type: 'note' as const, scope_kind: 'fund' as const, scope_id: null, params: {}, reason, expires_at: null },
      explanation: 'x',
    });
    await mockAssistant(page, [reply({ text: 'Two ideas.', proposals: [p('one'), p('two')] })]);
    let posts = 0;
    await page.route('**/api/directives', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      posts += 1;
      return route.fulfill({ status: 422, json: { detail: 'a note needs a text' } });
    });
    await open(page, '/details');
    await askButton(page).click();
    await panel(page).getByRole('textbox', { name: 'Your question' }).fill('Ideas?');
    await panel(page).getByRole('button', { name: 'Send' }).click();

    const cards = panel(page).getByRole('region', { name: 'Proposed directive: Note' });
    await expect(cards).toHaveCount(2);
    await cards.nth(0).getByRole('button', { name: 'Issue directive' }).click();
    await expect(cards.nth(0).getByTestId('proposal-result')).toHaveText('Not issued. The server refused it: a note needs a text');
    await cards.nth(1).getByRole('button', { name: 'Dismiss' }).click();
    await expect(cards.nth(1).getByTestId('proposal-result')).toHaveText('Dismissed. Nothing was issued.');
    expect(posts).toBe(1);
  });

  test('the conversation survives a reload in the same tab', async ({ page }) => {
    await mockAssistant(page, [reply({ text: 'Kept.' })]);
    await open(page, '/details');
    await askButton(page).click();
    await panel(page).getByRole('textbox', { name: 'Your question' }).fill('Remember me');
    await panel(page).getByRole('button', { name: 'Send' }).click();
    await expect(panel(page).getByText('Kept.')).toBeVisible();
    await page.reload();
    await askButton(page).click();
    await expect(panel(page).getByText('Remember me')).toBeVisible();
    await expect(panel(page).getByText('Kept.')).toBeVisible();
  });
});
