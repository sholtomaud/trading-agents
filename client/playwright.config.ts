import fs from 'node:fs';
import path from 'node:path';
import { chromium, defineConfig, devices } from '@playwright/test';
import { EMPTY_URL, GOLDEN_URL, LAB_URL, LIVE_URL, SETTINGS_URL, SIMS_URL, STUDIES_URL } from './e2e/servers.ts';

// The built client served by the stub agent server (python -m trading_agents), as in production:
// one server on the golden fixtures, one with no run files so every trial is waiting, and one in
// store mode whose market a test moves forward (live.ini). That one starts from an empty store
// every run and is never reused, so the day it refreshes to is always new. The lab server
// (lab.ini) first runs the lab's rooms for six generations from fixtures in one process, with a
// fixed clock, so its Trainees pages are the same on every run.
// PYTHON picks the interpreter (default python3), e.g. PYTHON=../.venv/bin/python.
const python = process.env.PYTHON ?? 'python3';
const e2e = path.resolve(import.meta.dirname, 'e2e');

const server = (ini: string, url: string, build = false) => ({
  command: `${build ? 'npm --prefix ../client run build && ' : ''}${python} -m trading_agents --config ${path.join(e2e, ini)}`,
  cwd: '../server',
  url: `${url}/api/health`,
  reuseExistingServer: !process.env.CI,
  timeout: 120_000,
  stdout: 'ignore' as const,
  stderr: 'pipe' as const,
});

// Playwright expects the exact Chromium build it pins. Where that build is not installed and
// cannot be downloaded (a sandbox with browsers for another Playwright release), fall back to
// the newest Chromium in the browsers directory. CI installs the pinned build.
function fallbackChromium(): string | undefined {
  const expected = chromium.executablePath();
  if (fs.existsSync(expected)) return undefined;
  const parts = expected.split(path.sep);
  const at = parts.findIndex((p) => /^chromium-\d+$/.test(p));
  if (at === -1) return undefined;
  const dir = parts.slice(0, at).join(path.sep);
  if (!fs.existsSync(dir)) return undefined;
  return fs
    .readdirSync(dir)
    .filter((n) => /^chromium-\d+$/.test(n))
    .sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1]))
    .map((n) => path.join(dir, n, ...parts.slice(at + 1)))
    .find((f) => fs.existsSync(f));
}
const executablePath = fallbackChromium();

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  expect: {
    toHaveScreenshot: { animations: 'disabled', caret: 'hide', maxDiffPixelRatio: 0.01 },
  },
  use: {
    ...devices['Desktop Chrome'],
    baseURL: GOLDEN_URL,
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
    timezoneId: 'UTC',
    locale: 'en-US',
    colorScheme: 'dark',
    reducedMotion: 'reduce',
    trace: 'retain-on-failure',
    launchOptions: executablePath ? { executablePath } : {},
  },
  projects: [{ name: 'chromium' }],
  webServer: [
    server('golden.ini', GOLDEN_URL, true),
    server('empty.ini', EMPTY_URL),
    {
      ...server('live.ini', LIVE_URL),
      command: `rm -rf ../var/e2e-live && ${python} -m trading_agents --config ${path.join(e2e, 'live.ini')}`,
      reuseExistingServer: false,
    },
    {
      ...server('settings.ini', SETTINGS_URL),
      command: `rm -rf ../var/e2e-settings && ${python} -m trading_agents --config ${path.join(e2e, 'settings.ini')}`,
      reuseExistingServer: false,
    },
    {
      ...server('sims.ini', SIMS_URL),
      command: `rm -rf ../var/e2e-sims && ${python} -m trading_agents --config ${path.join(e2e, 'sims.ini')}`,
      reuseExistingServer: false,
    },
    {
      ...server('studies.ini', STUDIES_URL),
      command: `rm -rf ../var/e2e-studies && ${python} -m trading_agents --config ${path.join(e2e, 'studies.ini')}`,
      reuseExistingServer: false,
    },
    {
      ...server('lab.ini', LAB_URL),
      command:
        `${python} -m trading_agents.lab --config ${path.join(e2e, 'lab.ini')} --generations 6 --queue-next --reset ` +
        `--now 2026-12-16T08:00:00Z && ${python} -m trading_agents --config ${path.join(e2e, 'lab.ini')}`,
    },
  ],
});
