# SPDX-License-Identifier: Apache-2.0
"""Put new content into a person's own document and keep its design.

`listing` prints every line once. `swap` takes plain pairs, finds every place first, then
changes the document opened once, saves once and compares the saved file with the source:
only the lines, tables and objects a pair named may differ. The source is never written.

  {"find": "줄의 일부", "replace": "새 줄", "line": true}      whole line, anywhere in the document
  {"find": "글", "replace": "새 글", "all": true}             the words only; all places
  {"find": "줄의 일부", "delete": true}                       "pageBreak": false|true goes with any line
  {"after": "줄 또는 표4", "add": ["새 줄", "새 줄"], "like": "서식을 본뜰 줄"}
  {"after": "줄 또는 표4", "like": "표4", "rows": [[…], […]]}   a new table that looks like 표4
  {"table": 4, "rows": [["제목", "행"], ["칸", null]], "widths": [1, 3]}    {"table": 2, "delete": true}
  {"from": "#40", "to": "#71", "write": ["Ⅱ | 추진 과제", "○ 새 줄", {"table": 7}]}
  {"from": "첫 줄", "to": "끝 줄 또는 표5", "delete": true}      {"from": …, "to": …, "after": "줄 또는 표4"} moves
  {"picture": 1, "replace": "파일.png", "description": "설명"}   {"picture": 2, "delete": true}
"""
from __future__ import annotations

from difflib import SequenceMatcher
import os
import re
from collections import Counter
from pathlib import Path

import carried_layout
import format_check
import safe_edit as se
import swap_tables
from document_lines import HP, OBJECTS, MARKER, NUMBERING, Line, child, children, common_ends, keep_marker, lines_in, tables_in
from workspace_candidate_directory import workspace_candidate_directory

FORMS = [  # required keys, optional keys
    ({'after', 'addRow'}, set()), ({'find', 'deleteRow'}, set()),
    ({'find', 'replace'}, {'line', 'all', 'pageBreak', 'keepWithNext'}), ({'find', 'delete'}, {'all'}), ({'find', 'pageBreak'}, {'keepWithNext'}),
    ({'find', 'keepWithNext'}, set()),
    ({'after', 'add'}, {'all', 'like', 'pageBreak', 'keepWithNext'}), ({'after', 'like', 'rows'}, {'widths'}),
    ({'table', 'rows'}, {'widths'}), ({'table', 'delete'}, set()),
    ({'from', 'to', 'write'}, set()), ({'from', 'to', 'delete'}, set()), ({'from', 'to', 'after'}, set()),
    ({'picture', 'replace'}, {'description'}), ({'picture', 'delete'}, set())]
TABLE_NAME = re.compile(r'^표\s*(\d+)$')
PICTURE_FORMATS = {'.png': 'png', '.jpg': 'jpg', '.jpeg': 'jpg', '.bmp': 'bmp', '.gif': 'gif'}
SETTINGS = format_check.SETTINGS
BREAKS = {'pageBreak', 'keepWithNext'}
OBJECT_KEYS = {'tbl': 'tables', 'pic': 'pictures'}
MAX_PAIRS = 300


def _check(pairs, form):
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_PAIRS:
        raise ValueError(f'pairs는 1~{MAX_PAIRS}개 짝의 목록입니다.')
    for i, pair in enumerate(pairs):
        keys = set(pair) if isinstance(pair, dict) else set()
        if form and 'write' not in keys and keys & (BREAKS | {'deleteRow', 'delete', 'after', 'from', 'widths'}):
            raise ValueError(f'짝 {i}: --form에서는 삭제·추가·이동·쪽 나눔·열 너비 변경을 할 수 없습니다.')
        if not any(need <= keys <= need | extra for need, extra in FORMS):
            raise ValueError(f'짝 {i}의 모양이 맞지 않습니다: {sorted(keys)}. 쓸 수 있는 모양: '
                             + ' / '.join('+'.join(sorted(need)) for need, _ in FORMS))
        if pair.get('deleteRow', True) is not True:
            raise ValueError('deleteRow는 true로 쓰세요.')
        if 'addRow' in pair:
            values = pair['addRow']
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError('addRow에는 새 칸의 글을 목록으로 쓰세요.')
            if values:
                swap_tables.check_rows('addRow', {'rows': [values]})
        if pair.get('delete', True) is not True or any(type(pair.get(k, True)) is not bool for k in ('line', 'all', 'pageBreak', 'keepWithNext')):
            raise ValueError(f'짝 {i}: delete·line·all은 true, pageBreak·keepWithNext는 true 또는 false입니다.')
        for key in ('find', 'after', 'like', 'from', 'to'):
            if key in pair and not (isinstance(pair[key], str) and pair[key].strip()):
                raise ValueError(f'짝 {i}: {key}에 글을 적으세요.')
        if 'table' in pair and type(pair['table']) is not int:
            raise ValueError(f'짝 {i}: table은 swap --list의 표 번호입니다.')
        if 'rows' in pair:
            swap_tables.check_rows(f"표{pair.get('table', '')}", pair)
        if 'add' in pair and not (isinstance(pair['add'], list) and pair['add'] and all(isinstance(t, str) for t in pair['add'])):
            raise ValueError(f'짝 {i}: add는 새 줄의 목록입니다.')
        for text in [pair.get('replace'), pair.get('description'), *pair.get('add', [])]:
            if text is not None:
                if not isinstance(text, str):
                    raise ValueError(f'짝 {i}: 새 글은 문자열입니다.')
                se.single_line(re.sub('[\t\n]', ' ', text))
        if 'picture' in pair and 'replace' in pair:
            image = Path(pair['replace'])
            if image.suffix.lower() not in PICTURE_FORMATS or not image.is_file():
                raise ValueError(f'짝 {i}: png/jpg/bmp/gif 그림 파일이 필요합니다: {image}')


def table_text(table):
    return tuple(carried_layout.own_text(p) for p in table.iter(HP + 'p'))


def has_formula(table):
    return any(n.get('type') == 'FORMULA' for n in table.iter(HP + 'fieldBegin'))


def _cells(table):
    return (cell for row in carried_layout.rows_of(table) for cell in swap_tables.cells_of(row))


def _title_cells(table):
    # One value per cell, even if a cell contains several paragraphs.
    for cell in _cells(table):
        lines = list(cell.iter(HP + 'p'))
        main = next((p for p in lines if carried_layout.own_text(p).strip()), lines[0])
        yield main, [p for p in lines if p is not main and carried_layout.own_text(p).strip()]


def _title_values(table, text):
    for (main, rest), value in zip(_title_cells(table), text.split('|')):
        yield main, value.strip()
        for p in rest:
            yield p, ''


class Document:
    """The opened document: roots in reading order, numbered tables, every line."""

    def __init__(self, doc, order):
        by_part = {s.part_name: s for s in doc.sections}
        self.doc, self.sections = doc, [by_part[name] for name in order]
        self.roots = [s.element for s in self.sections]
        self.tables = tables_in(self.roots)
        self.by_number = {n: t for t, n in self.tables.items()}
        self.breaks, self.rewrites, self.report, self.notes = {}, {}, Counter(), []
        self.before_rows = {}
        self.layout = None
        self.form = False
        self.relaxed = {}
        self.setting_ids, self.dropped = {}, set()
        first = {child(root, 'p') for root in self.roots}
        for i, root in enumerate(self.roots, 1):
            seen = Counter()
            for part in root.iter():
                name = se.local(part)
                if name in SETTINGS:
                    seen[name] += 1
                    self.setting_ids[part] = i, name, seen[name]
        self.first_hiding = {n for n in self.setting_ids if se.local(n) == 'pageHiding' and self.holder(n) in first}
        self.formulas = {t: table_text(t) for t in self.tables if has_formula(t)}
        self.lines = lines_in(self.roots, self.tables)
        self.original = {line.node: line.text for line in self.lines}
        self.origins = {line.node: i for i, line in enumerate(self.lines)}
        self.columns = {n: t.get('colCnt') for t, n in self.tables.items()}
        self.origins.update(self.tables)
        for table in self.tables:
            self.origins.update((cell, j) for j, cell in enumerate(_cells(table), 1))
        self.line_of = {line.node: line for line in self.lines}

    def table(self, n):
        if n not in self.by_number:
            raise ValueError(f'표{n}이 없습니다. 표는 {len(self.by_number)}개입니다.')
        return self.by_number[n]

    def holder(self, table):
        return next(table.iterancestors(HP + 'p'))

    def numbered(self, words):
        if re.fullmatch(r'#\d+', words.strip()):
            n = int(words.strip()[1:])
            if not 1 <= n <= len(self.lines):
                raise ValueError(f'{words} 줄이 없습니다. 원본 swap --list의 번호를 쓰세요.')
            return self.lines[n - 1]

    def numbers(self, lines):
        return ', '.join(f'#{self.origins[l.node] + 1}' for l in lines)

    def title(self, table):
        holder = self.line_of[self.holder(table)]
        return (not holder.text.strip() and holder.objects == [table]
                and next(table.iterancestors(HP + 'tbl'), None) is None
                and not any(se.local(n) in OBJECTS for n in table.iterdescendants())
                and sum(bool(t.strip()) for t in table_text(table)) <= 3)

    def place(self, wording):
        """The paragraph a line's wording or a table name (표4) points at."""
        named = TABLE_NAME.match(wording.strip())
        if named:
            return self.holder(self.table(int(named.group(1))))
        words = wording.strip()
        numbered = self.numbered(words)
        body = [line for line in self.lines if line.kind == '본문']
        others = [line for line in self.lines if line.kind != '본문' and not line.story]
        for found in ([numbered] if numbered else [], [l for l in body if l.text.strip() == words], [l for l in body if words in l.text],
                      [l for l in others if l.text.strip() == words], [l for l in others if words in l.text]):
            if len(found) == 1:
                line = found[0]
                if line.table is None:
                    return line.node
                table = self.by_number[line.table]  # a title drawn as a small table stands for the table
                return self.holder(table) if self.title(table) else line.node
            if found:
                raise ValueError(f"'{words[:40]}' 줄이 {len(found)}개 있습니다({self.numbers(found)}). 한 줄만 가리키게 더 길게 쓰거나 표 번호(표5)로 쓰세요.")
        raise ValueError(f"'{words[:40]}' 줄이 없습니다. swap --list의 글을 그대로 쓰세요.")

    def span(self, pair):
        first, last = self.place(pair['from']), self.place(pair['to'])
        # a line inside a table or box stands for the whole of it when the other end lies outside
        outer = {p.getparent(): p for p in reversed([last, *last.iterancestors(HP + 'p')])}
        first = next(p for p in [first, *first.iterancestors(HP + 'p')] if p.getparent() in outer or se.local(p.getparent()) == 'sec')
        parent = first.getparent()
        if parent not in outer:
            raise ValueError(f"'{pair['from'][:30]}'과 '{pair['to'][:30]}'이 서로 다른 구역에 있습니다. 구역마다 나눠 쓰세요.")
        last = outer[parent]
        a, b = parent.index(first), parent.index(last)
        if a > b:
            raise ValueError(f"'{pair['from'][:30]}'이 '{pair['to'][:30]}'보다 뒤에 있습니다.")
        return [n for n in parent[a:b + 1] if se.local(n) == 'p']

    def pictures(self):
        return [n for root in self.roots for n in root.iter(HP + 'pic')]


def _open(source):
    from hwpx import HwpxDocument
    return HwpxDocument.open(source), [name for name, _ in se.sections(source)]


def _picture_rows(document):
    rows = []
    for i, pic in enumerate(document.pictures(), 1):
        line = document.line_of[document.holder(pic)]
        size = child(pic, 'sz') if child(pic, 'sz') is not None else child(pic, 'curSz')
        width, height = (int(size.get(k) or 0) if size is not None else 0 for k in ('width', 'height'))
        rows.append({'picture': i, 'node': pic, 'width': width, 'height': height,
                     'grouped': se.local(pic.getparent()) == 'container',
                     'place': line.kind + ('의 묶음' if se.local(pic.getparent()) == 'container' else '')})
    return rows


def listing(source):
    source = se.source_path(source)
    doc, order = _open(source)
    with doc:
        document = Document(doc, order)
        out, joined = [], set()
        merged = {n for n, t in document.by_number.items() if swap_tables.is_merged(t)}
        for n, line in enumerate(document.lines, 1):
            text = line.text
            if line.row and line.kind.startswith('표'):
                row = line.cell.getparent()
                if row in joined:
                    continue
                cells = swap_tables.cells_of(row)
                if all(len(list(c.iter(HP + 'p'))) == 1 for c in cells):
                    joined.add(row)
                    values = [carried_layout.own_text(next(c.iter(HP + 'p'))) for c in cells]
                    if any(v.strip() for v in values):
                        out.append(f"#{n} [표{line.table} {line.row}행{' 병합' if line.table in merged else ''}] " + ' | '.join(values))
                    continue
            if text.strip():
                styles = len({r['char_pr'] for r in line.runs if r['text'].strip()})
                out.append(f'#{n} [{line.kind}] {text}' + (f'  (서식 {styles}종)' if styles > 1 else ''))
        pictures = [f"[그림{r['picture']}] {r['place']} · {round(r['width'] / carried_layout.HWPUNIT_PER_MM)}×"
                    f"{round(r['height'] / carried_layout.HWPUNIT_PER_MM)}mm" for r in _picture_rows(document)]
    return {'status': 'LISTED', 'source': str(source), 'lines': out, 'pictureList': pictures,
            'carried': carried_layout.messages(carried_layout.check(source))}


def _blank(node):
    return (node is not None and se.local(node) == 'p' and not carried_layout.own_text(node).strip() and node.get('pageBreak') != '1'
            and all(se.local(n) == 't' and not len(n) for run in children(node, 'run') for n in run))


def _empty(node):
    """No words and nothing carried, whatever its page break."""
    return se.local(node) == 'p' and all(se.local(n) in ('t', 'lineseg') and not len(n) and not (n.text or '').strip()
                                         for part in node for n in part)


def _paragraph_after(node):
    node = node.getnext()
    while node is not None and se.local(node) != 'p':
        node = node.getnext()
    return node


def _paragraph_before(node):
    node = node.getprevious()
    while node is not None and se.local(node) != 'p':
        node = node.getprevious()
    return node


def _mark(text):
    body = text.lstrip()
    number = NUMBERING.match(body)
    symbol = MARKER.match(text).group().strip()
    if number:
        symbol = re.sub('[Ⅰ-Ⅹ]', 'Ⅰ', number[0].strip())
        symbol = re.sub('[①-⑳]', '①', symbol)
        symbol = re.sub(r'\d+', '1', re.sub(r'^[가-하](?=[.)])', '가', symbol))
    return symbol, len(text) - len(body)


def _spacing(lines, fmt):
    """Count each spacing once per source line of the same level and character format."""
    groups, ids = {}, {}
    for line in lines:
        level = _mark(line.text)[0]
        seen = set()
        for run in line.runs:
            if not run['text'].strip():
                continue
            key = run['char_pr']
            value = fmt.ref('charPr', key)
            ids.setdefault((level, value), set()).add(key)
            if value not in seen:
                shape = tuple(p for p in value if not p[0].startswith('charPr/spacing/'))
                groups.setdefault((level, shape), Counter())[value] += 1
                seen.add(value)

    def spacing(value):
        return {k: int(v) for k, v in value if k.startswith('charPr/spacing/')}

    result = {}
    for (level, _), counts in groups.items():
        best = max(counts, key=counts.get)
        target = min(ids[level, best]), best
        wide = spacing(best)
        for value in counts:
            old = spacing(value)
            if (old.keys() == wide.keys() and any(v < 0 for v in old.values())
                    and old != wide and all(wide[k] >= v for k, v in old.items())):
                result.setdefault(level, {}).update(dict.fromkeys(ids[level, value], target))
    return result


class Editor:
    def __init__(self, document, pairs, emphasis, formats):
        self.document, self.pairs, self.emphasis, self.formats = document, pairs, emphasis, formats
        self.header = document.doc.parts.headers[0]
        self.unresolved, self.report = [], document.report
        self.notes, self.deleted, self.fitted, self.echoes = document.notes, [], {}, []
        self.owner = {}   # paragraph -> pair that removes, moves or rewrites it as a whole
        self.styles, self.resets = {}, set()
        self.whole, self.leading = set(), {}
        self.spacing = {}

    def replace_line(self, line, edits, whole=True):
        styles = self.spacing.get(_mark(line.text)[0]) if whole else None
        chosen = line.write(edits, self.emphasis, styles)
        if chosen:
            self.document.relaxed[line.node] = chosen

    # finding ---------------------------------------------------------------
    def skip(self, i, reason, hint, where=()):
        pair = self.pairs[i]
        name = pair.get('find') or f"그림{pair.get('picture')}"
        entry = {'pair': i, 'find': name[:60], 'reason': reason, 'hint': hint}
        if where:
            entry['where'] = [f'[{line.kind}] {line.text[:60]}' for line in where[:4]]
        self.unresolved.append(entry)

    def claim(self, i, nodes):
        parts = {p for node in nodes for p in node.iter(HP + 'p')}
        for part in parts.intersection(self.owner):
            raise ValueError(f'짝 {self.owner[part]}과 {i}이 같은 곳을 바꿉니다. 짝 하나로 합치세요.')
        self.owner.update(dict.fromkeys(parts, i))

    def hits(self, i, pair):
        """[(line, [start, …])] the pair's wording names, or None after reporting why not."""
        words = pair['find']
        if pair.get('line') or 'delete' in pair or BREAKS.intersection(pair):
            line = self.document.numbered(words)
            if line:
                if line.node in self.owner:
                    raise ValueError(f'짝 {i}과 {self.owner[line.node]}이 같은 곳을 바꿉니다.')
                return [(line, [0])]
        found = [line for line in self.document.lines if words in line.text]
        if not found and words != words.strip():
            words = words.strip()
            found = [line for line in self.document.lines if words in line.text]
        if not found:
            return self.skip(i, 'not_found', 'swap --list의 글자를 그대로 쓰세요. 여러 줄에 걸친 글은 줄마다 따로 찾습니다.')
        free = [line for line in found if line.node not in self.owner]
        if not free:
            if 'write' in self.pairs[self.owner[found[0].node]]:
                raise ValueError(f'짝 {self.owner[found[0].node]}과 {i}이 같은 곳을 바꿉니다.')
            return self.skip(i, 'inside_text_changed_by_earlier_pair', f'짝 {self.owner[found[0].node]}이 그 글을 이미 바꾸거나 지웁니다.')
        if not pair.get('all'):
            outside = [line for line in free if not line.story]
            if outside:
                self.echoes += [(words, line) for line in free if line.story]
                free = outside
            elif len({line.text for line in free}) == 1:
                return [(line, self.starts(line, words)) for line in free]  # first/odd/even copies of one header
            whole = [line for line in free if line.text.strip() == words.strip()]
            if len(free) > 1:
                free = whole if len(whole) == 1 else free
            if len(free) > 1 or (len(self.starts(free[0], words)) > 1 and not pair.get('line') and not pair.get('delete')):
                return self.skip(i, 'ambiguous', f'여러 곳에 있습니다({self.document.numbers(free)}). 더 긴 글로 찾거나 모두 바꾸려면 "all": true.', free)
        return [(line, self.starts(line, words)) for line in free]

    @staticmethod
    def starts(line, words):
        return [m.start() for m in re.finditer(re.escape(words), line.text)]

    # changing --------------------------------------------------------------
    def style(self, base, **setting):
        key = (base, tuple(setting.items()))
        if key not in self.styles:
            self.styles[key] = self.header.ensure_paragraph_format(base_para_pr_id=base, break_setting=setting)
        return self.styles[key]

    def settings(self, node, pair):
        allowed = self.document.breaks.setdefault(node, set())
        base, setting = node.get('paraPrIDRef'), {}
        if 'pageBreak' in pair:
            wanted = pair['pageBreak']
            node.set('pageBreak', '1' if wanted else '0')
            allowed.add('pageBreak')
            if not wanted and base in self.formats.breaks:
                setting['page_break_before'] = False
                allowed.add('pageBreakBefore')
            self.report['pageBreaksAdded' if wanted else 'pageBreaksRemoved'] += 1
        if 'keepWithNext' in pair:
            setting['keep_with_next'] = pair['keepWithNext']
            allowed.add('keepWithNext')
            self.report['keptWithNext' if pair['keepWithNext'] else 'keepWithNextRemoved'] += 1
        if setting:
            node.set('paraPrIDRef', self.style(base, **setting))

    def removed_objects(self, node):
        for part in node.iter():
            name = se.local(part)
            if name in format_check.SHAPES | {'tbl'}:
                self.report[OBJECT_KEYS.get(name, name) + 'Deleted'] += 1

    def discard(self, setting):
        self.document.dropped.add(self.document.setting_ids[setting])
        self.report['settingsDropped'] += 1
        parent = setting.getparent()
        parent.remove(setting)
        if not len(parent) and se.local(parent) == 'ctrl':
            parent.getparent().remove(parent)

    def carry(self, nodes, target, forward):
        """Move whole settings, never their sibling text, fields or objects."""
        moved = {}
        for node in nodes:
            for part in list(node.iter()):
                name = se.local(part)
                if name not in SETTINGS or any(se.local(a) in SETTINGS for a in part.iterancestors() if a is not node):
                    continue
                direct = self.document.holder(part) is node
                if (name == 'colPr' and not direct or name == 'pageHiding' and part not in self.document.first_hiding
                        or name == 'newNum' and not forward):
                    self.discard(part)
                    continue
                if name == 'newNum':
                    self.resets.add(part)
                run = next(part.iterancestors(HP + 'run'))
                if run not in moved:
                    moved[run] = run.makeelement(run.tag, dict(run.attrib))
                copy = moved[run]
                ctrl = part.getparent()
                if se.local(ctrl) == 'ctrl':
                    wrapper = ctrl.makeelement(ctrl.tag, dict(ctrl.attrib))
                    copy.append(wrapper)
                    wrapper.append(part)
                else:
                    copy.append(part)
        for offset, copy in enumerate(moved.values()):
            if forward:
                target.insert(offset, copy)
            else:
                runs = children(target, 'run')
                target.insert(target.index(runs[-1]) + 1 if runs else 0, copy)
        if moved:
            Line(target).touch()
            self.report['settingsMoved'] += len(moved)

    def remove(self, nodes):
        """Remove lines; section settings, headers and page numbers they carry move to the next line that stays."""
        gone = set(nodes)
        parent = nodes[0].getparent()
        stay = [p for p in children(parent, 'p') if p not in gone]
        if not stay:  # a cell or box keeps one empty line
            if se.local(parent) == 'sec':
                raise ValueError('본문 전체를 지울 수는 없습니다.')
            blank = self.model(nodes[-1], spaced=False)['node']
            nodes[-1].addnext(blank)
            stay = [blank]
            line = Line(blank)
            if line.text:
                line.write([(0, len(line.text), '')], self.emphasis)
        after = [p for p in stay if parent.index(p) > parent.index(nodes[0])]
        self.carry(nodes, after[0] if after else stay[-1], bool(after))
        for node in nodes:
            self.removed_objects(node)
            text = Line(node).text.strip()
            if text:
                self.deleted.append(text[:60])
        for node in nodes:
            self.report['deleted'] += 1
            parent.remove(node)

    def add(self, pair, anchor, model, before=False):
        """New lines after the anchor, looking like the model line; blank spacer lines are repeated."""
        spacer = model['spacer']
        at = anchor
        if not before and spacer is not None and _blank(_paragraph_after(anchor)):
            at = _paragraph_after(anchor)
        for i, text in enumerate(pair['add']):
            node = swap_tables.fresh(model['node'], self.document.origins)
            table = next(node.iter(HP + 'tbl'), None)
            if table is None:
                line = Line(node)
                self.replace_line(line, [(0, len(line.text), keep_marker(line.text, text))], model.get('whole', True))
            else:
                for p, value in _title_values(table, text):
                    line = Line(p)
                    self.replace_line(line, [(0, len(line.text), keep_marker(line.text, value))])
                self.report['tablesAdded'] += 1
            (at.addprevious if before and not i else at.addnext)(node)
            if 'leading' in model:
                self.leading[node] = model['leading']
            if not i and BREAKS.intersection(pair):
                self.settings(node, pair)
            self.report['added'] += 1
            at = node
            if spacer is not None:
                at.addnext(swap_tables.fresh(spacer, self.document.origins))
                at = at.getnext()
        return at

    def model(self, node, tables=False, spaced=True):
        """A copy of the look to repeat, taken before any change."""
        copy = swap_tables.fresh(node, self.document.origins)
        copy.set('pageBreak', '0')
        if copy.get('paraPrIDRef') in self.formats.breaks:
            copy.set('paraPrIDRef', self.style(copy.get('paraPrIDRef'), page_break_before=False))
        if not tables:
            swap_tables.strip_objects(copy)
        else:
            for part in list(copy.iter()):
                if se.local(part) in SETTINGS and part.getparent() is not None:
                    part.getparent().remove(part)
            for run in children(copy, 'run'):
                for part in [n for n in run if se.local(n) not in ('tbl', 't')]:
                    run.remove(part)
        after, before = _paragraph_after(node), _paragraph_before(node)
        spacer = swap_tables.fresh(after, self.document.origins) if spaced and not tables and _blank(after) and (before is None or _blank(before)) else None
        return {'node': copy, 'spacer': spacer}

    def write(self, i, pair, texts, inserts, removals):
        doc = self.document
        nodes = doc.span(pair)
        items = pair['write']
        if not isinstance(items, list):
            raise ValueError('write는 새 줄과 표의 목록입니다.')
        items = [{'text': v} if isinstance(v, str) else v for v in items]
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f'write 항목을 확인하세요: {item}')
            if set(item) in ({'text'}, {'text', 'like'}) and isinstance(item['text'], str):
                _check([dict(after='줄', add=[item['text']], like=item.get('like', '줄'))], False)
                if '\n' in item['text']:
                    raise ValueError('write에는 한 줄씩 나누어 적으세요.')
            elif set(item) == {'table'} and type(item['table']) is int:
                doc.table(item['table'])
            elif {'rows', 'like'} <= set(item) <= {'rows', 'like', 'widths'}:
                _check([dict(item, after='줄')], False)
            else:
                raise ValueError(f'write 항목을 확인하세요: {item}')

        keep = [v['table'] for v in items if 'table' in v]
        deleted = {p['table'] for p in self.pairs if 'table' in p and 'delete' in p}
        pictures = doc.pictures()
        errors, fixed, old, spaces = [], [], [], {}
        for p in nodes:
            line = doc.line_of[p]
            owner = self.pairs[self.owner[p]] if p in self.owner else {}
            if line.objects and 'from' in owner and 'delete' in owner:
                continue
            if _blank(p):
                if old:
                    spaces.setdefault(old[-1], []).append(p)
                continue
            for obj in line.objects:
                n = doc.tables.get(obj)
                if n and n in keep:
                    fixed.append(n)
                elif n and (n in deleted or doc.title(obj)):
                    continue
                elif n:
                    errors.append(f'표{n}: {{"table":{n}}} 또는 {{"table":{n},"delete":true}}를 넣으세요.')
                elif obj in pictures:
                    k = pictures.index(obj) + 1
                    if {'picture': k, 'delete': True} not in self.pairs:
                        errors.append(f'그림{k}: 범위를 나누거나 {{"picture":{k},"delete":true}}를 넣으세요.')
                else:
                    errors.append(f'글상자·도형({se.local(obj)})이 있습니다. 범위를 나누거나 {{"from":"#{doc.origins[p]+1}","to":"#{doc.origins[p]+1}","delete":true}}로 따로 지우세요.')
            if line.objects and not line.text.strip() and all(doc.tables.get(o) in deleted for o in line.objects):
                continue
            old.append(p)
        if fixed != keep or deleted.intersection(keep) or len(set(keep)) != len(keep):
            errors.append(f'범위 안의 표를 원본 순서로 한 번씩 쓰세요. 원본 {fixed}, 요청 {keep}')
            raise ValueError(' / '.join(errors))

        def parts(p):
            line = doc.line_of[p]
            if line.objects and line.objects[0] in doc.tables and doc.title(line.objects[0]):
                return [doc.line_of[q] for q, _ in _title_cells(line.objects[0])] or [line]
            return [line]

        pool = [l.node for l in doc.lines if l.node in old or l.kind == '본문' and
                (l.text.strip() and not l.objects or len(l.objects) == 1 and l.objects[0] in doc.tables and doc.title(l.objects[0]))]
        samples = {p: parts(p) for p in pool}
        indents = {}
        for group in (old, pool):
            prior = set(indents)
            for p in group:
                symbol, indent = _mark(samples[p][0].text)
                if symbol not in prior:
                    indents.setdefault(symbol, set()).add(indent)

        def level(text, count):
            symbol, indent = _mark(text)
            return symbol, indent if symbol and len(indents.get(symbol, ())) > 1 else 0, count

        levels = {p: level(ls[0].text, len(ls)) for p, ls in samples.items()}

        def style(p):
            return tuple((l.node.get('paraPrIDRef'), l.node.get('styleIDRef'),
                          tuple(dict.fromkeys(r['char_pr'] for r in l.runs if r['text'].strip()))) for l in samples[p])

        # A retained table is a fixed boundary, even when both sides have identical bullets.
        anchors = [doc.holder(doc.table(n)) for n in keep]
        if len(set(anchors)) != len(anchors):
            raise ValueError('여러 표가 한 문단에 있습니다. 해당 문단 앞뒤로 범위를 나누세요.')
        matches = {}
        a = b = 0
        positions = [j for j, v in enumerate(items) if 'table' in v]
        boundaries = [(old.index(p), j) for p, j in zip(anchors, positions)]
        for x, y in boundaries + [(len(old), len(items))]:
            keys = [level(v['text'], len(v['text'].split('|'))) if 'text' in v else None for v in items[b:y]]
            matcher = SequenceMatcher(None, [levels[p] for p in old[a:x]], keys, autojunk=False)
            for u, v, size in matcher.get_matching_blocks():
                matches.update((b+v+k, old[a+u+k]) for k in range(size))
            if x < len(old):
                matches[y] = old[x]
            a, b = x+1, y+1
        if doc.form and (len(matches) != len(old) or len(matches) != len(items)):
            raise ValueError('--form에서는 줄을 늘리거나 줄일 수 없습니다.')
        remaining = set(matches.values())
        gone = [p for p in old if p not in remaining]
        fields = Counter(se.local(n) for p in gone for n in p.iter() if se.local(n) in ('fieldBegin', 'fieldEnd'))
        if fields['fieldBegin'] != fields['fieldEnd']:
            errors.append('지운 범위가 링크·차례 같은 필드의 한쪽 끝만 포함합니다.')
        for p in gone:
            if removals and removals[-1][-1].getnext() is p:
                removals[-1].extend([p, *spaces.get(p, [])])
            else:
                removals.append([p, *spaces.get(p, [])])
        anchor = None
        for j, item in enumerate(items):
            if j in matches:
                anchor = matches[j]
                if 'like' in item:
                    try:
                        doc.place(item['like'])
                    except ValueError as e:
                        errors.append(f'{j+1}번째 {item["text"][:50]}: {e}')
                if 'table' not in item:
                    values = [(anchor, item['text'])] if samples[anchor][0].node is anchor else _title_values(
                        doc.line_of[anchor].objects[0], item['text'])
                    for p, value in values:
                        line = doc.line_of[p]
                        self.whole.add(line)
                        texts[line] = [(0, len(line.text), keep_marker(line.text, value))]
                        self.report['replaced'] += 1
                continue
            try:
                if 'rows' in item:
                    model = self.table_model(item)
                else:
                    value = item['text']
                    key = level(value, len(value.split('|')))
                    local = [p for p in old if p not in anchors and levels[p] == key]
                    candidates = local or [p for p in pool if p not in anchors and levels[p] == key]
                    if 'like' in item:
                        p = doc.place(item['like'])
                    elif local and key[0]:
                        pos = old.index(anchor)+1 if anchor is not None else 0
                        p = min(local, key=lambda q: abs(old.index(q)-pos))
                    elif (local or key[0]) and len({style(q) for q in candidates}) == 1:
                        p = candidates[0]
                    else:
                        refs = [samples[q][0] for q in (candidates or old or pool)[:5]]
                        raise ValueError(f'기호·칸 수를 확인하거나 like로 본뜰 줄을 지정하세요. 후보 {doc.numbers(refs) or "없음"}')
                    lines = parts(p)
                    if len(lines) != key[2] or lines[0].node is p and doc.line_of[p].objects:
                        raise ValueError('본뜰 줄의 제목 표 칸 수나 개체를 확인하세요.')
                    model = self.model(p, tables=lines[0].node is not p)
                    if key[0] and _blank(_paragraph_before(p)):
                        peers = [q for q in pool if levels[q] == key]
                        if sum(_blank(_paragraph_before(q)) for q in peers) * 2 > len(peers):
                            model['leading'] = _paragraph_before(p)
                    item = {'add': [value]}
                if anchor is None:
                    model['before'] = True
                at = nodes[0] if anchor is None else spaces.get(anchor, [anchor])[-1]
                inserts.append((i, item, at, model))
            except ValueError as e:
                errors.append(f'{j+1}번째 {str(item)[:70]}: {e}')
        if errors:
            raise ValueError(' / '.join(errors))
        self.claim(i, [q for p in old if p not in anchors for q in [p, *spaces.get(p, [])]])
        for p in anchors:
            if p in self.owner:
                raise ValueError(f'짝 {self.owner[p]}과 {i}이 같은 곳을 바꿉니다.')
            self.owner[p] = i

    def table_model(self, pair):
        named = TABLE_NAME.match(pair['like'].strip())
        if not named:
            raise ValueError('새 표의 like는 본뜰 표 번호(표4)입니다.')
        holder = self.document.holder(self.document.table(int(named.group(1))))
        if len(Line(holder).objects) != 1 or Line(holder).text.strip():
            raise ValueError(f"{pair['like']}은 다른 글과 한 줄에 있어 본뜰 수 없습니다.")
        return self.model(holder, tables=True)

    def run(self):
        document, pairs = self.document, self.pairs
        texts, tables, inserts, moves, removals, breaks, pictures, drops = {}, [], [], [], [], [], [], []
        row_ops = {}
        listed = _picture_rows(document)
        # 1. Find every place in the source as it is, tables and ranges first.
        for i, pair in enumerate(pairs):
            if 'write' in pair:
                continue
            if 'from' in pair:
                nodes = document.span(pair)
                self.claim(i, nodes)
                if 'after' in pair:
                    anchor = document.place(pair['after'])
                    if anchor in nodes or anchor.getparent() is not nodes[0].getparent():
                        raise ValueError(f"짝 {i}: 옮길 곳 '{pair['after'][:30]}'은 옮길 범위 밖의 같은 본문이어야 합니다.")
                    moves.append((nodes, anchor))
                else:
                    removals.append(nodes)
            elif 'table' in pair:
                table = document.table(pair['table'])
                if 'rows' in pair:
                    self.claim(i, list(table.iter(HP + 'p')))
                    tables.append((f"표{pair['table']}", pair['table'], table, pair))
                else:
                    holder = document.holder(table)
                    alone = not Line(holder).text.strip() and len(Line(holder).objects) == 1
                    self.claim(i, [holder] if alone else list(table.iter(HP + 'p')))
                    if alone and any(p is not holder for p in children(holder.getparent(), 'p')):
                        removals.append([holder])
                    else:
                        drops.append(table)
                        self.removed_objects(table)
            elif 'addRow' in pair or 'deleteRow' in pair:
                key = pair.get('after') or pair['find']
                line = document.numbered(key)
                if line is None:
                    hits = [l for l in document.lines if l.table and key in l.text]
                    exact = [l for l in hits if l.text.strip() == key.strip()]
                    if len(exact or hits) != 1:
                        raise ValueError(f"짝 {i}: '{key}'에 해당하는 표의 줄 하나를 #번호로 지정하세요.")
                    line = (exact or hits)[0]
                if not line.table:
                    raise ValueError(f'짝 {i}: 표 안의 줄을 지정하세요.')
                table = document.table(line.table)
                row = line.cell.getparent()
                if 'deleteRow' in pair:
                    self.claim(i, [c for c in swap_tables.cells_of(row) if swap_tables._span(c, 'rowSpan') == 1])
                row_ops.setdefault(table, []).append((row, pair))
            elif 'after' in pair:
                if pair.get('all') and not TABLE_NAME.match(pair['after'].strip()) and not document.numbered(pair['after']):
                    anchors = [l.node for l in document.lines if pair['after'].strip() in l.text]
                    if not anchors:
                        raise ValueError(f"'{pair['after']}' 줄이 없습니다.")
                else:
                    anchors = [document.place(pair['after'])]
                named = TABLE_NAME.match(pair.get('like', '').strip())
                if 'rows' in pair:
                    inserts.append((i, pair, anchors[0], self.table_model(pair)))
                    continue
                for anchor in anchors:
                    like = document.place(pair['like']) if 'like' in pair else anchor
                    if named or not Line(like).text.strip():
                        raise ValueError(f"짝 {i}: like에 서식을 본뜰 줄을 적으세요(표가 아닌 줄).")
                    inserts.append((i, pair, anchor, self.model(like)))
            elif 'picture' in pair:
                row = next((r for r in listed if r['picture'] == pair['picture']), None)
                if row is None:
                    self.skip(i, 'not_found', f'그림은 {len(listed)}개입니다(swap --list의 pictureList).')
                elif 'delete' in pair:
                    drops.append(row['node'])
                    self.removed_objects(row['node'])
                else:
                    pictures.append((pair, row))
        for table in row_ops:
            if any(t is table for _, _, t, _ in tables) or table in drops or document.holder(table) in self.owner:
                raise ValueError('같은 표 전체와 개별 행을 동시에 바꿀 수 없습니다.')
        errors = []
        for i, pair in enumerate(pairs):
            if 'write' in pair:
                try:
                    self.write(i, pair, texts, inserts, removals)
                except ValueError as e:
                    errors.append(f'짝 {i}: {e}')
        if errors:
            raise ValueError(' / '.join(errors))
        for i, pair in enumerate(pairs):
            if 'find' not in pair or 'deleteRow' in pair:
                continue
            if BREAKS.intersection(pair) and 'replace' not in pair:
                node = document.place(pair['find'])
                if node in self.owner and 'write' in pairs[self.owner[node]]:
                    raise ValueError(f'짝 {self.owner[node]}과 {i}이 같은 곳을 바꿉니다.')
                breaks.append((node, pair))
                continue
            found = self.hits(i, pair)
            if not found:
                continue
            if 'delete' in pair:
                for line, _ in found:
                    if line.objects:
                        texts.setdefault(line, []).append((0, len(line.text), ''))
                        self.notes.append(f"'{line.text.strip()[:30]}' 줄에는 표·그림이 함께 있어 글만 지웠습니다.")
                    elif len(children(line.node.getparent(), 'p')) == 1:
                        texts.setdefault(line, []).append((0, len(line.text), ''))
                    else:
                        removals.append([line.node])
                    self.owner[line.node] = i
                continue
            for line, starts in found:
                size = len(pair['find']) if pair['find'] in line.text else len(pair['find'].strip())
                spans = [(0, len(line.text), keep_marker(line.text, pair['replace']))] if pair.get('line') or (BREAKS.intersection(pair) and document.numbered(pair['find'])) \
                    else [(a, a + size, pair['replace']) for a in starts]
                taken = texts.setdefault(line, [])
                if any(a < y and x < b for a, b, _ in spans for x, y, _ in taken):
                    self.skip(i, 'inside_text_changed_by_earlier_pair', '앞의 짝이 이 줄을 이미 바꿉니다. 짝 하나로 합치세요.')
                    continue
                a, b, new = spans[0]
                parts = new.split('\n')
                keep = line.text[a:b].count('\n') + 1
                if len(parts) > keep:
                    if document.form:
                        raise ValueError(f'짝 {i}: --form에서는 새 문단을 추가할 수 없습니다.')
                    if b != len(line.text):
                        raise ValueError(f'짝 {i}: 뒤에 글이 남아 줄 가운데서 문단을 나눌 수 없습니다. 줄 끝까지 지정하세요.')
                    spans = [(a, b, '\n'.join(parts[:keep]))]
                    model = self.model(line.node, spaced=False)
                    model['whole'] = bool(pair.get('line'))
                    inserts.insert(0, (i, {'add': parts[keep:]}, line.node, model))
                if BREAKS.intersection(pair):
                    breaks.append((line.node, pair))
                if pair.get('line'):
                    self.whole.add(line)
                taken += spans
                self.report['replaced'] += len(spans)
        for table in [*row_ops, *(t for _, _, t, _ in tables)]:
            document.before_rows[table] = {r: dict(zip(swap_tables.cells_of(r), swap_tables.row_values(r)))
                                           for r in carried_layout.rows_of(table)}
        # 2. Change: words, tables, new lines, moves, and removals last so that every anchor still stands.
        for pair, row in pictures:
            self.replace_picture(pair, row)
        for node, pair in breaks:
            self.settings(node, pair)
        for line, edits in texts.items():
            if edits:
                fields = _field_texts(line.node)
                self.replace_line(line, edits, line in self.whole)
                if any(old.strip() and not new.strip() for old, new in zip(fields, _field_texts(line.node))):
                    self.notes.append(f"'{line.text.strip()[:30]}' 줄의 링크·누름틀 안 글이 비었습니다. 한글에서 확인하세요.")
        for table, ops in row_ops.items():
            swap_tables.edit_rows(f'표{document.tables[table]}', table, ops, document.origins, self.emphasis, self.notes)
            document.rewrites[table] = {}
            Line(document.holder(table)).touch()
            self.report['rowsAdded'] += sum('addRow' in pair for _, pair in ops)
            self.report['rowsDeleted'] += sum('deleteRow' in pair for _, pair in ops)
        for name, n, table, pair in tables:
            document.rewrites[table] = pair
            if document.form:
                swap_tables.write_values(name, carried_layout.rows_of(table), pair['rows'], self.emphasis,
                                         document.origins, self.notes, form=True)
                fitted = []
            else:
                fitted = swap_tables.rewrite(name, table, pair, self.formats, self.emphasis, document.origins, self.notes)
            Line(document.holder(table)).touch()
            self.report['tablesRewritten'] += 1
            if fitted:
                self.fitted[n] = fitted
        ends = {}
        for i, pair, anchor, model in inserts:
            key = (anchor, 'before') if model.get('before') else anchor
            before = key != anchor and key not in ends
            at = ends.get(key, anchor)
            if 'add' in pair:
                ends[key] = self.add(pair, at, model, before)
            else:
                node = model['node']
                table = next(node.iter(HP + 'tbl'))
                document.rewrites[table] = pair
                swap_tables.rewrite('새 표', table, pair, self.formats, self.emphasis, document.origins, self.notes)
                (at.addprevious if before else at.addnext)(node)
                ends[key] = node
                self.report['tablesAdded'] += 1
        for nodes, anchor in moves:
            if any(n for node in nodes for n in node.iter(HP + 'secPr')):
                raise ValueError('구역 설정이 든 첫 줄은 옮길 수 없습니다. 그 다음 줄부터 옮기세요.')
            at = ends.get(anchor, anchor)
            for node in nodes:
                at.addnext(node)
                at = node
            ends[anchor] = at
            self.report['moved'] += len(nodes)
        for node in drops:
            holder = document.holder(node)
            self.carry([node], holder, True)
            node.getparent().remove(node)
            Line(holder).touch()
        bodies = {root for root in document.roots}
        removing = {p for nodes in removals for p in nodes}
        ended = [root for root in document.roots if next((p for p in reversed(children(root, 'p')) if not _empty(p)), None) in removing]
        for nodes in removals:
            before, after = _paragraph_before(nodes[0]), _paragraph_after(nodes[-1])
            if (len(nodes) > 1 and nodes[0].getparent() in bodies and _blank(nodes[-1])
                    and after is not None and after not in removing and not _blank(after)
                    and not _blank(before)):
                nodes = nodes[:-1]
            elif nodes[0].getparent() in bodies and _blank(before) and _blank(after) and after not in removing:
                self.report['spacersRemoved'] += 1  # one blank line is enough where a line left
                after.getparent().remove(after)
            self.remove(nodes)
        for root in ended:  # blank lines after a removed ending would print as an empty page
            while _empty(children(root, 'p')[-1]) and len(children(root, 'p')) > 1:
                root.remove(children(root, 'p')[-1])
                self.report['spacersRemoved'] += 1
        for node, blank in self.leading.items():
            before = _paragraph_before(node)
            if before is not None and not _blank(before):
                node.addprevious(swap_tables.fresh(blank, document.origins))
        for node in {document.holder(n) for n in self.resets if n.getparent() is not None}:
            resets = [n for n in node.iter(HP + 'newNum') if document.holder(n) is node]
            tail = [node, *node.itersiblings(HP + 'p')]
            if not any(carried_layout.own_text(p).strip() for q in tail for p in q.iter(HP + 'p')):
                resets = [n for n in resets if n in self.resets]
            else:
                resets = resets[:-1]
            for reset in resets:
                self.discard(reset)
        applied = bool(texts or any(self.report.values()))
        return applied

    def replace_picture(self, pair, row):
        image = Path(pair['replace'])
        data, media = image.read_bytes(), self.document.doc.media
        name = child(row['node'], 'img') if child(row['node'], 'img') is not None else next(n for n in row['node'].iter() if se.local(n) == 'img')
        index = next(i for i, ref in enumerate(self.document.pictures()) if ref is row['node'])
        replaced = media.replace_picture(data, PICTURE_FORMATS[image.suffix.lower()], picture_index=index)
        if replaced.picture.element is not row['node']:
            raise ValueError(f"그림{pair['picture']}의 위치를 하나로 정할 수 없습니다({name.get('binaryItemIDRef')}).")
        comment = child(row['node'], 'shapeComment')
        if comment is None and pair.get('description'):
            comment = row['node'].makeelement(HP + 'shapeComment', {})
            row['node'].append(comment)
        if comment is not None:
            comment.text = pair.get('description', '')
        self.report['picturesReplaced'] += 1
        try:
            import pymupdf
            pix = pymupdf.Pixmap(data)
            box, new = row['width'] / row['height'], pix.width / pix.height
            if abs(new / box - 1) > 0.1:
                self.notes.append(f"그림{pair['picture']}: 칸 비율 {box:.2f}, 새 그림 비율 {new:.2f}라 늘어나 보일 수 있습니다. 같은 비율의 그림을 쓰세요.")
        except Exception:
            self.notes.append(f"그림{pair['picture']}: 새 그림의 비율을 확인하지 못했습니다.")

def _field_texts(paragraph):
    """Text inside each field (link, click-here box) that starts in this line."""
    texts, open_fields = [], []
    for run in children(paragraph, 'run'):
        for node in run:
            if se.local(node) == 't':
                for i in open_fields:
                    texts[i] += ''.join(node.itertext())
            for mark in node if se.local(node) == 'ctrl' else ():
                if se.local(mark) == 'fieldBegin':
                    open_fields.append(len(texts))
                    texts.append('')
                elif se.local(mark) == 'fieldEnd' and open_fields:
                    open_fields.pop()
    return texts


def _facts(roots):
    """What must survive: section settings, headers, balanced fields, whole tables, unique ids."""
    count = Counter(se.local(n) for root in roots for n in root.iter() if se.local(n) in OBJECTS | SETTINGS | {'fieldBegin', 'fieldEnd', 'footNote', 'endNote'})
    broken = [i for table, i in tables_in(roots).items() if not se.valid_table_geometry(table)]
    ids = [n.get('id') for root in roots for n in root.iter(HP + 'p') if n.get('id') not in (None, '', '0', '2147483648')]
    return count, broken, len(ids) - len(set(ids))


def _verify(source, candidate, expected, edited):
    """Read the saved file again: it must hold exactly the lines written, and nothing else may differ."""
    import zipfile
    saved = se.sections(candidate)
    if [line.text for line in lines_in([root for _, root in saved])] != expected:
        raise ValueError('저장한 파일의 글이 바꾼 내용과 다릅니다. 결과를 만들지 않았습니다.')
    old, new = _facts([root for _, root in se.sections(source)]), _facts([root for _, root in saved])
    for name in ('secPr', 'header', 'footer', 'pageNum'):
        if old[0][name] != new[0][name]:
            raise ValueError(f'{name} 설정의 수가 달라졌습니다. 결과를 만들지 않았습니다.')
    if old[0]['fieldBegin'] - old[0]['fieldEnd'] != new[0]['fieldBegin'] - new[0]['fieldEnd']:
        raise ValueError('지운 범위가 링크·차례 같은 필드의 한쪽 끝만 포함합니다. 범위를 필드 전체로 넓히거나 줄이세요.')
    if set(new[1]) and len(new[1]) > len(old[1]) or new[2] > old[2]:
        raise ValueError('표 구조나 문단 번호가 어긋났습니다. 결과를 만들지 않았습니다.')
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(candidate) as b:
        for name in a.namelist():
            if name in edited or name.startswith(('Preview/', 'BinData/')) or name == 'Contents/content.hpf':
                continue
            if name not in b.namelist() or a.read(name) != b.read(name):
                raise ValueError(f'바꾸지 않은 부분({name})이 달라졌습니다. 결과를 만들지 않았습니다.')


def _drop_unused_images(document, before):
    """Pictures no longer shown would stay in the file as old content."""
    media = document.doc.media
    parts = [*document.roots, *(h.element for h in document.doc.parts.headers), *(m.element for m in document.doc.parts.master_pages)]
    used = {n.get('binaryItemIDRef') for root in parts for n in root.iter() if isinstance(n.tag, str) and n.get('binaryItemIDRef')}
    for item in before - used:
        media.remove_image(item)


VALUE = re.compile(r'(?<!\d)(?:\d{4}[-./]\s*\d{1,2}[-./]\s*\d{1,2}|\d+(?:,\d{3})*(?:\.\d+)?)(?:월\s*\d+주|조원|억원|천만원|백만원|만원|원|년|월|일|주|명|개교|개|건|회|곳|시간|분|%|점|배|대|학기|학년)?')


def _values(text):
    # Skip list numbers, page numbers and the trailing page reference in a contents entry.
    text = re.sub(r'^\s*(?:\(?\d{1,3}[.)]\s+|-?\s*\d{1,3}\s*-?\s*$)|(?:[.·…]{2,}|\t)\s*\d+\s*$', '', text)
    return {v for v in VALUE.findall(text) if len(v) > 1}


def _excerpt(line, old, bold):
    front, back = common_ends(old, line.text) if old != line.text else (0, 0)
    start, end = max(0, front - 20), len(line.text) - max(0, back - 20)
    out, heavy = '…' if start else '', False
    for run, a, b in se.run_pieces(line.runs, start, end):
        if (run['char_pr'] in bold) != heavy:
            out += '**'
            heavy = not heavy
        out += run['text'][a:b]
    return out + ('**' if heavy else '') + ('…' if end < len(line.text) else '')


def _table_changes(document, table, n):
    before = document.before_rows.get(table, {})
    old = {c: t for cells in before.values() for c, t in cells.items()}
    rows = carried_layout.rows_of(table)
    current = {c for r in rows for c in swap_tables.cells_of(r)}
    details, same = [], False
    for i, row in enumerate(rows, 1):
        values = swap_tables.row_values(row)
        if row not in before:
            details.append(f"표{n} {i}행 추가: " + ' | '.join(values))
            continue
        for j, (c, value) in enumerate(zip(swap_tables.cells_of(row), values), 1):
            if old.get(c) != value:
                details.append(f"표{n} {i}행 {j}칸: {old.get(c, '')} → {value}")
            elif value:
                same = True
    for i, (row, cells) in enumerate(before.items(), 1):
        if row not in rows:
            details.append(f"표{n} 원본 {i}행 삭제: " + ' | '.join(t for c, t in cells.items() if c not in current))
    if not same and document.rewrites.get(table, {}).get('rows'):
        return [f'표{n}: {len(rows)}행을 새로 씀']
    return details


def _summary(document, lines, tables):
    header = document.doc.parts.headers[0].element
    bold = {n.get('id') for n in header.iter() if se.local(n) == 'charPr' and child(n, 'bold') is not None}
    changed, untouched, lost = Counter(), [], set()
    remaining = document.original.copy()
    for line in lines:
        old = remaining.pop(line.node, None)
        if old == line.text and line.node not in document.breaks:
            untouched.append(line)
            continue
        if old:
            lost.update(_values(old) - _values(line.text))
        if line.table not in tables and (old is not None or line.text):
            excerpt = _excerpt(line, old or '', bold) or '(빈 줄)'
            if line.table and old is not None and old != line.text:
                excerpt = f'{line.kind}: {old} → {excerpt}'
            changed[excerpt] += 1
    deleted = {row for table, cells in document.before_rows.items() if not document.rewrites.get(table, {}).get('rows')
               for row in cells if row.getparent() is None}
    for node, old in remaining.items():
        if deleted.isdisjoint(node.iterancestors()):  # other rows may well share a deleted row's date
            lost.update(_values(old))
    for table, n in tables_in(document.roots).items():
        if n in tables:
            changed.update(_table_changes(document, table, n))
    items = [t + (f' ×{n}' if n > 1 else '') for t, n in changed.items()]
    document.report['changedLines'] = items[:40] + ([f'외 {len(items) - 40}건'] if len(items) > 40 else [])
    if lost:
        left = [f'[{l.kind}] {l.text[:80]}' for l in untouched if lost & _values(l.text)]
        if left:
            document.report['oldValuesLeft'] = left[:15]


def _formats(source, candidate, document, lines):
    report = document.report
    changes = {}
    for name in format_check.SHAPES | {'tbl'}:
        key = OBJECT_KEYS.get(name, name)
        changes[name] = report[key + 'Added'] - report[key + 'Deleted']
    breaks = {i: document.breaks[l.node] for i, l in enumerate(lines) if l.node in document.breaks}
    rewrites, models, written = {}, {}, {}
    for table, n in tables_in(document.roots).items():
        original = document.origins[table]
        models[n] = original, [document.origins[c] for c in _cells(table)]
        if table in document.rewrites:
            written[n] = document.rewrites[table]
            rewrites[n] = {'rowCnt', 'colCnt', 'rowSpan', 'colSpan', 'rowAddr', 'colAddr'}
            if 'widths' in document.rewrites[table] or table.get('colCnt') != document.columns[original]:
                rewrites[n].add('cellWidth')
        if (table in document.formulas or has_formula(table)) and table_text(table) != document.formulas.get(table):
            document.notes.append(f'표{n}에 계산식이 있습니다. 바꾼 숫자에 맞게 합계를 확인하세요.')
    _summary(document, lines, written)
    from page_risk import value_notes
    report['styleNotes'], report['tellUser'] = value_notes(document, lines)
    if document.layout:
        from page_risk import risks
        report['pageRisk'] = risks(document, document.layout, lines)
    origins = [document.origins[line.node] for line in lines]
    copied = {i for i, line in enumerate(lines) if line.node not in document.original}
    relaxed = {i: document.relaxed[l.node] for i, l in enumerate(lines) if l.node in document.relaxed}
    report['spacingRelaxed'] = len(relaxed)
    check = format_check.compare(source, candidate, changes=changes, breaks=breaks, rewrites=rewrites, relaxed=relaxed,
                                 origins=origins, copied=copied, table_origins=models, dropped=document.dropped)
    if check['problemCount']:
        details = ' / '.join(f"{p['where']} {p['kind']} {p['before']} → {p['after']}" for p in check['problems'])
        raise ValueError('원본 서식이 달라져 결과를 만들지 않았습니다. ' + details)


def publish(source, output, change):
    """Open once, let change(document, emphasis) edit, save once, compare with the source, publish. None if nothing changed."""
    from hwpx.tools.package_validator import validate_editor_open_safety
    source, output = se.source_path(source), Path(output).absolute()
    if output.exists() or output.suffix.lower() != '.hwpx' or not output.parent.is_dir():
        raise ValueError('결과는 이미 있는 폴더 안의 새 .hwpx 파일이어야 합니다.')
    sha = se.digest(source)
    doc, order = _open(source)
    with doc:
        document = Document(doc, order)
        emphasis = se.emphasized_styles(source)
        shown = {n.get('binaryItemIDRef') for root in document.roots for n in root.iter() if isinstance(n.tag, str) and n.get('binaryItemIDRef')}
        if not change(document, emphasis):
            return None
        _drop_unused_images(document, shown)
        for section in document.sections:
            section.mark_dirty()
        lines = lines_in(document.roots)
        expected = [line.text for line in lines]
        with workspace_candidate_directory(prefix='hwpx-swap-', dir=output.parent) as temp:
            candidate = Path(temp) / 'candidate.hwpx'
            doc.save_to_path(candidate)
            _verify(source, candidate, expected, set(order) | {'Contents/header.xml'})
            _formats(source, candidate, document, lines)
            carried_layout.refresh_preview(candidate)
            if not validate_editor_open_safety(candidate).ok:
                raise ValueError('결과 파일이 열기 안전 검사를 통과하지 못했습니다. 결과를 만들지 않았습니다.')
            if se.digest(source) != sha:
                raise ValueError('작업하는 동안 원본이 바뀌었습니다. 결과를 만들지 않았습니다.')
            os.link(candidate, output)
    return str(output)


def swap(source, output, pairs, form=False):
    _check(pairs, form)
    editor = None

    def change(document, emphasis):
        nonlocal editor
        document.form = form
        if form:
            for pair in pairs:
                if 'rows' in pair:
                    old = carried_layout.rows_of(document.table(pair['table']))
                    if list(map(len, pair['rows'])) != [len(swap_tables.cells_of(r)) for r in old]:
                        raise ValueError(f"표{pair['table']}: --form에서는 행 수와 열 수를 바꿀 수 없습니다.")
        editor = Editor(document, pairs, emphasis, carried_layout.Formats(document.doc.parts.headers[0].element))
        if not form and any(p.get('line') or 'write' in p or 'add' in p for p in pairs):
            editor.spacing = _spacing(document.lines, format_check.Formats(source))
        from page_risk import snapshot
        document.layout = snapshot(document, editor.formats)
        applied = editor.run()
        left = dict.fromkeys((line.kind, words) for words, line in editor.echoes if words in carried_layout.own_text(line.node))
        editor.notes += [f"{kind}에도 '{words[:40]}'이 남아 있습니다. 함께 바꾸려면 그 줄의 짝을 더하세요." for kind, words in left]
        return applied
    done = publish(source, output, change)
    result = {'status': 'NOTHING_APPLIED' if not done else 'PARTIAL' if editor.unresolved else 'PASS_STRUCTURE',
              'output': done, **{k: v for k, v in editor.report.items() if v}}
    if editor.deleted:
        result['deletedLines'] = editor.deleted
    if editor.fitted:
        result['rowsFitted'] = editor.fitted
    if editor.notes:
        result['notes'] = editor.notes
    if editor.unresolved:
        result['unresolved'] = editor.unresolved
    if done:
        result.setdefault('changedLines', [])
        result.setdefault('spacingRelaxed', 0)
        result['checked'] = ('저장한 파일을 다시 열어 모든 줄의 글과 문단 서식, 표 구조·서식, 개체 수와 쪽 설정을 비교했습니다. '
                             '그대로인 글자는 제자리 서식을, 새 글자는 본뜬 줄에 있던 서식인지 글자마다 확인했습니다. '
                             '원본과 편집 대상 밖의 파일 부분을 확인했으므로 파일 속을 다시 보지 않아도 됩니다.')
        carried = carried_layout.messages(carried_layout.check(output))
        if carried:
            result['carried'] = carried
    if result.get('pageRisk'):
        from page_risk import message
        result.setdefault('tellUser', []).extend(message(result['pageRisk']))
    result['native'] = 'NOT_CHECKED'
    return result
