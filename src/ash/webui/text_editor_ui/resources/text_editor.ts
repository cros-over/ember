// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

import {ColorChangeUpdater} from 'chrome://resources/cr_components/color_change_listener/colors_css_updater.js';
import type {DecorationSet, Extension, ViewUpdate} from 'chrome://text-editor/codemirror/codemirror.next.js';
import * as cm from 'chrome://text-editor/codemirror/codemirror.next.js';

import {languageFor} from './languages.js';
import type {Match, Query} from './search.js';
import {compile, expand, findAll, MAX_MATCHES} from './search.js';
import type {Encoding, LineEnding} from './text_file.js';
import {decode, detectIndent, encode, NotTextError} from './text_file.js';

const MAX_FILE_SIZE = 64 * 1024 * 1024;
const MAX_HIGHLIGHTED_SIZE = 4 * 1024 * 1024;
const TEXT_SIZES = [10, 11, 12, 13, 14, 16, 18, 20, 24, 28, 32, 40];

interface Tab {
  name: string;
  handle: FileSystemFileHandle|null;
  state: cm.EditorState;
  saved: cm.Text;
  scroll: cm.StateEffect<unknown>|null;
  encoding: Encoding;
  lineEnding: LineEnding;
  // The file's modification time when it was last read or written.
  modified: number;
  // Keeps two saves of the same file from overlapping.
  saving: Promise<boolean>|null;
  element: HTMLElement;
}

interface Settings {
  wrap: boolean;
  numbers: boolean;
  size: number;
}

declare global {
  interface Window {
    launchQueue: {
      setConsumer(consumer: (params: {files: readonly FileSystemHandle[]}) => void): void,
    };
    showOpenFilePicker(options?: object): Promise<FileSystemFileHandle[]>;
    showSaveFilePicker(options?: object): Promise<FileSystemFileHandle>;
  }
  interface DataTransferItem {
    getAsFileSystemHandle(): Promise<FileSystemHandle|null>;
  }
}

function element<T extends HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}

function loadSettings(): Settings {
  const defaults = {wrap: true, numbers: true, size: 14};
  try {
    return {...defaults, ...JSON.parse(localStorage.getItem('settings') ?? '{}')};
  } catch {
    return defaults;
  }
}

const settings = loadSettings();
const tabs: Tab[] = [];
let active: Tab;
let matches: Match[] = [];
let pattern: RegExp|null = null;

const appearance = new cm.Compartment();
const language = new cm.Compartment();
const setMatches = cm.StateEffect.define<void>();

const highlightStyle = cm.HighlightStyle.define([
  {tag: cm.tags.comment, color: 'var(--syntax-comment)', fontStyle: 'italic'},
  {tag: [cm.tags.keyword, cm.tags.modifier, cm.tags.operatorKeyword], color: 'var(--syntax-keyword)'},
  {tag: [cm.tags.string, cm.tags.special(cm.tags.string), cm.tags.regexp], color: 'var(--syntax-string)'},
  {tag: [cm.tags.number, cm.tags.bool, cm.tags.null, cm.tags.atom], color: 'var(--syntax-number)'},
  {
    tag: [
      cm.tags.function(cm.tags.variableName), cm.tags.function(cm.tags.propertyName),
      cm.tags.definition(cm.tags.variableName), cm.tags.heading, cm.tags.link,
    ],
    color: 'var(--syntax-name)',
  },
  {tag: [cm.tags.typeName, cm.tags.className, cm.tags.namespace], color: 'var(--syntax-type)'},
  {tag: [cm.tags.tagName, cm.tags.attributeName, cm.tags.meta], color: 'var(--syntax-tag)'},
  {tag: cm.tags.heading, fontWeight: 'bold'},
  {tag: cm.tags.strong, fontWeight: 'bold'},
  {tag: cm.tags.emphasis, fontStyle: 'italic'},
]);

const theme = cm.EditorView.theme({
  '&': {height: '100%', color: 'var(--cros-sys-on_surface)'},
  '&.cm-focused': {outline: 'none'},
  '.cm-scroller': {fontFamily: '\'Noto Sans Mono\', monospace', lineHeight: '1.5'},
  '.cm-content': {padding: '12px 0', caretColor: 'var(--cros-sys-on_surface)'},
  '.cm-line': {padding: '0 16px'},
  '.cm-gutters + .cm-content .cm-line': {paddingInlineStart: '8px'},
  '.cm-gutters': {
    backgroundColor: 'var(--cros-sys-app_base)',
    border: 'none',
    color: 'var(--cros-sys-on_surface_variant)',
  },
  '.cm-lineNumbers .cm-gutterElement': {minWidth: '40px', padding: '0 8px 0 12px'},
  '.cm-cursor': {borderLeftColor: 'var(--cros-sys-on_surface)', borderLeftWidth: '2px'},
  '.cm-selectionBackground, &.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground':
      {backgroundColor: 'var(--cros-sys-highlight_text, #8ab4f866)'},
  '.cm-matchingBracket, &.cm-focused .cm-matchingBracket':
      {backgroundColor: 'transparent', outline: '1px solid var(--cros-sys-on_surface_variant)'},
  '.match': {backgroundColor: 'var(--match)', borderRadius: '2px'},
  '.match.current': {backgroundColor: 'var(--match-current)'},
});

const matchMark = cm.Decoration.mark({class: 'match'});
const currentMatchMark = cm.Decoration.mark({class: 'match current'});

function firstMatchFrom(position: number): number {
  let low = 0;
  let high = matches.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (matches[middle]!.from < position) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
}

// Only the visible matches are marked, so a big file with many stays fast.
const matchHighlighter = cm.ViewPlugin.fromClass(class {
  decorations: DecorationSet;

  constructor(view: cm.EditorView) {
    this.decorations = this.mark(view);
  }

  update(update: ViewUpdate) {
    if (update.docChanged) {
      findMatches(update.state);
    }
    if (update.docChanged || update.viewportChanged || update.selectionSet ||
        update.transactions.some(transaction => transaction.effects.some(effect => effect.is(setMatches)))) {
      this.decorations = this.mark(update.view);
    }
  }

  mark(view: cm.EditorView): DecorationSet {
    const {from, to} = view.state.selection.main;
    const marks = [];
    for (let i = Math.max(0, firstMatchFrom(view.viewport.from) - 1);
         i < matches.length && matches[i]!.from < view.viewport.to; i++) {
      const match = matches[i]!;
      const current = match.from === from && match.to === to;
      marks.push((current ? currentMatchMark : matchMark).range(match.from, match.to));
    }
    return cm.Decoration.set(marks);
  }
}, {decorations: plugin => plugin.decorations});

function appearanceExtensions(): Extension {
  return [
    settings.numbers ? cm.lineNumbers() : [],
    settings.wrap ? cm.EditorView.lineWrapping : [],
    cm.EditorView.theme({'.cm-scroller': {fontSize: `${settings.size}px`}}),
  ];
}

function insertTab(view: cm.EditorView): boolean {
  if (view.state.selection.ranges.some(range => !range.empty)) {
    return cm.indentMore(view);
  }
  const unit = view.state.facet(cm.indentUnit);
  view.dispatch(view.state.changeByRange(range => {
    const column = range.head - view.state.doc.lineAt(range.head).from;
    const text = unit === '\t' ? unit : ' '.repeat(unit.length - column % unit.length);
    return {
      changes: {from: range.head, insert: text},
      range: cm.EditorSelection.cursor(range.head + text.length),
    };
  }), {scrollIntoView: true, userEvent: 'input'});
  return true;
}

function createState(text: string, lineEnding: LineEnding): cm.EditorState {
  return cm.EditorState.create({
    doc: text,
    extensions: [
      lineEnding === 'Mixed' ? cm.EditorState.lineSeparator.of('\n') : [],
      appearance.of(appearanceExtensions()),
      language.of([]),
      cm.history(),
      cm.drawSelection(),
      cm.EditorState.allowMultipleSelections.of(true),
      cm.highlightSpecialChars(),
      cm.indentOnInput(),
      cm.indentUnit.of(detectIndent(text)),
      cm.bracketMatching(),
      cm.syntaxHighlighting(highlightStyle),
      matchHighlighter,
      theme,
      cm.keymap.of([
        {key: 'Tab', run: insertTab, shift: cm.indentLess},
        {key: 'Mod-/', run: cm.toggleComment},
        ...cm.historyKeymap,
        ...cm.standardKeymap,
      ]),
      cm.EditorView.contentAttributes.of({'aria-label': 'Text'}),
      cm.EditorView.updateListener.of(onUpdate),
    ],
  });
}

function onUpdate(update: ViewUpdate) {
  active.state = update.state;
  if (update.docChanged) {
    renderTab(active);
  }
  if (update.docChanged || update.selectionSet) {
    renderPosition();
    renderCount();
  }
}

function isUnsaved(tab: Tab): boolean {
  return !tab.state.doc.eq(tab.saved);
}

function isUntouched(tab: Tab): boolean {
  return !tab.handle && !isUnsaved(tab);
}

function textOf(tab: Tab): string {
  return tab.state.doc.sliceString(0, tab.state.doc.length, '\n');
}


function createTabElement(): HTMLElement {
  const template = element<HTMLTemplateElement>('tab');
  return (template.content.cloneNode(true) as DocumentFragment).firstElementChild as HTMLElement;
}

function renderTab(tab: Tab) {
  const unsaved = isUnsaved(tab);
  tab.element.querySelector('span')!.textContent = tab.name;
  tab.element.title = tab.name;
  tab.element.classList.toggle('unsaved', unsaved);
  tab.element.setAttribute('aria-selected', String(tab === active));
  tab.element.setAttribute('aria-label', unsaved ? `${tab.name}, not saved` : tab.name);
  tab.element.tabIndex = tab === active ? 0 : -1;
  if (tab === active) {
    document.title = `${unsaved ? '• ' : ''}${tab.name}`;
  }
}

function renderPosition() {
  const {state} = view;
  const head = state.selection.main.head;
  const line = state.doc.lineAt(head);
  const selected = state.selection.ranges.reduce((sum, range) => sum + range.to - range.from, 0);
  element('position').textContent =
      `Line ${line.number}, column ${head - line.from + 1}${selected ? ` (${selected} selected)` : ''}`;
}

function renderDetails() {
  element('language').textContent = languageFor(active.name, textOf(active).slice(0, 200)).name;
  element('encoding').textContent = active.encoding;
  element('line-ending').textContent = active.lineEnding === 'Mixed' ? 'Mixed line endings' : active.lineEnding;
}

function renderSettings() {
  element('wrap').setAttribute('aria-checked', String(settings.wrap));
  element('numbers').setAttribute('aria-checked', String(settings.numbers));
  element('size').textContent = String(settings.size);
}

async function loadLanguage(tab: Tab) {
  const {load} = languageFor(tab.name, tab.state.doc.sliceString(0, 200));
  const extension = load && tab.state.doc.length < MAX_HIGHLIGHTED_SIZE ? await load() : [];
  const effects = language.reconfigure(extension);
  if (tab === active) {
    view.dispatch({effects});
  } else {
    tab.state = tab.state.update({effects}).state;
  }
}

function activate(tab: Tab) {
  if (active && active !== tab && tabs.includes(active)) {
    active.scroll = view.scrollSnapshot();
  }
  const previous = active;
  active = tab;
  findMatches(tab.state);
  view.setState(tab.state);
  view.dispatch({effects: [appearance.reconfigure(appearanceExtensions()), ...(tab.scroll ? [tab.scroll] : [])]});
  if (previous && tabs.includes(previous)) {
    renderTab(previous);
  }
  renderTab(tab);
  renderPosition();
  renderDetails();
  renderCount();
  tab.element.scrollIntoView({block: 'nearest', inline: 'nearest'});
  view.focus();
  void refresh(tab);
}

function untitledName(): string {
  const taken = new Set(tabs.map(tab => tab.name));
  for (let i = 1;; i++) {
    const name = i === 1 ? 'Untitled.txt' : `Untitled ${i}.txt`;
    if (!taken.has(name)) {
      return name;
    }
  }
}

function addTab(options: Partial<Tab>&{text?: string} = {}): Tab {
  const lineEnding = options.lineEnding ?? 'LF';
  const state = createState(options.text ?? '', lineEnding);
  const tab: Tab = {
    name: options.name ?? untitledName(),
    handle: options.handle ?? null,
    state,
    saved: state.doc,
    scroll: null,
    encoding: options.encoding ?? 'UTF-8',
    lineEnding,
    modified: options.modified ?? 0,
    saving: null,
    element: createTabElement(),
  };
  tab.element.addEventListener('click', () => activate(tab));
  tab.element.addEventListener('auxclick', event => {
    if (event.button === 1) {
      void closeTab(tab);
    }
  });
  tab.element.querySelector('button')!.addEventListener('click', event => {
    event.stopPropagation();
    void closeTab(tab);
  });
  tabs.push(tab);
  element('tabs').append(tab.element);
  activate(tab);
  void loadLanguage(tab);
  return tab;
}

function removeTab(tab: Tab) {
  const index = tabs.indexOf(tab);
  tabs.splice(index, 1);
  tab.element.remove();
  if (!tabs.length) {
    addTab();
  } else if (tab === active) {
    activate(tabs[Math.min(index, tabs.length - 1)]!);
  }
}

async function closeTab(tab: Tab) {
  if (isUnsaved(tab)) {
    activate(tab);
    const choice = await ask(
        `Save changes to ${tab.name}?`, 'If you don\'t save, your changes will be lost.',
        ['Cancel', 'Don\'t save', 'Save']);
    if (choice === 'Cancel' || (choice === 'Save' && !await save(tab))) {
      return;
    }
  }
  if (tabs.includes(tab)) {
    removeTab(tab);
  }
}

let lastDialog = Promise.resolve('');

// The first button is what Escape does and the last one is the default.
function ask(title: string, text: string, buttons: string[]): Promise<string> {
  lastDialog = lastDialog.then(() => new Promise(resolve => {
    const dialog = element<HTMLDialogElement>('dialog');
    element('dialog-title').textContent = title;
    element('dialog-text').textContent = text;
    element('dialog-buttons').replaceChildren(...buttons.map((name, index) => {
      const button = document.createElement('button');
      button.textContent = name;
      button.className = index === buttons.length - 1 ? 'filled' : 'text';
      button.autofocus = index === buttons.length - 1;
      button.addEventListener('click', () => dialog.close(name));
      return button;
    }));
    dialog.returnValue = buttons[0]!;
    dialog.addEventListener('close', () => {
      view.focus();
      resolve(dialog.returnValue);
    }, {once: true});
    dialog.showModal();
  }));
  return lastDialog;
}

function tell(title: string, text: string): Promise<string> {
  return ask(title, text, ['OK']);
}

function isCancelled(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

async function openHandle(handle: FileSystemFileHandle) {
  for (const tab of tabs) {
    if (tab.handle && await tab.handle.isSameEntry(handle)) {
      activate(tab);
      return;
    }
  }
  try {
    const file = await handle.getFile();
    if (file.size > MAX_FILE_SIZE) {
      await tell(`${file.name} is too big`, 'Text can open files of up to 64 MB.');
      return;
    }
    const {text, encoding, lineEnding} = decode(new Uint8Array(await file.arrayBuffer()));
    const replaced = tabs.length === 1 && isUntouched(active) ? active : null;
    addTab({name: file.name, handle, text, encoding, lineEnding, modified: file.lastModified});
    if (replaced && !isUnsaved(replaced)) {
      removeTab(replaced);
    }
  } catch (error) {
    await tell(
        `Couldn't open ${handle.name}`,
        error instanceof NotTextError ? 'This isn\'t a text file.' :
                                        'The file may have been moved, or you may not have permission to read it.');
  }
}

let opening = Promise.resolve();

function openAll(handles: readonly FileSystemHandle[]): Promise<void> {
  opening = opening.then(async () => {
    for (const handle of handles) {
      if (handle.kind === 'file') {
        await openHandle(handle as FileSystemFileHandle);
      }
    }
  });
  return opening;
}

async function pickFiles() {
  try {
    await openAll(await window.showOpenFilePicker({multiple: true, id: 'text'}));
  } catch (error) {
    if (!isCancelled(error)) {
      await tell('Couldn\'t open the file picker', String(error));
    }
  }
}

async function write(tab: Tab, handle: FileSystemFileHandle): Promise<boolean> {
  const saved = tab.state.doc;
  const {bytes, encoding} = encode({text: textOf(tab), encoding: tab.encoding, lineEnding: tab.lineEnding});
  let stream: FileSystemWritableFileStream|null = null;
  try {
    stream = await handle.createWritable();
    await stream.write(bytes as Uint8Array<ArrayBuffer>);
    await stream.close();
  } catch {
    await stream?.abort().catch(() => {});
    await tell(
        `Couldn't save ${handle.name}`,
        'The disk may be full, or you may not have permission to change this file. Your text is still open here.');
    return false;
  }
  const renamed = tab.name !== handle.name;
  Object.assign(tab, {saved, handle, encoding, name: handle.name});
  tab.modified = (await handle.getFile()).lastModified;
  renderTab(tab);
  if (tab === active) {
    renderDetails();
  }
  if (renamed) {
    await loadLanguage(tab);
  }
  return true;
}

async function saveNow(tab: Tab, asNew: boolean): Promise<boolean> {
  let {handle} = tab;
  if (!handle || asNew) {
    try {
      handle = await window.showSaveFilePicker({suggestedName: tab.name, id: 'text'});
    } catch (error) {
      if (!isCancelled(error)) {
        await tell(`Couldn't save ${tab.name}`, String(error));
      }
      return false;
    }
  } else {
    const modified = await handle.getFile().then(file => file.lastModified, () => null);
    if (modified !== null && modified !== tab.modified) {
      const choice = await ask(
          `Replace ${tab.name}?`, 'Another app changed this file after you opened it. Saving will replace those changes.',
          ['Cancel', 'Replace']);
      if (choice !== 'Replace') {
        return false;
      }
    }
  }
  return write(tab, handle);
}

function save(tab: Tab, asNew = false): Promise<boolean> {
  tab.saving ??= saveNow(tab, asNew).finally(() => tab.saving = null);
  return tab.saving;
}

// Picks up changes that other apps made, unless there are unsaved changes here.
async function refresh(tab: Tab) {
  if (!tab.handle || tab.saving || isUnsaved(tab)) {
    return;
  }
  try {
    const file = await tab.handle.getFile();
    if (file.lastModified === tab.modified || file.size > MAX_FILE_SIZE) {
      return;
    }
    const {text, encoding, lineEnding} = decode(new Uint8Array(await file.arrayBuffer()));
    if (tab !== active || tab.saving || isUnsaved(tab) || (lineEnding === 'Mixed') !== (tab.lineEnding === 'Mixed')) {
      return;
    }
    Object.assign(tab, {encoding, lineEnding, modified: file.lastModified});
    const head = Math.min(view.state.selection.main.head, text.length);
    tab.saved = view.state.toText(text);
    view.dispatch({
      changes: {from: 0, to: view.state.doc.length, insert: tab.saved},
      selection: {anchor: head},
    });
    renderTab(tab);
    renderDetails();
  } catch {
    // A deleted file stays open, and saving creates it again.
  }
}

function query(): Query {
  const pressed = (id: string) => element(id).getAttribute('aria-pressed') === 'true';
  return {
    text: element<HTMLInputElement>('query').value,
    matchCase: pressed('case'),
    wholeWord: pressed('word'),
    regex: pressed('regex'),
  };
}

function findMatches(state: cm.EditorState) {
  matches = pattern && !element('find').hidden ? findAll(state.doc.sliceString(0, state.doc.length, '\n'), pattern) : [];
}

function currentMatch(): number {
  const {from, to} = view.state.selection.main;
  const index = firstMatchFrom(from);
  return matches[index]?.from === from && matches[index]?.to === to ? index : -1;
}

function renderCount(invalid = false) {
  const count = element('count');
  count.classList.toggle('error', invalid || (pattern !== null && !matches.length));
  const total = matches.length === MAX_MATCHES ? `${MAX_MATCHES}+` : String(matches.length);
  const current = currentMatch();
  count.textContent = invalid ? 'Not valid' :
      !pattern                ? '' :
      !matches.length         ? 'No results' :
      current < 0             ? total :
                                `${current + 1} of ${total}`;
}

function updateSearch(select: boolean) {
  let invalid = false;
  try {
    pattern = compile(query());
  } catch {
    pattern = null;
    invalid = true;
  }
  findMatches(view.state);
  view.dispatch({effects: setMatches.of()});
  if (select && matches.length) {
    selectMatch(firstMatchFrom(view.state.selection.main.from) % matches.length);
  }
  renderCount(invalid);
}

function selectMatch(index: number) {
  const {from, to} = matches[index]!;
  view.dispatch({
    selection: {anchor: from, head: to},
    effects: cm.EditorView.scrollIntoView(from, {y: 'nearest', yMargin: 80}),
  });
}

function step(direction: 1|-1) {
  if (!matches.length) {
    return;
  }
  const {from, to} = view.state.selection.main;
  const next = direction > 0 ? firstMatchFrom(currentMatch() < 0 ? from : to) : firstMatchFrom(from) - 1;
  selectMatch((next + matches.length) % matches.length);
}

function openFind() {
  const input = element<HTMLInputElement>('query');
  const {from, to} = view.state.selection.main;
  const selected = view.state.sliceDoc(from, to);
  if (selected && !selected.includes('\n') && !element('find').contains(document.activeElement)) {
    input.value = selected;
  }
  element('find').hidden = false;
  input.focus();
  input.select();
  updateSearch(false);
}

function closeFind() {
  element('find').hidden = true;
  updateSearch(false);
  view.focus();
}

function replaceOne() {
  const index = currentMatch();
  if (index < 0) {
    step(1);
    return;
  }
  const match = matches[index]!;
  const insert = expand(element<HTMLInputElement>('replacement').value, match, query().regex);
  view.dispatch({
    changes: {from: match.from, to: match.to, insert},
    selection: {anchor: match.from + insert.length},
    userEvent: 'input.replace',
  });
  step(1);
}

function replaceAll() {
  if (!pattern || !matches.length) {
    return;
  }
  const replacement = element<HTMLInputElement>('replacement').value;
  const {regex} = query();
  const all = findAll(textOf(active), pattern, Infinity);
  view.dispatch({
    changes: all.map(match => ({from: match.from, to: match.to, insert: expand(replacement, match, regex)})),
    userEvent: 'input.replace.all',
  });
  const count = element('count');
  count.classList.remove('error');
  count.textContent = `${all.length} replaced`;
}

function change(update: Partial<Settings>) {
  Object.assign(settings, update);
  localStorage.setItem('settings', JSON.stringify(settings));
  view.dispatch({effects: appearance.reconfigure(appearanceExtensions())});
  renderSettings();
}

function resize(direction: 1|-1) {
  const sizes = direction > 0 ? TEXT_SIZES : [...TEXT_SIZES].reverse();
  const size = sizes.find(size => (size - settings.size) * direction > 0);
  if (size) {
    change({size});
  }
}

function cycle(direction: 1|-1) {
  activate(tabs[(tabs.indexOf(active) + direction + tabs.length) % tabs.length]!);
}

const COMMANDS: Record<string, () => unknown> = {
  'Ctrl+N': () => addTab(),
  'Ctrl+T': () => addTab(),
  'Ctrl+O': pickFiles,
  'Ctrl+S': () => save(active),
  'Ctrl+Shift+S': () => save(active, true),
  'Ctrl+W': () => closeTab(active),
  'Ctrl+F': openFind,
  'Ctrl+H': openFind,
  'Ctrl+G': () => step(1),
  'Ctrl+Shift+G': () => step(-1),
  'Ctrl+Tab': () => cycle(1),
  'Ctrl+Shift+Tab': () => cycle(-1),
  'Ctrl+=': () => resize(1),
  'Ctrl+Shift++': () => resize(1),
  'Ctrl+-': () => resize(-1),
  'Ctrl+0': () => change({size: 14}),
  'Alt+Z': () => change({wrap: !settings.wrap}),
};

function onKeyDown(event: KeyboardEvent) {
  if (element<HTMLDialogElement>('dialog').open) {
    return;
  }
  if (event.key === 'Escape' && !element('find').hidden && !element('menu').matches(':popover-open')) {
    closeFind();
    return;
  }
  const key = event.key.length === 1 ? event.key.toUpperCase() : event.key;
  const name = `${event.ctrlKey ? 'Ctrl+' : ''}${event.altKey ? 'Alt+' : ''}${event.shiftKey ? 'Shift+' : ''}${key}`;
  const command = COMMANDS[name];
  if (command) {
    event.preventDefault();
    event.stopPropagation();
    command();
  }
}

function onTabKeyDown(event: KeyboardEvent) {
  const direction = {ArrowLeft: -1, ArrowRight: 1}[event.key] as 1 | -1 | undefined;
  if (direction) {
    cycle(direction);
    active.element.focus();
  } else if (event.key === 'Delete') {
    void closeTab(active);
  } else if (event.key === 'Enter' || event.key === ' ') {
    view.focus();
  } else {
    return;
  }
  event.preventDefault();
}

function onMenuKeyDown(event: KeyboardEvent) {
  const items = [...element('menu').querySelectorAll('button')];
  const index = items.indexOf(document.activeElement as HTMLButtonElement);
  const target = {
    ArrowDown: items[(index + 1) % items.length],
    ArrowUp: items[(index - 1 + items.length) % items.length],
    Home: items[0],
    End: items.at(-1),
  }[event.key];
  if (target) {
    event.preventDefault();
    target.focus();
  }
}

async function onDrop(event: DragEvent) {
  const items = [...event.dataTransfer?.items ?? []].filter(item => item.kind === 'file');
  if (!items.length) {
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  const handles = await Promise.all(items.map(item => item.getAsFileSystemHandle()));
  await openAll(handles.filter(handle => handle !== null));
}

const view = new cm.EditorView({parent: element('editor')});

function initialize() {
  ColorChangeUpdater.forDocument().start();
  renderSettings();
  addTab();

  const menu = element('menu');
  const run = (id: string, command: () => unknown) => element(id).addEventListener('click', () => {
    if (menu.contains(element(id)) && element(id).role === 'menuitem') {
      menu.hidePopover();
    }
    command();
  });
  run('new', () => addTab());
  run('open', pickFiles);
  run('save', () => save(active));
  run('search', () => element('find').hidden ? openFind() : closeFind());
  run('menu-new', () => addTab());
  run('menu-open', pickFiles);
  run('menu-save', () => save(active));
  run('menu-save-as', () => save(active, true));
  run('wrap', () => change({wrap: !settings.wrap}));
  run('numbers', () => change({numbers: !settings.numbers}));
  run('smaller', () => resize(-1));
  run('larger', () => resize(1));
  run('previous', () => step(-1));
  run('next', () => step(1));
  run('close-find', closeFind);
  run('replace', replaceOne);
  run('replace-all', replaceAll);
  for (const id of ['case', 'word', 'regex']) {
    run(id, () => {
      element(id).setAttribute('aria-pressed', String(element(id).getAttribute('aria-pressed') !== 'true'));
      updateSearch(true);
    });
  }
  element('query').addEventListener('input', () => updateSearch(true));
  element('query').addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      step(event.shiftKey ? -1 : 1);
    }
  });
  element('replacement').addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      replaceOne();
    }
  });
  element('find').addEventListener('submit', event => event.preventDefault());
  element('tabs').addEventListener('keydown', onTabKeyDown);
  menu.addEventListener('keydown', onMenuKeyDown);
  menu.addEventListener('toggle', event => {
    if (event.newState === 'open') {
      menu.querySelector('button')!.focus();
    }
  });
  window.addEventListener('keydown', onKeyDown, {capture: true});
  window.addEventListener('dragover', event => event.preventDefault());
  window.addEventListener('drop', onDrop, {capture: true});
  window.addEventListener('focus', () => refresh(active));
  window.addEventListener('beforeunload', event => {
    if (tabs.some(isUnsaved)) {
      event.preventDefault();
    }
  });
  window.launchQueue?.setConsumer(({files}) => void openAll(files));
}

initialize();
