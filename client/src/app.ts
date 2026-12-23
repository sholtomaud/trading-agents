/**
 * The app's one store and stream connection. Components read the store; main.ts starts the
 * stream. WP4/WP6 pages import `store` from here.
 */
import type { MarketsMessage } from '../../contract/types.ts';
import { Api } from './services/api.ts';
import { FloorSync } from './services/floor-sync.ts';
import { createLiveStore, LiveClient } from './services/live-client.ts';
import { createAppStore, StreamClient, streamUrl } from './services/stream-client.ts';

export const store = createAppStore();
export const stream = new StreamClient({ url: streamUrl(document.baseURI), store });
/** Live prices and the fund marked to them, on their own socket (`/ws/live`). */
export const liveStore = createLiveStore();
export const live = new LiveClient({ url: `${streamUrl(document.baseURI)}/live`, store: liveStore });
/** The market leaderboards (`/ws/markets`). Connected only while a panel is on the page (market-panel). */
export const marketsStore = createLiveStore<MarketsMessage>();
export const markets = new LiveClient<MarketsMessage>({ url: `${streamUrl(document.baseURI)}/markets`, store: marketsStore });
/** Fetches GET /api/floor again when the stream says the floor changed (main.ts starts it). */
export const floorSync = new FloorSync({ store, fetchFloor: () => new Api(document.baseURI).floor() });
