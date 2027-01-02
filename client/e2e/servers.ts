/** The servers playwright.config.ts starts (see golden.ini, empty.ini and live.ini). */
export const GOLDEN_URL = 'http://127.0.0.1:8781';
export const EMPTY_URL = 'http://127.0.0.1:8782';
/** Store mode on the recorded market cut off at 2026-12-14, with the test-only market control. */
export const LIVE_URL = 'http://127.0.0.1:8783';
/** The lab's Trainees pages: a lab run from fixtures before the server starts (lab.ini), not training. */
export const LAB_URL = 'http://127.0.0.1:8784';
/** The golden fixtures with data of its own, for the tests that save settings (settings.ini). */
export const SETTINGS_URL = 'http://127.0.0.1:8785';
/** Simulated funds on the recorded test prices, with costs entered (sims.ini). */
export const SIMS_URL = 'http://127.0.0.1:8786';
/** Agents trained once, then simulated funds, on the recorded test prices (studies.ini). */
export const STUDIES_URL = 'http://127.0.0.1:8787';
