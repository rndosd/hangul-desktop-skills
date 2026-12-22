# SPDX-License-Identifier: Apache-2.0
"""Read-only format comparison and the publication gate on synthetic examples."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree as ET
from hwpx import HwpxDocument

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import cell_edit
import format_check
import hangul_task
import source_swap
from document_lines import HP, lines_in

MIXED = ROOT/'assets/mixed-runs/source.hwpx'
MERGED = ROOT/'assets/document-templates/source-library/source-C.hwpx'
SCHOOL = ROOT/'assets/document-templates/full-plans/plan-school/example.hwpx'


class FormatTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.copy = Path(folder.name)/'copy.hwpx'
        self.out = Path(folder.name)/'result.hwpx'

    def changed(self, modify):
        with ZipFile(MIXED) as src, ZipFile(self.copy, 'w') as dst:
            xml = {k: ET.fromstring(src.read('Contents/'+k+'.xml')) for k in ('header', 'section0')}
            modify(*xml.values())
            for entry in src.infolist():
                data = src.read(entry)
                key = Path(entry.filename).stem
                dst.writestr(entry, ET.tostring(xml[key]) if key in xml else data)
        return format_check.compare(MIXED, self.copy)

    def test_self_and_renumbered(self):
        for path in (MERGED, MIXED, SCHOOL):
            self.assertEqual(format_check.compare(path, path), dict(status='FORMAT_KEPT', problems=[], problemCount=0))

        def renumber(h, s):
            for node in [*h.iter(), *s.iter()]:
                name = source_swap.se.local(node)
                for key, value in node.attrib.items():
                    if (key == 'id' and name in ('charPr', 'paraPr', 'borderFill', 'font', 'tabPr', 'style')
                            or key in ('charPrIDRef', 'paraPrIDRef', 'borderFillIDRef', 'tabPrIDRef', 'styleIDRef', 'nextStyleIDRef')
                            or name == 'fontRef') and value.isdigit():
                        node.set(key, str(int(value) + 1000))
        self.assertEqual(self.changed(renumber)['status'], 'FORMAT_KEPT')

    def test_properties_and_cli(self):
        def title(h, s):
            h.find(".//{*}charPr[@id='7']").attrib.update({'height':'1600', 'textColor':'#0000FF'})

        def background(h, s):
            cell = s.find('.//{*}tc')
            border = h.find(".//{*}borderFill[@id='%s']" % cell.get('borderFillIDRef'))
            border.find('.//{*}winBrush').set('faceColor', '#ABCDEF')

        def remove(h, s):
            table = s.find('.//{*}tbl')
            table.getparent().remove(table)

        for kind, change, words in [
            ('구역', lambda h, s: s.find('.//{*}pagePr/{*}margin').set('left', '4252'), ['20.0mm', '15.0mm']),
            ('글자', title, ['16pt', '#0000FF']),
            ('문단', lambda h, s: h.find(".//{*}paraPr[@id='20']/{*}align").set('horizontal', 'RIGHT'), ['RIGHT']),
            ('표', background, ['#ABCDEF']), ('표 수', remove, [])]:
            with self.subTest(kind):
                report = self.changed(change)
                self.assertEqual(report['status'], 'FORMAT_CHANGED')
                found = [p for p in report['problems'] if p['kind'] == kind]
                self.assertTrue(found, report)
                for word in words:
                    self.assertIn(word, str(found))
        for other, code in [(MIXED, 0), (self.copy, 3)]:
            cmd = [sys.executable, '-X', 'utf8', '-B', ROOT/'scripts/hangul_task.py', 'compare', MIXED, other]
            self.assertEqual(subprocess.run(cmd, stdout=subprocess.PIPE).returncode, code)

    def test_retyped(self):
        with HwpxDocument.new() as doc:
            for line in lines_in([root for _, root in source_swap.se.sections(MIXED)]):
                doc.add_paragraph(line.text)
            doc.save_to_path(self.out)
        result = format_check.compare(MIXED, self.out)
        self.assertEqual(result['status'], 'FORMAT_CHANGED')
        self.assertGreater(result['problemCount'], 20)
        self.assertEqual(len(result['problems']), 20)

    def test_requested_edits(self):
        png = self.out.with_suffix('.png')
        png.write_bytes(source_swap.carried_layout.blank_png())
        for source, pairs in [
            (MIXED, [dict(find='검토 의견: 추가 확인', replace='새 의견'), dict(after='담당이 바뀌기 전에', add=['새 줄'], keepWithNext=True),
                     dict(find='비상 연락은', delete=True), dict(picture=1, replace=str(png))]),
            (MIXED, [dict(table=1, rows=[[None]*3]*3 + [['새 분류', '새 담당', '새 상태']])]),
            (MERGED, [dict(table=27, rows=[['과제', '지표'], ['읽기', '참여율'], ['대출 권수'], ['기록장'], ['나누기', '동아리 수']])]),
            (MIXED, [{'from': '후속 검토 / 확인 자료', 'to': '표3', 'after': '보호 영역 / 검토'}]),
            (MIXED, [dict(table=1, delete=True), dict(after='표2', like='표3', rows=[['항목', '내용'], ['하나', '첫 내용']])]),
            (SCHOOL, [{'from': '독서·책놀이 주간', 'to': '추진 방침', 'delete': True}])]:
            with self.subTest(pairs):
                self.out.unlink(missing_ok=True)
                self.assertEqual(source_swap.swap(source, self.out, pairs)['status'], 'PASS_STRUCTURE')

    def test_same_append_preserves_each_character(self):
        short, long = '12.2%', '(’24.) 12.2%'
        def styles(path):
            return [(text, format_check._characters(style[2])) for _, text, style in format_check._read(path)[2] if long in text]
        old = styles(MERGED)
        self.assertEqual(len(old), 2)
        results = []
        for find, whole in [(short, False), (long, False), (old[0][0], True)]:
            self.out.unlink(missing_ok=True)
            pair = dict(find=find, replace=find + ' → (’25.) 13.0%', all=True, line=whole)
            source_swap.swap(MERGED, self.out, [pair])
            results.append(styles(self.out))
        for result in results:
            self.assertEqual(result, results[0])
            self.assertEqual(len(result), 2)
            for (text, before), (new, after) in zip(old, result):
                self.assertEqual(new, text + ' → (’25.) 13.0%')
                self.assertEqual(after, before + [before[-1]] * (len(new) - len(text)))
                self.assertEqual(dict(after[text.rindex('’')])['charPr/fontRef/hangul'], '한양중고딕')

    def test_budget_echo_only_on_untouched_line(self):
        pair = dict(find='123억원', replace='150억원', all=True)
        hits = source_swap.Editor.hits
        # The two paragraphs are identical, so select only the summary after matching.
        with patch.object(source_swap.Editor, 'hits', lambda *args: hits(*args)[:1]):
            one = source_swap.swap(MERGED, self.copy, [pair])
        self.assertIn('150억원', one['changedLines'][0])
        self.assertEqual(len(one['oldValuesLeft']), 1)
        self.assertIn('123억원', one['oldValuesLeft'][0])
        both = source_swap.swap(MERGED, self.out, [pair])
        self.assertEqual(both['changedLines'], [one['changedLines'][0] + ' ×2'])
        self.assertNotIn('oldValuesLeft', both)

    def test_wrong_local_character_and_cell_styles_are_refused(self):
        original = source_swap.Editor.run
        def corrupt(editor):
            result = original(editor)
            doc = editor.document
            if doc.rewrites:
                cells = list(source_swap._cells(doc.table(1)))
                cells[3].set('borderFillIDRef', cells[0].get('borderFillIDRef'))
            else:
                line = next(l for l in doc.lines if l.text == '새 제목')
                other = next(l for l in doc.lines if l.text == '실제 시설 근거 아님')
                line.node.find(HP + 'run').set('charPrIDRef', other.runs[0]['char_pr'])
            return result
        for pair, kind in [(dict(find='검토 배경과 자료의 범위', replace='새 제목'), '글자'),
                           (dict(table=1, rows=[[None]*3, ['새 값', None, None], [None]*3]), '번째 칸|표')]:
            with patch.object(source_swap.Editor, 'run', corrupt), self.assertRaisesRegex(ValueError, kind):
                source_swap.swap(MIXED, self.out, [pair])
            self.assertFalse(self.out.exists())

    def test_unrequested_format_never_published(self):
        original = source_swap.Editor.run
        def corrupt(editor):
            result = original(editor)
            editor.document.roots[0].find('.//{*}pagePr/{*}margin').set('left', '4252')
            return result
        with patch.object(source_swap.Editor, 'run', corrupt), self.assertRaisesRegex(ValueError, '15.0mm'):
            source_swap.swap(MIXED, self.out, [dict(find='가상 담당자', replace='새 담당')])
        self.assertFalse(self.out.exists())

    def test_an_untouched_line_restyled_like_another_line_is_refused(self):
        original = source_swap.Editor.run
        def corrupt(editor):
            result = original(editor)
            body = [l for l in editor.document.lines if l.kind == '본문' and l.text.strip()]
            styles = {l.node.get('paraPrIDRef'): l.node for l in body}
            a, b = list(styles.values())[:2]
            a.set('paraPrIDRef', b.get('paraPrIDRef'))
            return result
        with patch.object(source_swap.Editor, 'run', corrupt), self.assertRaisesRegex(ValueError, '서식이 달라져'):
            source_swap.swap(MIXED, self.out, [dict(find='가상 담당자', replace='새 담당')])
        self.assertFalse(self.out.exists())

    def test_wording_found_elsewhere_or_an_emptied_cell_is_not_a_format_change(self):
        for rows in ([[None]*3]*2 + [[None, None, '']], [[None]*3]*2 + [[None, None, '검토 의견: 추가 확인']]):
            self.out.unlink(missing_ok=True)
            self.assertEqual(source_swap.swap(MIXED, self.out, [dict(table=1, rows=rows)])['status'], 'PASS_STRUCTURE')

    def test_lines_added_like_a_page_top_heading_do_not_break_pages(self):
        title = '검토 의견: 추가 확인'
        source_swap.swap(MIXED, self.copy, [dict(find=title, pageBreak=True)])
        source_swap.swap(self.copy, self.out, [dict(after=title, add=['둘째 줄', '셋째 줄'], like=title)])
        added = [l.node.get('pageBreak') for l in lines_in([r for _, r in source_swap.se.sections(self.out)]) if l.text in ('둘째 줄', '셋째 줄')]
        self.assertEqual(added, ['0', '0'])

    def test_form(self):
        change = dict(find='가상 담당자', replace='새 담당')
        for pair in [dict(table=1, delete=True), dict(table=1, rows=[['가', '나', '다']]),
                     dict(table=1, rows=[['가', '나']]*3), dict(find='검토 사항과 확인 순서', keepWithNext=True),
                     dict(after='표1', add=['추가'])]:
            with self.assertRaisesRegex(ValueError, '--form'):
                source_swap.swap(MIXED, self.out, [change, pair], form=True)
            self.assertFalse(self.out.exists())
        self.assertEqual(source_swap.swap(MIXED, self.out, [change], form=True)['status'], 'PASS_STRUCTURE')

    def test_form_cells_and_explicit_breaks(self):
        rows = [[None]*3, [None, '새 담당', None], [None]*3]
        source_swap.swap(MIXED, self.out, [dict(table=1, rows=rows)], form=True)
        self.assertIn('새 담당', str(source_swap.listing(self.out)['lines']))
        title = '검토 의견: 추가 확인'
        source_swap.swap(self.out, self.copy, [dict(find=title, keepWithNext=True, pageBreak=True)])
        self.assertEqual(format_check.compare(self.out, self.copy)['problemCount'], 1)
        reset = self.copy.with_name('reset.hwpx')
        source_swap.swap(self.copy, reset, [dict(find=title, keepWithNext=False, pageBreak=False)])
        self.assertEqual(format_check.compare(self.out, reset)['status'], 'FORMAT_KEPT')

    def test_widths_only_for_requested_table(self):
        source_swap.swap(MIXED, self.out, [dict(table=1, rows=[[None]*3]*3, widths=[1, 2, 3])])
        self.assertIn('칸 너비', str(format_check.compare(MIXED, self.out)['problems']))

    def test_formula(self):
        def formula(h, s):
            run = s.find('.//{*}tbl').findall('.//{*}tc')[4].find('.//{*}run')
            run.find(HP+'t').text = '123456'
            for tag in ('fieldBegin', 'fieldEnd'):
                ctrl = ET.SubElement(run, HP+'ctrl')
                ET.SubElement(ctrl, HP+tag, type='FORMULA', id='987')
        self.changed(formula)
        for edit in [lambda: source_swap.swap(self.copy, self.out, [dict(find='123456', replace='123457')]),
                     lambda: hangul_task.replace(self.copy, self.out, '123456', '123457'),
                     lambda: cell_edit.cell(self.copy, self.out, '작성', '담당 표시', '123457')]:
            self.out.unlink(missing_ok=True)
            self.assertIn('표1에 계산식이 있습니다. 바꾼 숫자에 맞게 합계를 확인하세요.', edit()['notes'])


if __name__ == '__main__':
    unittest.main()
