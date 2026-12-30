// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

export interface Query {
  text: string;
  matchCase: boolean;
  wholeWord: boolean;
  regex: boolean;
}

export interface Match {
  from: number;
  to: number;
  groups: RegExpExecArray;
}

export const MAX_MATCHES = 20000;

// Throws a SyntaxError if the user's regular expression is invalid.
export function compile(query: Query): RegExp|null {
  if (!query.text) {
    return null;
  }
  let source = query.regex ? query.text : query.text.replace(/[\\^$.*+?()[\]{}|\/]/g, '\\$&');
  if (query.wholeWord) {
    source = `(?<![\\p{L}\\p{N}_])(?:${source})(?![\\p{L}\\p{N}_])`;
  }
  return new RegExp(source, query.matchCase ? 'gmu' : 'gimu');
}

export function findAll(text: string, pattern: RegExp, limit = MAX_MATCHES): Match[] {
  const matches: Match[] = [];
  pattern.lastIndex = 0;
  for (let found = pattern.exec(text); found && matches.length < limit; found = pattern.exec(text)) {
    if (found[0]) {
      matches.push({from: found.index, to: found.index + found[0].length, groups: found});
    } else {
      pattern.lastIndex += (text.codePointAt(pattern.lastIndex) ?? 0) > 0xffff ? 2 : 1;
    }
  }
  return matches;
}

export function expand(replacement: string, match: Match, regex: boolean): string {
  if (!regex) {
    return replacement;
  }
  return replacement.replace(/\$([$&]|\d{1,2})|\\([nt\\])/g, (whole, group, escape) => {
    if (escape) {
      return {n: '\n', t: '\t'}[escape as string] ?? '\\';
    }
    if (group === '$') {
      return '$';
    }
    if (group === '&') {
      return match.groups[0];
    }
    return Number(group) in match.groups ? match.groups[Number(group)] ?? '' : whole;
  });
}
