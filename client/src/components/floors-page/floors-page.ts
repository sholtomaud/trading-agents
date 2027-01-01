import { BaseComponent } from '../../core/base-component.ts';
import '../fund-overview/fund-overview.ts';
import template from './floors-page.html?raw';

/** The floors compared (/floors, under Details): ranks, curves, top strategies, the lab and the gate settings. */
export class FloorsPage extends BaseComponent {
  constructor() {
    super(template, '');
  }
}

customElements.define('floors-page', FloorsPage);
