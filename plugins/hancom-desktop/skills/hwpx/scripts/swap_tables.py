# SPDX-License-Identifier: Apache-2.0
"""Give an existing table new content: any number of rows, merged cells included.

Each new row lists the cells that start in it, as `swap --list` prints them. It takes its
look from an old row with the same number of cells; a merged cell reaches down to the next
row that has its own cell in that column, so groups grow and shrink with the content.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from copy import deepcopy

import carried_layout
import safe_edit as se
from document_lines import HP, MARKER, Line, child, children, keep_marker, number

TOTAL = re.compile(r'^\s*(?:합\s*계|총\s*계|소\s*계|누\s*계|계|합계.*|총계.*)\s*$')


def check_rows(name, pair):
    rows, widths = pair['rows'], pair.get('widths')
    if not isinstance(rows, list) or not rows or not all(isinstance(r, list) and r for r in rows) \
            or not all(v is None or isinstance(v, str) for r in rows for v in r):
        raise ValueError(f'{name} rows: [["제목", "행"], ["칸", "칸"], …] 모양으로 모든 행을 쓰세요(칸은 글 또는 null).')
    for value in (v for r in rows for v in r if v):
        for line in value.split('\n'):
            se.single_line(line.replace('\t', ' '))
    if widths is not None and not (isinstance(widths, list) and all(type(w) in (int, float) and w > 0 for w in widths)):
        raise ValueError(f'{name} widths는 열마다 양수 하나씩입니다(비율).')


def cells_of(row):
    return children(row, 'tc')


def _span(cell, name):
    return number(child(cell, 'cellSpan'), name, 1)


def _column(cell):
    return number(child(cell, 'cellAddr'), 'colAddr')


def _plain(table):
    return all(_span(c, 'rowSpan') == _span(c, 'colSpan') == 1 for row in carried_layout.rows_of(table) for c in cells_of(row))


def is_merged(table):
    return not _plain(table)


def _cell_text(cell):
    return ' '.join(carried_layout.own_text(p) for p in cell.iter(HP + 'p')).strip()


def fresh(node, origins):
    """A copy with its own ids and no saved line positions."""
    from hwpx.oxml._document_primitives import _object_id, _paragraph_id, _refresh_copied_paragraph_subtree_ids
    copy = deepcopy(node)
    for old, new in zip(node.iter(), copy.iter()):
        if old in origins:
            origins[new] = origins[old]
    _refresh_copied_paragraph_subtree_ids(copy)
    for part in copy.iter(HP + 'p'):
        for cache in [c for c in part if se.local(c).lower() == 'linesegarray']:
            part.remove(cache)
    copy.tail = None
    return copy


def row_values(row):
    return tuple(_cell_text(c) for c in cells_of(row))


def _alignment(old, rows):
    # A group label may change even when its first data row has only moved.
    masks = {len(row): set() for row in rows}
    for row in old:
        cells = cells_of(row)
        masks.setdefault(len(cells), set()).update(i for i, c in enumerate(cells) if _span(c, 'rowSpan') > 1)

    def key(values):
        return len(values), tuple(v.replace('\n', '').strip() if v is not None else None
                                  for i, v in enumerate(values) if i not in masks[len(values)])

    matcher = SequenceMatcher(None, [key(row_values(r)) for r in old], [key(r) for r in rows], autojunk=False)
    paired = {}
    for op, a, b, x, y in matcher.get_opcodes():
        if op == 'equal':
            paired.update(zip(range(x, y), range(a, b)))
        elif op == 'replace':
            # Align edited neighbours between unchanged rows. Keep the original
            # header/body/total fallback when replacing the entire table.
            if a == x == 0 and b == len(old) and y == len(rows):
                continue
            for k, i in zip(range(a, b), range(x, y)):
                if len(cells_of(old[k])) == len(rows[i]):
                    paired[i] = k
    return paired


def _templates(old, rows, paired=None):
    """Index of the old row each new row copies its look from."""
    if paired is None:
        paired = _alignment(old, rows)
    merged_head = max((_span(c, 'rowSpan') for c in cells_of(old[0])), default=1)
    head = merged_head if merged_head < len(old) else 1
    total = len(old) - 1 if len(old) > 2 and any(TOTAL.match(_cell_text(c)) for c in cells_of(old[-1])[:1]) else None
    chosen = []
    for i, values in enumerate(rows):
        if i in paired:
            chosen.append(paired[i])
            continue
        fits = [k for k, row in enumerate(old) if len(cells_of(row)) == len(values)]
        if not fits:
            return i
        if i < head and i in fits:
            chosen.append(i)
            continue
        if total in fits and i == len(rows) - 1 and values[0] is not None and TOTAL.match(values[0]):
            chosen.append(total)
            continue
        body = [k for k in fits if k >= head and k != total] or fits
        same = [k for k in body if k == i]
        if same:
            chosen.append(i)
        else:  # past the end: go on alternating between the last two rows, as striped tables do
            before = [k for k in body if k < i] or body
            chosen.append(before[-2] if len(before) > 1 and before[-1] - before[-2] == 1 and (i - before[-1]) % 2 else before[-1])
    return chosen


def _reshape(name, table, wanted, origins):
    """Same number of columns as the new rows, for a table without merged cells."""
    rows = carried_layout.rows_of(table)
    have = len(cells_of(rows[0]))
    if wanted == have or not _plain(table):
        return
    total = sum(number(child(c, 'cellSz'), 'width') for c in cells_of(rows[0]))
    widths = [number(child(c, 'cellSz'), 'width') for c in cells_of(rows[0])]
    widths = widths[:wanted] + [round(total / have)] * (wanted - have)
    for row in rows:
        cells = cells_of(row)
        for cell in cells[wanted:]:
            row.remove(cell)
        for column in range(have, wanted):
            cell = fresh(cells[-1], origins)
            child(cell, 'cellAddr').set('colAddr', str(column))
            for paragraph in cell.iter(HP + 'p'):
                Line(paragraph).write([(0, len(Line(paragraph).text), '')], {})
            row.insert(row.index(cells_of(row)[-1]) + 1, cell)
    table.set('colCnt', str(wanted))
    set_widths(name, table, widths, total)


def set_widths(name, table, shares, total=None):
    rows, columns = carried_layout.rows_of(table), number(table, 'colCnt')
    if len(shares) != columns:
        raise ValueError(f'{name} widths는 열 {columns}개에 하나씩 쓰세요.')
    total = total or max(sum(number(child(c, 'cellSz'), 'width') for c in cells_of(row)) for row in rows)
    widths = [round(total * s / sum(shares)) for s in shares]
    widths[-1] += total - sum(widths)
    if min(widths) < 5 * carried_layout.HWPUNIT_PER_MM:
        raise ValueError(f'{name}: 5mm보다 좁은 열이 생깁니다. 열을 줄이거나 widths를 고치세요.')
    for cell in (c for row in rows for c in cells_of(row)):
        at = _column(cell)
        child(cell, 'cellSz').set('width', str(sum(widths[at:at + _span(cell, 'colSpan')])))


def write_cell(name, cell, value, emphasis, origins=None, form=False):
    """Put the value in the cell; \\n starts another paragraph. The cell keeps its paragraph styles and pictures."""
    holder = child(cell, 'subList')
    if any(True for _ in cell.iter(HP + 'tbl')):
        raise ValueError(f"{name}의 '{_cell_text(cell)[:20]}' 칸에는 표가 들어 있습니다. 그 칸은 null로 두고 안쪽 표 번호로 고치세요.")
    lines = [Line(p) for p in children(holder, 'p')]
    spoken = [line for line in lines if line.text.strip()] or lines[:1]
    words = value.split('\n')
    kept = False
    if value.strip() and spoken[0].text.strip() and not (len(value.strip()) <= 20 and value.strip()[0].isdigit()):
        words[0] = keep_marker(spoken[0].text, words[0])
        kept = bool(MARKER.match(words[0]).group().strip() and not MARKER.match(value).group().strip())
    if form and len(words) > len(spoken):
        raise ValueError(f'{name}: --form에서는 새 문단을 추가할 수 없습니다.')
    while len(spoken) < len(words):
        copy = fresh(spoken[-1].node, origins if origins is not None else {})
        spoken[-1].node.addnext(copy)
        strip_objects(copy)
        spoken.append(Line(copy))
    for line, text in zip(spoken, words):
        if line.text != text:
            line.write([(0, len(line.text), text)], emphasis)
    for line in lines:
        if line not in spoken[:len(words)] and not line.objects and (line in spoken or value == '') and len(children(holder, 'p')) > 1:
            holder.remove(line.node)
    return kept


def strip_objects(paragraph):
    """Leave only text runs in a copied line: no pictures, tables, fields or section settings."""
    for run in children(paragraph, 'run'):
        extra = [n for n in run if se.local(n) != 't']
        for node in extra:
            run.remove(node)
        if extra and not len(run) and len(children(paragraph, 'run')) > 1:
            paragraph.remove(run)


def _regrid(name, table, templates):
    """Number rows and columns again and let merged cells end where the next own cell starts."""
    rows, columns = carried_layout.rows_of(table), number(table, 'colCnt')
    owned = [{x for c in cells_of(row) for x in range(_column(c), _column(c) + _span(c, 'colSpan'))} for row in rows]
    covered = [set() for _ in rows]
    for i, row in enumerate(rows):
        for cell in cells_of(row):
            at = _column(cell)
            down = 1
            while i + down < len(rows) and at not in owned[i + down]:
                down += 1
            child(cell, 'cellAddr').set('rowAddr', str(i))
            child(cell, 'cellSpan').set('rowSpan', str(down))
            for k in range(i, i + down):
                span = set(range(at, at + _span(cell, 'colSpan')))
                if covered[k] & span:
                    raise ValueError(f'{name} {k + 1}행의 칸 배치가 원본의 병합과 맞지 않습니다. swap --list의 행별 칸 수를 따르세요.')
                covered[k] |= span
    for k, seen in enumerate(covered):
        if seen != set(range(columns)):
            raise ValueError(f'{name} {k + 1}행이 병합된 칸과 맞지 않아 빈 자리가 생깁니다. swap --list의 행별 칸 수를 따르세요.')
    table.set('rowCnt', str(len(rows)))


def _spans(rows):
    return {c: _span(c, 'rowSpan') for row in rows for c in cells_of(row)}


def fit_heights(table, formats, preserve=(), spans=None):
    """Rows far taller than their new text take the title row's height, or what the text needs."""
    rows = carried_layout.rows_of(table)
    title = max((number(child(c, 'cellSz'), 'height') for c in cells_of(rows[0]) if _span(c, 'rowSpan') == 1), default=0)
    fitted = []
    for row, height, need in carried_layout.tall_rows(table, formats):
        target = round(max(need, title if row > 1 else need))
        if target < height and rows[row - 1] not in preserve:
            for cell in cells_of(rows[row - 1]):
                child(cell, 'cellSz').set('height', str(target))
            fitted.append(row)
    update_height(table, rows, preserve, spans or {})
    return fitted


def update_height(table, rows, preserve, spans):
    """A merged cell left taller than its rows makes Hangul stretch the last of them."""
    heights = []
    for row in rows:
        single = [number(child(c, 'cellSz'), 'height') for c in cells_of(row) if _span(c, 'rowSpan') == 1]
        heights.append(max(single, default=min((number(child(c, 'cellSz'), 'height') // _span(c, 'rowSpan') for c in cells_of(row)), default=0)))
    for i, row in enumerate(rows):
        for cell in cells_of(row):
            down = _span(cell, 'rowSpan')
            if (down > 1 or spans.get(cell, 1) > 1) and (row not in preserve or spans.get(cell) != down):
                child(cell, 'cellSz').set('height', str(sum(heights[i:i + down])))
    size = child(table, 'sz')
    if size is not None and sum(heights):
        size.set('height', str(sum(heights)))


def same_value(cell, value):
    return value is None or value == _cell_text(cell) or value == '\n'.join(
        Line(p).text for p in children(child(cell, 'subList'), 'p'))


def check_cut(name, cell, value):
    text = '\n'.join(Line(p).text for p in children(child(cell, 'subList'), 'p'))
    for match in re.finditer('\n', text):
        before, after = text[:match.start()], text[match.end():].strip()
        if after and value.strip() in {before.strip(), before.replace('\n', '').strip(), before.replace('\n', ' ').strip()}:
            raise ValueError(f"{name}의 '{value}' 칸에서 줄바꿈 뒤의 글 '{after}'이 빠졌습니다. "
                             "그대로 둘 칸은 null로 쓰세요. 일부러 지우려면 find/replace로 지우세요.")


def edit_rows(name, table, operations, origins, emphasis, notes):
    old = carried_layout.rows_of(table)
    if (table.get('lock') in ('1', 'true') or table.find('.//{*}tbl') is not None
            or next(table.iterancestors(HP + 'tbl'), None) is not None):
        raise ValueError(f'{name}: 잠긴 표나 칸 안에 표가 있는 표는 행을 바꿀 수 없습니다.')
    spans = _spans(old)
    # Insert before deleting so a newly extended group survives deletion of its head.
    for row, pair in reversed(operations):
        if 'addRow' not in pair:
            continue
        copy = fresh(row, origins)
        for cell in cells_of(copy):
            if _span(cell, 'rowSpan') > 1:
                copy.remove(cell)
        values = pair['addRow']
        if len(values) != len(cells_of(copy)):
            labels = {_column(c): _cell_text(c) for c in cells_of(old[0])}
            wanted = [labels.get(_column(c)) or _cell_text(c) or f'{_column(c)+1}열' for c in cells_of(copy)]
            raise ValueError(f"{name} addRow에 {len(wanted)}칸이 필요합니다. " + ' | '.join(wanted))
        for p in copy.iter(HP + 'p'):
            strip_objects(p)
        write_values(name, [copy], [values], emphasis, origins, notes, guard=False)
        row.addnext(copy)
    _regrid(name, table, None)
    for row, pair in operations:
        if 'deleteRow' not in pair:
            continue
        rows = carried_layout.rows_of(table)
        if len(rows) == 1:
            raise ValueError(f'{name}: 마지막 한 행은 지울 수 없습니다.')
        for cell in cells_of(row):
            if _span(cell, 'rowSpan') > 1:
                target = rows[rows.index(row) + 1]
                at = next((target.index(c) for c in cells_of(target) if _column(c) > _column(cell)), len(target))
                target.insert(at, cell)
        table.remove(row)
        _regrid(name, table, None)
    rows = carried_layout.rows_of(table)
    update_height(table, rows, set(rows), spans)


def write_values(name, rows, values, emphasis, origins, notes, form=False, guard=True):
    kept = []
    for i, (row, items) in enumerate(zip(rows, values), 1):
        for j, (cell, value) in enumerate(zip(cells_of(row), items), 1):
            if not same_value(cell, value):
                if guard:
                    check_cut(name, cell, value)
                if write_cell(name, cell, value, emphasis, origins, form):
                    kept.append(f'{i}행 {j}칸')
    if kept and notes is not None:
        notes.append(f"{name} {', '.join(kept)}: 원래 기호를 남겼습니다. 필요 없으면 결과에서 기호를 find로 찾아 빈 글로 바꾸세요.")


def rewrite(name, table, pair, formats, emphasis, origins, notes=None):
    """Make the table hold pair['rows']; returns the numbers of rows made lower."""
    new = pair['rows']
    if _plain(table):
        if len({len(r) for r in new}) != 1:
            raise ValueError(f'{name} rows의 행마다 칸 수가 다릅니다.')
        _reshape(name, table, len(new[0]), origins)
    old = carried_layout.rows_of(table)
    spans = _spans(old)
    paired = _alignment(old, new)
    templates = _templates(old, new, paired)
    if isinstance(templates, int):
        raise ValueError(f'{name} {templates + 1}행에 {len(new[templates])}칸을 주었는데 원본 행은 {sorted({len(cells_of(r)) for r in old})}칸입니다. '
                         '병합된 표는 swap --list에 보이는 행별 칸 수를 따르세요.')
    reserved = set(paired.values())
    for i, k in enumerate(templates):
        if k not in reserved and (i == k or i == len(new)-1 and k == len(old)-1):
            paired[i] = k
            reserved.add(k)
    preserve, result = set(), []
    for i, k in enumerate(templates):
        row = old[k] if i in paired else fresh(old[k], origins)
        if row is old[k]:
            if all(same_value(c, v) for c, v in zip(cells_of(row), new[i])):
                preserve.add(row)
        elif any(v is None for v in new[i]):
            raise ValueError(f'{name} {i + 1}행은 새 행이라 모든 칸을 적어야 합니다(null 대신 글 또는 "").')
        else:  # a copied row brings no old pictures or fields along
            for paragraph in row.iter(HP + 'p'):
                strip_objects(paragraph)
        result.append(row)
    at = table.index(old[0])
    for row in old:
        table.remove(row)
    for row in reversed(result):
        table.insert(at, row)
    for i, k in paired.items():
        for cell, value in zip(cells_of(old[k]), new[i]):
            if not same_value(cell, value):
                check_cut(name, cell, value)
    write_values(name, result, new, emphasis, origins, notes, guard=False)
    _regrid(name, table, templates)
    if pair.get('widths'):
        set_widths(name, table, pair['widths'])
    return fit_heights(table, formats, preserve, spans)
