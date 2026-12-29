/**
 * @fileoverview Shows and changes the host's sound, displays, pointers and
 * keyboard through the session's Linux helper.
 */
import 'chrome://resources/ash/common/cr_elements/cr_button/cr_button.js';
import 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import 'chrome://resources/ash/common/cr_elements/cr_link_row/cr_link_row.js';
import 'chrome://resources/ash/common/cr_elements/cr_slider/cr_slider.js';
import 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import 'chrome://resources/ash/common/cr_elements/md_select.css.js';
import '../os_settings_page/settings_card.js';
import '../settings_shared.css.js';

import type {CrDialogElement} from 'chrome://resources/ash/common/cr_elements/cr_dialog/cr_dialog.js';
import type {CrSliderElement} from 'chrome://resources/ash/common/cr_elements/cr_slider/cr_slider.js';
import type {CrToggleElement} from 'chrome://resources/ash/common/cr_elements/cr_toggle/cr_toggle.js';
import {sendWithPromise} from 'chrome://resources/js/cr.js';
import type {DomRepeatEvent} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';
import {PolymerElement} from 'chrome://resources/polymer/v3_0/polymer/polymer_bundled.min.js';

import {RouteObserverMixin} from '../common/route_observer_mixin.js';
import {Section} from '../mojom-webui/routes.mojom-webui.js';
import type {Route} from '../os_settings_routes.js';
import {Router, routes} from '../router.js';

import {DevicePageBrowserProxyImpl} from './device_page_browser_proxy.js';
import {getTemplate} from './ember_device_page.html.js';

interface Choice {
  id: string;
  name: string;
}

interface Sound {
  devices: Choice[];
  current: string;
  volume: number;
  muted: boolean;
}

interface SoundRow extends Sound {
  kind: 'output'|'input';
  label: string;
  volumeLabel: string;
  muteLabel: string;
}

interface Display extends Choice {
  on: boolean;
  size: string;
  sizes: string[];
  rate: string;
  rates: string[];
  rotation: string;
}

interface Pointer {
  id: string;
  touchpad: boolean;
  speed: number;
  toggles:
      Array<{key: string, label: string, description: string, on: boolean}>;
}

interface DeviceState {
  displays: Display[];
  // 'mirror', 'extend', 'only:<display>', or empty with a single display.
  layout: string;
  // Seconds left to confirm a display change.
  confirm: number|null;
  brightness: number|null;
  sound: {output: Sound, input: Sound}|null;
  pointers: Pointer[];
  keyboard: {
    layout: string,
    variant: string,
    layouts: Choice[],
    variants: Choice[],
    repeat: {on: boolean, delay: number, rate: number}|null,
  };
  error: string;
  zoom: number;
  zooms: number[];
  night: boolean;
  warmth: number;
}

const POLL_MS = 1000;
const SETTLE_MS = 300;
// How long a dragged slider ignores the host's older values.
const DRAG_MS = 1500;

const EmberDevicePageElementBase = RouteObserverMixin(PolymerElement);

export class EmberDevicePageElement extends EmberDevicePageElementBase {
  static get is() {
    return 'ember-device-page' as const;
  }

  static get template() {
    return getTemplate();
  }

  static get properties() {
    return {
      state_: {type: Object, value: null},
      message_: {type: String, value: ''},
      confirming_: {type: Boolean, value: false},
      rotations_: {
        type: Array,
        value: () =>
            [{id: 'normal', name: 'Standard'},
             {id: 'left', name: 'Turned left'},
             {id: 'inverted', name: 'Upside down'},
             {id: 'right', name: 'Turned right'}],
      },
    };
  }

  declare private state_: DeviceState|null;
  declare private message_: string;
  declare private confirming_: boolean;
  declare private rotations_: Choice[];
  private text_ = '';
  private timer_ = 0;
  private dragged_ = 0;
  private card_ = '';

  override connectedCallback() {
    super.connectedCallback();
    this.poll_();
  }

  override disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer_);
  }

  override currentRouteChanged(route: Route) {
    this.card_ = route === routes.DISPLAY ? 'displays' :
        route === routes.AUDIO            ? 'sound' :
        route === routes.PER_DEVICE_KEYBOARD ? 'keyboard' :
        [routes.PER_DEVICE_MOUSE, routes.PER_DEVICE_TOUCHPAD].includes(route) ?
                                               'pointers' :
                                               '';
    if (this.isConnected) {
      this.poll_();
      this.reveal_();
    }
  }

  private reveal_() {
    if (this.card_ && this.state_) {
      const card = this.card_;
      this.card_ = '';
      requestAnimationFrame(
          () => this.shadowRoot!.getElementById(card)?.scrollIntoView());
    }
  }

  private async poll_() {
    clearTimeout(this.timer_);
    this.timer_ = 0;
    const visible = !document.hidden &&
        Router.getInstance().currentRoute.section === Section.kDevice;
    if (visible || this.confirming_) {
      chrome.send('sendEmberDevice', [{action: 'watch'}]);
      const state: DeviceState|null = await sendWithPromise('getEmberDevices');
      const text = JSON.stringify(state);
      if (state && text !== this.text_ &&
          Date.now() - this.dragged_ > DRAG_MS) {
        // Discards what the user picked if Linux did not accept it.
        if (state.error && state.error !== this.message_) {
          this.state_ = null;
        }
        this.text_ = text;
        this.state_ = state;
        this.message_ = state.error;
        this.confirming_ = state.confirm !== null;
        this.reveal_();
      }
    }
    clearTimeout(this.timer_);
    if (this.isConnected) {
      this.timer_ = setTimeout(() => this.poll_(), POLL_MS);
    }
  }

  private send_(action: string, args: object = {}) {
    chrome.send('sendEmberDevice', [{...args, action}]);
    this.settle_();
  }

  private drag_(action: string, args: object) {
    this.dragged_ = Date.now();
    chrome.send('sendEmberDevice', [{...args, action}]);
  }

  private settle_() {
    clearTimeout(this.timer_);
    this.timer_ = setTimeout(() => this.poll_(), SETTLE_MS);
  }

  private sliderValue_(e: Event): number {
    return Math.round((e.target as CrSliderElement).value);
  }

  private selected_(e: Event): string {
    return (e.target as HTMLSelectElement).value;
  }

  private checked_(e: Event): boolean {
    return (e.target as CrToggleElement).checked;
  }

  private equal_(a: unknown, b: unknown): boolean {
    return a === b;
  }

  private soundRows_({output, input}: {output: Sound, input: Sound}):
      SoundRow[] {
    return [
      {
        ...output,
        kind: 'output',
        label: 'Output',
        volumeLabel: 'Volume',
        muteLabel: 'Mute',
      },
      {
        ...input,
        kind: 'input',
        label: 'Microphone',
        volumeLabel: 'Microphone volume',
        muteLabel: 'Mute microphone',
      },
    ];
  }

  private onSoundDeviceChange_(e: DomRepeatEvent<SoundRow>) {
    this.send_(
        'sound_device', {kind: e.model.item.kind, device: this.selected_(e)});
  }

  private onVolumeChange_(e: DomRepeatEvent<SoundRow>) {
    this.drag_(
        e.model.item.kind === 'output' ? 'volume' : 'gain',
        {value: this.sliderValue_(e)});
  }

  private onMuteChange_(e: DomRepeatEvent<SoundRow>) {
    this.send_('mute', {kind: e.model.item.kind, on: this.checked_(e)});
  }

  private hasBrightness_(state: DeviceState): boolean {
    return state.brightness !== null;
  }

  private onBrightnessChange_(e: Event) {
    this.drag_('brightness', {value: this.sliderValue_(e)});
  }

  private zooms_({zoom, zooms}: DeviceState): number[] {
    return [...new Set([...zooms, zoom])].sort((a, b) => a - b);
  }

  private percent_(value: number): string {
    return `${Math.round(value * 100)}%`;
  }

  private onZoomChange_(e: Event) {
    chrome.send('setEmberZoom', [Number(this.selected_(e))]);
    this.settle_();
  }

  private arrangements_({displays}: DeviceState): Choice[] {
    return [
      ...displays.map(d => ({id: `only:${d.id}`, name: `${d.name} only`})),
      {id: 'mirror', name: 'Same picture on every display'},
      {id: 'extend', name: 'One wide desktop across displays'},
    ];
  }

  private onArrangementChange_(e: Event) {
    this.send_('arrange', {layout: this.selected_(e)});
  }

  private activeDisplays_(displays: Display[]): Display[] {
    return displays.filter(d => d.on);
  }

  private sizeLabel_(size: string): string {
    return size.replace('x', ' \u00d7 ');
  }

  private onDisplayChange_(e: DomRepeatEvent<Display>) {
    const key = (e.target as HTMLElement).dataset['key']!;
    this.send_('display', {id: e.model.item.id, [key]: this.selected_(e)});
  }

  private onKeepClick_() {
    this.confirming_ = false;
    this.send_('keep');
  }

  private onRevertClick_() {
    this.shadowRoot!.querySelector<CrDialogElement>('#dialog')!.cancel();
  }

  private onConfirmClose_() {
    if (this.confirming_) {
      this.confirming_ = false;
      this.send_('revert');
    }
  }

  private warmth_(warmth: number): number {
    return Math.round(warmth * 100);
  }

  private onNightChange_() {
    this.dragged_ = 0;
    const root = this.shadowRoot!;
    chrome.send('setEmberNightLight', [
      root.querySelector<CrToggleElement>('#night')!.checked,
      root.querySelector<CrSliderElement>('#warmth')!.value / 100,
    ]);
    this.settle_();
  }

  private onSpeedChange_(e: DomRepeatEvent<Pointer>) {
    const {pointer} = e.model as unknown as {pointer: Pointer};
    this.drag_(
        'speed',
        {id: pointer.id, key: 'speed', value: this.sliderValue_(e)});
  }

  private onPointerToggle_(e: DomRepeatEvent<Pointer['toggles'][number]>) {
    const id = (e.target as HTMLElement).dataset['pointer']!;
    this.send_(
        'pointer', {id, key: e.model.item.key, value: this.checked_(e)});
  }

  private onLayoutChange_(e: Event) {
    this.send_('layout', {layout: this.selected_(e)});
  }

  private onVariantChange_(e: Event) {
    this.send_('layout', {
      layout: this.state_!.keyboard.layout,
      variant: this.selected_(e),
    });
  }

  private onRepeatToggle_(e: Event) {
    this.send_('repeat', {on: this.checked_(e)});
  }

  private onRepeatChange_(e: Event) {
    const key = (e.target as HTMLElement).dataset['key']!;
    this.drag_('repeat', {[key]: this.sliderValue_(e)});
  }

  private onShortcutsClick_() {
    DevicePageBrowserProxyImpl.getInstance().showShortcutCustomizationApp();
  }

  private onInputClick_() {
    Router.getInstance().navigateTo(routes.OS_LANGUAGES_INPUT);
  }
}

declare global {
  interface HTMLElementTagNameMap {
    [EmberDevicePageElement.is]: EmberDevicePageElement;
  }
}

customElements.define(EmberDevicePageElement.is, EmberDevicePageElement);
