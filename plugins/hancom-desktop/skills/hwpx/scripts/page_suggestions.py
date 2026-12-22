# SPDX-License-Identifier: Apache-2.0
"""Match measured PDF boundaries to unambiguous swap targets."""
import math
import re
import zipfile
from collections import Counter

import safe_edit as se
from carried_layout import Formats, rows_of
from document_lines import HP, MARKER, NUMBERING, lines_in


def flat(text):
    return ''.join(text.split())


def table_text(page, box):
    return flat(''.join(l['text'] for l in page['lines']
                        if box['top'] <= l['top'] < box['bottom'] and box['x0'] <= l['x'] < box['x1']))


def following(node):
    """The next paragraph that shows something."""
    node = node.getnext()
    while node is not None and node.tag == HP + 'p' and not flat(''.join(node.itertext())) and node.find('.//{*}tbl') is None:
        node = node.getnext()
    return node


def spills(pages, lines, roots, formats, original, top):
    old = {flat(l.text) for l in lines_in([r for _, r in se.sections(original)])} if original else set()
    # Join PDF lines only at actual line boundaries, including wraps exported as separate blocks.
    printed = [l for p in pages for l in p['lines']]
    offsets, words = {}, ''
    for l in printed:
        offsets[len(words)] = l
        words += flat(l['text'])
    starts, tails = {}, {}
    pending = None

    def whole(pos, key):
        return pos in offsets and (pos + len(key) == len(words) or pos + len(key) in offsets)

    keys = [flat(l.text or ''.join(l.node.itertext())) for l in lines]
    seen, places, order = Counter(), {}, []
    for line, key in zip(lines, keys):
        order.append(seen[key])
        outer = next(iter([*line.node.iterancestors(HP + 'p')][::-1]), None)
        if outer is None or flat(''.join(outer.itertext())) != key:  # a one-line box is counted once
            seen[key] += 1
    for n, line in enumerate(lines, 1):
        if line.node.getparent() not in roots:
            continue
        if formats.starts_page(line.node):
            pending = line.text.strip() or f'#{n}'
        key = keys[n - 1]
        if not key:
            continue
        target, pending = pending, None
        if key not in places:  # the same words printed twice are told apart by their order
            places[key] = [m.start() for m in re.finditer(f'(?={re.escape(key)})', words) if whole(m.start(), key)]
        if len(places[key]) != seen[key]:
            continue
        pos = places[key][order[n - 1]]
        end = pos + len(key)
        if target:
            starts[id(offsets[pos])] = target
        if line.objects or '\n' in line.text:
            continue
        for cut in range(1, min(17, len(key))):
            if end - cut in offsets:
                item = dict(line=f'#{n}', text=line.text.strip()[:60], cut=len(offsets[end - cut]['text'].strip()))
                if original and key not in old:
                    item['changed'] = True
                tails[id(offsets[end - cut])] = item
                break

    candidates = []
    for i, p in enumerate(pages):
        here = p['lines']
        if not here:
            count = p.get('images', 0)
            if i and (count or i == len(pages) - 1):
                steps = [b['top'] - a['top'] for a, b in zip(pages[i-1]['lines'][:-1], pages[i-1]['lines'][1:])]
                pitch = max(sorted(steps)[len(steps)//2] if steps else 14, 10)
                need = p['bottom'] - p['top'] - (pages[i-1]['limit'] - (pages[i-1]['bottom'] or top)) if count else 0
                yield dict(page=p['page'], text=f'그림 {count}개' if count else '빈 쪽',
                           needLines=max(1, math.ceil(need / pitch)), shorten=sorted(candidates, key=lambda c: c['cut'])[:5])
            continue
        forced = id(here[0]) in starts
        if forced:
            candidates.clear()
        prev = pages[i - 1]
        nxt = pages[i + 1]['lines'] if i + 1 < len(pages) else []
        first = starts.get(id(nxt[0])) if nxt else None
        table = len(p['tables']) == 1 and table_text(p, p['tables'][0]) == flat(''.join(l['text'] for l in here))
        if (i and not forced and (first or i == len(pages) - 1)
                and prev['bottom'] is not None and prev['bottom'] - top >= .85 * (prev['limit'] - top)
                and p['bottom'] - top <= .15 * (p['limit'] - top)
                and (table or not p['tables'] and len(here) <= 3)):
            pitch = max((b['top'] - a['top'] for a, b in zip(prev['lines'][-3:], prev['lines'][-2:])), default=14)
            need = p['bottom'] - p['top'] - (prev['limit'] - prev['bottom'])
            choices = sorted(candidates, key=lambda c: (not c.get('changed'), c['cut']))
            spill = dict(page=p['page'], text=' '.join(l['text'] for l in here)[:80],
                         needLines=max(1, math.ceil(need / max(pitch, 1))), shorten=choices[:5])
            if first:
                spill['else'] = dict(find=first, pageBreak=False)
            yield spill
        candidates.extend(tails[id(l)] for l in here if id(l) in tails)


def suggest(source, pages, findings, top, gap, overflow, comparison):
    if len(pages) < 2:
        return []
    with zipfile.ZipFile(source) as package:
        header = se.parse(package.read('Contents/header.xml'))
    formats = Formats(header)
    kept = {p.get('id') for p in header.iterfind('.//{*}paraPr')
            if p.find('.//{*}breakSetting[@keepWithNext="1"]') is not None}
    roots = [root for _, root in se.sections(source)]
    lines = lines_in(roots)
    original = Counter(flat(l.text) for l in lines)
    printed = Counter(flat(l['text']) for p in pages for l in p['lines'])
    body = {flat(l.text): l for l in lines if l.node.getparent() in roots and not l.objects}
    thin = {f['page'] for f in findings if f['code'] == 'TABLE_SPLIT_THIN'}
    overflow.extend(spills(pages, lines, roots, formats, comparison, top))
    spill_pages = {item['page'] for item in overflow}
    result = []

    def match(line):
        key = flat(line['text'])
        if key in body and original[key] == printed[key] == 1:
            return body[key]

    def add(line, why, **change):
        result.append(dict(page=p['page'], why=why, pair=dict(find=line.text.strip(), **change)))

    for p, nxt in zip(pages, pages[1:]):
        here, there = p['lines'], nxt['lines']
        if not here or not there:
            continue
        first = match(there[0])
        # Without the break a title and its table would only part again when the table has no room above.
        table = min(nxt['tables'], key=lambda t: t['top'], default=None)
        held = (table and sum(l['bottom'] <= table['top'] for l in there) <= 3
                and table['bottom'] - top > p['limit'] - p['bottom'])
        if (p['page'] not in spill_pages and not held and first and formats.starts_page(first.node) and p['fill'] <= 1 - gap
                and (p['page'] > 1 or len(here) > 3)
                and not re.search('차례|목차', flat(there[0]['text']))):
            add(first, '앞쪽이 크게 비었습니다. 원본에서 일부러 나눈 자리일 수 있습니다.', pageBreak=False)

        split = p['page'] in thin
        if split:
            end, start = p['tables'][-1], nxt['tables'][0]
            here = [l for l in here if l['bottom'] <= end['top']]
            if len(here) < 2 or (here[-2]['bottom'] - top) <= (1 - gap) * (p['limit'] - top):
                continue
            if end['bottom'] - here[-1]['top'] + start['bottom'] - start['top'] > nxt['limit'] - top:
                continue
        if not split:
            title = match(here[-1])
            after = following(title.node) if title else None
            table = after.find('./{*}run/{*}tbl') if after is not None else None
            if (table is not None and here[-1]['visible'] <= 40
                    and flat(there[0]['text']) in flat(''.join(table.find('./{*}tr').itertext()))):
                head = here[-1]
                for previous in reversed(here[-3:-1]):
                    candidate = match(previous)
                    if (not candidate or following(candidate.node) is not title.node or previous['visible'] > 40
                            or not (NUMBERING.match(candidate.text.strip()) or candidate.text.strip().startswith(('[', '【', '□'))
                                    or previous['size'] >= here[-1]['size'] > there[0]['size']
                                    or previous['visible'] <= 20 and not candidate.text.rstrip().endswith(('.', '다')))):
                        break
                    title = candidate
                    head = previous
                # A break cannot help when almost nothing stands above the title.
                if head['top'] - top < .15 * (p['limit'] - top):
                    if p['fill'] <= .3:
                        findings.append(dict(code='TITLE_ALONE', page=p['page'], detail=title.text.strip()[:40]))
                elif not formats.starts_page(title.node):
                    result.append(dict(page=p['page'], why='제목과 표가 갈라졌습니다. 원본에서도 나뉜 자리인지 확인하세요.',
                                       pair=dict(find=f'#{lines.index(title)+1}', pageBreak=True)))
                continue
        last = here[-1]
        title = match(last)
        if not title or last['visible'] > 30:
            continue
        text = title.text.strip()
        if not (MARKER.match(text).group() or NUMBERING.match(text) or last['size'] > there[0]['size'] + 0.1):
            continue
        after = title.node.getnext()
        if after is None or after.tag != HP + 'p' or formats.starts_page(after):
            continue
        table = after.find('./{*}run/{*}tbl')
        if split:
            if table is None or formats.starts_page(title.node):
                continue
            rows = [flat(''.join(row.itertext())) for row in rows_of(table)]
            cut = end['rows']
            repeat = cut + start['rows'] - len(rows)
            if not 0 < cut < len(rows) or repeat not in (0, 1):
                continue
            if (table_text(p, end) == ''.join(rows[:cut])
                    and table_text(nxt, start) == ''.join(rows[:repeat] + rows[cut:])):
                add(title, '표가 한 행만 남기고 나뉘어 제목과 함께 옮길 수 있습니다.', pageBreak=True)
        elif flat(''.join(after.itertext())).startswith(flat(there[0]['text'])):
            if title.node.get('paraPrIDRef') not in kept:
                add(title, '쪽 끝의 제목을 다음 내용과 묶습니다.', keepWithNext=True)
            elif table is not None and not formats.starts_page(title.node):
                add(title, '다음 문단과 묶어도 표가 넘어가 제목부터 새 쪽에서 시작합니다.', pageBreak=True)
    return result
