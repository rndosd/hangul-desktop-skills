# SPDX-License-Identifier: Apache-2.0
"""Compare used HWPX formats by value, independent of document-local IDs."""
from collections import Counter, defaultdict
from hashlib import sha256
from zipfile import ZipFile

import carried_layout as layout
import safe_edit as se
from document_lines import HP, OBJECTS, child, children, common_ends, lines_in, tables_in
from swap_tables import cells_of

SETTINGS = {'secPr', 'colPr', 'header', 'footer', 'pageNum', 'newNum', 'pageHiding'}
SHAPES = OBJECTS - {'tbl'} | {'drawText'}
LABELS = dict(height='크기', textColor='색', shadeColor='음영', fontRef='글꼴', bold='굵게', italic='기울임',
              underline='밑줄', strikeout='취소선', spacing='자간', ratio='장평', horizontal='정렬', vertAlign='세로 정렬',
              left='왼쪽 여백', right='오른쪽 여백', top='위 여백', bottom='아래 여백', intent='들여쓰기',
              lineSpacing='줄 간격', pageBreak='쪽 나눔', pageBreakBefore='문단 앞 쪽 나눔', keepWithNext='다음 문단과 함께',
              faceColor='배경색', cellWidth='칸 너비', width='너비', rowCnt='행 수', colCnt='열 수', rowSpan='행 병합', colSpan='열 병합',
              landscape='용지 방향', applyPageType='적용 쪽', pagePr='용지', borderFill='테두리·배경', tabPr='탭',
              pic='그림', drawText='글상자', rect='사각형', header='머리말', footer='꼬리말', pageNum='쪽 번호',
              hangul='한글', latin='영문', hanja='한자', japanese='일본어', other='기타', symbol='기호', user='사용자')


class Formats:
    def __init__(self, path):
        with ZipFile(path) as z:
            header = se.parse(z.read('Contents/header.xml'))
            used = {x.get('binaryItemIDRef') for x in header.iter() if x.get('binaryItemIDRef')}
            self.media = {n.get('id'): sha256(z.read(n.get('href'))).digest() for n in se.parse(z.read('Contents/content.hpf')).iter()
                          if se.local(n) == 'item' and n.get('href', '').startswith('BinData/')
                          and n.get('id') in used}
        self.nodes = {(se.local(n), n.get('id')): n for n in header.iter() if 'id' in n.attrib}
        self.fonts = {(f.get('lang').lower(), n.get('id')): n.get('face') for f in header.iter()
                      if se.local(f) == 'fontface' for n in children(f, 'font')}
        self.cache = {}

    def ref(self, name, key):
        index = name, key
        if index not in self.cache:
            node = self.nodes.get(index)
            self.cache[index] = ((name, '참조 없음'),)
            if node is not None:
                self.cache[index] = tuple(sorted(self.values(node).items()))
        return self.cache[index]

    def values(self, node, skip=()):
        """Flatten properties so the report can name just the differing leaves."""
        out = {}
        def visit(n, path):
            name = se.local(n)
            if name in skip:
                return
            if not len(n) and not n.attrib:
                out[path] = '있음'
            if n.text and n.text.strip():
                out[path] = n.text
            for k, v in n.attrib.items():
                if k in ('id', 'linkListIDRef', 'linkListNextIDRef'):
                    continue
                if name == 'fontRef':
                    v = self.fonts.get((k, v), '글꼴 없음')
                elif k == 'binaryItemIDRef':
                    v = self.media.get(v, b'')
                elif k == 'idRef' and name == 'heading':
                    kind = {'NUMBER': 'numbering', 'BULLET': 'bullet'}.get(n.get('type'))
                    if not kind:
                        continue
                    out.update((path + '/' + a, b) for a, b in self.ref(kind, v))
                    continue
                elif k.endswith('IDRef'):
                    kind = {'outlineShape': 'numbering', 'memoShape': 'memoPr'}.get(k[:-5], k[:-5])
                    out.update((path + '/' + a, b) for a, b in self.ref(kind, v))
                    continue
                out[path + '/' + k] = v
            counts = Counter()
            for c in n:
                tag = se.local(c)
                counts[tag] += 1
                visit(c, path + '/' + tag + (str(counts[tag]) if counts[tag] > 1 else ''))
        visit(node, se.local(node))
        return out

    def line(self, line, positional=False):
        p = line.node
        para = self.ref('paraPr', p.get('paraPrIDRef', '0')) + tuple((k, p.get(k, '0')) for k in ('pageBreak', 'columnBreak'))
        pieces = [(r['text'], r['char_pr']) for r in line.runs if r['text']]
        if not pieces:
            pieces = [('', r['char_pr']) for r in line.runs] or [('', r.get('charPrIDRef')) for r in children(p, 'run')[-1:]]
        if positional and not pieces:
            pieces = [('', '0')]
        runs = []
        for text, key in pieces:
            style = self.ref('charPr', key or '0')
            if runs and runs[-1][1] == style:
                text = runs.pop()[0] + text
            runs.append((text, style))
        return ('표' if line.kind.startswith('표') else line.kind, para, tuple(runs))

    def table(self, table):
        shape = self.values(table, {'tr', 'caption'})
        shape.pop('tbl/sz/height', None)
        margins = {k: v for k, v in shape.items() if k.startswith('tbl/inMargin/')}
        text, cells = [], []
        for row in layout.rows_of(table):
            for cell in cells_of(row):
                text.append(tuple(layout.own_text(p) for p in cell.iter(HP + 'p')))
                values = {k: v for k, v in self.values(cell, {'subList', 'cellSz', 'cellSpan', 'cellAddr'}).items()
                          if k.startswith(('tc/borderFill', 'tc/cellMargin', 'tc/hasMargin'))}
                values.update(margins)
                cells.append(tuple(sorted(values.items())))
                prefix = f'{len(cells)}칸/'
                sub = child(cell, 'subList')
                values['vertAlign'] = sub.get('vertAlign', '') if sub is not None else ''
                for part in ('cellAddr', 'cellSpan', 'cellSz'):
                    for n in children(cell, part):
                        values.update(('cellWidth' if k == 'width' else k, v) for k, v in n.attrib.items() if k != 'height')
                shape.update((prefix + k, v) for k, v in values.items())
        return tuple(text), shape, cells


def _show(key, value):
    if isinstance(value, bytes):
        return '배경 그림 ' + value.hex()[:8]
    parts = key.split('/')
    name = parts[-1]
    if value is not None and str(value).lstrip('-').isdigit():
        if key == 'charPr/height':
            value = f'{int(value)/100:g}pt'
        elif name in ('left', 'right', 'top', 'bottom', 'cellWidth', 'width', 'height', 'header', 'footer', 'gutter'):
            value = f'{int(value)/layout.HWPUNIT_PER_MM:.1f}mm'
    if name in ('value', 'type', 'color', 'shape') and len(parts) > 1:
        name = parts[-2]
    label = LABELS.get(name, name)
    if 'pagePr' in parts and name in ('width', 'height'):
        label = '용지 너비' if name == 'width' else '용지 높이'
    if 'fontRef' in parts:
        label += ' 글꼴'
    return f'{label} {value if value is not None else "없음"}'


def _diff(old, new):
    a, b = dict(old), dict(new)
    keys = [k for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]
    return tuple(', '.join(dict.fromkeys(_show(k, d.get(k)) for k in keys[:5])) for d in (a, b))


def _read(path, positional=False, dropped=()):
    roots = [r for _, r in se.sections(path)]
    fmt = Formats(path)
    tables = tables_in(roots)
    sections, counts = {}, Counter()
    for i, root in enumerate(roots, 1):
        seen, kept = Counter(), Counter()
        sections[f'{i}구역'] = '있음'
        for n in root.iter():
            name = se.local(n)
            if name in SHAPES:
                counts[name] += 1
            if name in SETTINGS or name == 'autoNum' and n.get('numType') == 'PAGE':
                seen[name] += 1
                if (i, name, seen[name]) in dropped:
                    continue
                kept[name] += 1
                prefix = f'{i}구역/{kept[name]}/'
                sections[prefix + name] = '있음'
                sections.update((prefix + k, v) for k, v in fmt.values(n, {'p'}).items())
    lines = [(line.kind, line.text, fmt.line(line, positional)) for line in lines_in(roots, tables)]
    return sections, counts, lines, [fmt.table(t) for t in tables]


def _characters(runs):
    return [style for words, style in runs for _ in words]


def _table_model(shape, columns):
    model = {k: v for k, v in shape.items() if k.startswith('tbl/')}
    cells = defaultdict(dict)
    for k, v in shape.items():
        index, _, key = k.partition('/')
        if index.endswith('칸'):
            cells[int(index[:-1])][key] = v
    for j, original in enumerate(columns, 1):
        model.update((f'{j}칸/{k}', v) for k, v in cells[original].items())
    return model


def compare(source, result, *, changes=None, breaks=None, rewrites=None, origins=None, copied=(), table_origins=None, dropped=(), relaxed=None):
    """Optional allowances use positions in the saved document, never wording alone.

    origins gives, for each saved line, its original position or the model of a copied line;
    without it a line is compared with the source lines of the same wording.
    """
    old, counts, lines, tables = _read(source, origins is not None, dropped)
    new, actual, saved, output = _read(result, origins is not None)
    problems, total = [], 0

    def issue(kind, where, before, after):
        nonlocal total
        total += 1
        if len(problems) < 20:
            problems.append(dict(kind=kind, where=where, before=str(before), after=str(after)))

    if old != new:
        issue('구역', '[구역]', *_diff(old, new))
    for name in sorted(counts.keys() | actual.keys() | {'tbl'} | set(changes or {})):
        a, b = (len(tables), len(output)) if name == 'tbl' else (counts[name], actual[name])
        if b - a != (changes or {}).get(name, 0):
            issue('표 수' if name == 'tbl' else '개체 수', LABELS.get(name, '표' if name == 'tbl' else name), a, b)

    by_text, paras, chars = defaultdict(list), {}, {}
    for _, text, style in lines:
        by_text[text].append(style)
        paras[style[1]] = None
        chars.update((v, None) for _, v in style[2])
    for i, (kind, text, style) in enumerate(saved):
        where = f'[{kind}] {text[:40]}'
        category, para, runs = style
        allowed = set((breaks or {}).get(i, ()))
        origin = origins[i] if origins else None
        if i in copied:
            allowed |= {'pageBreak', 'pageBreakBefore'}  # a copied look does not copy its page break
        def normalized(p):
            return tuple((k, v) for k, v in p if k.split('/')[-1] not in allowed) if allowed else p
        matches = [] if origins or not text.strip() else by_text.get(text, [])
        if origin is not None:
            _, old_text, (old_kind, old_para, prior) = lines[origin]
            if normalized(old_para) != normalized(para):
                issue('문단', where, *_diff(normalized(old_para), normalized(para)))
            if i not in copied and old_kind != category:
                issue('문단', where, old_kind, category)
            if not text or prior == runs:
                continue
            front, back = (0, 0) if i in copied else common_ends(old_text, text)
            previous = _characters(prior)
            palette = [v for _, v in prior]
            selected = (relaxed or {}).get(i, {})
            for j, value in enumerate(_characters(runs)):
                choices = palette
                if j < front or j >= len(text) - back:
                    choices = [previous[j if j < front else j - len(text)]]
                if value not in choices and value != selected.get(j):
                    issue('글자', f'{where} ({j + 1}번째 글자)', *_diff(choices[0], value))
                    break
            continue
        if matches:
            same = [s for s in matches if s[0] == category]
            if not same:
                issue('문단', where, matches[0][0], category)
                continue
            candidates = [s for s in same if normalized(s[1]) == normalized(para)]
            if not candidates:
                issue('문단', where, *_diff(normalized(same[0][1]), normalized(para)))
            if any(s[2] == runs for s in candidates or same):
                continue
            prior = (candidates or same)[0][2]
            for a, b in zip(prior, runs):
                if a != b:
                    if a[1] != b[1]:
                        issue('글자', where, *_diff(a[1], b[1]))
                    else:
                        issue('글자', where, f'서식 범위 {len(a[0])}자', f'서식 범위 {len(b[0])}자')
                    break
            else:
                issue('글자', where, f'서식 {len(prior)}개', f'서식 {len(runs)}개')
        else:
            if para not in paras and not any(normalized(p) == normalized(para) for p in paras):
                issue('문단', where, *_diff(normalized(next(iter(paras), ())), normalized(para)))
            for _, value in runs:
                if value not in chars:
                    issue('글자', where, *_diff(next(iter(chars), ()), value))

    originals, styles = defaultdict(list), {}
    for text, shape, cells in tables:
        originals[text].append(shape)
        styles.update((v, None) for v in cells)
    for i, (text, shape, cells) in enumerate(output, 1):
        where = f'[표{i}] ' + ' '.join(t for cell in text for t in cell)[:40]
        if table_origins is not None:
            index, columns = table_origins[i]
            model = tables[index - 1][1]
            if i in rewrites:
                model = _table_model(model, columns)
            originals_here = [model]
        else:
            originals_here = originals.get(text)
        if originals_here:
            ignore = (rewrites or {}).get(i, ())
            def filtered(d):
                return {k: v for k, v in d.items() if k.split('/')[-1] not in ignore} if ignore else d
            if not any(filtered(s) == filtered(shape) for s in originals_here):
                issue('표', where, *_diff(filtered(originals_here[0]), filtered(shape)))
        else:
            for j, value in enumerate(cells, 1):
                if value not in styles:
                    issue('표', f'{where} ({j}번째 칸)', *_diff(next(iter(styles), ()), value))
    return dict(status='FORMAT_CHANGED' if total else 'FORMAT_KEPT', problems=problems, problemCount=total)
