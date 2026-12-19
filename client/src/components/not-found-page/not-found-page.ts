import { BaseComponent } from '../../core/base-component.ts';
import template from './not-found-page.html?raw';
import style from './not-found-page.css?raw';

export class NotFoundPage extends BaseComponent {
  constructor() {
    super(template, style);
  }
}

customElements.define('not-found-page', NotFoundPage);
