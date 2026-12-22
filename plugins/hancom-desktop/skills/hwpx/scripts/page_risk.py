# SPDX-License-Identifier: Apache-2.0
"""Estimate small spills from the source layout before swap drops its line caches."""
import re
from collections import Counter, defaultdict
from math import ceil

from document_lines import HP, child, children, keep_marker, number

NUMBER = re.compile(r'[+−-]?\d+(?:,\d{3})*(?:[./-]\d+)*\.?')
GUIDE = re.compile(r'예시|예\s*[:)]|작성|입력|기재|선택|적어|쓰세요|바랍니다|○○|△△|_{2,}|홍길동')


def too_wide(line, styles):
    cell = line.cell
    if len(children(child(cell, 'subList'), 'p')) != 1:
        return False
    margin = child(cell, 'cellMargin')
    if cell.get('hasMargin') == '0':
        margin = child(cell.getparent().getparent(), 'inMargin')
    width = number(child(cell, 'cellSz'), 'width') - number(margin, 'left') - number(margin, 'right')
    used = 0
    for run in line.runs:
        style = styles.get(run['char_pr'])
        if style is None or not run['text']:
            continue
        height = number(style, 'height') * number(child(style, 'relSz'), 'latin', 100) / 100
        ratio = number(child(style, 'ratio'), 'latin', 100) / 100
        spacing = number(child(style, 'spacing'), 'latin') / 100
        used += height * (units(run['text']) * ratio + len(run['text']) * spacing)
    return width > 0 and used > width * 1.12


def value_notes(doc, lines):
    styles = {p.get('id'): p for p in doc.doc.parts.headers[0].element.iterfind('.//{*}charPr')}
    groups = defaultdict(list)
    notes, warnings = [], []
    for i, line in enumerate(lines, 1):
        if not line.text.strip() or line.story:
            continue
        old = doc.original.get(line.node)
        if line.table and old != line.text and NUMBER.fullmatch(line.text.strip()) and too_wide(line, styles):
            warnings.append(f"{line.kind}의 '{line.text}'이 칸 너비를 넘어 두 줄로 나뉠 수 있습니다.")
        if line.table and (line.row == 1 or line.cell.get('header') == '1'):
            continue
        if not line.table and line.node.getparent() not in doc.roots:
            continue
        style = styles.get(next((r['char_pr'] for r in line.runs if r['text'].strip()), None))
        if style is not None:
            groups[line.table or line.node.getparent()].append((i, line, style.get('textColor', '#000000').upper()))
    for group in groups.values():
        color, count = Counter(c for _, _, c in group).most_common(1)[0]
        if count * 2 <= len(group):
            continue
        for i, line, actual in group:
            old = doc.original.get(line.node)
            if (actual == color or old is None or old == line.text or old.strip() and not GUIDE.search(old)):
                continue
            note = dict(line=f'#{i}', value=line.text, color=actual)
            # like is available for new paragraphs. Only replace a plain body paragraph this way.
            if not line.table and not doc.form and not line.objects and not list(line.node.iter(HP + 'ctrl')):
                peers = [(abs(i-j), j) for j, other, c in group if c == color and not other.objects
                         and other.node.get('paraPrIDRef') == line.node.get('paraPrIDRef')
                         and keep_marker(other.text, line.text) == line.text]
                if (peers and line.node.getprevious() is not None and line.node.find('.//{*}secPr') is None
                        and line.node.get('pageBreak') != '1' and '\n' not in line.text):
                    note['pairs'] = [dict(after=f'#{i}', add=[line.text], like=f'#{min(peers)[1]}'),
                                     dict(find=f'#{i}', delete=True)]
            notes.append(note)
    return notes, warnings


def message(risks=(), spills=()):
    """One ready sentence per place, so the person hears it even when nobody can open Hangul."""
    def end(text):
        return "'" + (text[:24] + '…' if len(text) > 24 else text) + "'"
    out = []
    for r in risks:
        why = ', '.join(f"{end(c['text'])}(약 {c['cut']}자 줄이거나 옆 줄과 합치면 들어감)" for c in r['causes'][:2])
        out.append(f"{end(r['text'])}이 다음 쪽으로 밀릴 수 있습니다. 늘어난 줄: {why}")
    for s in spills:
        if s['text'] == '빈 쪽' or re.fullmatch(r'그림 \d+개', s['text']):
            out.append(f"{s['page']}쪽이 비었습니다. 쪽 나눔을 확인하세요." if s['text'] == '빈 쪽'
                       else f"{s['page']}쪽에 {s['text']}만 넘어갔습니다. 앞쪽에서 {s['needLines']}줄쯤 줄이거나 그림 위치를 확인하세요.")
            continue
        why = ', '.join(f"{end(c['text'])} 약 {c['cut']}자" for c in s['shorten'][:2])
        out.append(f"{s['page']}쪽에 {end(s['text'])}만 넘어가 거의 비었습니다. 앞쪽에서 {s['needLines']}줄을 줄이면 들어갑니다" + (f'. 줄일 만한 곳: {why}' if why else ''))
    return out


def snapshot(doc, formats):
    groups, segments = [], {}
    for root in doc.roots:
        page = root.find('.//{*}pagePr')
        if page is None:
            continue
        margin = page.find('{*}margin')
        if margin is None:
            continue
        height = number(page, 'height') - sum(number(margin, k) for k in ('top', 'bottom', 'header', 'footer'))
        for i, p in enumerate(root.iterchildren(HP + 'p')):
            if not i or formats.starts_page(p):
                groups.append((height, [], []))
            groups[-1][1].append(p)
            segments[p] = p.findall('./{*}linesegarray/{*}lineseg')
    return groups, segments


def risks(doc, layout, lines):
    groups, segments = layout
    owners = {p: current for _, old, current in groups for p in old}
    numbers = {}
    for i, line in enumerate(lines, 1):
        p = line.node
        if p.getparent() in doc.roots:
            numbers[p] = i, line
            group = owners.get(p, owners.get(p.getprevious()))
            if group is not None:
                group.append(p)
                owners[p] = group
    header = doc.doc.parts.headers[0].element
    gaps = {pr.get('id'): sum(number(pr.find('.//{*}' + k), 'value') for k in ('prev', 'next'))
            for pr in header.iterfind('.//{*}paraPr')}
    result = []
    for height, old, current in groups:
        risk = estimate(height, old, current, doc, numbers, segments, gaps)
        if risk:
            result.append(risk)
    return result


def units(text):
    return sum(1 if ord(c) > 0x2E7F else .5 for c in text)


def estimate(height, old, current, doc, numbers, segments, gaps):
    if not current or any(p in doc.breaks for p in current):
        return
    bottom = previous = -1
    for p in old:
        if not segments[p] or (doc.line_of[p].objects and
                               (p not in numbers or p.find(HP + 'linesegarray') is None)):
            return
        for s in segments[p]:
            y, size = number(s, 'vertpos', -1), number(s, 'vertsize')
            if y < 0 or size <= 0 or y + size > height or y == previous:
                return
            if number(s, 'horzsize') <= 0 and not doc.line_of[p].objects:
                return
            if y < previous:  # automatic page boundary
                bottom = 0
            previous, bottom = y, max(bottom, y + size)

    growth = extra = edits = 0
    causes = []
    for p in old + [p for p in current if p not in segments]:
        added, removed = p not in segments, p not in numbers
        i, line = numbers.get(p, (0, None))
        if not removed and not added and line.text == doc.original[p]:
            continue
        model = doc.lines[doc.origins[p]].node
        rows = segments.get(model)
        if not rows or doc.line_of[model].objects:
            return
        s = rows[-1]
        size = number(s, 'textheight') or number(s, 'vertsize')
        step = number(s, 'vertsize') + number(s, 'spacing')
        if size <= 0 or step <= 0 or s.get('spacing') is None or number(s, 'horzsize') < size:
            return
        capacity = number(s, 'horzsize') / size
        text = '' if removed else line.text
        width = units(text)
        if not added:
            capacity = max(capacity, units(doc.original[p]) / len(rows))
        count = 0 if removed else max(1, ceil(width / capacity))
        before = 0 if added else len(rows)
        delta = count - before
        edits += max(1, abs(delta))
        extra += delta
        growth += delta * step + (added - removed) * gaps.get(model.get('paraPrIDRef'), 0)
        if delta > 0:
            cut = ceil((width - (count - 1) * capacity) * len(text) / max(width, 1))
            causes.append(dict(line=f'#{i}', text=text.strip()[:60], cut=cut))
    if edits <= 5 and 0 < extra <= 5 and growth > height - bottom:
        last = current[-1]
        text = numbers[last][1].text or ''.join(last.itertext())
        if last in segments and text == doc.original[last] and not doc.line_of[last].objects:
            text = text[number(segments[last][-1], 'textpos'):]
        return dict(text=text.strip()[:80], extraLines=extra, causes=causes,
                    note='원본 배치로 어림한 값입니다. cut은 한 줄 줄이는 데 필요한 대략적인 글자 수입니다.')
