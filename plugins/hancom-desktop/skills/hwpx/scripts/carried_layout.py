# SPDX-License-Identifier: Apache-2.0
"""Layout a reused document carries over from its source, read from the HWPX alone.

A plan rewritten from last year's file keeps the forced page breaks, the tall table
rows and the preview text of the old content. None of them is an error in the file, so
no other check reports them. Findings are for review: a page break or a tall row can be
wanted (a cover, a box to sign or write in). Hangul's own PDF decides the final pages.
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from pathlib import Path

import safe_edit as se

HWPUNIT_PER_MM = 7200 / 25.4
PREVIEW = 'Preview/PrvText.txt'
PREVIEW_LIMIT = 1000  # characters; Hangul also keeps only the start of the text
# Rows that people sign or stamp keep their height.
SIGNING = re.compile(r'결재|서명|날인|\(인\)|직인')


def _child(node, name):
    return next((c for c in node if se.local(c) == name), None)


def _number(node, name, default=0):
    try:
        return int(node.get(name))
    except (AttributeError, TypeError, ValueError):
        return default


def own_text(paragraph):
    """Text of the paragraph itself, without tables, boxes or headers it anchors."""
    return ''.join(''.join(t.itertext()) for run in paragraph if se.local(run) == 'run'
                   for t in run if se.local(t) == 't')


class Formats:
    def __init__(self, header):
        self.size, self.spacing, self.breaks = {}, {}, set()
        for node in header.iter():
            name = se.local(node)
            if name == 'charPr':
                self.size[node.get('id')] = _number(node, 'height', 1000)
            elif name == 'paraPr':
                line = next((c for c in node.iter() if se.local(c) == 'lineSpacing'), None)
                percent = line is not None and line.get('type', 'PERCENT') == 'PERCENT'
                self.spacing[node.get('id')] = _number(line, 'value', 160) if percent else 160
                setting = next((c for c in node.iter() if se.local(c) == 'breakSetting'), None)
                if setting is not None and setting.get('pageBreakBefore') == '1':
                    self.breaks.add(node.get('id'))

    def starts_page(self, paragraph):
        return paragraph.get('pageBreak') == '1' or paragraph.get('paraPrIDRef') in self.breaks


def _needed_height(cell, formats):
    """Height the cell's text needs, estimated from its font size and width."""
    size, margin = _child(cell, 'cellSz'), _child(cell, 'cellMargin')
    width = _number(size, 'width') - _number(margin, 'left') - _number(margin, 'right')
    total = _number(margin, 'top') + _number(margin, 'bottom')
    for paragraph in _child(cell, 'subList') if _child(cell, 'subList') is not None else ():
        if se.local(paragraph) != 'p':
            continue
        height = max((formats.size.get(r.get('charPrIDRef'), 1000) for r in paragraph if se.local(r) == 'run'), default=1000)
        text = own_text(paragraph)
        run = sum(height if ord(c) > 0x2E7F else height * 0.55 for c in text)
        lines = max(1, math.ceil(run * 1.05 / width)) if width > 0 else 1
        total += lines * height * formats.spacing.get(paragraph.get('paraPrIDRef'), 160) / 100
    return total


def rows_of(table):
    return [row for row in table if se.local(row) == 'tr']


def tall_rows(table, formats):
    """(1-based row, height, needed height) of rows much taller than their text, in HWPUNIT."""
    rows = rows_of(table)
    texts = [[''.join(''.join(t.itertext()) for t in cell.iter() if se.local(t) == 't').strip()
              for cell in row if se.local(cell) == 'tc'] for row in rows]
    if any(SIGNING.search(text) for row in texts for text in row):
        return []
    found = []
    for number, (row, values) in enumerate(zip(rows, texts), 1):
        cells = [c for c in row if se.local(c) == 'tc']
        if not cells or sum(not v for v in values) * 2 >= len(values):
            continue  # a row mostly left blank is there to be written in
        if any(_number(_child(c, 'cellSpan'), 'rowSpan', 1) > 1 for c in cells):
            continue
        if any(se.local(n) in ('tbl', 'pic', 'container', 'equation') for c in cells for n in c.iter()):
            continue
        height = max(_number(_child(c, 'cellSz'), 'height') for c in cells)
        need = max(_needed_height(c, formats) for c in cells)
        if height >= need * 1.5 and height - need >= 5 * HWPUNIT_PER_MM:
            found.append((number, height, need))
    return found


def preview_text(roots):
    """Start of the document as Hangul writes it: paragraphs, and table rows as <cell><cell>."""
    lines = []
    for root in roots:
        for paragraph in (n for n in root if se.local(n) == 'p'):
            text = own_text(paragraph).strip()
            if text:
                lines.append(text)
            for table in (n for run in paragraph if se.local(run) == 'run' for n in run if se.local(n) == 'tbl'):
                for row in rows_of(table):
                    lines.append(''.join('<' + ' '.join(filter(None, (own_text(p).strip() for p in cell.iter() if se.local(p) == 'p'))) + '>'
                                         for cell in row if se.local(cell) == 'tc'))
            if sum(map(len, lines)) > PREVIEW_LIMIT:
                break
    return '\r\n'.join(lines)[:PREVIEW_LIMIT]


def _flat(text):
    return re.sub(r'\s+', '', text)


def stale_preview(package, roots):
    """'EMPTY', 'STALE' or None for the preview text Explorer and search show."""
    if PREVIEW not in package.namelist():
        return None
    old = package.read(PREVIEW).decode('utf-8', 'replace')
    document = _flat(''.join(''.join(t.itertext()) for root in roots for t in root.iter() if se.local(t) == 't'))
    if not document:
        return None
    if not old.strip('\ufeff\r\n \x00'):
        return 'EMPTY'
    # Editors write table rows as <a><b> or a | b, and automatic numbers as text ("가. "), so a few
    # pieces never match; old content leaves many.
    pieces = [_flat(re.sub(r'^\s*(?:[가-하]|\d{1,2})[.)]\s', '', p)) for line in old.splitlines()[:-1] or [old] for p in re.split(r'[<>|]', line)]
    pieces = [p for p in pieces if len(p) > 3]
    missing = sum(p not in document for p in pieces)
    return 'STALE' if missing >= 2 and missing * 5 >= len(pieces) else None


def blank_png():
    import pymupdf
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
    pixmap.clear_with(255)
    return pixmap.tobytes('png')


def refresh_preview(path):
    """Rewrite the preview text from the document; blank the old first-page picture.
    Every other package member is copied as is."""
    path = Path(path)
    text = preview_text([root for _, root in se.sections(path)]).encode('utf-8')
    buffer = io.BytesIO()
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(buffer, 'w') as new:
        if PREVIEW not in old.namelist():
            return False
        for info in old.infolist():
            data = text if info.filename == PREVIEW else blank_png() if info.filename == 'Preview/PrvImage.png' else old.read(info)
            new.writestr(info, data, compress_type=info.compress_type)
    path.write_bytes(buffer.getvalue())
    return True


def check(path):
    with zipfile.ZipFile(path) as package:
        formats = Formats(se.parse(package.read('Contents/header.xml')))
        roots = [root for _, root in se.sections(path)]
        preview = stale_preview(package, roots)
    findings, number = [], 0
    for root in roots:
        for index, paragraph in enumerate(n for n in root if se.local(n) == 'p'):
            if index and formats.starts_page(paragraph):
                text = (own_text(paragraph).strip() or ' '.join(t for t in (own_text(p).strip() for p in paragraph.iter() if se.local(p) == 'p') if t))[:40]
                findings.append({'code': 'FORCED_PAGE_BREAK', 'text': text,
                                 'message': f"'{text}' 앞에서 늘 새 쪽이 시작됩니다. 내용이 줄었으면 swap 짝에 \"pageBreak\": false를 넣어 풉니다."})
        for table in (n for n in root.iter() if se.local(n) == 'tbl'):
            number += 1
            tall = tall_rows(table, formats)
            if tall:
                heights = [round(h / HWPUNIT_PER_MM, 1) for _, h, _ in tall]
                findings.append({'code': 'TALL_ROWS', 'table': number, 'rows': [r for r, _, _ in tall],
                                 'heightMm': max(heights), 'neededMm': round(max(n for _, _, n in tall) / HWPUNIT_PER_MM, 1),
                                 'message': f"표{number}의 {len(tall)}개 행이 글보다 많이 높습니다(최대 {max(heights)}mm). 새 내용으로 바꾼 표면 swap의 표 짝(rows)이 맞춥니다."})
    if preview:
        findings.append({'code': 'PREVIEW_' + preview,
                         'message': '미리보기 글이 비어 있습니다.' if preview == 'EMPTY' else '미리보기 글에 지금 문서에 없는 옛 내용이 있습니다.'})
    return findings


def messages(findings):
    """One line per kind of finding, so a long document does not repeat the same advice."""
    lines = []
    breaks = [f"'{f['text']}'" for f in findings if f['code'] == 'FORCED_PAGE_BREAK']
    if breaks:
        lines.append(f"이 줄 앞에서 늘 새 쪽이 시작됩니다: {', '.join(breaks)}. 내용이 줄어 앞쪽이 비면 swap 짝에 \"pageBreak\": false를 넣어 풉니다.")
    tall = [f"표{f['table']}({len(f['rows'])}개 행, 최대 {f['heightMm']}mm)" for f in findings if f['code'] == 'TALL_ROWS']
    if tall:
        lines.append(f"글보다 많이 높은 행이 있습니다: {', '.join(tall)}. swap의 표 짝(rows)으로 새 내용을 넣으면 맞춰집니다.")
    return lines + [f['message'] for f in findings if f['code'].startswith('PREVIEW_')]
