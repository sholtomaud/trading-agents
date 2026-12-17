import './styles/global.css';
import { Router } from './core/router/router.ts';
import { floorSync, stream } from './app.ts';
import './components/app-header/app-header.ts';

const router = Router.getInstance();
router.notFound = 'not-found-page';
router.registerRoute({ path: '/', component: 'home-page' });
router.registerRoute({ path: '/floor', component: 'floor-page' });
router.registerRoute({ path: '/trainees', component: 'trainees-page' });
router.registerRoute({ path: '/trainees/:id', component: 'trainee-page' });
router.registerRoute({ path: '/trials', component: 'trials-page' });
router.registerRoute({ path: '/trials/:id', component: 'trial-page' });
router.registerRoute({ path: '/risk', component: 'risk-page' });
router.registerRoute({ path: '/events', component: 'events-page' });
router.start();
stream.start();
floorSync.start();
