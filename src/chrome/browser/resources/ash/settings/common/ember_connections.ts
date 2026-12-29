/**
 * @fileoverview Shares the host's network and Bluetooth state, as published by
 * the session's Linux helper, between Settings pages.
 */
import {sendWithPromise} from 'chrome://resources/js/cr.js';

import {Section} from '../mojom-webui/routes.mojom-webui.js';
import {Router} from '../router.js';

export interface EmberNetwork {
  id: string;
  name: string;
  level: number;
  security: 'none'|'owe'|'psk'|'sae'|'enterprise'|'wep';
  known: boolean;
  state: ''|'connecting'|'connected';
  address: string;
}

export interface EmberWired {
  id: string;
  name: string;
  state: ''|'connecting'|'connected';
  address: string;
  plugged: boolean;
}

export interface EmberDevice {
  id: string;
  name: string;
  icon: string;
  paired: boolean;
  connected: boolean;
  busy: ''|'pairing'|'connecting'|'disconnecting';
  battery: number;
}

export interface EmberPrompt {
  id: number;
  kind: 'pin'|'passkey'|'confirm'|'authorize'|'display';
  name: string;
  code: string;
}

export interface EmberState {
  network: {
    available: boolean,
    // Null without a Wi-Fi adapter.
    wifi: boolean|null,
    blocked?: boolean,
    networks: EmberNetwork[],
    wired: EmberWired[],
  };
  bluetooth: {available: boolean, powered: boolean, devices: EmberDevice[]};
  prompt: EmberPrompt|null;
  results: Record<string, string>;
}

type Listener = (state: EmberState) => void;

const IDLE_MS = 1000;
const BUSY_MS = 250;
const TIMEOUT_MS = 180000;

export class EmberConnections {
  private listeners_ = new Set<Listener>();
  private pending_ = new Map<string, (error: string) => void>();
  private state_: EmberState|null = null;
  private text_ = '';
  private timer_ = 0;
  private count_ = 0;

  static getInstance(): EmberConnections {
    return instance || (instance = new EmberConnections());
  }

  constructor() {
    document.addEventListener('visibilitychange', () => this.poll_());
  }

  /** Calls `listener` with the current and each later state. */
  subscribe(listener: Listener): () => void {
    this.listeners_.add(listener);
    if (this.state_) {
      listener(this.state_);
    }
    this.poll_();
    return () => this.listeners_.delete(listener);
  }

  /** Resolves to an error message, which is empty on success. */
  request(action: string, args: object = {}): Promise<string> {
    const id = `${Date.now()}-${++this.count_}`;
    return new Promise(resolve => {
      const timer = setTimeout(
          () => this.settle_(id, 'Linux did not respond. Try again.'),
          TIMEOUT_MS);
      this.pending_.set(id, error => {
        clearTimeout(timer);
        resolve(error);
      });
      this.send_({...args, action, id});
      this.poll_();
    });
  }

  private send_(command: object) {
    chrome.send('sendEmberConnection', [command]);
  }

  private settle_(id: string, error: string) {
    const resolve = this.pending_.get(id);
    this.pending_.delete(id);
    resolve?.(error);
  }

  private async poll_() {
    clearTimeout(this.timer_);
    this.timer_ = 0;
    if (document.hidden && !this.pending_.size) {
      return;
    }
    const section = Router.getInstance().currentRoute.section;
    this.send_({
      action: 'watch',
      page: section === Section.kNetwork ? 'network' :
          section === Section.kBluetooth ? 'bluetooth' :
                                           '',
    });
    const state: EmberState|null =
        await sendWithPromise('getEmberConnections');
    if (state) {
      const text = JSON.stringify(state);
      if (text !== this.text_) {
        this.text_ = text;
        this.state_ = state;
        this.listeners_.forEach(listener => listener(state));
      }
      for (const id of [...this.pending_.keys()]) {
        if (id in state.results) {
          this.settle_(id, state.results[id]);
        }
      }
    }
    clearTimeout(this.timer_);
    this.timer_ = setTimeout(
        () => this.poll_(), this.pending_.size ? BUSY_MS : IDLE_MS);
  }
}

let instance: EmberConnections|null = null;
