// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

import type {Extension} from 'chrome://text-editor/codemirror/codemirror.next.js';
import * as cm from 'chrome://text-editor/codemirror/codemirror.next.js';

export interface Language {
  name: string;
  load?: () => Extension | Promise<Extension>;
}

const PLAIN: Language = {name: 'Plain text'};

const LANGUAGES: Array<[names: string, language: Language]> = [
  ['c cc cpp cxx h hh hpp hxx ino', {name: 'C++', load: async () => (await cm.cpp()).cpp()}],
  ['css', {name: 'CSS', load: () => cm.css.css()}],
  ['dart', {name: 'Dart', load: () => cm.dart()}],
  ['go', {name: 'Go', load: () => cm.go()}],
  ['htm html xhtml', {name: 'HTML', load: () => cm.html.html()}],
  ['java', {name: 'Java', load: async () => (await cm.java()).java()}],
  ['cjs js mjs', {name: 'JavaScript', load: () => cm.javascript.javascript()}],
  ['jsx', {name: 'JavaScript', load: () => cm.javascript.javascript({jsx: true})}],
  ['ts', {name: 'TypeScript', load: () => cm.javascript.javascript({typescript: true})}],
  ['tsx', {name: 'TypeScript', load: () => cm.javascript.javascript({typescript: true, jsx: true})}],
  ['json jsonc webmanifest', {name: 'JSON', load: async () => (await cm.json()).json()}],
  ['kt kts', {name: 'Kotlin', load: () => cm.kotlin()}],
  ['less', {name: 'Less', load: async () => (await cm.less()).less()}],
  ['markdown md', {name: 'Markdown', load: async () => (await cm.markdown()).markdown()}],
  ['php', {name: 'PHP', load: async () => (await cm.php()).php()}],
  ['gn gni gyp py pyw', {name: 'Python', load: async () => (await cm.python()).python()}],
  ['scala', {name: 'Scala', load: () => cm.scala()}],
  ['sass', {name: 'Sass', load: async () => (await cm.sass()).sass({indented: true})}],
  ['scss', {name: 'Sass', load: async () => (await cm.sass()).sass()}],
  ['bash bash_profile bashrc profile sh zsh zshrc', {name: 'Shell', load: () => cm.shell()}],
  ['rss svg xml xsl', {name: 'XML', load: async () => (await cm.xml()).xml()}],
];

const BY_EXTENSION = new Map(
    LANGUAGES.flatMap(([names, language]) => names.split(' ').map(name => [name, language] as const)));

export function languageFor(name: string, text: string): Language {
  const extension = name.includes('.') ? name.split('.').pop()!.toLowerCase() : '';
  const found = BY_EXTENSION.get(extension);
  if (found) {
    return found;
  }
  const interpreter = text.slice(0, 200).match(/^#!.*?\b(python|node|bash|zsh|sh)/)?.[1];
  const alias = {python: 'py', node: 'js'}[interpreter ?? ''] ?? interpreter;
  return BY_EXTENSION.get(alias ?? '') ?? PLAIN;
}
