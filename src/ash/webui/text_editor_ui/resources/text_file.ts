// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

export type Encoding = 'UTF-8'|'UTF-8 BOM'|'UTF-16 LE'|'UTF-16 BE'|'Windows-1252';
export type LineEnding = 'LF'|'CRLF'|'CR'|'Mixed';

export interface TextFile {
  text: string;
  encoding: Encoding;
  lineEnding: LineEnding;
}

export class NotTextError extends Error {}

const LEGACY_BYTES = new Map(Array.from(
    new TextDecoder('windows-1252').decode(Uint8Array.from({length: 256}, (_, i) => i)),
    (character, byte) => [character, byte] as const));

function detectLineEnding(text: string): LineEnding {
  const crlf = text.match(/\r\n/g)?.length ?? 0;
  const cr = (text.match(/\r/g)?.length ?? 0) - crlf;
  const lf = (text.match(/\n/g)?.length ?? 0) - crlf;
  if (Number(crlf > 0) + Number(cr > 0) + Number(lf > 0) > 1) {
    return 'Mixed';
  }
  return crlf ? 'CRLF' : cr ? 'CR' : 'LF';
}

function decodeBytes(bytes: Uint8Array): {text: string, encoding: Encoding} {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) {
    return {text: new TextDecoder('utf-16le').decode(bytes), encoding: 'UTF-16 LE'};
  }
  if (bytes[0] === 0xfe && bytes[1] === 0xff) {
    return {text: new TextDecoder('utf-16be').decode(bytes), encoding: 'UTF-16 BE'};
  }
  if (bytes.includes(0)) {
    throw new NotTextError();
  }
  const bom = bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf;
  try {
    return {
      text: new TextDecoder('utf-8', {fatal: true}).decode(bytes),
      encoding: bom ? 'UTF-8 BOM' : 'UTF-8',
    };
  } catch {
    return {text: new TextDecoder('windows-1252').decode(bytes), encoding: 'Windows-1252'};
  }
}

// Mixed line endings are left in the text so that saving doesn't change lines
// the user never touched. Otherwise the text only contains \n.
export function decode(bytes: Uint8Array): TextFile {
  const {text, encoding} = decodeBytes(bytes);
  const lineEnding = detectLineEnding(text);
  return {
    text: lineEnding === 'Mixed' ? text : text.replace(/\r\n?/g, '\n'),
    encoding,
    lineEnding,
  };
}

function encodeUtf16(text: string, littleEndian: boolean): Uint8Array {
  const view = new DataView(new ArrayBuffer(2 + text.length * 2));
  view.setUint16(0, 0xfeff, littleEndian);
  for (let i = 0; i < text.length; i++) {
    view.setUint16(2 + i * 2, text.charCodeAt(i), littleEndian);
  }
  return new Uint8Array(view.buffer);
}

// Returns the encoding that was used, because Windows-1252 falls back to UTF-8
// when it can't represent the text.
export function encode(file: TextFile): {bytes: Uint8Array, encoding: Encoding} {
  const {encoding, lineEnding} = file;
  const text = lineEnding === 'CRLF' ? file.text.replaceAll('\n', '\r\n') :
      lineEnding === 'CR'            ? file.text.replaceAll('\n', '\r') :
                                       file.text;
  switch (encoding) {
    case 'UTF-16 LE':
    case 'UTF-16 BE':
      return {bytes: encodeUtf16(text, encoding === 'UTF-16 LE'), encoding};
    case 'UTF-8 BOM':
      return {bytes: new TextEncoder().encode('\ufeff' + text), encoding};
    case 'Windows-1252': {
      const bytes = Array.from(text, character => LEGACY_BYTES.get(character) ?? -1);
      if (!bytes.includes(-1)) {
        return {bytes: Uint8Array.from(bytes), encoding};
      }
      break;
    }
    default:
      break;
  }
  return {bytes: new TextEncoder().encode(text), encoding: 'UTF-8'};
}

export function detectIndent(text: string): string {
  const counts = new Map<number, number>();
  let tabs = 0;
  for (const line of text.slice(0, 100000).split('\n')) {
    if (line.startsWith('\t')) {
      tabs++;
    } else {
      const width = line.match(/^ +(?=\S)/)?.[0].length ?? 0;
      if (width > 1) {
        counts.set(width, (counts.get(width) ?? 0) + 1);
      }
    }
  }
  const spaces = [...counts.values()].reduce((a, b) => a + b, 0);
  if (tabs >= spaces) {
    return '\t';
  }
  return ' '.repeat([8, 4, 3, 2].find(size => {
    let fits = 0;
    counts.forEach((count, width) => fits += width % size ? 0 : count);
    return fits >= spaces * .9;
  }) ?? 2);
}
