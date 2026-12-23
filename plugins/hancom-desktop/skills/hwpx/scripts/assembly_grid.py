"""Editable text positions in a plain HWPX table, including tails following line breaks."""
import hashlib
import json
import re

HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'


def slots(table):
    """Return each nonempty text position, retaining its node and the attribute to edit."""
    result = []
    for t in table.iter(HP + 't'):
        if t.text:
            result.append((t, 'text'))
        result.extend((child, 'tail') for child in t if child.tail)
    return result


def fingerprint(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode('utf-8')).hexdigest()


def join_slots(values, groups):
    offset = 0
    for size in groups:
        yield ''.join(values[offset:offset+size])
        offset += size


def inline_text(t):
    return (t.text or '') + ''.join((' ' if c.tag in (HP+'lineBreak', HP+'fwSpace') else '') + (c.tail or '') for c in t)


def cell_value(cell):
    texts = []
    for p in cell.iter(HP + 'p'):
        value = ' '.join(''.join(inline_text(t) for t in p.iter(HP + 't')).split())
        if value:
            texts.append(value)
    return texts[0] if len(texts) == 1 else texts or ''


def matches_outline(table, header, rows, caption, spec):
    """Both the formatted slots and the ordinary variant must describe the same logical cells."""
    grid = [[cell_value(c) for c in row.findall(HP + 'tc')] for row in table.findall(HP + 'tr')]
    if len(grid) != 1 + len(rows):
        return False
    headers = [' '.join(c) if isinstance(c, list) else c for c in grid[0]]
    if header is not None and headers != header:
        return False
    prefix = spec.get('firstColumnPrefix', '').strip()
    if prefix:
        col = spec.get('prefixColumn', 0)
        for row in grid[1:]:
            if isinstance(row[col], str):
                row[col] = re.sub(r'^\s*' + re.escape(prefix) + r'\s*', '', row[col])
    box = table.find(HP + 'caption')
    return grid[1:] == rows and (cell_value(box) if box is not None else '') == (caption or '')
