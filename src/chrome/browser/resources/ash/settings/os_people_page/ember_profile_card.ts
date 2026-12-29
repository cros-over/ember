/**
 * @fileoverview Edits the local Ember profile. The session's Linux helper
 * stores it and reports the outcome of each request.
 */
import 'chrome://resources/ash/common/cr_elements/cr_button/cr_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_input/cr_input.js';
import '../os_settings_page/settings_card.js';
import '../settings_shared.css.js';

import type {CrInputElement} from 'chrome://resources/ash/common/cr_elements/cr_input/cr_input.js';
import {sendWithPromise} from 'chrome://resources/js/cr.js';
import type {DomRepeatEvent} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';
import {PolymerElement} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';

import {getTemplate} from './ember_profile_card.html.js';

interface Avatar {
  index: number;
  label: string;
}

interface EmberProfile {
  name: string;
  login: string;
  avatar: number;
  avatars: Avatar[];
  login_picture: boolean;
  profile_result?: {id: string, error: string};
}

const POLL_MS = 200;
const TIMEOUT_MS = 20000;

export class EmberProfileCardElement extends PolymerElement {
  static get is() {
    return 'ember-profile-card' as const;
  }

  static get template() {
    return getTemplate();
  }

  static get properties() {
    return {
      profile_: {type: Object, value: null},
      saving_: {type: Boolean, value: false},
      message_: {type: String, value: ''},
      error_: {type: Boolean, value: false},
    };
  }

  declare private profile_: EmberProfile|null;
  declare private saving_: boolean;
  declare private message_: string;
  declare private error_: boolean;
  private pending_: Promise<void> = Promise.resolve();

  override async connectedCallback() {
    super.connectedCallback();
    this.profile_ = await this.load_();
    if (!this.profile_) {
      this.show_('Your profile is unavailable. Sign in to Ember again.', true);
    }
  }

  private load_(): Promise<EmberProfile|null> {
    return sendWithPromise('getEmberProfile');
  }

  private show_(message: string, error: boolean) {
    this.message_ = message;
    this.error_ = error;
  }

  private isSelected_(index: number, selected: number): string {
    return String(index === selected);
  }

  private onNameChange_(e: Event) {
    const input = e.target as CrInputElement;
    const name = input.value.trim();
    if (!name) {
      input.value = this.profile_!.name;
      this.show_('Enter a display name.', true);
      return;
    }
    this.queue_({name}, false, 'Profile saved');
  }

  private onPictureClick_(e: DomRepeatEvent<Avatar>) {
    this.queue_({avatar: e.model.item.index}, false, 'Profile saved');
  }

  private onLoginPictureClick_() {
    this.queue_({}, true, 'Login screen picture updated');
  }

  private queue_(
      change: Partial<EmberProfile>, login: boolean, success: string) {
    this.pending_ =
        this.pending_.then(() => this.save_(change, login, success));
  }

  private async save_(
      change: Partial<EmberProfile>, login: boolean, success: string) {
    const {name, avatar} = {...this.profile_!, ...change};
    this.saving_ = true;
    this.show_('Saving\u2026', false);
    const id = String(Date.now());
    chrome.send('setEmberProfile', [id, name, avatar, login]);
    const deadline = Date.now() + TIMEOUT_MS;
    let error = 'Ember did not respond. Your profile was not confirmed.';
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, POLL_MS));
      const profile = await this.load_();
      if (profile?.profile_result?.id === id) {
        this.profile_ = profile;
        error = profile.profile_result.error;
        break;
      }
    }
    this.saving_ = false;
    this.show_(error || success, !!error);
  }
}

declare global {
  interface HTMLElementTagNameMap {
    [EmberProfileCardElement.is]: EmberProfileCardElement;
  }
}

customElements.define(EmberProfileCardElement.is, EmberProfileCardElement);
