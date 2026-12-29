/**
 * @fileoverview Shows, pairs and connects the host's Bluetooth devices through
 * BlueZ.
 */
import 'chrome://resources/ash/common/bluetooth/bluetooth_icons.html.js';
import 'chrome://resources/ash/common/cr_elements/cr_button/cr_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import 'chrome://resources/ash/common/cr_elements/cr_icon_button/cr_icon_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_input/cr_input.js';
import 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import 'chrome://resources/polymer/v3_0/iron-icon/iron-icon.js';
import '../os_settings_page/settings_card.js';
import '../settings_shared.css.js';

import type {CrDialogElement} from 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import type {CrToggleElement} from 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import type {DomRepeatEvent} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';
import {PolymerElement} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';

import {EmberConnections} from '../common/ember_connections.js';
import type {EmberDevice, EmberPrompt, EmberState} from '../common/ember_connections.js';

import {getTemplate} from './ember_bluetooth_page.html.js';

type BluetoothState = EmberState['bluetooth'];

// Prefixes of the icon names that BlueZ reports.
const ICONS: Array<[string, string]> = [
  ['audio', 'bluetooth:headset'],
  ['phone', 'bluetooth:phone'],
  ['computer', 'bluetooth:computer'],
  ['input-keyboard', 'bluetooth:keyboard'],
  ['input-mouse', 'bluetooth:mouse'],
  ['input-gaming', 'bluetooth:game-controller'],
  ['input-tablet', 'bluetooth:tablet'],
  ['camera', 'bluetooth:video-camera'],
];

export class EmberBluetoothPageElement extends PolymerElement {
  static get is() {
    return 'ember-bluetooth-page' as const;
  }

  static get template() {
    return getTemplate();
  }

  static get properties() {
    return {
      state_: {type: Object, value: null},
      paired_: {type: Array, value: () => []},
      found_: {type: Array, value: () => []},
      prompt_: {type: Object, value: null},
      toggling_: {type: Boolean, value: false},
      message_: {type: String, value: ''},
      code_: {type: String, value: ''},
      dialogError_: {type: String, value: ''},
    };
  }

  declare private state_: BluetoothState|null;
  declare private paired_: EmberDevice[];
  declare private found_: EmberDevice[];
  declare private prompt_: EmberPrompt|null;
  declare private toggling_: boolean;
  declare private message_: string;
  declare private code_: string;
  declare private dialogError_: string;
  private connections_ = EmberConnections.getInstance();
  private unsubscribe_: (() => void)|null = null;

  override connectedCallback() {
    super.connectedCallback();
    this.unsubscribe_ =
        this.connections_.subscribe(state => this.onState_(state));
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    this.unsubscribe_?.();
  }

  private onState_(state: EmberState) {
    if (JSON.stringify(state.bluetooth) !== JSON.stringify(this.state_)) {
      this.state_ = state.bluetooth;
      this.paired_ = state.bluetooth.devices.filter(d => d.paired);
      this.found_ = state.bluetooth.devices.filter(d => !d.paired);
    }
    if (state.prompt?.id !== this.prompt_?.id) {
      this.code_ = '';
      this.dialogError_ = '';
      this.prompt_ = state.prompt;
    }
  }

  private async request_(action: string, args: object) {
    this.message_ = '';
    this.message_ = await this.connections_.request(action, args);
  }

  private unavailable_(state: BluetoothState|null): string {
    return state ? 'No Bluetooth adapter was found.' : 'Checking\u2026';
  }

  private onOff_(on: boolean): string {
    return on ? 'On' : 'Off';
  }

  private icon_(item: EmberDevice): string {
    const match = ICONS.find(([prefix]) => item.icon.startsWith(prefix));
    return match ? match[1] : 'bluetooth:default';
  }

  private describe_(item: EmberDevice): string {
    switch (item.busy) {
      case 'pairing':
        return 'Pairing\u2026';
      case 'connecting':
        return 'Connecting\u2026';
      case 'disconnecting':
        return 'Disconnecting\u2026';
      default:
        break;
    }
    if (!item.connected) {
      return item.paired ? 'Not connected' : '';
    }
    return item.battery < 0 ? 'Connected' :
                              `Connected \u00b7 ${item.battery}% battery`;
  }

  private isBusy_(item: EmberDevice): boolean {
    return !!item.busy;
  }

  private connectLabel_(item: EmberDevice): string {
    return item.connected ? 'Disconnect' : 'Connect';
  }

  private async onPowerChange_(e: Event) {
    const toggle = e.target as CrToggleElement;
    this.toggling_ = true;
    await this.request_('bluetooth', {on: toggle.checked});
    this.toggling_ = false;
    if (this.message_) {
      toggle.checked = !!this.state_?.powered;
    }
  }

  private onPairClick_(e: DomRepeatEvent<EmberDevice>) {
    this.request_('pair', {device: e.model.item.id});
  }

  private onConnectClick_(e: DomRepeatEvent<EmberDevice>) {
    const {id, connected} = e.model.item;
    this.request_(connected ? 'disconnect' : 'connect', {device: id});
  }

  private onForgetClick_(e: DomRepeatEvent<EmberDevice>) {
    this.request_('forget_device', {device: e.model.item.id});
  }

  private instructions_(prompt: EmberPrompt): string {
    switch (prompt.kind) {
      case 'confirm':
        return 'Check that the device shows the same code.';
      case 'display':
        return 'Type this code on the device, then press Enter.';
      case 'authorize':
        return 'Allow this device to connect?';
      default:
        return 'Enter the code shown on the device or in its manual.';
    }
  }

  private needsCode_(prompt: EmberPrompt): boolean {
    return prompt.kind === 'pin' || prompt.kind === 'passkey';
  }

  private isDisplay_(prompt: EmberPrompt): boolean {
    return prompt.kind === 'display';
  }

  private async answer_(accept: boolean) {
    const prompt = this.prompt_;
    if (!prompt) {
      return;
    }
    const error = await this.connections_.request(
        'answer', {prompt: prompt.id, accept, code: this.code_.trim()});
    if (this.prompt_?.id === prompt.id) {
      this.dialogError_ = error;
    }
  }

  private onAcceptClick_() {
    this.answer_(true);
  }

  private onRejectClick_() {
    this.shadowRoot!.querySelector<CrDialogElement>('#dialog')!.cancel();
  }

  private onDialogClose_() {
    this.answer_(false);
  }
}

declare global {
  interface HTMLElementTagNameMap {
    [EmberBluetoothPageElement.is]: EmberBluetoothPageElement;
  }
}

customElements.define(EmberBluetoothPageElement.is, EmberBluetoothPageElement);
