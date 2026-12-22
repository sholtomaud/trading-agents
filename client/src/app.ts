/**
 * The app's one store and stream connection. Components read the store; main.ts starts the
 * stream. WP4/WP6 pages import `store` from here.
 */
import { Api } from './services/api.ts';
import { FloorSync } from './services/floor-sync.ts';
import { createAppStore, StreamClient, streamUrl } from './services/stream-client.ts';

export const store = createAppStore();
export const stream = new StreamClient({ url: streamUrl(document.baseURI), store });
/** Fetches GET /api/floor again when the stream says the floor changed (main.ts starts it). */
export const floorSync = new FloorSync({ store, fetchFloor: () => new Api(document.baseURI).floor() });
