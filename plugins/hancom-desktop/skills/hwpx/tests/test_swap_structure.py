# SPDX-License-Identifier: Apache-2.0
"""The one swap path on every kind of content: notes, boxes, captions, merged tables, new lines and tables."""
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import source_swap  # noqa: E402
from document_lines import keep_marker  # noqa: E402

MIXED = ROOT/'assets/mixed-runs/source.hwpx'
MERGED = ROOT/'assets/document-templates/source-library/source-C.hwpx'
SCHOOL = ROOT/'assets/document-templates/full-plans/plan-school/example.hwpx'


def lines(path, start=''):
    return [t for t in (row.split(' ', 1)[1] for row in source_swap.listing(path)['lines']) if t.startswith(start)]


class SwapStructureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)/'결과.hwpx'

    def swap(self, source, *pairs):
        before = source.read_bytes()
        result = source_swap.swap(source, self.out, list(pairs))
        self.assertEqual(result['status'], 'PASS_STRUCTURE', result)
        self.assertEqual(source.read_bytes(), before)
        return result

    def fixture(self, change):
        path = self.out.with_name('원본.hwpx')
        doc, order = source_swap._open(MIXED)
        with doc:
            d = source_swap.Document(doc, order)
            change(d, [None, *d.lines])
            d.sections[0].mark_dirty()
            doc.save_to_path(path)
        return path

    def test_numbered_places_and_exact_find(self):
        self.assertIn('#14 [표1 1행] 구분 | 담당 표시 | 상태', source_swap.listing(MIXED)['lines'])
        with self.assertRaisesRegex(ValueError, '#57.*#58'):
            self.swap(MIXED, {'after': '확인 자료를 받은 뒤', 'add': ['새 줄']})
        with self.assertRaisesRegex(ValueError, '#999'):
            self.swap(MIXED, {'find': '#999', 'delete': True})
        self.swap(MIXED, {'after': '#57', 'like': '#24', 'add': ['새 줄']},
                  {'find': '#58', 'replace': '여기만', 'line': True},
                  {'find': '#59', 'delete': True}, {'find': '#60', 'keepWithNext': True},
                  {'find': '#24', 'pageBreak': True})
        text = lines(self.out)
        self.assertEqual(text[text.index('[본문] 새 줄')+1], '[본문] 여기만')
        self.assertEqual(sum('확인 자료를 받은 뒤' in t for t in text), 2)

    def test_write_preserves_mixed_runs_and_copies_matching_level(self):
        def prepare(d, ls):
            for n, text in [(24, '○ 원문'), (25, '- 세부'), (26, '※ 삭제')]:
                ls[n].write([(0, len(ls[n].text), text)], {})
            ls[9].node.set('pageBreak', '1')
        source = self.fixture(prepare)
        report = self.swap(source, {'from': '#9', 'to': '#9', 'write': ['검토 의견: 추가 확인 / 새 의견']},
                           {'from': '#24', 'to': '#26', 'write': ['○ 계획', '- 하나', '- 둘']})
        self.assertEqual((report['added'], report['deleted']), (1, 1))
        def read(path):
            return source_swap.lines_in([r for _, r in source_swap.se.sections(path)])
        old, new = read(source), read(self.out)
        self.assertEqual(new[8].node.get('pageBreak'), '1')
        self.assertEqual(new[8].node.get('paraPrIDRef'), old[8].node.get('paraPrIDRef'))
        self.assertEqual(new[8].runs[1]['char_pr'], old[8].runs[1]['char_pr'])
        self.assertIn('추가 확인', new[8].runs[1]['text'])
        self.assertEqual(new[25].node.get('paraPrIDRef'), old[24].node.get('paraPrIDRef'))
        self.assertEqual(new[25].text, '- 둘')

    def test_write_protects_objects_and_collects_errors(self):
        with self.assertRaises(ValueError) as caught:
            self.swap(MIXED, {'from': '#9', 'to': '#23', 'write': []},
                      {'from': '#50', 'to': '#53', 'write': []},
                      {'from': '#23', 'to': '#24', 'write': ['가', '나', '새 문장', '다른 문장']})
        for word in ('글상자', '{"table":1}', '{"table":1,"delete":true}', '그림1', '새 문장', '다른 문장', '#23', '#24'):
            self.assertIn(word, str(caught.exception))
        self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(ValueError, '순서'):
            self.swap(MIXED, {'from': '표1', 'to': '표2', 'write': [{'table': 2}, {'table': 1}]})
        with self.assertRaisesRegex(ValueError, '같은 곳'):
            self.swap(MIXED, {'from': '#4', 'to': '#6', 'write': ['가']}, {'find': '#5', 'delete': True})

    def test_write_keeps_rewrites_adds_and_deletes_tables(self):
        self.swap(MIXED, {'from': '#12', 'to': '표2', 'write': [
            {'like': '표1', 'rows': [['가', '나'], ['다', '라']], 'widths': [1, 2]},
            '첫 제목', {'table': 1}, {'text': '둘째 제목', 'like': '#23'}]},
            {'table': 1, 'rows': [['제목', '담당'], ['추진', '가팀']]}, {'table': 2, 'delete': True})
        text = lines(self.out)
        at = text.index('[본문] 첫 제목')
        self.assertEqual(text[at-1:at+4], ['[표1 2행] 다 | 라', '[본문] 첫 제목', '[표2 1행] 제목 | 담당',
                                           '[표2 2행] 추진 | 가팀', '[본문] 둘째 제목'])

    def test_write_form_and_explicit_model(self):
        for values in (['하나'], ['하나', '둘', '셋']):
            with self.assertRaisesRegex(ValueError, '--form'):
                source_swap.swap(MIXED, self.out, [{'from': '#4', 'to': '#5', 'write': values}], form=True)
        result = source_swap.swap(MIXED, self.out, [{'from': '#4', 'to': '#5', 'write': ['가', '나']}], form=True)
        self.assertEqual(result['status'], 'PASS_STRUCTURE')

    def test_title_counts_cells_instead_of_paragraphs(self):
        path = self.out.with_name('두문단.hwpx')
        source_swap.swap(MIXED, path, [{'table': 1, 'rows': [['Ⅰ', '옛 제목\n옛 부제']]}])
        self.swap(path, {'from': '표1', 'to': '표1', 'write': ['Ⅱ | 과제', 'Ⅲ | 일정']})
        shown = ' '.join(lines(self.out))
        self.assertNotIn('옛 부제', shown)
        self.assertIn('과제', shown)
        self.assertIn('일정', shown)

    def test_title_table_and_marker_notes(self):
        path = self.out.with_name('제목.hwpx')
        source_swap.swap(MIXED, path, [{'table': 1, 'rows': [['Ⅰ', '제목']]},
                                       {'table': 2, 'rows': [['날짜', '내용'], ['가', '○ 회의'], ['나', '○ 활동'], ['다', '○ 설명']]}])
        with self.assertRaisesRegex(ValueError, '칸'):
            self.swap(path, {'from': '표1', 'to': '표1', 'write': [{'text': 'Ⅱ | 글 | 셋', 'like': '표1'}]})
        r = self.swap(path, {'from': '표1', 'to': '표1', 'write': ['Ⅱ | 과제', 'Ⅲ | 일정']},
                      {'table': 2, 'rows': [['날짜', '내용'], ['가', '회의'], ['나', '활동'], ['다', '123원']]})
        self.assertEqual(lines(self.out, '[표1'), ['[표1 1행] Ⅱ | 과제'])
        self.assertEqual(lines(self.out, '[표2'), ['[표2 1행] Ⅲ | 일정'])
        self.assertIn('표2 2행 2칸, 3행 2칸', ' '.join(r['notes']))
        self.assertIn('[표3 4행] 다 | 123원', lines(self.out))

    def test_nested_page_controls_survive_and_only_named_settings_may_drop(self):
        def prepare(d, ls):
            run = next(ls[14].node.iter(source_swap.HP+'run'))
            for name in ('header', 'footer', 'pageNum'):
                part = next(d.roots[0].iter(source_swap.HP+name))
                run.append(part.getparent())
            for n in (1, 14, 24):
                run = next(ls[n].node.iter(source_swap.HP+'run'))
                ctrl = run.makeelement(source_swap.HP+'ctrl', {})
                ctrl.append(run.makeelement(source_swap.HP+'pageHiding', {'num': str(n)}))
                run.append(ctrl)
        source = self.fixture(prepare)
        result = self.swap(source, {'from': '#1', 'to': '표1', 'delete': True})
        self.assertEqual(result['settingsDropped'], 1)
        root = source_swap.se.sections(self.out)[0][1]
        self.assertEqual([n.get('num') for n in root.iter(source_swap.HP+'pageHiding')], ['1', '24'])
        for name in ('header', 'footer', 'pageNum'):
            self.assertEqual(len(list(root.iter(source_swap.HP+name))), 1)
        read = source_swap.format_check._read
        self.assertEqual(read(source, dropped={(1, 'pageHiding', 2)})[0], read(self.out)[0])
        self.assertNotEqual(read(source, dropped={(1, 'pageHiding', 1)})[0], read(self.out)[0])

    def test_write_rejects_cut_field_and_unknown_models(self):
        def prepare(d, ls):
            for n, name in [(24, 'fieldBegin'), (25, 'fieldEnd')]:
                run = next(ls[n].node.iter(source_swap.HP+'run'))
                ctrl = run.makeelement(source_swap.HP+'ctrl', {})
                ctrl.append(run.makeelement(source_swap.HP+name, {}))
                run.append(ctrl)
        source = self.fixture(prepare)
        with self.assertRaisesRegex(ValueError, '필드.*#999'):
            self.swap(source, {'from': '#24', 'to': '#24', 'write': []},
                      {'from': '#4', 'to': '#4', 'write': [{'text': '새 글', 'like': '#999'}]})

    def test_small_shared_piece_of_a_word_is_new(self):
        for old, new, ends in [('총사업비 123억', '총 8천만원', (0, 0)), ('독서는 좋다', '독서가 좋다', (2, 3)),
                               ('총 4개교', '총 5개교', (2, 2)), ('(’24.) 12.2%', '(’25.) 13.0%', (2, 0))]:
            self.assertEqual(source_swap.common_ends(old, new), ends)

    def test_removed_ending_leaves_no_empty_page(self):
        def prepare(document, _):
            root = document.roots[-1]
            for page in ('1', '0', '0'):
                p = root.makeelement(source_swap.HP+'p', dict(root[-1].attrib, id='0', pageBreak=page))
                p.append(p.makeelement(source_swap.HP+'run', dict(charPrIDRef='0')))
                root.append(p)
        source = self.fixture(prepare)
        def paragraphs(path):
            return source_swap.children(source_swap.se.sections(path)[-1][1], 'p')
        last = source_swap.listing(source)['lines'][-1].split()[0]
        self.swap(source, {'find': last, 'replace': '다른 글', 'line': True})
        self.assertEqual(len(paragraphs(self.out)), len(paragraphs(source)))
        self.out.unlink()
        self.swap(source, {'from': last, 'to': last, 'delete': True})
        self.assertTrue(''.join(paragraphs(self.out)[-1].itertext()).strip())

    def test_numeric_boundaries(self):
        for old, new, ends in [('비율 12.2%', '목표 62%', (0, 0)), ('1,234명', '1,294명', (0, 1)),
                               ('12', '123', (0, 0)), ('123', '23', (0, 0)),
                               ('가나다', '가라다', (1, 1)), ('2. 가', '2. 나', (3, 0))]:
            self.assertEqual(source_swap.common_ends(old, new), ends)

    def test_spacing_only_on_new_words(self):
        from copy import deepcopy
        def prepare(d, ls):
            header = d.doc.parts.headers[0]
            base = next(n for n in header.element.iter() if source_swap.se.local(n) == 'charPr')
            parent = base.getparent()
            tight = deepcopy(base)
            tight.set('id', str(len(parent)))
            parent.append(tight)
            parent.set('itemCnt', str(len(parent)))
            source_swap.child(tight, 'spacing').set('hangul', '-15')
            header.mark_dirty()
            for i in range(24, 33):
                line = ls[i]
                text = ('※' if i == 32 else '□') + f' 옛말{i} 끝'
                line.write([(0, len(line.text), text)], {})
                source_swap.child(line.node, 'run').set('charPrIDRef', (base if i < 29 else tight).get('id'))
            self.wide, self.tight = base.get('id'), tight.get('id')
        source = self.fixture(prepare)
        pair = dict(find='#29', line=True, replace='□ 새말29 끝')
        report = self.swap(source, pair, {'from':'#30','to':'#30','write':['□ 새말30 끝']},
                           dict(find='옛말31', replace='새말31'), dict(after='#31', like='#29', add=['□ 추가']),
                           dict(find='#32', line=True, replace='※ 새말32 끝'))
        self.assertEqual(report['spacingRelaxed'], 3)
        def styles(path):
            return {l.text: [r['char_pr'] for r in l.runs for c in r['text']]
                    for l in source_swap.lines_in([r for _, r in source_swap.se.sections(path)])}
        saved = styles(self.out)
        for text in ['□ 새말29 끝', '□ 새말30 끝']:
            self.assertEqual(saved[text], [self.tight]*2 + [self.wide] + [self.tight]*5)
        for text in ['□ 새말31 끝', '※ 새말32 끝']:
            self.assertEqual(set(saved[text]), {self.tight})
        self.assertEqual(saved['□ 추가'], [self.tight]*2 + [self.wide]*2)
        out = self.out.with_name('form.hwpx')
        source_swap.swap(source, out, [pair], form=True)
        self.assertEqual(set(styles(out)['□ 새말29 끝']), {self.tight})
        from unittest.mock import patch
        compare = source_swap.format_check.compare
        def wrong_position(*args, relaxed, **kwargs):
            return compare(*args, relaxed={i+1: v for i, v in relaxed.items()}, **kwargs)
        with patch.object(source_swap.format_check, 'compare', wrong_position), self.assertRaisesRegex(ValueError, '글자'):
            source_swap.swap(source, self.out.with_name('wrong.hwpx'), [pair])

    def test_spacing_never_tightens_or_changes_other_properties(self):
        from types import SimpleNamespace
        values = {'a': (-5, 'black'), 'b': (-10, 'black'), 'c': (0, 'red')}
        def ref(_, key):
            width, color = values[key]
            return (('charPr/spacing/hangul', str(width)), ('charPr/textColor', color))
        rows = [SimpleNamespace(text='□ 글', runs=[dict(text='글', char_pr=k)]) for k in 'abbccc']
        self.assertEqual(source_swap._spacing(rows, SimpleNamespace(ref=ref)), {})

    def test_range_keeps_one_blank(self):
        def prepare(d, ls):
            for i, text in enumerate(['앞', '삭제', '', '제목', '', '제거', '', '다음'], 24):
                ls[i].write([(0, len(ls[i].text), text)], {})
        self.swap(self.fixture(prepare), {'from':'#25','to':'#26','delete':True},
                  {'from':'#29','to':'#30','delete':True})
        body = [source_swap.Line(p).text for p in source_swap.children(source_swap.se.sections(self.out)[0][1], 'p')]
        i = body.index('앞')
        self.assertEqual(body[i:i+5], ['앞', '', '제목', '', '다음'])

    def test_write_heading_and_explicit_blank_delete(self):
        def prepare(d, ls):
            for i, text in enumerate(['앞', '', '□ 제목', '설명', '내용', '', '□ 둘째', '본문', '', '끝'], 24):
                ls[i].write([(0, len(ls[i].text), text)], {})
        source = self.fixture(prepare)
        self.swap(source, {'from':'#27','to':'#28','write':['설명', {'text':'□ 추가','like':'#26'}, '내용']},
                  {'from':'#32','to':'#32','delete':True})
        body = [source_swap.Line(p).text for p in source_swap.children(source_swap.se.sections(self.out)[0][1], 'p')]
        i = body.index('앞')
        self.assertEqual(body[i:i+11], ['앞', '', '□ 제목', '설명', '', '□ 추가', '내용', '', '□ 둘째', '본문', '끝'])

    def test_write_global_style_and_spacers(self):
        def prepare(d, ls):
            for n, text in [(24, '○ 첫째'), (25, ''), (26, '※ 참고'), (27, ''), (28, '□ 제목')]:
                ls[n].write([(0, len(ls[n].text), text)], {})
        source = self.fixture(prepare)
        self.swap(source, {'from': '#24', 'to': '#27', 'write': ['□ 새 제목', '○ 하나', '○ 둘']})
        body = [source_swap.Line(p) for p in source_swap.children(source_swap.se.sections(self.out)[0][1], 'p')]
        at = next(j for j, l in enumerate(body) if l.text == '□ 새 제목')
        self.assertEqual([l.text for l in body[at:at+6]], ['□ 새 제목', '○ 하나', '', '○ 둘', '', '□ 제목'])
        self.assertEqual(body[at].node.get('paraPrIDRef'), body[at+5].node.get('paraPrIDRef'))

    def test_page_controls_in_removed_table_and_shared_run(self):
        def prepare(d, ls):
            page = next(d.roots[0].iter(source_swap.HP+'pageNum'))
            run = d.table(1).getparent()
            run.append(page.getparent())
            for n, name in [(14, 'colPr'), (15, 'pageHiding'), (24, 'pageHiding'), (25, 'newNum'), (26, 'newNum'), (71, 'newNum')]:
                run = next(ls[n].node.iter(source_swap.HP+'run'))
                ctrl = run.makeelement(source_swap.HP+'ctrl', {})
                ctrl.append(run.makeelement(source_swap.HP+name, {'num': str(n)}))
                run.append(ctrl)
        source = self.fixture(prepare)
        result = self.swap(source, {'table': 1, 'delete': True}, {'from': '#24', 'to': '#26', 'delete': True},
                           {'find': '#71', 'delete': True})
        self.assertEqual(result['settingsDropped'], 5)
        root = source_swap.se.sections(self.out)[0][1]
        self.assertEqual([n.get('num') for n in root.iter(source_swap.HP+'newNum')], ['26'])
        self.assertEqual(len(list(root.iter(source_swap.HP+'pageNum'))), 1)
        self.assertGreater(source_swap.format_check.compare(source, self.out)['problemCount'], 0)

    def test_checked_only_when_output_is_created(self):
        result = source_swap.swap(MIXED, self.out, [{'find': '문서에 없는 문구', 'replace': '새 글'}])
        self.assertEqual(result['status'], 'NOTHING_APPLIED')
        self.assertNotIn('checked', result)

        result = self.swap(MIXED, {'find': '야간 운영 검토 / 합성', 'replace': '새 머리말', 'line': True})
        self.assertTrue(self.out.is_file())
        self.assertIn('checked', result)

    def test_ambiguous_line_leaves_no_output(self):
        pair = {'find': '복지부 사업 및 라이즈와 연계한 필수의료인력 양성 예시', 'replace': '새 글', 'line': True}
        result = source_swap.swap(MERGED, self.out, [pair])
        self.assertEqual(result['status'], 'NOTHING_APPLIED', result)
        self.assertEqual(result['unresolved'][0]['reason'], 'ambiguous')
        self.assertNotIn('keptWithNext', result)
        self.assertFalse(self.out.exists())

    def test_only_the_requested_heading_gets_keep_with_next(self):
        def body(path):
            return [p for _, root in source_swap.se.sections(path) for p in source_swap.children(root, 'p')]

        before = body(MERGED)
        texts = [source_swap.carried_layout.own_text(p).strip() for p in before]
        heading = texts.index('Ⅲ. 사업 요약')
        words = '※ 지자체, 대학, 교육청 등으로 구성된 컨소시엄에서 공동으로 사업계획 수립'
        result = self.swap(MERGED, {'find': 'Ⅲ. 사업 요약', 'keepWithNext': True}, {'find': words, 'replace': '새 글', 'line': True})
        self.assertEqual(result['keptWithNext'], 1)
        after = body(self.out)
        self.assertEqual(len(before), len(after))
        self.assertEqual([i for i, (old, new) in enumerate(zip(before, after))
                          if old.get('paraPrIDRef') != new.get('paraPrIDRef')], [heading])

    def test_every_story_is_changed_by_the_same_pair(self):
        words = {'머리말': '야간 운영 검토 / 합성', '꼬리말': '실제 시설 근거', '각주': '가상 입력을 사용한', '글상자': '검토 방향: 기록', '캡션': '합성 개념도 /',
                 '본문': '검토 의견: 추가 확인', '표1 2행': '가상 담당자'}
        self.swap(MIXED, *({'find': find, 'replace': f'새 {kind[:2]} 글', 'line': True} for kind, find in words.items()))
        text = '\n'.join(lines(self.out))
        for kind in ('머리말', '꼬리말', '각주', '글상자', '캡션', '본문'):
            self.assertRegex(text, rf'\[{kind}\] *새 {kind[:2]} 글')
        self.assertIn('[표1 2행] 작성 | 새 표1 글 | 초안 검토 전', text)

    def test_a_header_left_with_the_old_wording_is_reported(self):
        title = {'find': '야간 운영 검토', 'replace': '새 제목', 'line': True}
        self.assertIn('머리말', self.swap(MIXED, title)['notes'][0])
        self.out.unlink()
        self.assertNotIn('notes', self.swap(MIXED, title, {'find': '야간 운영 검토 / 합성', 'replace': '새 머리말', 'line': True}))

    def test_lines_and_a_table_are_added_like_existing_ones(self):
        result = self.swap(MIXED, {'after': '담당이 바뀌기 전에', 'add': ['첫 줄', '둘째 줄']},
                           {'after': '표1', 'like': '표3', 'rows': [['항목', '내용'], ['하나', '첫 내용']]})
        self.assertEqual((result['added'], result['tablesAdded']), (2, 1))
        text = lines(self.out)
        at = text.index('[본문] 첫 줄')
        self.assertTrue(text[at - 1].startswith('[본문] 담당이 바뀌기 전에'))
        self.assertEqual(text[at + 1], '[본문] 둘째 줄')
        self.assertEqual(lines(self.out, '[표2'), ['[표2 1행] 항목 | 내용', '[표2 2행] 하나 | 첫 내용'])
        self.assertEqual(len(lines(self.out, '[표4')), len(lines(MIXED, '[표3')))

    def test_a_section_moves_with_its_table(self):
        result = self.swap(MIXED, {'from': '후속 검토 / 확인 자료', 'to': '표3', 'after': '보호 영역 / 검토'})
        self.assertEqual(result['moved'], 2)
        text = lines(self.out)
        at = next(i for i, t in enumerate(text) if t.startswith('[본문] 후속 검토 / 확인 자료'))
        self.assertTrue(text[at - 1].startswith('[본문] 보호 영역'))
        self.assertEqual(text[at + 1], '[표1 1행] 검토 단위 | 확인 방법')
        self.assertEqual(sorted(t.split('] ')[1] for t in text), sorted(t.split('] ')[1] for t in lines(MIXED)))

    def test_a_table_gains_a_column_and_keeps_its_width(self):
        rows = [['자료', '내용', '조건', '담당'], ['기록', '범위', '없음', '가팀'], ['메모', '용어', '없음', '나팀']]
        self.swap(MIXED, {'table': 2, 'rows': rows, 'widths': [2, 3, 2, 1]})
        self.assertEqual(lines(self.out, '[표2'), [f'[표2 {i + 1}행] ' + ' | '.join(r) for i, r in enumerate(rows)])

        def width(path):
            tables = [t for _, root in source_swap.se.sections(path) for t in root.iter() if source_swap.se.local(t) == 'tbl']
            first = source_swap.carried_layout.rows_of(tables[1])[0]
            return sum(int(n.get('width')) for n in first.iter() if source_swap.se.local(n) == 'cellSz')
        self.assertEqual(width(self.out), width(MIXED))

    def table_rows(self, path, n=2):
        roots = [r for _, r in source_swap.se.sections(path)]
        return source_swap.carried_layout.rows_of(list(source_swap.tables_in(roots))[n - 1])

    def normalized(self, row):
        from lxml import etree
        for addr in row.iter(source_swap.HP + 'cellAddr'):
            addr.set('rowAddr', '0')
        return etree.tostring(row)

    def fit(self, rows):
        """Hangul stretches the last row when a merged cell stays taller than its rows."""
        size = lambda c: int(c.find('{*}cellSz').get('height'))
        span = lambda c: int(c.find('{*}cellSpan').get('rowSpan'))
        heights = [max((size(c) for c in row if span(c) == 1), default=0) for row in rows]
        for i, row in enumerate(rows):
            for c in row:
                if span(c) > 1 and all(heights[i:i + span(c)]):
                    self.assertEqual(size(c), sum(heights[i:i + span(c)]))

    def test_insert_at_group_end_and_delete_head(self):
        before = self.table_rows(MERGED, 27)
        report = self.swap(MERGED, dict(after='#400', addRow=['첫 추가']), dict(after='#400', addRow=['둘째 추가']),
                           dict(find='#402', deleteRow=True))
        after = self.table_rows(self.out, 27)
        self.assertEqual(after[1].find('.//{*}cellSpan').get('rowSpan'), '4')
        self.assertIn('첫 추가', ''.join(after[3].itertext()))
        self.assertIn('둘째 추가', ''.join(after[4].itertext()))
        moved, head = after[5].find('{*}tc'), before[3].find('{*}tc')
        head.find('{*}cellSpan').set('rowSpan', '1')
        self.fit(after)
        head.find('{*}cellSz').set('height', moved.find('{*}cellSz').get('height'))
        self.assertEqual(self.normalized(head), self.normalized(moved))
        for i, j in [(0, 0), (2, 2), (5, 6), (6, 7)]:
            self.assertEqual(self.normalized(before[i]), self.normalized(after[j]))
        self.assertEqual(len(report['changedLines']), 3)
        self.assertIn('삭제', report['changedLines'][-1])

    def test_insert_after_group_head_and_remove_singleton(self):
        self.swap(MERGED, dict(after='#398', addRow=['추가']))
        self.assertEqual(self.table_rows(self.out, 27)[1].find('.//{*}cellSpan').get('rowSpan'), '3')
        path = self.out.with_name('묶음.hwpx')
        source_swap.swap(MERGED, path, [dict(find='#400', deleteRow=True)])
        self.out = self.out.with_name('삭제.hwpx')
        self.swap(path, dict(find='#398', deleteRow=True))
        self.assertEqual(self.normalized(self.table_rows(MERGED, 27)[3]), self.normalized(self.table_rows(self.out, 27)[1]))

    def test_row_guards(self):
        for pair in (dict(after='#39', addRow=['가']), dict(find='#39', deleteRow=True)):
            with self.assertRaisesRegex(ValueError, '--form'):
                source_swap.swap(MIXED, self.out, [pair], form=True)
        with self.assertRaisesRegex(ValueError, '자료.*확인할 내용.*남은 조건'):
            self.swap(MIXED, dict(after='#39', addRow=['가']))
        with self.assertRaisesRegex(ValueError, '마지막'):
            self.swap(MIXED, *(dict(find=f'#{i}', deleteRow=True) for i in (36, 39, 42, 45)))

    def test_shift_keeps_xml_and_refuses_cut(self):
        from lxml import etree
        def prepare(d, ls):
            t = ls[42].node.find('.//{*}t')
            t.text = '앞'
            etree.SubElement(t, source_swap.HP + 'lineBreak').tail = '중간'
            etree.SubElement(t, source_swap.HP + 'lineBreak').tail = '뒤'
            ls[42].node.find('{*}run').set('charPrIDRef', '5')
            for cell in ls[42].cell.getparent().findall('{*}tc'):
                cell.find('{*}cellSz').set('height', '12000')
        path = self.fixture(prepare)
        old = self.table_rows(path)
        rows = [list(source_swap.swap_tables.row_values(row)) for row in old]
        for prefix in ('앞', '앞중간'):
            rows[2][0] = prefix
            with self.assertRaisesRegex(ValueError, '(?s)줄바꿈 뒤.*뒤.*null'):
                self.swap(path, dict(table=2, rows=rows))
            self.assertFalse(self.out.exists())
        rows[2][0] = '앞중간뒤'
        rows.insert(2, ['새 기록', '새 범위', '새 조건'])
        result = self.swap(path, dict(table=2, rows=rows))
        after = self.table_rows(self.out)
        for i, j in [(0, 0), (1, 1), (2, 3), (3, 4)]:
            self.assertEqual(self.normalized(old[i]), self.normalized(after[j]))
        self.assertIn('새 기록', result['changedLines'][0])

    def test_paragraph_cut_and_locked_row(self):
        path = self.out.with_name('두문단.hwpx')
        source_swap.swap(MIXED, path, [dict(find='#39', line=True, replace='첫 문단\n다음 문단')])
        rows = [[None] * 3 for _ in range(4)]
        rows[1][0] = '첫 문단'
        with self.assertRaisesRegex(ValueError, '다음 문단.*null'):
            self.swap(path, dict(table=2, rows=rows))
        locked = self.fixture(lambda d, ls: d.table(2).set('lock', '1'))
        with self.assertRaisesRegex(ValueError, '잠긴'):
            self.swap(locked, dict(find='#39', deleteRow=True))

    def test_guide_like_pairs_work_on_result(self):
        def prepare(d, ls):
            ls[29].node.find('.//{*}t').text = '예시 입력'
            ls[29].node.find('{*}run').set('charPrIDRef', '5')
        path = self.fixture(prepare)
        result = self.swap(path, dict(find='#29', line=True, replace='실제 값'))
        note, = result['styleNotes']
        self.assertEqual(note['line'], '#29')
        self.assertIn('like', note['pairs'][0])
        fixed = self.out.with_name('서식.hwpx')
        source_swap.swap(self.out, fixed, note['pairs'])
        body = source_swap.lines_in([r for _, r in source_swap.se.sections(fixed)])
        self.assertEqual([l.text for l in body].count('실제 값'), 1)
        self.assertNotEqual(body[28].runs[0]['char_pr'], '5')

    def test_guide_and_numeric_width(self):
        def prepare(d, ls):
            ls[39].node.find('.//{*}t').text = '예시 입력'
            ls[39].node.find('{*}run').set('charPrIDRef', '5')
            ls[40].cell.find('{*}cellSz').set('width', '1800')
        path = self.fixture(prepare)
        result = self.swap(path, dict(find='#39', line=True, replace='성수'), dict(find='#40', line=True, replace='2,646.38'))
        self.assertEqual(result['styleNotes'], [dict(line='#39', value='성수', color='#2E74B5')])
        self.assertIn('2,646.38', result['tellUser'][0])
        same = source_swap.swap(self.out, self.out.with_name('동일.hwpx'), [dict(find='#40', line=True, replace='2,646.38')])
        self.assertNotIn('tellUser', same)
        self.assertNotIn('styleNotes', same)

    def test_pdf_images_blank_number_and_table_heading(self):
        import pymupdf
        sys.path.insert(0, str(ROOT.parent/'hwpx-windows-finalize/scripts'))
        import page_layout
        pdf = self.out.with_suffix('.pdf')
        self.swap(MIXED, dict(find='#33', line=True, replace='[양식 3] 신청 단체 현황'),
                  dict(find='#34', line=True, replace='단체 현황'), dict(find='#39', line=True, replace='2024.12.26'))
        with pymupdf.open() as doc:
            page = doc.new_page()
            for y, text in [(420, '[양식 3] 신청 단체 현황'), (445, '단체 현황')]:
                page.insert_text((50, y), text, fontname='korea')
            page = doc.new_page()
            page.insert_text((50, 110), '자료', fontname='korea')
            page.draw_rect((50, 130, 110, 180))
            page.insert_text((54, 145), '2024.12.')
            page.insert_text((54, 160), '26')
            page = doc.new_page()
            pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 20, 20), 0)
            pix.clear_with(0)
            for y in (20, 130, 170, 790):
                page.insert_image((50, y, 70, y+20), pixmap=pix)
            doc.new_page()
            doc.save(pdf)
        report = page_layout.measure(pdf, self.out, MIXED)
        self.assertEqual(report['counts']['NUMBER_SPLIT'], 1)
        self.assertEqual([v['text'] for v in report['overflow']], ['그림 2개', '빈 쪽'])
        self.assertEqual([v['pair'] for v in report['suggestions']], [dict(find='#33', pageBreak=True)])
        self.assertNotIn('NUMBER_SPLIT', page_layout.measure(pdf, self.out, self.out)['counts'])
        # Once broken before the title, the table that has no room above must not ask to undo it.
        broken = self.out.with_name('나눔.hwpx')
        source_swap.swap(self.out, broken, [dict(find='#33', pageBreak=True)])
        for bottom, wanted in ((700, []), (300, [dict(find='[양식 3] 신청 단체 현황', pageBreak=False)])):
            again = pdf.with_name(f'{bottom}.pdf')
            with pymupdf.open() as doc:
                page = doc.new_page()
                for y in range(90, 300, 20):
                    page.insert_text((50, y), f'앞 {y}', fontname='korea')
                page = doc.new_page()
                page.insert_text((50, 90), '[양식 3] 신청 단체 현황', fontname='korea')
                page.insert_text((50, 115), '단체 현황', fontname='korea')
                for x in (50, 250):
                    for k in range(4):
                        step = (bottom - 130) / 4
                        page.draw_rect((x, 130 + k*step, x + 200, 130 + (k+1)*step))
                        page.insert_text((x + 5, 150 + k*step), f'칸{x}{k}', fontname='korea')
                doc.new_page().insert_text((50, 90), '끝', fontname='korea')
                doc.save(again)
            pairs = [v['pair'] for v in page_layout.measure(again, broken)['suggestions'] if v['page'] == 1]
            self.assertEqual(pairs, wanted)

    def test_merged_rows_follow_the_new_groups(self):
        for rows in ([['과제', '지표'], ['󰊱 읽기', '참여율'], ['대출 권수'], ['기록장'], ['󰊲 나누기', '동아리 수']], [['과제', '지표'], ['󰊱 읽기', '참여율']]):
            with self.subTest(len(rows)):
                self.out.unlink(missing_ok=True)
                self.swap(MERGED, {'table': 27, 'rows': rows})
                shown = [t.split('] ', 1)[1].replace('▪', '') for t in lines(self.out, '[표27')]
                self.assertEqual(shown, [' | '.join(r) for r in rows])

    def test_deleting_the_front_keeps_page_settings_and_drops_its_unused_files(self):
        result = self.swap(SCHOOL, {'from': '독서·책놀이 주간', 'to': '추진 방침', 'delete': True})
        self.assertEqual(result['settingsMoved'], 1)
        with zipfile.ZipFile(self.out) as package:
            section = package.read('Contents/section0.xml').decode('utf-8')
        self.assertEqual(section.count('<hp:secPr'), 1)

    def test_only_a_picture_named_by_a_pair_leaves_the_package(self):
        def images(path):
            with zipfile.ZipFile(path) as package:
                return sorted(n for n in package.namelist() if n.startswith('BinData/'))
        self.swap(MIXED, {'find': '검토 의견: 추가 확인', 'replace': '새 의견', 'line': True})
        self.assertEqual(images(self.out), images(MIXED))
        self.out.unlink()
        self.swap(MIXED, {'picture': 1, 'delete': True})
        self.assertLess(len(images(self.out)), len(images(MIXED)))

    def test_marks_stay_and_names_that_look_like_marks_are_text(self):
        for old, new, want in [('□ 옛 제목', '새 제목', '□ 새 제목'), ('󰊱 옛 과제', '새 과제', '󰊱 새 과제'), ('1. 옛 제목', '2. 새 제목', '2. 새 제목'),
                               ('○○학교 안내', '새봄학교 안내', '새봄학교 안내'), ('-5도', '3도', '3도'), ('- 옛 줄', '- 새 줄', '- 새 줄')]:
            with self.subTest(old):
                self.assertEqual(keep_marker(old, new), want)


if __name__ == '__main__':
    unittest.main()
