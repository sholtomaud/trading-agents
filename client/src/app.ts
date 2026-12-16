/**
 * The app's one store and stream connection. Components read the store; main.ts starts the
 * stream. WP4/WP6 pages import `store` from here.
 */
import { createAppStore, StreamClient, streamUrl } from './services/stream-client.ts';

export const store = createAppStore();
export const stream = new StreamClient({ url: streamUrl(document.baseURI), store });
