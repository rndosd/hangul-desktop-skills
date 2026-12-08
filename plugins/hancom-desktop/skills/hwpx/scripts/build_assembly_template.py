"""Build an assembly template from one source HWPX (build tool; also the "register my form" helper).

Input is a part map (tools/assembly-maps/<id>.json): part name -> source paragraph range, kind,
heading level or table rows. Installed Hangul block-saves every range (assembly_native.ps1);
this tool then rewrites each saved part so that no source wording ships:
  fonts        every legacy (HFT) face a character format names becomes TrueType 바탕
  text parts   the text after the leading spaces and symbol becomes one plain run holding the
               part's placeholder, in the character format of the first body character
  item parts   left aligned, plus a "-deep" variant that adds deepIndentHwp to the left margin
               (the source indents items under a level-3 heading by that much). Hangul renders a
               wrapping text in each and the hanging indent is set so wrapped lines start under
               the first body character
  table parts  headerRows rows stay (default 1) and one unit of unitRows rows (default 1; cells
               may merge inside it) is kept empty for native_assembly to repeat per outline row;
               "repeat": false keeps a fixed table filled once; "unitRow" (body row index) picks another
               source row as the unit. Optionally resized first (map
               "size": width, row and character height, holder margins) so tables from different
               source pages match. Every cell wraps by word, and a prefixed first column is left
               aligned with a hanging indent ("prefixColumn" names another column for the prefix)
               calibrated like the items; the holding paragraph gets at least 100% line spacing so
               the next line clears a grown table
  chapter box  kept with the next paragraph, like headings. Hangul renders calibration strings
               in the box; the measured character advances let the renderer size it to each title
and writes manifest.json (schema hwpx.assembly-template.v1) with file hashes.
Requires Windows, Hangul and the reviewed security module of the installed skill.

A part with "replace" swaps exact source texts for placeholders in their own runs (titles held in
table cells, or number and title in separate runs; a prepared source may already hold placeholders),
"fitTitleCell" lets native_assembly widen that title's cell, and "pageBreakBefore" starts it on a new
page. "fromAltSource" parts come from the map's altSource (the original of a prepared source), and the
map's "rules" override the default page numbering, section and spacer rules ("textBeforeFirstChapter"
lets an outline open with bars and text). Other part options: "tableAsChar" saves a floating table from a
copy where it sits in the line, "keepFaces" keeps a cover's display faces, "dropPictures" removes its pictures (a logo), "dropHeaderFooter" its header and footer, "context": "after-<kind>" marks a
spacing variant used right after an outline node of that kind, table "role" (schedule, grid, steps, targets,
indicators) and "columns" (names of the unit cells) let an outline pick a table by role, table "headerRequired" makes an outline give
its own header (the source's header names that document's subject), table "fixedTexts" cells (step arrows) keep
their text and take no value, and table "holderLineSpacing" sets the holding line's spacing. Table "footerRows" keeps the source's last rows (a total or remarks
row) once after the repeated units; its "footerLabels" cells (계) keep their text, the rest take outline values.
A "block" part keeps a source range as it is (an irregular table, a paragraph with footnotes) and lists its texts,
numbered-looking lines and date-like texts for review. Table "labelColumn" (a fixed table whose rows are named, such as 운영 요일 · 운영 시간) keeps that column's names
and records each row's value cell count, so an outline can fill the table by row name.
Item parts take "baseLeftHwp" (left margin; a "-" drawn under ○ with "context": "after-item" starts under
the ○ text). "spaceBeforeHwp" sets the room above any part's first paragraph (more for higher ranks).
"keepWithNext": false leaves a heading or subhead
unbound to the next paragraph (a source that writes body lists as □ or "1. 기간: ..." lines). A cover field
may name a list of placeholders that take the same value.

Usage: build_assembly_template.py MAP SOURCE.hwpx WORK_DIR [--out DIR] [--alt-source ORIGINAL.hwpx] [--render-source PDF]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import statistics
import subprocess
import zipfile
from pathlib import Path

from lxml import etree
import assembly_grid

from normalize_template_layout import substitute_fonts

HERE = Path(__file__).resolve().parent
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # no console window taking the screen focus per Hangul step
TEMPLATES = HERE.parent / 'assets/document-templates/assembly'  # the skill's own templates (the repository's when built there)
HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
HH = '{http://www.hancom.co.kr/hwpml/2011/head}'
HC = '{http://www.hancom.co.kr/hwpml/2011/core}'
PREFIX = {'cover': r'\s*', 'chapter_first': r'\s*', 'chapter': r'\s*', 'heading': r'\s*',
          'item': r'\s*◦\s*', 'dash': r'\s*-\s*', 'dot': r'\s*‧\s*', 'note': r'\s*※\s*', 'arrow': r'\s*⇒\s*', 'subhead': r'\s*□?\s*',
          'lead': r'\s*\uf06d\s*'}
ITEM_KINDS = ('item', 'dash', 'dot', 'note', 'arrow', 'lead')
# Short strings stay on one line; every string ends in 가 so its last character has a successor.
CALIBRATION = ['가가0123456789가', '.,·‧()-~/:%「」ㆍ가', 'ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ가', 'ABCDEFGHIJKLM가',
               'NOPQRSTUVWXYZ가', 'abcdefghijklm가', 'nopqrstuvwxyz가', "&+=[]'\"!?가 가"]
CALIBRATION_BOX_HWP = 46000
WRAP_TEXT = '가나다라마바사 아자차카타 ' * 10
SYMBOL = {'item': '◦', 'dash': '-', 'dot': '‧', 'note': '※', 'arrow': '⇒', 'lead': '\uf06d'}
PDF_SYMBOL = {'lead': 'm'}  # the lead symbol is Wingdings, whose PDF text is the letter it is mapped on
TITLE_KINDS = ('chapter_first', 'chapter', 'heading', 'task', 'subhead', 'summary', 'summary_chapter')
DEFAULT_RULES = {'spacerBeforeLaterChapters': True, 'bodyStartsNewSection': True,
                 'pageNumbers': {'position': 'BottomCenter', 'format': 'Digit', 'sideChar': '-'}, 'deepItemsUnderHeadingLevel': 3}
TRUETYPE_FACE = '바탕'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def flat(values):
    """Cover fields name one placeholder or a list of them (the same value in several places)."""
    return [p for value in values for p in (value if isinstance(value, list) else [value])]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def native(plan, work, name):
    if not plan.get('blocks') and not plan.get('renders'):
        return  # nothing to save or print: Hangul is not opened
    plan_path = work / f'{name}.json'
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')
    argv = ['powershell', '-NoProfile', '-STA', '-File', str(HERE / 'assembly_native.ps1'), '-PlanPath', str(plan_path)]
    done = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8-sig', errors='replace', creationflags=NO_WINDOW)
    (work / f'{name}.result.json').write_text(done.stdout + done.stderr, encoding='utf-8')
    need(done.returncode == 0, f'Hangul step {name} failed: {done.stdout[-600:]} {done.stderr[-600:]}')


def text_of(element):
    return ''.join(t.text or '' for t in element.iter(HP + 't'))


def set_placeholder(paragraph, pattern, placeholder):
    """Keep the leading prefix runs; the body becomes one run holding the placeholder."""
    pieces = [(run, t) for run in paragraph.findall(HP + 'run') for t in run.findall(HP + 't')]
    full = ''.join(''.join(t.itertext()) for _, t in pieces)
    start = re.match(pattern, full).end()
    need(full[start:].strip(), f'no body text after the prefix: {full!r}')
    offset, placed = 0, False
    for run, t in pieces:
        text = ''.join(t.itertext())
        if placed:
            run.remove(t)
            if len(run) == 0:
                run.getparent().remove(run)
        elif offset + len(text) > start:
            if len(t):
                need(start - offset <= len(t.text or '') and all(child.tag in {HP+'tab', HP+'lineBreak'} for child in t),
                     f'inline control inside the prefix run: {full!r}')
                for child in list(t):
                    t.remove(child)  # the replaced body after the prefix contained a tab or hard line break

            t.text = text[:start - offset] + placeholder
            if start == offset and start:
                # Hangul inserts replacement text in the format of the character before the
                # selection, so the last prefix character moves into the placeholder's run.
                before = next(piece for piece in reversed(pieces[:pieces.index((run, t))]) if piece[1].text)[1]
                before.text, t.text = before.text[:-1], before.text[-1] + t.text
            placed = True
        offset += len(text)
    for lines in paragraph.findall(HP + 'linesegarray'):
        paragraph.remove(lines)
    return full


def replace_text(section, original, placeholder):
    """Swap one exact source text for a placeholder inside its run (text or the tail after an inline control)."""
    matches = []
    for paragraph in section.iter(HP + 'p'):
        slots = []
        for run in paragraph.findall(HP + 'run'):
            for el in run.findall(HP + 't'):
                slots.extend([(el, 'text'), *((child, 'tail') for child in el)])
        values = [getattr(el, field) or '' for el, field in slots]
        joined = ''.join(values)
        for hit in re.finditer(re.escape(original), joined):
            matches.append((slots, values, hit.span()))
    need(len(matches) == 1, f'{original!r} appears {len(matches)} times; one is required')
    slots, values, (start, end) = matches[0]
    offset = 0
    for (el, field), value in zip(slots, values):
        left, right = max(start-offset, 0), min(end-offset, len(value))
        if left < right:
            replacement = placeholder if offset <= start < offset + len(value) else ''
            setattr(el, field, value[:left] + replacement + value[right:])
        offset += len(value)


def keep_with_next(header, paragraph):
    """Give the paragraph its own format copy that stays with the next paragraph (titles never end a page)."""
    shapes = header.find(f'.//{HH}paraProperties')
    clone = copy.deepcopy(shapes.find(f'{HH}paraPr[@id="{paragraph.get("paraPrIDRef")}"]'))
    clone.set('id', str(max(int(s.get('id')) for s in shapes) + 1))
    clone.find(HH + 'breakSetting').set('keepWithNext', '1')
    shapes.append(clone)
    shapes.set('itemCnt', str(len(shapes)))
    paragraph.set('paraPrIDRef', clone.get('id'))


def shape_of(header, section, paragraph):
    """The paragraph format of a part paragraph; the block-save trailer paragraph must not share it."""
    pid = paragraph.get('paraPrIDRef')
    need(section.findall(HP + 'p')[-1].get('paraPrIDRef') != pid or section.findall(HP + 'p')[-1] is paragraph, f'paragraph format {pid} is shared with the trailer')
    return header.find(f'.//{HH}paraPr[@id="{pid}"]')


def shape_margin(shape, name, value=None):
    if value is None:
        return int(shape.find(f'.//{HP}case/{HH}margin/{HC}{name}').get('value'))
    for branch, scale in (('case', 1), ('default', 2)):  # the compatibility branch stores doubled values
        shape.find(f'.//{HP}{branch}/{HH}margin/{HC}{name}').set('value', str(value * scale))


def margin(header, section, paragraph, name, value=None):
    """Read or set one paragraph margin (left, intent) of a paragraph format used only by this paragraph."""
    pid = paragraph.get('paraPrIDRef')
    need(sum(p.get('paraPrIDRef') == pid for p in section.iter(HP + 'p')) == 1, f'paragraph format {pid} is shared')
    return shape_margin(shape_of(header, section, paragraph), name, value)


def own_shape(header, pid, word_wrap=True):
    """A copy of paragraph format pid under a new id, so cells can change it without touching other paragraphs.
    Cells wrap by word unless the table keeps its source's wrap (table "keepWrap": a registered source's cells
    packed character by character would grow)."""
    shapes = header.find(f'.//{HH}paraProperties')
    clone = copy.deepcopy(shapes.find(f'{HH}paraPr[@id="{pid}"]'))
    clone.set('id', str(max(int(s.get('id')) for s in shapes) + 1))
    shapes.append(clone)
    shapes.set('itemCnt', str(len(shapes)))
    # In OWPML BREAK_WORD for non-Latin text is Hangul's word wrap (어절); KEEP_WORD breaks between characters.
    if word_wrap:
        clone.find(HH + 'breakSetting').attrib.update({'breakLatinWord': 'KEEP_WORD', 'breakNonLatinWord': 'BREAK_WORD'})
    return clone


def resize_table(table, header_xml, size):
    """Give a table part another part's measures (map "size"): total width with columns scaled in proportion,
    every row's height and the character height of every cell. Tables block-saved from different pages of
    one source can differ in these, which shows when an outline puts them side by side."""
    rows = table.findall(HP + 'tr')
    need(all(cell.find(HP + 'cellSpan').attrib == {'colSpan': '1', 'rowSpan': '1'} for row in rows for cell in row.findall(HP + 'tc')),
         'table size applies to tables without merged cells')
    widths = [int(cell.find(HP + 'cellSz').get('width')) for cell in rows[0].findall(HP + 'tc')]
    total = size.get('widthHwp', sum(widths))  # each measure is optional
    scaled = [round(w * total / sum(widths)) for w in widths]
    scaled[-1] += total - sum(scaled)
    chars, clones = header_xml.find(f'.//{HH}charProperties'), {}
    if 'columnWidthsHwp' in size:
        need(sum(size['columnWidthsHwp']) == total and len(size['columnWidthsHwp']) == len(widths), 'columnWidthsHwp must fill the table width')
        scaled = size['columnWidthsHwp']
    if 'outMarginHwp' in size:
        table.find(HP + 'outMargin').attrib.update({k: str(v) for k, v in size['outMarginHwp'].items()})
    for row in rows:
        for column, cell in enumerate(row.findall(HP + 'tc')):
            cell.find(HP + 'cellSz').set('width', str(scaled[column]))
            if 'rowHeightHwp' in size:
                cell.find(HP + 'cellSz').set('height', str(size['rowHeightHwp']))
            if 'charHeight' not in size:
                continue
            for run in cell.iter(HP + 'run'):
                old = run.get('charPrIDRef')
                if old not in clones:
                    clone = copy.deepcopy(chars.find(f'{HH}charPr[@id="{old}"]'))
                    clone.set('id', str(max(int(c.get('id')) for c in chars) + 1))
                    clone.set('height', str(size['charHeight']))
                    chars.append(clone)
                    clones[old] = clone.get('id')
                run.set('charPrIDRef', clones[old])
    chars.set('itemCnt', str(len(chars)))
    table.find(HP + 'sz').set('width', str(total))


def first_column_shape(header, section, header_rows, column=0):
    """Paragraph format of the first unit cell in the prefixed column; normalize_table gives that cell its own."""
    cell = next(section.iter(HP + 'tbl')).findall(HP + 'tr')[header_rows].findall(HP + 'tc')[column]
    return header.find(f'.//{HH}paraPr[@id="{cell.find(f"{HP}subList/{HP}p").get("paraPrIDRef")}"]')


def row_span(cell):
    address, span = cell.find(HP + 'cellAddr'), cell.find(HP + 'cellSpan')
    return int(address.get('rowAddr')), int(address.get('rowAddr')) + int(span.get('rowSpan'))


def unsqueezed(header_xml, char_id):
    """A character format like char_id with no negative letter spacing: a source author tightens the spacing of a
    cell to fit its own text on one line, which would cramp every outline value."""
    chars = header_xml.find(f'.//{HH}charProperties')
    original = chars.find(f'{HH}charPr[@id="{char_id}"]')
    spacing = original.find(HH + 'spacing')
    if spacing is None or all(int(v) >= 0 for v in spacing.attrib.values()):
        return char_id
    clone = copy.deepcopy(original)
    clone.set('id', str(max(int(c.get('id')) for c in chars) + 1))
    clone.find(HH + 'spacing').attrib.update({k: '0' for k, v in spacing.attrib.items() if int(v) < 0})
    chars.append(clone)
    chars.set('itemCnt', str(len(chars)))
    return clone.get('id')


def value_character_style(paragraphs, first_run):
    """A leading spacer can have its own tiny face. Prefer the style used by actual cell text."""
    def visible_length(run):
        value = ''.join(assembly_grid.inline_text(t) for t in run.findall(HP + 't'))
        return len(''.join(value.split()))

    initial = first_run.get('charPrIDRef')
    if visible_length(first_run):
        return initial
    lengths = {}
    for paragraph in paragraphs:
        for run in paragraph.findall(HP + 'run'):
            length = visible_length(run)
            if length:
                style = run.get('charPrIDRef')
                lengths[style] = lengths.get(style, 0) + length
    return max(lengths, key=lengths.get) if lengths else initial


def normalize_table(section, header_xml, spec):
    """Keep the header rows, one unit (unitRows rows that repeat, merges allowed inside it) and the last footerRows
    rows (a total or remarks row drawn once after the units), empty the unit and the footer's value cells.
    Footer cells holding one of footerLabels (계, 합계) keep their text and take no outline value."""
    table = next(section.iter(HP + 'tbl'))
    captions = table.findall(HP + 'caption')
    if captions:
        need(len(captions) == 1, 'multiple captions on one table')
        caption = captions[0]
        sub = caption.find(HP + 'subList')
        paragraphs = sub.findall(HP + 'p') if sub is not None else []
        need(len(caption) == 1 and paragraphs and len(sub) == len(paragraphs),
             'table caption needs plain paragraphs')
        for paragraph in paragraphs:
            runs = paragraph.findall(HP + 'run')
            need(runs and all(c.tag in (HP + 'run', HP + 'linesegarray') for c in paragraph)
                 and all(t.tag == HP + 't' and not len(t) for run in runs for t in run),
                 'table caption contains a field, number or other unsupported control')
        # Retain the caption box, paragraph and first text face as an empty input slot.
        for paragraph in paragraphs[1:]:
            sub.remove(paragraph)
        paragraph = paragraphs[0]
        first = next((r for r in paragraph.findall(HP + 'run') if text_of(r).strip()), paragraph.find(HP + 'run'))
        for child in list(paragraph):
            if child is not first:
                paragraph.remove(child)
        for child in list(first):
            first.remove(child)
    heads, size, feet = spec.get('headerRows', 1), spec.get('unitRows', 1), spec.get('footerRows', 0)
    rows = table.findall(HP + 'tr')
    need(len(rows) >= heads + size + feet, 'table has fewer rows than headerRows + unitRows + footerRows')
    pick = spec.get('unitRow', 0)  # the body row whose look the units take (a source may highlight its first row)
    if pick:
        need(heads + pick + size <= len(rows) - feet and all(row_span(c)[1] - row_span(c)[0] == 1 for r in rows[heads:len(rows) - feet]
                                                            for c in r.findall(HP + 'tc')), 'unitRow needs single-row units in range')
        for row in rows[heads:heads + pick]:
            table.remove(row)
        for row in rows[heads + pick:]:  # the rows after the dropped ones move up
            for cell in row.findall(HP + 'tc'):
                address = cell.find(HP + 'cellAddr')
                address.set('rowAddr', str(int(address.get('rowAddr')) - pick))
        rows = rows[:heads] + rows[heads + pick:]
    for row in rows[heads + size:len(rows) - feet]:
        table.remove(row)
    for row in rows[len(rows) - feet:]:  # footer rows follow the unit directly
        for cell in row.findall(HP + 'tc'):
            address = cell.find(HP + 'cellAddr')
            address.set('rowAddr', str(int(address.get('rowAddr')) - (len(rows) - feet) + heads + size))
    rows = rows[:heads + size] + rows[len(rows) - feet:]
    for row in rows:
        for cell in row.findall(HP + 'tc'):
            top, bottom = row_span(cell)
            need(bottom <= heads or heads <= top and bottom <= heads + size or heads + size <= top,
                 'a merged cell crosses the header, unit or footer boundary')
    if spec.get('size'):
        resize_table(table, header_xml, spec['size'])
    if heads and 'rowHeightHwp' not in spec.get('size', {}):
        # The kept unit row is one sample row of the source, often a tall one; as a minimum height it would make
        # every outline row that tall. Unit rows start at the header row's height and grow with their text.
        line = min(int(c.find(HP + 'cellSz').get('height')) for r in rows[:heads] for c in r.findall(HP + 'tc') if row_span(c)[1] - row_span(c)[0] == 1)
        for row in rows[heads:]:
            for cell in row.findall(HP + 'tc'):
                top, bottom = row_span(cell)
                measure = cell.find(HP + 'cellSz')
                measure.set('height', str(min(int(measure.get('height')), line * (bottom - top))))
    header_cells = [cell for row in rows[:heads] for cell in row.findall(HP + 'tc')]
    unit_cells = [cell for row in rows[heads:heads + size] for cell in row.findall(HP + 'tc')]
    footer_cells = [cell for row in rows[heads + size:] for cell in row.findall(HP + 'tc')]
    # Cells holding one of fixedTexts (the arrows of a step flow) keep their text and take no outline value, and so do
    # the cells of labelColumn in a fixed table whose rows are named (운영 요일, 운영 시간): each such row is recorded
    # with its value cell count, so an outline can fill the table by row name.
    column = spec.get('labelColumn')
    def is_label(cell):
        return column is not None and cell.find(HP + 'cellAddr').get('colAddr') == str(column)
    fixed = [i for i, cell in enumerate(unit_cells) if text_of(cell).strip() in spec.get('fixedTexts', []) or is_label(cell)]
    row_labels = []
    if column is not None:
        need(not spec.get('repeat', True), 'labelColumn needs a fixed table ("repeat": false)')
        for row in rows[heads:heads + size]:
            cells = row.findall(HP + 'tc')
            names = [text_of(c).strip() for c in cells if is_label(c)]
            need(len(names) == 1 and names[0], f'every unit row needs one named label cell in column {column}')
            row_labels.append(dict(label=names[0], cells=sum(not is_label(c) and text_of(c).strip() not in spec.get('fixedTexts', []) for c in cells)))
        need(len({r['label'] for r in row_labels}) == len(row_labels), 'row labels must differ')
    unit_cells = [cell for i, cell in enumerate(unit_cells) if i not in fixed]
    labels = [i for i, cell in enumerate(footer_cells) if text_of(cell).strip() in spec.get('footerLabels', [])]
    footer_values = [cell for i, cell in enumerate(footer_cells) if i not in labels]
    header = [text_of(cell) for cell in header_cells]
    for cell in header_cells:
        for paragraph in cell.iter(HP + 'p'):
            paragraph.set('paraPrIDRef', own_shape(header_xml, paragraph.get('paraPrIDRef'), not spec.get('keepWrap')).get('id'))
    empty_styles = {}
    for index, cell in enumerate(unit_cells + footer_values):
        sub = cell.find(HP + 'subList')
        if sub.get('lineWrap') == 'SQUEEZE':  # "한 줄로 입력" shrinks a long outline value to fit one line
            sub.set('lineWrap', 'BREAK')
        paragraphs = sub.findall(HP + 'p')
        first_run = paragraphs[0].find(HP + 'run')
        original_style = first_run.get('charPrIDRef')
        value_style = original_style
        if index < len(unit_cells) and spec.get('repeat', True):
            value_style = value_character_style(paragraphs, first_run)
            if value_style != original_style:
                empty_styles[str(index)] = unsqueezed(header_xml, original_style)
        for extra in paragraphs[1:]:
            sub.remove(extra)
        keep = paragraphs[0]
        runs = keep.findall(HP + 'run')
        for child in list(keep):
            if child is not runs[0]:
                keep.remove(child)
        for child in list(runs[0]):
            runs[0].remove(child)
        runs[0].set('charPrIDRef', unsqueezed(header_xml, value_style))
        shape = own_shape(header_xml, keep.get('paraPrIDRef'), not spec.get('keepWrap'))
        if cell.find(HP + 'cellAddr').get('colAddr') == str(spec.get('prefixColumn', 0)) and spec.get('firstColumnPrefix') and int(cell.find(HP + 'cellAddr').get('rowAddr')) < heads + size:
            shape.find(HH + 'align').set('horizontal', 'LEFT')  # justified lines widen the space after the prefix
            shape_margin(shape, 'intent', 0)  # calibrate_hanging measures and sets the hanging indent
        keep.set('paraPrIDRef', shape.get('id'))
    table.set('rowCnt', str(len(rows)))
    heights = [min((int(c.find(HP + 'cellSz').get('height')) for c in row.findall(HP + 'tc') if row_span(c)[1] - row_span(c)[0] == 1), default=0)
               for row in rows]
    table.find(HP + 'sz').set('height', str(sum(heights)))  # rows dropped; Hangul lays out the real height
    return dict(headerRows=heads, unitRows=size, headerCells=len(header_cells), unitCells=len(unit_cells),
                **({'caption': True} if captions else {}),
                **({'emptyValueStyles': empty_styles} if empty_styles else {}),
                repeat=spec.get('repeat', True), header=header, **({'fixedCells': fixed} if fixed else {}),
                **({'footerRows': feet, 'footerCells': len(footer_values), 'footerLabelCells': labels} if feet else {}),
                **({'rowLabels': row_labels} if row_labels else {}),
                role=spec.get('role', 'grid'), **({'columns': spec['columns']} if spec.get('columns') else {}),
                **({'firstColumnPrefix': spec['firstColumnPrefix']} if spec.get('firstColumnPrefix') else {}),
                **({'prefixColumn': spec['prefixColumn']} if spec.get('prefixColumn') else {}),
                **({'headerRequired': True} if spec.get('headerRequired') else {}))


def blank_png():
    import pymupdf
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
    pixmap.clear_with(255)
    return pixmap.tobytes('png')


def write_part(raw, target, section, header, preview=None, extra_sections=None):
    with zipfile.ZipFile(raw) as package:
        infos = package.infolist()
        data = {info.filename: package.read(info) for info in infos}
    data['Contents/section0.xml'] = etree.tostring(section, xml_declaration=True, encoding='UTF-8', standalone=True)
    for name, extra in (extra_sections or {}).items():
        data[name] = etree.tostring(extra, xml_declaration=True, encoding='UTF-8', standalone=True)
    hpf = data['Contents/content.hpf'].decode('utf-8')
    hpf = re.sub(r'<opf:title[^>]*?(?:/>|>.*?</opf:title>)', '<opf:title/>', hpf, flags=re.S)
    hpf = re.sub(r'(<opf:meta name="(?:creator|lastsaveby)" content="text">)[^<]*', r'\1', hpf)
    extra_names = sorted((n for n in data if re.fullmatch(r'Contents/section[1-9]\d*\.xml', n)),
                         key=lambda n: int(re.search(r'\d+', n).group()))
    retained = [section]
    section_roots = [section, header] + [etree.fromstring(data[n]) for n in extra_names]
    used = {el.get('binaryItemIDRef') for root in section_roots for el in root.iter() if el.get('binaryItemIDRef')}
    for item in re.findall(r'<opf:item [^>]*?href="BinData/[^"]*"[^>]*/>', hpf):  # images no paragraph shows
        name = re.search(r'id="([^"]*)"', item).group(1)
        if name not in used:
            hpf = hpf.replace(item, '')
            href = re.search(r'href="([^"]*)"', item).group(1)
            infos = [info for info in infos if info.filename != href]
    # A block that ends where the source's next section starts is saved with that section's empty first
    # paragraph as a section of its own; inserted, it adds an empty page before the next section break.
    for name, extra in zip(extra_names, section_roots[2:]):
        controls = ('tbl', 'pic', 'container', 'rect', 'ole', 'footNote', 'endNote', 'newNum', 'fieldBegin', 'fieldEnd')
        if (any(assembly_grid.inline_text(t).strip() for t in extra.iter(HP + 't'))
                or next(extra.iter(*(HP + tag for tag in controls)), None) is not None):
            retained.append(extra)
            continue
        sid = name[len('Contents/'):-len('.xml')]
        hpf = re.sub(rf'<opf:item id="{sid}" [^>]*/>|<opf:itemref idref="{sid}"[^>]*/>', '', hpf)
        infos = [info for info in infos if info.filename != name]
    count = sum(bool(re.fullmatch(r'Contents/section\d+\.xml', info.filename)) for info in infos)
    header.set('secCnt', str(count))
    data['Contents/header.xml'] = etree.tostring(header, xml_declaration=True, encoding='UTF-8', standalone=True)
    data['Contents/content.hpf'] = hpf.encode('utf-8')
    if preview is not None:
        data['Preview/PrvText.txt'] = preview.encode('utf-8')
    data['Preview/PrvImage.png'] = blank_png()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    with zipfile.ZipFile(target, 'w') as out:
        for info in infos:
            out.writestr(info, data[info.filename])
    return retained


def load(raw):
    with zipfile.ZipFile(raw) as package:
        return etree.fromstring(package.read('Contents/section0.xml')), etree.fromstring(package.read('Contents/header.xml'))


def body_paragraphs(section):
    return [p for p in section.findall(HP + 'p') if text_of(p).strip()]


def use_truetype_faces(header, section):
    """Every Hancom legacy (HFT) face a character format names becomes TrueType 바탕: Hangul draws HFT
    faces with a different font on each PC and version, which moves symbol widths and hanging indents."""
    legacy = set()
    for fontface in header.iter(HH + 'fontface'):
        fonts = fontface.findall(HH + 'font')
        legacy |= {f.get('face') for f in fonts if f.get('type') == 'HFT'
                   and any(ref.get(fontface.get('lang').lower()) == f.get('id') for ref in header.iter(HH + 'fontRef'))}
        if not any(f.get('face') == TRUETYPE_FACE and f.get('type') == 'TTF' for f in fonts):
            font = etree.SubElement(fontface, HH + 'font', id=str(max(int(f.get('id')) for f in fonts) + 1), face=TRUETYPE_FACE, type='TTF', isEmbedded='0')
            etree.SubElement(font, HH + 'typeInfo', familyType='FCAT_GOTHIC', weight='6', proportion='0', contrast='0',
                             strokeVariation='1', armStyle='1', letterform='1', midline='1', xHeight='1')
            fontface.set('fontCnt', str(len(fonts) + 1))
    substitute_fonts(header, dict.fromkeys(legacy, TRUETYPE_FACE))
    for paragraph in section.iter(HP + 'p'):  # saved line breaks were laid out with the old faces
        for lines in paragraph.findall(HP + 'linesegarray'):
            paragraph.remove(lines)


def prepare(name, spec, raw, out_dir, deep_indent):
    section, header = load(raw)
    extra_sections = {}
    # The block-save trailer takes the page break of the source paragraph after the range; inserted, it would start
    # a page. Page breaks come from the outline (pageBreakBefore) or the part's own "pageBreakBefore".
    section.findall(HP + 'p')[-1].set('pageBreak', '0')
    if spec.get('nextPageHiding'):
        # A native selection ending at the next paragraph's start can take its page-number control.
        trailer = section.findall(HP + 'p')[-1]
        if not text_of(trailer).strip():
            for flag in trailer.findall(f'{HP}run/{HP}ctrl/{HP}pageHiding'):
                if dict(flag.attrib) == spec['nextPageHiding']:
                    ctrl = flag.getparent()
                    ctrl.remove(flag)
                    if not len(ctrl):
                        ctrl.getparent().remove(ctrl)
    if spec.get('initialPageHiding'):
        first = section.findall(HP + 'p')[0]
        if first.find(f'{HP}run/{HP}ctrl/{HP}pageHiding') is None:
            ctrl = etree.Element(HP + 'ctrl')
            etree.SubElement(ctrl, HP + 'pageHiding', attrib=spec['initialPageHiding'])
            first.findall(HP + 'run')[-1].insert(0, ctrl)
    if not spec.get('keepFaces'):  # a cover may keep its display faces: centred lines carry no indents to drift
        use_truetype_faces(header, section)
    if spec.get('dropPictures'):  # an agency logo on a cover is the source's mark, not its layout
        for picture in list(section.iter(HP + 'pic')):
            picture.getparent().remove(picture)
    if spec.get('dropHeaderFooter'):  # a header or footer the range took from the document it was cut from
        for control in [c for c in section.iter(HP + 'ctrl') if c.find(HP + 'header') is not None or c.find(HP + 'footer') is not None]:
            control.getparent().remove(control)
    if 'spaceBeforeHwp' in spec:
        # Room above the part's first paragraph, more for higher ranks (chapter > heading > ○ > -), for a source set so
        # evenly that its levels read as one block. The paragraph gets its own format copy.
        first = section.findall(HP + 'p')[0]
        shapes = header.find(f'.//{HH}paraProperties')
        clone = copy.deepcopy(shapes.find(f'{HH}paraPr[@id="{first.get("paraPrIDRef")}"]'))
        clone.set('id', str(max(int(s.get('id')) for s in shapes) + 1))
        shape_margin(clone, 'prev', spec['spaceBeforeHwp'])
        shapes.append(clone)
        shapes.set('itemCnt', str(len(shapes)))
        first.set('paraPrIDRef', clone.get('id'))
    kind, entry, previews, variants = spec['kind'], {'kind': spec['kind']}, [], []
    if spec.get('context'):
        # "summary": used on the summary page, which spaces lines more tightly; "after-<kind>": right after an outline
        # node of that kind (a source that spaces a title differently there)
        entry['context'] = spec['context']
    if 'replace' in spec:
        # Titles held in table cells or split over runs (number, period, title): exact source texts become
        # placeholders in their own runs, so each keeps its format. A prepared source may already hold them.
        for original, placeholder in spec['replace'].items():
            replace_text(section, original, placeholder)
        entry.update({key: spec[key] for key in ('placeholder', 'numberPlaceholder', 'numbering', 'level') if key in spec})
        if kind == 'cover':
            entry['placeholder'] = spec['fields']
            if spec.get('fieldLimits'):  # a narrow label box holds a few letters (붙임, 결과)
                entry['fieldLimits'] = spec['fieldLimits']
        names = flat(entry['placeholder'].values()) if isinstance(entry.get('placeholder'), dict) else [entry['placeholder']]
        names += [entry['numberPlaceholder']] if 'numberPlaceholder' in entry else []
        text = ''.join(''.join(t.itertext()) for t in section.iter(HP + 't'))  # with text after inline controls
        need(all(text.count(p) == 1 for p in names), f'{name}: each placeholder must appear once: {names}')
        previews.extend(names)
        if kind in TITLE_KINDS:
            for paragraph in section.findall(HP + 'p')[:-1]:
                keep_with_next(header, paragraph)
        if spec.get('pageBreakBefore'):
            entry['pageBreakBefore'] = True  # a page break inserted before the part; the part's own flag is lost on insert
        if spec.get('fitTitleCell'):
            # The title cell has a fixed width; native_assembly widens it by the new title's extra width.
            cells = list(section.iter(HP + 'tc'))
            index = next(i for i, c in enumerate(cells) if entry['placeholder'] in ''.join(''.join(t.itertext()) for t in c.iter(HP + 't')))
            run = next(r for r in cells[index].iter(HP + 'run') if entry['placeholder'] in ''.join(''.join(t.itertext()) for t in r.iter(HP + 't')))
            page = next(section.iter(HP + 'pagePr'))
            entry['fit'] = {'cell': index, 'placeholder': entry['placeholder'],
                            'sourceText': next(o for o, p in spec['replace'].items() if p == entry['placeholder']),
                            'emHwp': int(header.find(f'.//{HH}charPr[@id="{run.get("charPrIDRef")}"]').get('height')),
                            'maxWidthHwp': int(page.get('width')) - int(page.find(HP + 'margin').get('left')) - int(page.find(HP + 'margin').get('right'))}
        for paragraph in section.iter(HP + 'p'):
            for lines in paragraph.findall(HP + 'linesegarray'):
                paragraph.remove(lines)
    elif kind == 'cover':
        top = section.findall(HP + 'p')
        entry['placeholder'] = {}
        for field, place in spec['fields'].items():
            if 'copyOf' in place:
                need(not text_of(top[place['paragraph']]).strip(), f'cover paragraph {place["paragraph"]} is not empty')
                clone = copy.deepcopy(top[place['copyOf']])
                set_placeholder(clone, PREFIX[kind], place['placeholder'])
                section.replace(top[place['paragraph']], clone)
            else:
                set_placeholder(top[place['paragraph']], PREFIX[kind], place['placeholder'])
            entry['placeholder'][field] = place['placeholder']
            previews.append(place['placeholder'])
    elif kind in ('chapter_first', 'chapter'):
        box = next(section.iter(HP + 'container'))
        title = next(p for p in box.iter(HP + 'p') if text_of(p).strip())
        original = set_placeholder(title, PREFIX[kind], spec['placeholder']).strip()
        need(original == spec['expect'], f'{name}: box title {original!r} differs from the map')
        page = next(section.iter(HP + 'pagePr'))
        page_margin = page.find(HP + 'margin')
        entry.update(placeholder=spec['placeholder'], numbering='roman',
                     box={'sourceTitle': original, 'sourceWidthHwp': int(box.find(HP + 'sz').get('width')),
                          # Resizing the group scales its framed rectangle and shadow offset together.
                          'frameRatio': round(int(next(r for r in box.iter(HP + 'rect') if r.find(HP + 'drawText') is not None).find(HP + 'curSz').get('width'))
                                              / int(box.find(HP + 'sz').get('width')), 5),
                          'maxWidthHwp': int(page.get('width')) - int(page_margin.get('left')) - int(page_margin.get('right'))})
        previews.append(spec['placeholder'])
        for paragraph in section.findall(HP + 'p')[:-1]:  # the box stays on the page of its first heading
            shape_of(header, section, paragraph).find(HH + 'breakSetting').set('keepWithNext', '1')
    elif kind in ('heading', 'subhead') or kind in ITEM_KINDS:
        paragraphs = body_paragraphs(section)
        need(len(paragraphs) == 1, f'{name}: one text paragraph expected, found {len(paragraphs)}')
        # "prefix": the source's own leading symbol (a regex), when it is not the kind's usual one (○ for ◦, • for ‧)
        set_placeholder(paragraphs[0], spec.get('prefix', PREFIX[kind]), spec['placeholder'])
        if spec.get('symbol'):
            prefix = next((t for t in paragraphs[0].iter(HP + 't') if t.text and SYMBOL.get(kind, '') in t.text), None)
            if prefix is not None and SYMBOL.get(kind) and spec['symbol'] not in prefix.text:
                prefix.text = prefix.text.replace(SYMBOL[kind], spec['symbol'], 1)
            entry['symbol'] = spec['symbol']
        entry['placeholder'] = spec['placeholder']
        previews.append(spec['placeholder'])
        shape = shape_of(header, section, paragraphs[0])
        if kind in ('heading', 'subhead'):
            if kind == 'heading':
                entry.update(level=spec['level'], numbering={1: 'decimal', 2: 'hangul', 3: 'paren'}[spec['level']])
            # "keepWithNext": false for a source that writes body lines in this form (□ or "1. 기간: ..." lists),
            # where a run of them chained to the next paragraph pushes the whole run to the next page
            if spec.get('keepWithNext', True):
                shape.find(HH + 'breakSetting').set('keepWithNext', '1')
        else:
            shape.find(HH + 'align').set('horizontal', 'LEFT')  # justified lines widen the space after the symbol
            margin(header, section, paragraphs[0], 'left', spec['baseLeftHwp'])
            entry['depth'] = 0
            deep_section, deep_header = copy.deepcopy(section), copy.deepcopy(header)
            margin(deep_header, deep_section, body_paragraphs(deep_section)[0], 'left', spec['baseLeftHwp'] + deep_indent)
            variants.append((f'{name}-deep', dict(entry, depth=1), deep_section, deep_header))
    elif kind == 'sourceGrid':
        tables = list(section.iter(HP + 'tbl'))
        need(len(tables) == 1 and assembly_grid.supported(tables[0]), 'saved grid contains another object')
        need(next(section.iter(*(HP + tag for tag in ('pic', 'ole', 'container', 'rect', 'footNote', 'endNote', 'fieldBegin'))), None) is None,
             'source grid range also contains a picture, drawing, note or field')
        table = tables[0]
        slots = assembly_grid.slots(table)
        values = [getattr(element, key) for element, key in slots]
        markers = [f'[{index+1}]' for index in range(spec['slotCount'])]
        if len(slots) != spec['slotCount'] or assembly_grid.fingerprint(values) != spec['slotHash']:
            groups = assembly_grid.saved_slot_groups(values, spec.get('slotLengths', []), spec['slotHash'])
            need(groups is not None, 'native-saved grid text differs from the selected source range')
            entry['slotGroups'] = groups
            markers = list(assembly_grid.join_slots(markers, groups))
        for (element, key), marker in zip(slots, markers):
            setattr(element, key, marker)
        if 'sourcePosition' in spec:
            table.find(HP + 'pos').attrib.update(spec['sourcePosition'])
        entry.update(variablePart=spec['variablePart'], slotCount=spec['slotCount'], originalSlotHash=spec['slotHash'])
    elif kind == 'formatted':
        paragraphs = body_paragraphs(section)
        need(len(paragraphs) == 1, 'formatted paragraph range changed')
        para = paragraphs[0]
        slots = [q for r in para.findall(HP + 'run') for q in r.findall(HP + 't') if q.text]
        need(all(len(q) == 0 for q in slots), 'formatted text contains inline controls')
        if 'textHash' in spec:
            text = ''.join(q.text for q in slots)
            need(hashlib.sha256(text.encode('utf-8')).hexdigest() == spec['textHash'],
                 'formatted paragraph content differs from source range')
        if len(slots) != spec['slotCount'] and 'runLengths' in spec:
            # Hangul merges adjacent equivalent character styles during block saving. Recreate
            # the original text slots within that same saved run only at verified boundaries.
            lengths = iter(spec['runLengths'])
            expanded = []
            for slot in slots:
                remaining = len(slot.text)
                index = slot.getparent().index(slot)
                while remaining:
                    size = next(lengths, 0)
                    need(0 < size <= remaining, 'formatted text run boundary changed')
                    clone = copy.deepcopy(slot)
                    slot.getparent().insert(index, clone)
                    expanded.append(clone)
                    remaining -= size
                    index += 1
                slot.getparent().remove(slot)
            slots = expanded
        need(len(slots) == spec['slotCount'], 'formatted text run count changed')
        para.set('pageBreak', '0')  # the outline owns the break
        for idx, slot in enumerate(slots):
            slot.text = f'[{idx + 1}]'
        entry.update(slotCount=len(slots), role=spec['role'])
    elif kind == 'spacer':
        need(not body_paragraphs(section), 'spacer part must be empty')
    elif kind == 'block':
        with zipfile.ZipFile(raw) as saved:
            names = sorted((n for n in saved.namelist() if re.fullmatch(r'Contents/section[1-9]\d*\.xml', n)),
                           key=lambda n: int(re.search(r'\d+', n).group()))
            extra_sections = {n: etree.fromstring(saved.read(n)) for n in names}
        sections = [section, *extra_sections.values()]
        top = [p for root in sections for p in root.findall(HP+'p')]
        boundary = spec.get('nextTableBoundary')
        if boundary:
            expected = spec['range'][1] - spec['range'][0]
            extra_tables = [t for p in top[expected:] for t in p.findall(f'{HP}run/{HP}tbl')]
            if extra_tables:
                if (len(top) == expected + 1 and len(extra_tables) == 1 and boundary['prefix'] is not None
                        and assembly_grid.plain_prefix_hash(top[:expected]) == boundary['prefix']
                        and assembly_grid.boundary_table_hash(top[-1]) == boundary['table']):
                    # The next paragraph's table came with the selection endpoint. Keep its trailer paragraph.
                    extra_tables[0].getparent().remove(extra_tables[0])
                else:
                    entry['rangeReview'] = '저장 범위 뒤 표가 다음 문단의 표와 일치하는지 확인해야 합니다.'
        for anchor in spec.get('blockAnchors', []):
            need(anchor['paragraph'] < len(top), 'floating table paragraph missing from saved range')
            paragraph = top[anchor['paragraph']]
            tables = paragraph.findall(f'{HP}run/{HP}tbl')
            need(anchor['table'] < len(tables), 'floating table missing from saved range')
            tables[anchor['table']].find(HP + 'pos').attrib.update(anchor['position'])

        # A part kept as the source has it (an irregular table, a paragraph with footnotes): no placeholder, no
        # numbering. Its source wording ships, so every text is listed for the person to review, and lines that look
        # like dates or numbered titles (the outline's numbering does not count them) are listed apart.
        texts = [piece.strip() for root in sections for t in root.iter(HP + 't')
                 for piece in [t.text, *(c.tail for c in t)] if piece and piece.strip()]
        lines = [''.join(assembly_grid.inline_text(t) for t in p.findall(f'{HP}run/{HP}t')).strip() for p in top]
        entry.update(texts=texts,
                     numberedLines=[line for line in lines if re.match(r'^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|\d{1,2}\.|[가-하]\.|\d{1,2}\))\s', line)],
                     reviewTexts=[text for text in texts if re.search(r'(19|20)\d\d|\d{1,2}\.\s?\d{1,2}\.', text)])
        previews.extend(texts)
        for paragraph in section.iter(HP + 'p'):
            for lines_element in paragraph.findall(HP + 'linesegarray'):
                paragraph.remove(lines_element)
    elif kind == 'table':
        entry['table'] = normalize_table(section, header, spec['table'])
        holder = next(p for p in section.findall(HP + 'p') if p.find(f'.//{HP}tbl') is not None)
        for margin_name, value in spec['table'].get('size', {}).get('holderMargins', {}).items():
            shape_margin(shape_of(header, section, holder), margin_name, value)  # where the table starts on the line
        if spec['table'].get('size', {}).get('holderAlign'):
            shape_of(header, section, holder).find(HH + 'align').set('horizontal', spec['table']['size']['holderAlign'])
        for spacing in shape_of(header, section, holder).iter(HH + 'lineSpacing'):
            if spacing.get('type') == 'PERCENT' and spec['table'].get('holderLineSpacing'):
                spacing.set('value', str(spec['table']['holderLineSpacing']))  # a table made inline from a floating one
            if spacing.get('type') == 'PERCENT' and int(spacing.get('value')) < 100:
                spacing.set('value', '100')  # below 100% the next line overlaps a table that grew
        previews.extend(entry['table']['header'] + spec['table'].get('fixedTexts', []) + spec['table'].get('footerLabels', [])
                        + [row['label'] for row in entry['table'].get('rowLabels', [])])
    else:
        raise ValueError(f'unknown kind {kind}')
    written = []
    for part_name, part_entry, part_section, part_header in [(name, entry, section, header), *variants]:
        target = out_dir / 'parts' / f'{part_name}.hwpx'
        retained = write_part(raw, target, part_section, part_header, '\n'.join(previews), extra_sections)
        pictures = [pic for root in retained for pic in root.iter(HP + 'pic')]
        if pictures:
            part_entry['sourcePictures'] = len(pictures)
            part_entry['pictureDescriptions'] = [p.findtext(HP + 'shapeComment', '') for p in pictures]
        written.append((part_name, dict(part_entry, file=f'parts/{part_name}.hwpx', sha256=sha(target))))
    return written


def leftover_wording(path, allowed, picture_descriptions=()):
    """Text of a prepared part (body, preview text, title metadata) that is neither a placeholder,
    an allowed header nor symbols/spaces."""
    with zipfile.ZipFile(path) as package:
        names = sorted((n for n in package.namelist() if re.fullmatch(r'Contents/section\d+\.xml', n)),
                       key=lambda n: int(re.search(r'\d+', n).group()))
        sections = [etree.fromstring(package.read(n)) for n in names]
        hpf = package.read('Contents/content.hpf').decode('utf-8')
        preview = package.read('Preview/PrvText.txt').decode('utf-8')
    # Retained picture descriptions must be explicitly inventoried as source content.
    descriptions = [p.findtext(HP + 'shapeComment', '') for s in sections for p in s.iter(HP + 'pic')]
    if descriptions != list(picture_descriptions):
        return 'unreviewed source picture or picture description'
    text = ''.join(''.join(t.itertext()) for section in sections for t in section.iter(HP + 't')) + preview + ''.join(re.findall(r'<opf:title[^>]*>(.*?)</opf:title>', hpf, re.S))
    for value in sorted(allowed, key=len, reverse=True):
        text = text.replace(value, '')
    return re.sub(r'[\s◦○\-‧※·⇒⇨□◈.\uf06d]', '', text)


def measure_advances(pdf, expected):
    """Pen distance from each visible calibration character to the next; keys keep any spaces between."""
    import pymupdf
    with pymupdf.open(pdf) as document:
        chars = [c for block in document[0].get_text('rawdict')['blocks'] for line in block.get('lines', [])
                 for span in line['spans'] for c in span['chars'] if not c['c'].isspace()]
    need(''.join(c['c'] for c in chars) == expected.replace(' ', ''), f'calibration text differs in {pdf}')
    need(len({round(c['origin'][1], 1) for c in chars}) == 1, f'calibration text wrapped in {pdf}')
    visible = [i for i, c in enumerate(expected) if c != ' ']
    return [(expected[i:j], b['origin'][0] - a['origin'][0]) for i, j, a, b in zip(visible, visible[1:], chars, chars[1:])]


def wrap_offset(pdf, symbol):
    """Body start minus wrapped-line start (pt) of the first item; zero means the wrap sits under the body."""
    import pymupdf
    rows = {}
    with pymupdf.open(pdf) as document:
        for block in document[0].get_text('rawdict')['blocks']:
            for line in block.get('lines', []):
                for span in line['spans']:
                    for c in span['chars']:
                        if not c['c'].isspace():
                            rows.setdefault(round(c['origin'][1]), []).append(c)
    lines = [sorted(rows[y], key=lambda c: c['bbox'][0]) for y in sorted(rows)]
    first = next(i for i, line in enumerate(lines) if line[0]['c'] == symbol)
    need(first + 1 < len(lines), f'calibration text did not wrap in {pdf}')
    return lines[first][1]['bbox'][0] - lines[first + 1][0]['bbox'][0]


def calibrate_hanging(parts, out_dir, work, extra=()):
    """Set the hanging indent of each item part and each prefixed first table column so wrapped
    lines start under the first body character. extra renders (other measurements) go in the checking run."""
    items = {name: entry for name, entry in parts.items() if entry['kind'] in ITEM_KINDS and entry['depth'] == 0}
    tables = {name: entry for name, entry in parts.items() if entry.get('table', {}).get('firstColumnPrefix')}
    def render(name, entry, attempt):
        pdf = str(work / f'hanging-{attempt}-{name}.pdf')
        if name in tables:
            return dict(part=str(out_dir / entry['file']), cell=[entry['table']['headerRows'], entry['table'].get('prefixColumn', 0)], text=entry['table']['firstColumnPrefix'] + WRAP_TEXT, pdf=pdf)
        return dict(part=str(out_dir / entry['file']), find=entry['placeholder'], text=WRAP_TEXT, pdf=pdf)
    def symbol(name, entry):
        if name in tables:
            return entry['table']['firstColumnPrefix'].strip()
        return PDF_SYMBOL.get(entry['kind']) or entry.get('symbol', SYMBOL[entry['kind']])
    targets = {**items, **tables}
    for attempt in range(2):
        if attempt and not extra:
            return {}  # the checking run only re-measures (residuals have been 0); it runs when other measurements ride on it
        native(dict(renders=[render(name, entry, attempt) for name, entry in targets.items()] + (list(extra) if attempt else [])),
               work, f'hanging-{attempt}')
        offsets = {name: wrap_offset(work / f'hanging-{attempt}-{name}.pdf', symbol(name, entry)) for name, entry in targets.items()}
        if attempt:
            return {name: round(offset * 25.4 / 72, 2) for name, offset in offsets.items()}
        for name, offset in offsets.items():
            for variant in (name,) if name in tables else (name, f'{name}-deep'):
                path = out_dir / parts[variant]['file']
                section, header = load(path)
                if name in tables:
                    shape = first_column_shape(header, section, parts[variant]['table']['headerRows'], parts[variant]['table'].get('prefixColumn', 0))
                    shape_margin(shape, 'intent', shape_margin(shape, 'intent') - round(offset * 100))
                else:
                    paragraph = body_paragraphs(section)[0]
                    margin(header, section, paragraph, 'intent', margin(header, section, paragraph, 'intent') - round(offset * 100))
                write_part(path, path, section, header)
                parts[variant]['sha256'] = sha(path)


def tables_as_char(source, paragraphs, target):
    """Copy of the source whose tables in the given top-level paragraphs sit in the line (treatAsChar)."""
    with zipfile.ZipFile(source) as package:
        infos = package.infolist()
        data = {info.filename: package.read(info) for info in infos}
    names = sorted((n for n in data if re.fullmatch(r'Contents/section\d+\.xml', n)), key=lambda n: int(re.search(r'\d+', n).group()))
    sections = {name: etree.fromstring(data[name]) for name in names}
    top = [p for name in names for p in sections[name].findall(HP + 'p')]  # numbered on through all sections, as Hangul does
    for index in paragraphs:
        tables = top[index].findall(f'{HP}run/{HP}tbl')
        need(tables, f'paragraph {index} holds no table')
        for table in tables:
            pos = table.find(HP + 'pos')
            if pos.get('treatAsChar') != '1':
                pos.attrib.update({'treatAsChar': '1', 'vertOffset': '0', 'horzOffset': '0'})
        for lines in top[index].findall(HP + 'linesegarray'):
            top[index].remove(lines)
    for name in names:
        data[name] = etree.tostring(sections[name], xml_declaration=True, encoding='UTF-8', standalone=True)
    with zipfile.ZipFile(target, 'w') as out:
        for info in infos:
            out.writestr(info, data[info.filename])
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('map'); parser.add_argument('source'); parser.add_argument('work'); parser.add_argument('--out')
    parser.add_argument('--alt-source', help='original of a prepared source, for parts marked fromAltSource')
    parser.add_argument('--render-source', help="also print the source to this PDF in the block-saving run (registration's check 1)")
    args = parser.parse_args()
    part_map = json.loads(Path(args.map).read_text(encoding='utf-8'))
    need(part_map.get('schema') == 'hwpx.assembly-part-map.v1', 'unsupported part map schema')
    source = Path(args.source).resolve(strict=True)
    need(sha(source) == part_map['source']['sha256'], 'source file differs from the part map hash')
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    out_dir = Path(args.out).resolve() if args.out else TEMPLATES / part_map['id']
    need(not (out_dir / 'manifest.json').exists() or args.out, f'{out_dir} exists; pass --out to rebuild elsewhere')
    raw_dir = work / 'raw'
    raw_dir.mkdir()
    sources = {False: source}
    if 'altSource' in part_map:  # the source's own original, for a part the prepared source dropped
        need(args.alt_source, 'the map names altSource; pass --alt-source')
        sources[True] = Path(args.alt_source).resolve(strict=True)
        need(sha(sources[True]) == part_map['altSource']['sha256'], 'alt source differs from the part map hash')
    floating = sorted({spec['range'][0] + anchor['paragraph'] for spec in part_map['parts'].values()
                       if spec.get('tableAsChar') and not spec.get('fromAltSource')
                       for anchor in spec.get('blockAnchors', [{'paragraph': 0}])})
    if floating:  # block save drops a table that is not treated as a character, so save from a copy where it is
        sources[False] = tables_as_char(source, floating, work / 'source-tables-as-char.hwpx')
    for alt, path in sources.items():
        with zipfile.ZipFile(path) as package:
            top_count = sum(len(etree.fromstring(package.read(n)).findall(HP+'p')) for n in package.namelist()
                            if re.fullmatch(r'Contents/section\d+\.xml', n))
        blocks = [dict(name=name, start=spec['range'][0], end=spec['range'][1], allowDocEnd=spec['range'][1] == top_count, path=str(raw_dir / f'{name}.hwpx'),
                       **({'check': spec['check']} if 'check' in spec else {}))
                  for name, spec in part_map['parts'].items() if bool(spec.get('fromAltSource')) == alt]
        renders = [dict(part=str(source), pdf=str(Path(args.render_source).resolve()))] if args.render_source and not alt else []
        native(dict(source=str(path), blocks=blocks, renders=renders), work, 'save-blocks' + ('-alt' if alt else ''))

    parts = {}
    for name, spec in part_map['parts'].items():
        try:
            parts.update(prepare(name, spec, raw_dir / f'{name}.hwpx', out_dir, part_map['deepIndentHwp']))
        except Exception as error:  # register_assembly_template.py redraws a failed part as a block
            raise ValueError(f'part {name}: {error}') from error
    for name, entry in parts.items():
        if entry['kind'] == 'block':
            continue  # a block ships its source wording on purpose; its texts are listed in the manifest for review
        placeholders = entry.get('placeholder', {})
        allowed = flat(placeholders.values()) if isinstance(placeholders, dict) else [placeholders]
        if entry['kind'] in ('formatted', 'sourceGrid'):
            allowed += [f'[{idx+1}]' for idx in range(entry['slotCount'])]
        allowed += [entry['numberPlaceholder']] if 'numberPlaceholder' in entry else []
        allowed += part_map['parts'].get(name, {}).get('keep', [])  # fixed labels of the design, such as [요약]
        allowed += part_map['parts'].get(name, {}).get('table', {}).get('fixedTexts', [])
        allowed += part_map['parts'].get(name, {}).get('table', {}).get('footerLabels', [])
        allowed += [row['label'] for row in entry.get('table', {}).get('rowLabels', [])]  # names of a fixed table's rows
        allowed += [entry['symbol']] if entry.get('symbol') else []  # the source's own leading symbol
        left = leftover_wording(out_dir / entry['file'], allowed + entry.get('table', {}).get('header', []),
                                entry.get('pictureDescriptions', []))
        need(not left, f'part {name}: source wording left in the prepared part: {left[:60]!r}')

    # chapter boxes are measured in the run that checks the hanging indents: one Hangul start fewer
    renders = [dict(part=str(out_dir / entry['file']), find=entry['placeholder'], text=text, boxWidth=CALIBRATION_BOX_HWP,
                    pdf=str(work / f'calibrate-{name}-{index}.pdf'))
               for name, entry in parts.items() if 'box' in entry for index, text in enumerate(CALIBRATION)]
    residual = calibrate_hanging(parts, out_dir, work, renders)
    need(all(abs(value) <= 0.3 for value in residual.values()), f'hanging calibration did not converge: {residual}')
    for name, entry in parts.items():
        if 'box' not in entry:
            continue
        samples = {}
        for index, text in enumerate(CALIBRATION):
            for char, advance in measure_advances(work / f'calibrate-{name}-{index}.pdf', text):
                samples.setdefault(char, []).append(advance)
        advances = {char: round(statistics.median(values), 2) for char, values in sorted(samples.items()) if len(char) == 1}
        advances[' '] = round(statistics.median(samples['가 ']) - advances['가'], 2)
        need(all(char in advances or '가' <= char <= '힣' for char in entry['box']['sourceTitle']), f'{name}: calibration misses a source title character')
        entry['box'].update(advancePt=advances, fallbackAdvancePt=advances['가'])

    manifest = {'schema': 'hwpx.assembly-template.v1', 'id': part_map['id'], 'label': part_map['label'],
                'source': part_map['source'],
                'rules': {**DEFAULT_RULES, **part_map.get('rules', {}), 'deepIndentHwp': part_map['deepIndentHwp']},
                'parts': parts}
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({'status': 'BUILT', 'manifest': str(out_dir / 'manifest.json'), 'parts': sorted(parts),
                      'wrapResidualMm': residual}, ensure_ascii=False))


if __name__ == '__main__':
    main()
