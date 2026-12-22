# SPDX-License-Identifier: Apache-2.0
"""Last year's document to this year's: table/range pairs, one-cell edits and layout carried over."""
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

from hwpx import HwpxDocument

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'hwpx-windows-finalize/scripts'))
import carried_layout  # noqa: E402
import cell_edit  # noqa: E402
import layout_rules  # noqa: E402
import native_account  # noqa: E402
import source_swap  # noqa: E402


def lines(path):
    return [t.split(' ', 1)[1] for t in source_swap.listing(path)['lines']]


class LastYearTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source, self.out = self.root/'작년.hwpx', self.root/'올해.hwpx'
        with HwpxDocument.new() as doc:
            for text in ('작년 운영계획', '추진 목적', '작년 목적 문장', '작년에만 있던 절', '작년 절의 설명'):
                doc.add_paragraph(text)
            self.fill(doc, [['항목', '담당'], ['작년 표', '작년 담당']])
            doc.add_paragraph('일정과 담당')
            self.fill(doc, [['날짜', '활동', '담당'], ['3월', '전시', '가팀'], ['4월', '장터', '나팀'], ['5월', '나눔', '가팀']])
            doc.add_paragraph('완료 보고')
            doc.add_paragraph('완료 보고는 담당이 쓴다.')
            doc.save_to_path(self.source)
        self.before = self.source.read_bytes()

    def tearDown(self):
        self.assertEqual(self.source.read_bytes(), self.before)  # no path writes to the source

    @staticmethod
    def fill(doc, rows):
        table = doc.add_table(len(rows), len(rows[0]))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                table.cell(r, c).set_text(text)

    def swap(self, *pairs):
        return source_swap.swap(self.source, self.out, list(pairs))

    def test_listing_prints_plain_table_rows_on_one_line(self):
        self.assertIn('[표2 2행] 3월 | 전시 | 가팀', lines(self.source))

    def test_table_shrinks_and_range_goes_with_its_table(self):
        result = self.swap(
            {'table': 2, 'rows': [['날짜', '활동', '담당'], ['6월', '독서', '다팀']]},
            {'from': '작년에만 있던 절', 'to': '표1', 'delete': True},
            {'find': '작년 운영계획', 'replace': '올해 운영계획', 'line': True},
            {'find': '작년 목적 문장', 'replace': '올해 목적 문장', 'line': True})
        self.assertEqual(result['status'], 'PASS_STRUCTURE', result)
        self.assertEqual(result['tablesDeleted'], 1)
        self.assertEqual(result['deletedLines'], ['작년에만 있던 절', '작년 절의 설명'])
        text = lines(self.out)
        self.assertEqual([t for t in text if t.startswith('[표')], ['[표1 1행] 날짜 | 활동 | 담당', '[표1 2행] 6월 | 독서 | 다팀'])
        self.assertFalse([t for t in text if '작년' in t])

    def test_table_grows_and_null_keeps_a_cell(self):
        self.swap({'table': 2, 'rows': [[None] * 3, [None, '새 활동', None], ['4월', 'b', 'c'], ['5월', 'd', 'e'], ['6월', 'f', 'g']]})
        rows = [t for t in lines(self.out) if t.startswith('[표2')]
        self.assertEqual(rows[1:], ['[표2 2행] 3월 | 새 활동 | 가팀', '[표2 3행] 4월 | b | c', '[표2 4행] 5월 | d | e', '[표2 5행] 6월 | f | g'])

    def test_title_inside_a_table_names_a_range_and_cell_marker_stays(self):
        source = self.root/'표제목.hwpx'
        with HwpxDocument.new() as doc:
            doc.add_paragraph('머리글')
            self.fill(doc, [['1', '없앨 절']])
            doc.add_paragraph('없앨 설명')
            self.fill(doc, [['2', '남길 절']])
            self.fill(doc, [['날짜', '활동'], ['3월', '○ 전시']])
            doc.save_to_path(source)
        source_swap.swap(source, self.out, [{'from': '없앨 절', 'to': '없앨 설명', 'delete': True},
                                            {'table': 3, 'rows': [[None, None], ['6월', '독서']]}])
        self.assertEqual(lines(self.out), ['[본문] 머리글', '[표1 1행] 2 | 남길 절', '[표2 1행] 날짜 | 활동', '[표2 2행] 6월 | ○ 독서'])

    def test_header_line_is_listed_and_changed(self):
        source = self.root/'머리말.hwpx'
        header = ('<hp:ctrl><hp:header id="77" applyPageType="BOTH"><hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP" '
                  'linkListIDRef="0" linkListNextIDRef="0" textWidth="48190" textHeight="2835" hasTextRef="0" hasNumRef="0">'
                  '<hp:p id="78" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0"><hp:run charPrIDRef="0">'
                  '<hp:t>작년 행사 / 학교</hp:t></hp:run></hp:p></hp:subList></hp:header></hp:ctrl>')  # as Hangul saves it
        with zipfile.ZipFile(self.source) as old, zipfile.ZipFile(source, 'w') as new:
            for info in old.infolist():
                data = old.read(info)
                if info.filename == 'Contents/section0.xml':
                    text = data.decode('utf-8')
                    at = text.index('</hp:run>')
                    data = (text[:at] + header + text[at:]).encode('utf-8')
                new.writestr(info, data)
        self.assertIn('[머리말] 작년 행사 / 학교', lines(source))
        result = source_swap.swap(source, self.out, [{'find': '작년 행사', 'replace': '올해 행사 / 학교', 'line': True}])
        self.assertEqual((result['status'], result['replaced']), ('PASS_STRUCTURE', 1))
        self.assertEqual([t for t in lines(self.out) if t.startswith('[머리말]')], ['[머리말] 올해 행사 / 학교'])

    def test_fewer_columns_and_new_widths_keep_the_table_width(self):
        def widths(path):
            tables = [t for _, root in source_swap.se.sections(path) for t in root.iter() if source_swap.se.local(t) == 'tbl']
            first = carried_layout.rows_of(tables[1])[0]
            return [int(n.get('width')) for n in first.iter() if source_swap.se.local(n) == 'cellSz']
        self.swap({'table': 2, 'rows': [['항목', '금액'], ['재료', '90,000'], ['합계', None]], 'widths': [1, 3]})
        self.assertEqual([t for t in lines(self.out) if t.startswith('[표2')], ['[표2 1행] 항목 | 금액', '[표2 2행] 재료 | 90,000', '[표2 3행] 합계 | 장터'])
        new = widths(self.out)
        self.assertEqual(sum(new), sum(widths(self.source)))
        self.assertAlmostEqual(new[1] / new[0], 3, places=1)

    def test_bad_structure_pairs_publish_nothing(self):
        for pair, wording in [({'table': 2, 'rows': [['a', 'b'], ['c']]}, '칸 수가 다릅니다'), ({'table': 9, 'delete': True}, '표9'),
                              ({'from': '일정과 담당', 'to': '추진 목적', 'delete': True}, '뒤에'),
                              ({'table': 2, 'rows': []}, '모든 행')]:
            with self.subTest(pair), self.assertRaisesRegex(ValueError, wording):
                self.swap(pair)
            self.assertFalse(self.out.exists())

    def test_whole_line_wins_over_lines_that_contain_it(self):
        self.assertEqual(self.swap({'find': '완료 보고', 'replace': '마무리', 'line': True})['status'], 'PASS_STRUCTURE')
        text = lines(self.out)
        self.assertIn('[본문] 마무리', text)
        self.assertIn('[본문] 완료 보고는 담당이 쓴다.', text)

    def test_preview_text_follows_the_new_content(self):
        self.swap({'find': '작년 운영계획', 'replace': '올해 운영계획', 'line': True})
        with zipfile.ZipFile(self.out) as package:
            if carried_layout.PREVIEW in package.namelist():
                self.assertIn('올해 운영계획', package.read(carried_layout.PREVIEW).decode('utf-8'))
        self.assertFalse([f for f in carried_layout.check(self.out) if f['code'].startswith('PREVIEW')])

    def test_forced_page_is_found_and_released(self):
        forced = self.root/'쪽나눔.hwpx'
        source_swap.swap(self.source, forced, [{'find': '일정과 담당', 'pageBreak': True}])
        self.assertEqual([f['text'] for f in carried_layout.check(forced) if f['code'] == 'FORCED_PAGE_BREAK'], ['일정과 담당'])
        done = source_swap.swap(forced, self.out, [{'find': '일정과 담당', 'replace': '날짜별 운영', 'line': True, 'pageBreak': False}])
        self.assertEqual((done['status'], done['pageBreaksRemoved']), ('PASS_STRUCTURE', 1))
        self.assertFalse([f for f in carried_layout.check(self.out) if f['code'] == 'FORCED_PAGE_BREAK'])
        self.assertIn('[본문] 날짜별 운영', lines(self.out))

    def test_no_checked_paragraph_is_not_a_pass(self):
        report = layout_rules.check(self.source)
        self.assertEqual((report['checkedParagraphs'], report['status']), (0, 'NOT_CHECKED'))

    def test_one_cell_by_row_and_column_wording(self):
        result = cell_edit.cell(self.source, self.out, '장터', '담당', '다팀')
        self.assertEqual((result['status'], result['cell'], result['before'], result['otherTextChanged']), ('PASS_STRUCTURE', '표2 3행3열', '나팀', 0))
        self.assertIn('[표2 3행] 4월 | 장터 | 다팀', lines(self.out))

    def test_one_cell_refuses_a_guess(self):
        for row, column, wording in [('가팀', '활동', '여러 개'), ('없는 일', '담당', '맞는 칸이 없습니다')]:
            with self.subTest(row), self.assertRaisesRegex(ValueError, wording):
                cell_edit.cell(self.source, self.out, row, column, '값')
            self.assertFalse(self.out.exists())

    def test_pdf_print_method_and_rule_summary(self):
        from unittest.mock import patch
        import hangul_task
        seen = dict(pages=[], wrapAlignment=dict(warnings=[]),
                    pageLayout=dict(fill=[], suggestions=['원본'], warnings=['[PAGE_GAP] 간격']))
        checked = dict(warnings=['[R2] 첫 예', '[R3] 다른 예', '[R2] 둘째 예'], carried=[])
        for method in (0, 4):
            source = self.root/f'{method}.hwpx'
            with zipfile.ZipFile(source, 'w') as z:
                z.writestr('settings.xml', f'<settings><item name="PrintMethod">{method}</item></settings>')
                z.writestr('body', b'keep')
            before = source.read_bytes()
            with patch.object(hangul_task, 'sandbox_block', return_value=None), \
                    patch('run_native_job.run', return_value=dict(status='PASS_NATIVE')) as run, \
                    patch.object(hangul_task, 'preview', return_value=seen) as preview, \
                    patch.object(hangul_task, 'layout_check', return_value=checked):
                result = hangul_task.to_pdf(source, source.with_suffix('.pdf'))
            printing = run.call_args.args[0]
            self.assertEqual(printing == source, method == 0)
            self.assertEqual('printMethod' in result, method != 0)
            if method:
                self.assertEqual(printing.parent, self.root/'4-확인')
            with zipfile.ZipFile(printing) as z:
                self.assertIn(b'>0</item>', z.read('settings.xml'))
                self.assertEqual(z.read('body'), b'keep')
            self.assertEqual(source.read_bytes(), before)
            self.assertTrue(result['sourceUnchanged'])
            self.assertEqual(preview.call_args.args[2], source)
            self.assertEqual(result['suggestions'], ['원본'])
            self.assertEqual(result['warnings'], ['원본에서 온 서식이면 고치지 않습니다',
                             '[R2] 2건 · 첫 예', '[R3] 1건 · 다른 예', '[PAGE_GAP] 간격'])
        self.assertEqual(hangul_task._rule_warnings([]), [])

        def changed(*args):
            source.write_bytes(b'changed during export')
            return dict(status='PASS_NATIVE', sourceUnchanged=True)
        with patch.object(hangul_task, 'sandbox_block', return_value=None), patch('run_native_job.run', changed):
            result = hangul_task.to_pdf(source, self.root/'changed.pdf')
        self.assertEqual((result['status'], result['sourceUnchanged']), ('FAIL_SOURCE_CHANGED', False))

    def test_packaged_sandbox_stops_before_creating_pdf_folder(self):
        from unittest.mock import patch
        import hangul_task
        with patch.dict('os.environ', CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY='OpenAI.Codex_test',
                        TEMP=r'C:\Packages\OpenAI.Codex_test\AC\#!sandbox.{id}\Temp'), \
                patch.object(native_account, 'account_name', return_value='teacher'):
            result = hangul_task.to_pdf(self.source, self.root/'a.pdf')
        self.assertEqual(result['status'], 'BLOCKED_SANDBOX_ACCOUNT')
        self.assertEqual([p.name for p in self.root.iterdir()], ['작년.hwpx'])

    def test_sandbox_account_is_named_before_any_file(self):
        from unittest.mock import patch
        import hangul_task
        with patch.dict('os.environ', CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY='OpenAI.Codex_test',
                        TEMP=r'C:\Temp'):
            self.assertIsNone(native_account.sandbox_block('teacher'))
        with patch.object(native_account, 'account_name', return_value='CodexSandboxOffline'):
            result = hangul_task.to_pdf(self.source, self.root/'a.pdf')
        self.assertEqual((result['status'], result['filesCreated']), ('BLOCKED_SANDBOX_ACCOUNT', False))
        self.assertEqual([p.name for p in self.root.iterdir()], ['작년.hwpx'])


class PdfSuggestions(unittest.TestCase):
    asset = Path(__file__).resolve().parents[1]/'assets/complex-structure/source.hwpx'
    title = '이전 방식 비교'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.asset

    def prepare(self, *pairs):
        self.source = self.root/'source.hwpx'
        source_swap.swap(self.asset, self.source, list(pairs))

    def check(self, expected, first='검토 항목', title=None, count=5, split=0, previous=535):
        from unittest.mock import patch
        import hangul_task
        import pymupdf

        def export(source, mode, output, pdf, *args):
            with pymupdf.open() as doc:
                doc.new_page()
                b, a = doc.new_page(), doc[0]
                def put(page, y, text, size=11, x=60):
                    page.insert_text((x, y), text, fontsize=size, fontname='korea')
                for shift, page in enumerate((a, b)):  # a real page has a running header and footer
                    put(page, 45, '머리말 글', 9)
                    put(page, 785 + shift, '꼬리말 글', 9)
                for i in range(count):
                    put(a, 70 + i * 20, '본문')
                if title:
                    put(a, previous, '앞 문단')
                    put(a, 665, title, 16)
                if split:
                    rows = [l.split('] ')[1].split(' | ') for l in lines(source) if l.startswith('[표2 ')]
                    for page, y, data, height in [(a, 680, rows[:2], 50), (b, 60, [rows[0], *rows[2:]], split)]:
                        for row in data:
                            for x, right, text in zip((50, 150, 360), (150, 360, 560), row):
                                page.draw_rect((x, y, right, y + height))
                                put(page, y + 20, text, 8, x + 4)
                            y += height
                else:
                    put(b, 70, first)
                doc.save(pdf)
            return dict(status='PASS_NATIVE')

        with patch.object(hangul_task, 'sandbox_block', return_value=None), patch('run_native_job.run', export):
            report = hangul_task.to_pdf(self.source, self.root/f'{previous}-{split}-{count}.pdf')
        self.assertEqual(len(report['fill']), 2)
        pairs = [s['pair'] for s in report['suggestions']]
        self.assertEqual(pairs, [expected] if expected else [], report)
        if pairs:
            self.assertEqual(report['suggestions'][0]['page'], 1)
            result = source_swap.swap(self.source, self.root/'fixed.hwpx', pairs)
            self.assertEqual(result['status'], 'PASS_STRUCTURE', result)

    def test_page_risk(self):
        from lxml import etree
        self.source = self.root/'tight.hwpx'
        def layout(missing=False):
            with zipfile.ZipFile(self.asset) as old, zipfile.ZipFile(self.source, 'w') as new:
                for info in old.infolist():
                    data = old.read(info)
                    if info.filename == 'Contents/section0.xml':
                        root = source_swap.se.parse(data)
                        body = source_swap.lines_in([root])
                        body[71].node.findall('./{*}linesegarray/{*}lineseg')[-1].set('vertpos', '65700')
                        if missing:
                            body[37].touch()
                        data = etree.tostring(root, encoding='utf-8')
                    new.writestr(info, data)

        def check(name, *pairs):
            return source_swap.swap(self.source, self.root/f'{name}.hwpx', list(pairs)).get('pageRisk', [])

        longer = dict(find='#38', replace='가' * 43, line=True)
        shorter = dict(find='#39', replace='물품 목록', line=True)
        add = dict(after='#38', add=['새 항목'], like='#38')
        layout()
        risk, = check('wrap', longer)
        self.assertEqual((risk['extraLines'], risk['causes'][0]['line']), (1, '#38'))
        self.assertGreater(risk['causes'][0]['cut'], 0)
        from page_risk import message
        told, = message([risk])
        self.assertIn(f"약 {risk['causes'][0]['cut']}자", told)
        self.assertEqual(check('add', add)[0]['causes'][0]['line'], '#39')
        self.assertFalse(check('short', shorter))
        self.assertFalse(check('offset', longer, shorter))
        self.assertFalse(check('delete', longer, dict(find='#40', delete=True)))
        self.assertFalse(check('large', dict(add, add=['새 항목'] * 6)))
        layout(True)
        self.assertFalse(check('missing', longer))
        self.source = self.asset
        self.assertFalse(check('space', longer))

    def test_overflow(self):
        import page_layout
        import pymupdf
        self.prepare(dict(find='#38', replace='수정한 문장 끝부분', line=True))
        def check(name, following='실행 일정과 담당', bottom=788, table=False, first='남은 줄', original=None, count=1, y=70):
            path = self.root/f'{name}.pdf'
            with pymupdf.open() as doc:
                def put(y, text, x=60):
                    page.insert_text((x, y), text, fontsize=11, fontname='korea')
                page = doc.new_page()
                put(70, '검토 배경과 판단')
                put(90, '사항')
                page = doc.new_page()
                for i, text in enumerate(['대상과 제외 범위', '수정한 문장', '끝부분', '대상별 관리 기', '준']):
                    put(70 + 20*i, text)
                put(bottom, '앞쪽 끝')
                page = doc.new_page()
                if table:
                    for j in range(4):
                        page.draw_rect((50, 55+j*20, 200, 75+j*20))
                        put(70+j*20, f'항목{j}')
                else:
                    for j in range(count):
                        put(y + 20*j, first)
                if following:
                    page = doc.new_page()
                    put(70, following)
                doc.save(path)
            return page_layout.measure(path, self.source, original)

        report = check('spill', original=self.asset)
        item, = report['overflow']
        self.assertEqual(item['page'], 3)
        from page_risk import message
        self.assertRegex(message(spills=[item])[0], "3쪽에 '남은 줄'.*1줄.*약 3자")
        self.assertGreaterEqual(item['needLines'], 1)
        self.assertEqual(item['else'], dict(find='실행 일정과 담당', pageBreak=False))
        self.assertEqual([(c['line'], c['cut'], c.get('changed')) for c in item['shorten']],
                         [('#38', 3, True), ('#40', 1, None)])
        self.assertNotIn('PAGE_GAP', report['counts'])
        self.assertFalse(any('pageBreak' in s['pair'] for s in report['suggestions']))
        last, = check('end', following=None)['overflow']
        self.assertNotIn('else', last)
        self.assertEqual([c['cut'] for c in last['shorten']], [1, 3])
        self.assertTrue(check('table', table=True)['overflow'])
        self.assertFalse(check('room', bottom=450)['overflow'])
        self.assertFalse(check('four', count=4)['overflow'])
        self.assertFalse(check('low', y=250)['overflow'])
        self.assertFalse(check('auto', following='단계별 일정표')['overflow'])
        self.assertFalse(check('cover', first='업무 공백과 예외 대응')['overflow'])

    def test_title_without_its_table(self):
        import page_layout
        import pymupdf
        self.prepare(dict(find='#38', replace='수정한 문장', line=True))
        title, cell = '대상별 관리 기준', '수량·범위'  # the PDF may start with a cell that is not the first
        def check(y):
            path = self.root/f'{y}.pdf'
            with pymupdf.open() as doc:
                for texts in ([(70, '앞 문장')] * (y > 200) + [(y, title)], [(70, cell)], [(70, '끝')]):
                    page = doc.new_page()
                    for at, text in texts:
                        page.insert_text((60, at), text, fontsize=11, fontname='korea')
                doc.save(path)
            r = page_layout.measure(path, self.source)
            return [s['pair'] for s in r['suggestions'] if s['page'] == 1], 'TITLE_ALONE' in r['counts']
        pairs, alone = check(400)
        self.assertTrue(pairs[0]['pageBreak'] and not alone)
        self.assertEqual(check(75), ([], True))

    def test_overflow_tells_repeated_lines_apart(self):
        import page_layout
        import pymupdf
        self.prepare(*(dict(find=n, replace='수정한 문장 끝부분', line=True) for n in ('#38', '#40')))
        def check(times):
            path = self.root/f'{times}.pdf'
            with pymupdf.open() as doc:
                for texts in (['검토 배경과 판단', '사항'], ['대상과 제외 범위', *['수정한 문장', '끝부분'] * times, '앞쪽 끝'],
                              ['남은 줄'], ['실행 일정과 담당']):
                    page = doc.new_page()
                    for i, text in enumerate(texts):
                        page.insert_text((60, 788 if text == '앞쪽 끝' else 70 + 20*i), text, fontsize=11, fontname='korea')
                doc.save(path)
            item, = page_layout.measure(path, self.source)['overflow']
            return [(c['line'], c['cut']) for c in item['shorten']]
        self.assertEqual(check(2), [('#38', 3), ('#40', 3)])
        self.assertEqual(check(1), [])  # one print of two lines cannot be told apart

    def test_gap_and_cover(self):
        self.prepare(dict(find=self.title, pageBreak=True))
        self.check(dict(find=self.title, pageBreak=False), self.title)
        self.check(None, self.title, count=2)

    def test_contents(self):
        self.prepare(dict(find=self.title, replace='차 례', pageBreak=True))
        self.check(None, '차 례')

    def test_break_before_in_paragraph_format(self):
        from lxml import etree
        self.source = self.root/'style.hwpx'
        root = source_swap.se.sections(self.asset)[0][1]
        style = next(p.get('paraPrIDRef') for p in root if carried_layout.own_text(p) == self.title)
        with zipfile.ZipFile(self.asset) as old, zipfile.ZipFile(self.source, 'w') as new:
            for info in old.infolist():
                data = old.read(info)
                if info.filename == 'Contents/header.xml':
                    header = source_swap.se.parse(data)
                    header.find(f'.//{{*}}paraPr[@id="{style}"]/{{*}}breakSetting').set('pageBreakBefore', '1')
                    data = etree.tostring(header, encoding='utf-8')
                new.writestr(info, data)
        self.check(dict(find=self.title, pageBreak=False), self.title)

    def test_wrong_next_line(self):
        self.check(None, '다른 내용', self.title)

    def test_repeated_title(self):
        self.prepare(dict(find='이전 방식 검토', replace=self.title))
        self.check(None, title=self.title)

    def test_keep(self):
        self.prepare(dict(find='이전 방식 검토', keepWithNext=False))
        self.check(dict(find='이전 방식 검토', keepWithNext=True), self.title, '이전 방식 검토')

    def test_keep_failed_before_table(self):
        self.assertEqual(source_swap.lines_in([r for _, r in source_swap.se.sections(self.source)])[21].text.strip(), self.title)
        self.check(dict(find='#22', pageBreak=True), title=self.title)

    def test_thin_table_needs_room_on_both_pages(self):
        self.check(dict(find=self.title, pageBreak=True), title=self.title, split=50)
        self.check(None, title=self.title, split=50, previous=350)
        self.check(None, title=self.title, split=220)


if __name__ == '__main__':
    unittest.main()
