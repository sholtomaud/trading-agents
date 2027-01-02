import './styles/global.css';
import { Router } from './core/router/router.ts';
import { floorSync, live, stream } from './app.ts';
import './components/app-header/app-header.ts';
import './components/glossary-tip/glossary-tip.ts';
import './components/assistant-panel/assistant-panel.ts';
import { navigated } from './services/page-context-dom.ts';

const router = Router.getInstance();
router.notFound = 'not-found-page';
router.registerRoute({ path: '/', component: 'fund-page' });
// The CEO page's old address: the Fund page took its place, and its detail is the full report.
router.registerRoute({ path: '/ceo', component: 'fund-page' });
router.registerRoute({ path: '/details', component: 'ceo-page' });
router.registerRoute({ path: '/ceo/treasury', component: 'treasury-page' });
router.registerRoute({ path: '/ceo/runway', component: 'runway-page' });
router.registerRoute({ path: '/ceo/directives', component: 'directives-page' });
router.registerRoute({ path: '/ceo/settings', component: 'settings-page' });
router.registerRoute({ path: '/markets', component: 'markets-page' });
router.registerRoute({ path: '/markets/:panel', component: 'market-window' });
router.registerRoute({ path: '/map', component: 'map-page' });
router.registerRoute({ path: '/floor', component: 'floor-page' });
router.registerRoute({ path: '/floors', component: 'floors-page' });
router.registerRoute({ path: '/floors/:id', component: 'floor-detail-page' });
router.registerRoute({ path: '/strategies', component: 'strategies-page' });
router.registerRoute({ path: '/strategies/candidates', component: 'candidates-page' });
router.registerRoute({ path: '/strategies/candidates/:id', component: 'candidate-page' });
router.registerRoute({ path: '/strategies/:id', component: 'strategy-page' });
router.registerRoute({ path: '/traders/:id', component: 'trader-page' });
router.registerRoute({ path: '/trainees', component: 'trainees-page' });
router.registerRoute({ path: '/trainees/:id', component: 'trainee-page' });
router.registerRoute({ path: '/simulations', component: 'simulations-page' });
router.registerRoute({ path: '/simulations/many/:study', component: 'study-page' });
router.registerRoute({ path: '/simulations/many/:study/:fund', component: 'sim-replay-page' });
router.registerRoute({ path: '/simulations/:batch', component: 'sim-batch-page' });
router.registerRoute({ path: '/simulations/:batch/:run', component: 'sim-replay-page' });
router.registerRoute({ path: '/trials', component: 'trials-page' });
router.registerRoute({ path: '/trials/:id', component: 'trial-page' });
router.registerRoute({ path: '/risk', component: 'risk-page' });
router.registerRoute({ path: '/events', component: 'events-page' });
// The definition bubble for every [data-glossary] element on any page.
document.body.append(document.createElement('glossary-tip'));
// The assistant side panel; the header's Ask button opens it.
document.body.append(document.createElement('assistant-panel'));
// Each page's context for an assistant (page-context-dom.ts): the route's base, then its data.
router.addEventListener('navigate', () => navigated(router.currentPath));
router.start();
stream.start();
live.start();
floorSync.start();
