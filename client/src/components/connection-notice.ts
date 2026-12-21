import type { AppState } from '../services/stream-client.ts';

const PLUG = `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0V8zM12 17v5M3 3l18 18"/></svg>`;

/**
 * The banner above a stream-fed page: server offline (nothing received yet), offline with the last
 * data still shown, connecting, or nothing. Styled by .offline, .stale and .connecting in the page.
 */
export function connectionNotice(s: AppState): string {
  const loaded = s.serverId !== null;
  if (s.connection === 'offline' && !loaded) {
    const retry = s.retryInMs === null ? '' : ` Retrying in ${Math.round(s.retryInMs / 1000)} s.`;
    return `<div class="offline" role="alert">${PLUG}<div><strong>Server offline</strong>
        <p>The agent server can't be reached, so there is nothing to show yet.${retry}</p></div></div>`;
  }
  if (s.connection === 'offline') {
    return `<div class="stale" role="status">Offline. Showing the last data received; reconnecting.</div>`;
  }
  if (!loaded) return `<div class="connecting">Connecting to the agent server…</div>`;
  return '';
}
