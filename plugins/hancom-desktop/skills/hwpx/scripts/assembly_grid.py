"""Editable text positions in a plain HWPX table, including tails following line breaks."""
import hashlib
import json
import re

HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
GRID_TAGS = {HP + name for name in (
    'tbl', 'sz', 'pos', 'outMargin', 'inMargin', 'caption', 'tr', 'tc', 'cellAddr', 'cellSpan',
    'cellSz', 'cellMargin', 'subList', 'p', 'run', 't', 'lineBreak', 'linesegarray', 'lineseg',
    'markpenBegin', 'markpenEnd', 'fwSpace')}


def supported(table):
    return (sum(1 for _ in table.iter(HP + 'tbl')) == 1
            and all(element.tag in GRID_TAGS for element in table.iter())
            and all(el.getparent().tag == HP+'t' and len(el) == 0 and not el.text
                    and set(el.attrib) <= ({'color'} if el.tag == HP+'markpenBegin' else set())
                    for el in table.iter(HP+'markpenBegin', HP+'markpenEnd', HP+'fwSpace'))
            and not any(element.get('href') for element in table.iter())
            and any(t.text or len(t) for t in table.iter(HP + 't')))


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


def saved_slot_groups(saved_values, lengths, digest):
    """Recover only complete original slots merged inside one saved text value or inline tail."""
    restored, groups = [], []
    for value in saved_values:
        offset = 0
        group = 0
        while offset < len(value):
            if len(restored) >= len(lengths):
                return None
            size = lengths[len(restored)]
            if not 0 < size <= len(value) - offset:
                return None
            restored.append(value[offset:offset+size])
            offset += size
            group += 1
        groups.append(group)
    return groups if len(restored) == len(lengths) and fingerprint(restored) == digest else None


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


def plain_prefix_hash(paragraphs):
    """Prove the requested top-level text paragraphs survived a block save, including empty ones."""
    values = []
    for paragraph in paragraphs:
        if any(c.tag not in (HP+'run', HP+'linesegarray') for c in paragraph):
            return None
        texts = []
        for run in paragraph.findall(HP+'run'):
            for child in run:
                # A freshly saved range receives its own section/column setup in its first run.
                if child.tag == HP+'secPr' or (child.tag == HP+'ctrl' and all(c.tag == HP+'colPr' for c in child)):
                    continue
                if child.tag != HP+'t' or len(child):
                    return None
                texts.append(child.text or '')
        values.append(''.join(texts))
    return fingerprint(values)


def boundary_table_hash(paragraph):
    """Identify one plain table and its cell contents. Native block saves renumber object IDs."""
    tables = paragraph.findall(f'{HP}run/{HP}tbl')
    if len(tables) != 1 or not supported(tables[0]):
        return None
    if any(c.tag != HP+'tbl' and (c.tag != HP+'t' or len(c) or (c.text or '').strip())
           for run in paragraph.findall(HP+'run') for c in run):
        return None
    table = tables[0]
    grid = []
    for row in table.findall(HP+'tr'):
        cells = []
        for cell in row.findall(HP+'tc'):
            address, span = cell.find(HP+'cellAddr'), cell.find(HP+'cellSpan')
            if address is None or span is None:
                return None
            cells.append([address.get('colAddr'),address.get('rowAddr'),span.get('colSpan'),span.get('rowSpan'),cell_value(cell)])
        grid.append(cells)
    if not any(c[-1] for row in grid for c in row):
        return None
    caption = table.find(HP+'caption')
    return fingerprint([table.get('rowCnt'), table.get('colCnt'), grid, cell_value(caption) if caption is not None else None])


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
