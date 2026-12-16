import './styles/global.css';
import { Router } from './core/router/router.ts';
import { stream } from './app.ts';
import './components/app-header/app-header.ts';

const router = Router.getInstance();
router.notFound = 'not-found-page';
router.registerRoute({ path: '/', component: 'home-page' });
// Placeholders until work package 6 adds the Trials, Risk and Events pages.
router.registerRoute({ path: '/trials', component: 'placeholder-page' });
router.registerRoute({ path: '/trials/:id', component: 'placeholder-page' });
router.registerRoute({ path: '/risk', component: 'placeholder-page' });
router.registerRoute({ path: '/events', component: 'placeholder-page' });
router.start();
stream.start();
