/**
 * @fileoverview Shows and changes the host's networks through NetworkManager.
 */
import 'chrome://resources/ash/common/cr_elements/cr_button/cr_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import 'chrome://resources/ash/common/cr_elements/cr_icon_button/cr_icon_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_input/cr_input.js';
import 'chrome://resources/ash/common/cr_elements/cr_link_row/cr_link_row.js';
import 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import 'chrome://resources/ash/common/cr_elements/md_select.css.js';
import 'chrome://resources/polymer/v3_0/iron-icon/iron-icon.js';
import '../os_settings_page/settings_card.js';
import '../settings_shared.css.js';

import type {CrDialogElement} from 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import type {CrToggleElement} from 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import type {DomRepeatEvent} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';
import {PolymerElement} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';

import {EmberConnections} from '../common/ember_connections.js';
import type {EmberNetwork, EmberState, EmberWired} from '../common/ember_connections.js';

import {getTemplate} from './ember_network_page.html.js';

type NetworkState = EmberState['network'];

const PASSWORD_ERROR = 'password:';

export class EmberNetworkPageElement extends PolymerElement {
  static get is() {
    return 'ember-network-page' as const;
  }

  static get template() {
    return getTemplate();
  }

  static get properties() {
    return {
      state_: {type: Object, value: null},
      toggling_: {type: Boolean, value: false},
      message_: {type: String, value: ''},
      // The network being joined, or an empty object for one entered by name.
      dialog_: {type: Object, value: null},
      ssid_: String,
      security_: String,
      password_: String,
      joining_: {type: Boolean, value: false},
      dialogError_: {type: String, value: ''},
    };
  }

  declare private state_: NetworkState|null;
  declare private toggling_: boolean;
  declare private message_: string;
  declare private dialog_: Partial<EmberNetwork>|null;
  declare private ssid_: string;
  declare private security_: string;
  declare private password_: string;
  declare private joining_: boolean;
  declare private dialogError_: string;
  private connections_ = EmberConnections.getInstance();
  private unsubscribe_: (() => void)|null = null;

  override connectedCallback() {
    super.connectedCallback();
    this.unsubscribe_ = this.connections_.subscribe(state => {
      if (JSON.stringify(state.network) !== JSON.stringify(this.state_)) {
        this.state_ = state.network;
      }
    });
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    this.unsubscribe_?.();
  }

  private async request_(action: string, args: object) {
    this.message_ = '';
    this.message_ = await this.connections_.request(action, args);
  }

  private unavailable_(state: NetworkState|null): string {
    return state ? 'NetworkManager is not running on this computer.' :
                   'Checking\u2026';
  }

  private noAdapter_(state: NetworkState|null): boolean {
    return !!state && state.available && state.wifi === null;
  }

  private hasAdapter_(state: NetworkState|null): boolean {
    return !!state && state.wifi !== null;
  }

  private onOff_(on: boolean): string {
    return on ? 'On' : 'Off';
  }

  private isConnected_(item: EmberNetwork): boolean {
    return item.state === 'connected';
  }

  private describe_(item: EmberNetwork): string {
    if (item.state === 'connected') {
      return ['Connected', item.address].filter(Boolean).join(' \u00b7 ');
    }
    if (item.state === 'connecting') {
      return 'Connecting\u2026';
    }
    if (item.known) {
      return 'Saved';
    }
    switch (item.security) {
      case 'none':
        return 'Not secure';
      case 'owe':
        return 'Encrypted, no password';
      case 'psk':
      case 'sae':
        return 'Password required';
      default:
        return 'Set up in Advanced connections';
    }
  }

  private canJoin_(item: EmberNetwork): boolean {
    return !item.state &&
        (item.known || !['enterprise', 'wep'].includes(item.security));
  }

  private leaveLabel_(item: EmberNetwork): string {
    return item.state === 'connecting' ? 'Cancel' : 'Disconnect';
  }

  private describeWired_(item: EmberWired): string {
    if (item.state === 'connected') {
      return ['Connected', item.address].filter(Boolean).join(' \u00b7 ');
    }
    if (item.state === 'connecting') {
      return 'Connecting\u2026';
    }
    return item.plugged ? 'Not connected' : 'Cable unplugged';
  }

  private wiredLabel_(item: EmberWired): string {
    return item.state ? 'Disconnect' : 'Connect';
  }

  private async onWifiChange_(e: Event) {
    const toggle = e.target as CrToggleElement;
    this.toggling_ = true;
    await this.request_('wifi', {on: toggle.checked});
    this.toggling_ = false;
    if (this.message_) {
      toggle.checked = !!this.state_?.wifi;
    }
  }

  private async onJoinClick_(e: DomRepeatEvent<EmberNetwork>) {
    const item = e.model.item;
    if (!item.known && ['psk', 'sae'].includes(item.security)) {
      this.openDialog_(item, '');
      return;
    }
    this.message_ = '';
    const error =
        await this.connections_.request('join', {network: item.id});
    if (error.startsWith(PASSWORD_ERROR)) {
      this.openDialog_(item, error.slice(PASSWORD_ERROR.length));
    } else {
      this.message_ = error;
    }
  }

  private onLeaveClick_(e: DomRepeatEvent<EmberNetwork>) {
    this.request_('leave', {network: e.model.item.id});
  }

  private onForgetClick_(e: DomRepeatEvent<EmberNetwork>) {
    this.request_('forget_network', {network: e.model.item.id});
  }

  private onWiredClick_(e: DomRepeatEvent<EmberWired>) {
    const {id, state} = e.model.item;
    this.request_(state ? 'leave' : 'plug', {device: id});
  }

  private onAdvancedClick_() {
    chrome.send('openEmberNetworkEditor');
  }

  private onJoinOtherClick_() {
    this.openDialog_({}, '');
  }

  private openDialog_(network: Partial<EmberNetwork>, error: string) {
    this.message_ = '';
    this.ssid_ = '';
    this.password_ = '';
    this.security_ = network.security || 'psk';
    this.dialogError_ = error;
    this.dialog_ = network;
  }

  private dialogTitle_(network: Partial<EmberNetwork>): string {
    return network.name ? `Join ${network.name}` : 'Join other network';
  }

  private needsPassword_(_network: object, security: string): boolean {
    return security === 'psk' || security === 'sae';
  }

  private joinLabel_(joining: boolean): string {
    return joining ? 'Connecting\u2026' : 'Connect';
  }

  private onPasswordKeydown_(e: KeyboardEvent) {
    if (e.key === 'Enter') {
      e.stopPropagation();
      this.onDialogJoinClick_();
    }
  }

  private async onDialogJoinClick_() {
    const dialog = this.dialog_;
    if (!dialog || this.joining_) {
      return;
    }
    this.joining_ = true;
    this.dialogError_ = '';
    const password =
        this.needsPassword_(dialog, this.security_) ? this.password_ : '';
    const target = dialog.id ? {network: dialog.id} :
                               {name: this.ssid_, security: this.security_};
    const error =
        await this.connections_.request('join', {...target, password});
    this.joining_ = false;
    if (this.dialog_ !== dialog) {
      return;
    }
    if (error) {
      this.dialogError_ = error.replace(PASSWORD_ERROR, '');
    } else {
      this.shadowRoot!.querySelector<CrDialogElement>('#dialog')!.close();
    }
  }

  private onCancelClick_() {
    this.shadowRoot!.querySelector<CrDialogElement>('#dialog')!.cancel();
  }

  private onDialogClose_() {
    this.dialog_ = null;
    this.password_ = '';
    if (this.joining_) {
      this.connections_.request('cancel_join');
    }
  }
}

declare global {
  interface HTMLElementTagNameMap {
    [EmberNetworkPageElement.is]: EmberNetworkPageElement;
  }
}

customElements.define(EmberNetworkPageElement.is, EmberNetworkPageElement);
