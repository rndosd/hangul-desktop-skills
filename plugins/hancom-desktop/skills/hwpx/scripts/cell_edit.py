# SPDX-License-Identifier: Apache-2.0
"""Change the one table cell a person names by its row and column wording.

The cell is found by the wording of a cell in its row and of the title above its column and
is written only when exactly one cell fits. The result says what else changed (nothing), so
no second comparison is needed.
"""
from __future__ import annotations

import source_swap
import swap_tables
from document_lines import child


def _flat(text):
    return ''.join(text.split())


def _cells(table):
    """(row, column, rowSpan, columnSpan, cell, text) of every cell, counted from 1."""
    for row in source_swap.carried_layout.rows_of(table):
        for cell in swap_tables.cells_of(row):
            yield (int(child(cell, 'cellAddr').get('rowAddr')) + 1, swap_tables._column(cell) + 1, swap_tables._span(cell, 'rowSpan'),
                   swap_tables._span(cell, 'colSpan'), cell, swap_tables._cell_text(cell))


def find_cell(document, row, column, table=None):
    """(table number, cell) for the only cell at this row and column wording; ValueError lists the choices."""
    matches, titles, labels = [], [], []
    for number, node in document.by_number.items():
        if table is not None and number != table:
            continue
        cells = list(_cells(node))
        heads = [c for c in cells if _flat(c[5]) == _flat(column)]
        rows = [c for c in cells if _flat(c[5]) == _flat(row)] or [c for c in cells if _flat(row) in _flat(c[5])]
        titles += [number] * bool(heads)
        labels += [f"표{number} {c[0]}행{c[1]}열 '{c[5][:40]}'" for c in rows]
        for label in rows:
            for head in heads:
                if head[0] + head[2] > label[0] or head[1] == label[1]:
                    continue
                if head[3] > 1 or label[2] > 1:
                    raise ValueError(f'병합된 칸이라 한 칸으로 정할 수 없습니다: 표{number} {head[0]}행{head[1]}열, {label[0]}행{label[1]}열')
                matches += [(number, c) for c in cells if c[0] <= label[0] < c[0] + c[2] and c[1] <= head[1] < c[1] + c[3] and (number, c) not in matches]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError('맞는 칸이 여러 개입니다. --row를 더 길게 쓰거나 --table로 고르세요: '
                         + ', '.join(f"표{n} {c[0]}행{c[1]}열 '{c[5][:30]}'" for n, c in matches[:6]))
    raise ValueError(f"맞는 칸이 없습니다. 제목 '{column}'이 있는 표: {titles or '없음'}, '{row}'이 있는 칸: {labels[:6] or '없음'}")


def cell(source, output, row, column, value, table=None):
    source_swap.se.single_line(value)
    result = {}

    def change(document, emphasis):
        number, (r, c, down, across, node, old) = find_cell(document, row, column, table)
        where = f'표{number} {r}행{c}열'
        if down > 1 or across > 1:
            raise ValueError(f'{where}은 병합된 칸이라 다른 칸에도 영향을 줍니다. swap --list로 확인하고 고치세요.')
        if sum(bool(source_swap.Line(p).text.strip()) for p in node.iter(source_swap.HP + 'p')) > 1:
            raise ValueError(f'{where}은 여러 문단이 든 칸입니다. swap의 글 짝이나 표 짝으로 고치세요.')
        if old == value:
            raise ValueError(f"{where}은 이미 '{value}'입니다.")
        before = [line.text for line in document.lines]
        swap_tables.write_cell(where, node, value, emphasis)
        after = [line.text for line in source_swap.lines_in(document.roots)]
        others = sum(a != b for a, b in zip(before, after)) - 1 if len(before) == len(after) else 'PARAGRAPH_COUNT_CHANGED'
        result.update(status='REVIEW' if others else 'PASS_STRUCTURE', cell=where, before=old, after=swap_tables._cell_text(node), otherTextChanged=others)
        result["notes"] = document.notes
        return True
    result['output'] = source_swap.publish(source, output, change)
    if not result['notes']:
        del result['notes']
    return {**result, 'note': '원본과의 비교까지 끝났습니다. 인쇄·제출용이 아니면 한글 확인 없이 마칩니다.', 'native': 'NOT_CHECKED'}
