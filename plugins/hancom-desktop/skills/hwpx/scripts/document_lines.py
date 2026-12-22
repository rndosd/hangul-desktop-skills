# SPDX-License-Identifier: Apache-2.0
"""Every line of an HWPX document, wherever it sits, and one way to rewrite any of them.

A line is one hp:p: body, table cell (merged or nested), text box, caption, foot/endnote,
header or footer. Its text is a chain of pieces: the character data around the small
elements inside hp:t. Tabs, line breaks and fixed spaces are pieces of one character;
fields, pictures, tables and section settings beside the text are never touched.
"""
from __future__ import annotations

import re
from os.path import commonprefix

import safe_edit as se

HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
ATOMS = {'fwSpace': '\u3000', 'nbSpace': '\u00a0', 'tab': '\t', 'lineBreak': '\n'}
ATOM_NAMES = {char: name for name, char in ATOMS.items()}
STORIES = {'header': '머리말', 'footer': '꼬리말', 'footNote': '각주', 'endNote': '미주',
           'caption': '캡션', 'drawText': '글상자', 'hiddenComment': '숨은 설명'}
OBJECTS = {'tbl', 'pic', 'container', 'ole', 'equation', 'rect', 'ellipse', 'line', 'arc', 'polygon', 'curve',
           'connectLine', 'textart', 'video', 'chart'}
# Public documents often draw their marks with private-use characters (󰊱, , 󰋯).
SYMBOLS = '□■○●ㅇ◦▸▶▷▪▫‣·•◇◆★☆✓✔➢➤※＊\ue000-\uf8ff\U000f0000-\U000ffffd'
# The indentation and list mark a rewritten line keeps. "○○학교", "3학년 ○반", "-5" and a lone "-" are words, not marks.
MARKER = re.compile(rf'^[ 　]*(?:(?:[{SYMBOLS}](?![{SYMBOLS}]|(?:학년|반|월|일|명|시|분|원|회|개|차|번)(?:\W|$))|[{SYMBOLS}*\-]+(?=[ 　]))[ 　]*(?=\S))?')
NUMBERING = re.compile(r'^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ①-⑳]|[가-하][.)]\s|\d{1,2}[.)](?!\s*\d)\s|\(\d{1,2}\)|제\d+[장조절])')


def child(node, name):
    return next((c for c in node if se.local(c) == name), None)


def children(node, name):
    return [c for c in node if se.local(c) == name]


def number(node, name, default=0):
    try:
        return int(node.get(name))
    except (AttributeError, TypeError, ValueError):
        return default


def common_ends(old, new):
    front = len(commonprefix((old, new)))
    back = len(commonprefix((old[front:][::-1], new[front:][::-1])))
    for text in (old, new):
        for match in re.finditer(r'\d+(?:[.,]\d+)*', text):
            if match.start() < front < match.end():
                front = match.start()
            if match.start() < len(text) - back < match.end():
                back = len(text) - match.end()
        first, last = front, len(text) - back
        for match in re.finditer(r'\S+', text):  # a small shared piece of a word belongs to a change reaching past that word
            word, cut = match.group(), front - match.start()
            if last > match.end() and 0 < cut * 2 < len(word) and re.fullmatch(r'[\w%]+', word[:cut]):
                front = match.start()
            cut = match.end() - (len(text) - back)
            if first < match.start() and 0 < cut * 2 < len(word) and re.fullmatch(r'[\w%]+', word[-cut:]):
                back = len(text) - match.end()
    return front, back


class Line:
    """One paragraph with its place and its editable pieces."""

    def __init__(self, node, ancestry=(), tables=None):
        self.node = node
        self.table = self.row = self.column = self.story = None
        self.kind = '본문'
        for holder in ancestry:
            name = se.local(holder)
            if name == 'tbl':
                self.table = (tables or {}).get(holder)
            elif name == 'tc':
                self.cell, address = holder, child(holder, 'cellAddr')
                self.row, self.column = number(address, 'rowAddr') + 1, number(address, 'colAddr') + 1
                self.kind = f'표{self.table} {self.row}행{self.column}열'
            elif name in STORIES:
                self.kind = STORIES[name]
            if name in ('header', 'footer'):
                self.story = name
        self.read()

    def read(self):
        self.runs, self.text = [], ''
        for run in children(self.node, 'run'):
            style = run.get('charPrIDRef')
            for t in children(run, 't'):
                self._piece(t.text, style, (t, 'text'))
                for mark in t:
                    if se.local(mark) in ATOMS:
                        self._piece(ATOMS[se.local(mark)], style, (mark, None))
                    self._piece(mark.tail, style, (mark, 'tail'))

    def _piece(self, text, style, slot):
        self.runs.append({'text': text or '', 'char_pr': style, 'start': len(self.text), 'slot': slot,
                          'frozen': slot[1] is None, 'order': len(self.runs)})
        self.text += text or ''

    @property
    def objects(self):
        return [n for run in children(self.node, 'run') for n in run if se.local(n) in OBJECTS]

    def write(self, edits, emphasis, styles=None):
        """Replace [start, end) spans with new text; edits are (start, end, text), not overlapping."""
        patches = {}
        if not self.text:
            slot = self._first_slot()
            patches[slot] = [(0, 0, ''.join(new for _, _, new in edits))]
        else:
            for start, end, new in edits:
                for run, a, b, words in self._patches(start, end, new, emphasis):
                    patches.setdefault(run['slot'], []).append((a, b, words))
        changed = {}
        for slot, parts in patches.items():
            old = (getattr(slot[0], slot[1]) or '') if slot[1] else ATOMS[se.local(slot[0])]
            for a, b, words in sorted(parts, key=lambda p: (p[0], p[1]), reverse=True):
                old = old[:a] + words + old[b:]
            changed[slot] = old
        for (node, where), text in changed.items():
            if where:
                setattr(node, where, text)
        chosen = {}
        if styles:
            for (node, where), parts in reversed(patches.items()):
                a, _, words = parts[0]
                if where and words:
                    t = node if where == 'text' else node.getparent()
                    run = t.getparent()
                    key = run.get('charPrIDRef')
                    if key in styles:
                        target, value = styles[key]
                        fresh = _split_run(run, t, node, where, a, words, target)
                        chosen[fresh] = value
        for (node, where), text in changed.items():
            if where is None and not text:
                _remove_keeping_tail(node)
        for t in list(self.node.iter(HP + 't')):
            if t.getparent().getparent() is self.node:
                _spell_atoms(t)
        self.touch()
        self.read()
        if chosen:
            return {j: chosen[run] for r in self.runs
                    for run in [next(r['slot'][0].iterancestors(HP + 'run'))] if run in chosen
                    for j in range(r['start'], r['start'] + len(r['text']))}

    def _patches(self, start, end, new, emphasis):
        front, back = common_ends(self.text[start:end], new)
        start, end, new = start + front, end - back, new[front:len(new) - back]
        marks = [r for r in self.runs if r['frozen'] and start <= r['start'] < end]
        spans = [(start, end, new)]
        if marks and [c for c in new if c in ATOM_NAMES] == [r['text'] for r in marks]:
            words = re.split('[' + ''.join(ATOM_NAMES) + ']', new)
            bounds = [start] + [x for r in marks for x in (r['start'], r['start'] + 1)] + [end]
            spans = [(bounds[2 * i], bounds[2 * i + 1], word) for i, word in enumerate(words)]
        out = []
        for a, b, words in spans:
            if self.text[a:b] == words:
                continue
            pieces = se.run_pieces(self.runs, a, b)
            if not pieces:  # extend the preceding piece, including at a run boundary
                run = se.run_pieces(self.runs, max(0, a - 1), a or 1)[0][0]
                pieces = [(run, a - run['start'], a - run['start'])]
            base = se.pick_base_style(pieces, emphasis)
            for run, x, y in pieces:
                text = ''
                if run['char_pr'] == base:
                    text, words = words, ''
                if run['frozen'] and text:  # words never go into a mark: use the piece beside it
                    after = x > 0
                    beside = self.runs[run['order'] + (1 if after else -1)]
                    at = 0 if after else len(beside['text'])
                    out.append((beside, at, at, text))
                    text = ''
                    if x == y:
                        continue
                out.append((run, x, y, text))
        return out

    def _first_slot(self):
        if self.runs:
            return next(r['slot'] for r in self.runs if not r['frozen'])
        runs = children(self.node, 'run')
        run = next((r for r in runs if not len(r)), None)
        if run is None:
            run = self.node.makeelement(HP + 'run', {'charPrIDRef': runs[-1].get('charPrIDRef') if runs else '0'})
            self.node.insert(self.node.index(runs[-1]) + 1 if runs else 0, run)
        t = run.makeelement(HP + 't', {})
        run.append(t)
        return (t, 'text')

    def touch(self):
        """Drop saved line positions here and in the lines that hold this one; Hangul lays them out again."""
        for node in [self.node, *self.node.iterancestors(HP + 'p')]:
            for cache in [c for c in node if se.local(c).lower() == 'linesegarray']:
                node.remove(cache)


def _split_run(run, t, node, where, start, words, target):
    """Keep controls and unchanged text on their original side of the new words."""
    text = getattr(node, where)
    setattr(node, where, text[:start])
    tail = t.makeelement(t.tag, t.attrib)
    tail.text = text[start + len(words):]
    tail.extend(list(t)[0 if node is t else t.index(node) + 1:])
    rest = run.makeelement(run.tag, run.attrib)
    if tail.text or len(tail):
        rest.append(tail)
    rest.extend(list(run)[run.index(t) + 1:])
    if len(rest):
        run.addnext(rest)
    fresh = run.makeelement(run.tag, run.attrib)
    fresh.set('charPrIDRef', target)
    fresh.append(t.makeelement(t.tag, t.attrib))
    fresh[0].text = words
    run.addnext(fresh)
    return fresh


def _remove_keeping_tail(node):
    parent, before = node.getparent(), node.getprevious()
    if node.tail:
        if before is None:
            parent.text = (parent.text or '') + node.tail
        else:
            before.tail = (before.tail or '') + node.tail
        node.tail = None
    parent.remove(node)


def _spell_atoms(t):
    """Write tabs, line breaks and fixed spaces typed into the text as the elements Hangul uses."""
    slots = [(t, 'text')] + [(mark, 'tail') for mark in t]
    for node, where in slots:
        text = getattr(node, where) or ''
        if not any(c in ATOM_NAMES for c in text):
            continue
        words = re.split('([' + ''.join(ATOM_NAMES) + '])', text)
        setattr(node, where, words[0])
        at = 0 if node is t else t.index(node) + 1
        for i in range(1, len(words), 2):
            mark = t.makeelement(HP + ATOM_NAMES[words[i]], {'width': '4000', 'leader': '0', 'type': '1'} if words[i] == '\t' else {})
            mark.tail = words[i + 1]
            t.insert(at, mark)
            at += 1


def keep_marker(old, new):
    """Keep the old line's indentation and list mark unless the new text brings its own."""
    lead = MARKER.match(old).group()
    if not lead or not new.strip() or new.startswith(lead):
        return new
    body = new.lstrip(' 　')
    mark = lead.strip(' 　')
    indent = lead[:len(lead) - len(lead.lstrip(' 　'))]
    own = MARKER.match(body).group().strip() or NUMBERING.match(body)
    return indent + body if own or not mark else lead + body


def tables_in(roots):
    """Table element -> number, counted in document order as Hangul users see them."""
    return {table: i for i, table in enumerate((n for root in roots for n in root.iter(HP + 'tbl')), 1)}


def lines_in(roots, tables=None):
    tables = tables_in(roots) if tables is None else tables
    found = []

    def walk(node, ancestry):
        if se.local(node) == 'p':
            found.append(Line(node, ancestry, tables))
        for part in node:
            if len(part) or se.local(part) == 'p':
                walk(part, ancestry + [node])
    for root in roots:
        walk(root, [])
    return found
