"""Assembly regressions use synthetic HWPX fragments or synthetic printed pages."""
from pathlib import Path
from copy import deepcopy
from io import BytesIO
import json
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from lxml import etree
import pymupdf

SKILLS = Path(__file__).resolve().parents[1] / 'plugins/hancom-desktop/skills'
sys.path[:0] = [str(SKILLS/'hwpx/scripts'), str(SKILLS/'hwpx-windows-finalize/scripts')]
import assembly_grid as grid
import assembly_toc as toc
import hangul_task
from test_native_assembly import load_part, write_part
from native_assembly import HP, _by_label, build_plan, check_output, load_template, set_column_weights

CATALOG = SKILLS/'hwpx/assets/document-templates/assembly'


class AssemblyTests(unittest.TestCase):
    def test_merged_header_and_footer_survive_repeated_rows(self):
        manifest=load_template(CATALOG,'plan-official')
        part=manifest['parts']['schedule']
        seed=part['path']
        section,header=load_part(seed)
        table=next(section.iter(HP+'tbl'))
        first,unit=table.findall(HP+'tr')
        for row in (first,unit):
            for i,cell in enumerate(row.findall(HP+'tc')):
                run=next(cell.iter(HP+'run'))
                for child in list(run):
                    run.remove(child)
                etree.SubElement(run,HP+'t').text=f'ORIGINAL{i}'
        def merge_last_two(row):
            cells=row.findall(HP+'tc')
            cells[1].find(HP+'cellSpan').set('colSpan','2')
            width=sum(int(c.find(HP+'cellSz').get('width')) for c in cells[1:])
            cells[1].find(HP+'cellSz').set('width',str(width))
            row.remove(cells[2])
        merge_last_two(first)
        footer=deepcopy(first)
        for addr in footer.iter(HP+'cellAddr'):
            addr.set('rowAddr','2')
        table.append(footer)
        table.set('rowCnt','3')
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)
            caption=etree.SubElement(table,HP+'caption',side='TOP',gap='400')
            caption.append(deepcopy(first.find(HP+'tc').find(HP+'subList')))
            src=work/'merged.hwpx'
            write_part(seed,src,section,header)
            part['path']=str(src)
            part['table'].update(firstColumnPrefix='',headerCells=2,header=['A','B'],footerRows=1,footerCells=2,caption=True)
            node=dict(t='table',part='schedule',header=['Head','Merged head'],rows=[['A','B','C'],['D','E','F']],
                      footer=['Total','Done'],caption='New caption')
            plan=build_plan(manifest,dict(cover=dict(title='New title',date='2032.'),nodes=[dict(t='chapter',text='Opening'),node]),work/'instances')
            key=next(s['part'] for s in plan['steps'] if 'tableRows' in s.get('expect',{}))
            actual=next(load_part(plan['parts'][key]['path'])[0].iter(HP+'tbl'))
            self.assertEqual([len(r.findall(HP+'tc')) for r in actual.findall(HP+'tr')],[2,3,3,2])
            self.assertEqual([c.get('colSpan') for c in actual.findall(HP+'tr')[-1].iter(HP+'cellSpan')],['1','2'])
            self.assertEqual(''.join(actual.find(HP+'caption').itertext()),'New caption')
            self.assertEqual([grid.cell_value(c) for c in actual.iter(HP+'tc')],
                             ['Head','Merged head','A','B','C','D','E','F','Total','Done'])
    def test_row_label_whitespace_must_be_unambiguous(self):
        spec = {'rowLabels': [{'label':'NorthWing', 'cells':1}]}
        self.assertEqual(_by_label(spec, {'North Wing':['3']}, 'grid'), ['3'])
        spec['rowLabels'].append({'label':'North  Wing', 'cells':1})
        with self.assertRaises(ValueError):
            _by_label(spec, {'North Wing':['3']}, 'grid')

    def test_stale_contents_on_landscape_body_page(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'report.pdf'
            with pymupdf.open() as doc:
                contents=doc.new_page(width=400,height=600)
                contents.insert_text((50,40),'Contents')
                contents.insert_text((50,80),'Overview.....1')
                body = doc.new_page(width=600,height=400)
                body.insert_text((50,70),'Overview')
                body.insert_text((290,380),'- 2 -')
                doc.save(path)
            self.assertEqual(toc.toc_links(path)[0]['status'], 'MISMATCH')

    def test_toc_changes_only_verified_numbers_after_a_second_render(self):
        import shutil
        def make_pdf(path,listed,heading='Contents',other='Target',changed_body=False):
            with pymupdf.open() as doc:
                contents=doc.new_page(width=400,height=600)
                contents.insert_text((45,40),heading)
                for y,label in [(90,'Anchor.....1'),(125,'Target.....'+str(listed)),(160,'Missing title.....9')]:
                    contents.insert_text((45,y),label)
                for i,title in enumerate(('Anchor',other),1):
                    page=doc.new_page(width=400,height=600)
                    page.insert_text((45,80),title)
                    page.insert_text((45,170),'Body changed' if changed_body else 'Body stays')
                    page.insert_text((190,565),f'- {i} -')
                doc.save(path)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for case in ('normal','wrong-render','dot-price'):
                folder=root/case
                folder.mkdir()
                hwpx,pdf=folder/'output.hwpx',folder/'output.pdf'
                with zipfile.ZipFile(hwpx,'w') as z:
                    z.writestr('Contents/section0.xml',f'''<sec xmlns:h="{HP[1:-1]}">
                        <h:p><h:run><h:t>Anchor.....1</h:t></h:run></h:p>
                        <h:p><h:run><h:t>Target</h:t></h:run><h:run><h:t><h:tab leader="3"/> 8</h:t></h:run></h:p>
                        <h:p><h:run><h:t>Elsewhere 8</h:t></h:run></h:p></sec>''')
                make_pdf(pdf,8,'Price list' if case=='dot-price' else 'Contents')
                old_pair=hwpx.read_bytes(),pdf.read_bytes()
                def render(src,dst,printed,work):
                    self.assertNotEqual(case,'dot-price')
                    shutil.copyfile(src,dst)
                    make_pdf(printed,2,changed_body=case=='wrong-render')
                    return dict(status='PASS_NATIVE',receiptPath=str(work/'receipt.json'))
                def verify_plan(projected):
                    return check_output(projected,dict(steps=[dict(op='insert',expect=dict(texts=['Target 8'],formattedParagraph=True))]))['ok']
                result=toc.correct(hwpx,pdf,folder,render,verify_plan)
                if case=='normal':
                    self.assertEqual(result['status'],'REVIEW')  # third row still has no proven destination
                    self.assertEqual([(e['old'],e['new']) for e in result['changed']],[(8,2)])
                    self.assertEqual([e['status'] for e in result['entries']],['MATCH','MATCH','UNKNOWN'])
                    with zipfile.ZipFile(hwpx) as z:
                        text=z.read('Contents/section0.xml').decode()
                    self.assertIn(' 2</h:t>',text)
                    self.assertIn('Elsewhere 8',text)
                else:
                    self.assertEqual(result['status'],'NO_ENTRIES' if case=='dot-price' else 'REVIEW')
                    self.assertEqual((hwpx.read_bytes(),pdf.read_bytes()),old_pair)

    def test_toc_does_not_edit_ambiguous_xml_or_a_cross_paragraph_field(self):
        entry=dict(title='Target',listed=8,printed=2,status='MISMATCH',sameNumbering=True)
        item='<h:p><h:run><h:t>Target.....8</h:t></h:run></h:p>'
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for i,rows in enumerate([item+item,'<h:p><h:run><h:ctrl><h:fieldBegin/></h:ctrl></h:run></h:p>'+item]):
                path=root/f'{i}.hwpx'
                with zipfile.ZipFile(path,'w') as z:
                    z.writestr('Contents/section0.xml',f'<sec xmlns:h="{HP[1:-1]}">{rows}</sec>')
                self.assertEqual(toc.patch_copy(path,root/'changed.hwpx',[entry]),[])
                self.assertFalse((root/'changed.hwpx').exists())

    def test_one_remaining_dot_needs_the_same_leader_tab_and_only_dot_ink_may_disappear(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def make_hwpx(name,digit,tab):
                path=root/(name+'.hwpx')
                with zipfile.ZipFile(path,'w') as package:
                    package.writestr('Contents/section0.xml',f'<sec xmlns:h="{HP[1:-1]}"><h:p><h:run><h:t>'
                                     f'Target{tab} {digit}</h:t></h:run></h:p></sec>')
                return path
            def make_pdf(name,entry,mark=False):
                path=root/(name+'.pdf')
                with pymupdf.open() as document:
                    page=document.new_page(width=400,height=600)
                    page.insert_text((45,50),'Contents')
                    page.insert_text((45,90),'Anchor.....9')
                    page.insert_text((45,120),entry)
                    if mark:
                        x=45+pymupdf.get_text_length('Target.',fontsize=11)
                        page.draw_line((x,111),(x+.5,112),width=.5)
                    for title,folio in [('Anchor',9),('Target',10)]:
                        page=document.new_page(width=400,height=600)
                        page.insert_text((45,65),title)
                        page.insert_text((190,560),f'- {folio} -')
                    document.save(path)
                return path
            tab='<h:tab type="2" leader="3"/>'
            before=make_pdf('before','Target... 9')
            after=make_pdf('after','Target. 10')
            orig=make_hwpx('pre-edit',9,tab)
            edited=make_hwpx('edited',10,tab)
            saved=make_hwpx('saved',10,tab)
            old=toc.toc_links(before,orig)
            changes=[e for e in old if e['sameNumbering']]
            new=toc.toc_links(after,saved)
            self.assertEqual([e['listed'] for e in new],[9,10])
            self.assertTrue(new[-1]['shortLeader'])
            self.assertTrue(toc.confirm(edited,saved,before,after,old,new,changes))
            self.assertEqual([e['listed'] for e in toc.toc_links(after)],[9])
            literal=make_hwpx('literal',10,'.....')
            self.assertEqual([e['listed'] for e in toc.toc_links(after,literal)],[9])
            wrong_tab=make_hwpx('other-tab',10,'<h:tab type="2" leader="1"/>')
            self.assertFalse(toc.confirm(edited,wrong_tab,before,after,old,toc.toc_links(after,wrong_tab),changes))
            marked=make_pdf('changed-space','Target. 10',mark=True)
            self.assertFalse(toc.confirm(edited,saved,before,marked,old,toc.toc_links(marked,saved),changes))

    def test_assemble_uses_final_pdf_physical_pages_and_keeps_unsupported_folios_for_review(self):
        import shutil
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for index,labels in enumerate([[],['Front matter.....iv'],['Front matter.....iv','Appendix.....A-3','Chapter.....1']]):
                case=root/str(index)
                case.mkdir()
                def render(source,mode,output,pdf,run_dir,context,timeout,composition):
                    shutil.copyfile(source,output)
                    with pymupdf.open() as doc:
                        page=doc.new_page(width=400,height=600)
                        page.insert_text((40,40),'Contents' if labels else 'Ordinary cover')
                        for i,label in enumerate(labels):
                            page.insert_text((40,75+i*20),label)
                        body=doc.new_page(width=400,height=600)
                        body.insert_text((40,70),'Chapter')
                        body.insert_text((190,560),'- 1 -')
                        doc.save(pdf)
                    Path(run_dir).mkdir()
                    receipt=Path(run_dir)/'receipt.json'
                    receipt.write_text(json.dumps(dict(pageCountAfter=9)),encoding='utf-8')
                    return dict(status='PASS_NATIVE',receiptPath=str(receipt))
                outline=dict(cover=dict(title='Plan',date='2030'),nodes=[dict(t='chapter',text='Opening')])
                with patch.object(hangul_task,'sandbox_block',return_value=None), patch('run_native_job.run',side_effect=render),patch('native_assembly.check_output',return_value={'ok':True}):
                    result=hangul_task.assemble('plan-official',outline,case/'result.hwpx',case/'printed.pdf',case/'run',
                                                'ordinary-shell',catalog=CATALOG)
                self.assertEqual((result['pages'],result['receiptPages']),(2,9))
                self.assertEqual(result['status'],'REVIEW_TOC' if labels else 'PASS_NATIVE')
                self.assertEqual(result['tocCorrection']['changed'],[])
                if labels:
                    entries=result['tocCorrection']['entries']
                    self.assertEqual([(e['listed'],e['status']) for e in entries if isinstance(e['listed'],str)],
                                     [(value.split('.....')[1],'UNKNOWN') for value in labels if not value.endswith('1')])

    def test_resave_keeps_editable_content_but_may_merge_runs_and_clean_unused_styles(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def write(name,runs,objects,asset=b'original'):
                path=root/name
                with zipfile.ZipFile(path,'w') as z:
                    z.writestr('Contents/section0.xml',f'<sec xmlns:h="{HP[1:-1]}"><h:p>{runs}{objects}</h:p></sec>')
                    z.writestr('Contents/header.xml',f'<styles unused="{name}"/>')
                    z.writestr('Contents/content.hpf','<manifest><item id="asset" href="BinData/p.png"/></manifest>')
                    z.writestr('BinData/p.png',asset)
                return toc.saved_contents(path)
            split='<h:run><h:t>A</h:t></h:run><h:run><h:t>B</h:t></h:run>'
            merged='<h:run><h:t>AB</h:t></h:run>'
            table='<h:tbl rowCnt="1" colCnt="1"><h:tr><h:tc/></h:tr></h:tbl>'
            field='<h:fieldBegin type="FORMULA"/><h:fieldEnd/>'
            picture='<h:pic><h:img binaryItemIDRef="asset"/></h:pic>'
            objects=table+field+picture
            baseline=write('before.hwpx',split,objects)
            self.assertEqual(baseline,write('merged.hwpx',merged,objects))
            for i,deleted in enumerate((table,field,picture)):
                self.assertNotEqual(baseline,write(f'deleted-{i}.hwpx',merged,objects.replace(deleted,'')))
            self.assertNotEqual(baseline,write('lost-text.hwpx','',objects))
            self.assertNotEqual(baseline,write('changed-picture.hwpx',merged,objects,b'different'))

    def test_folio_anchor_is_local_to_its_contents_and_summary_prose_is_not_a_heading(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'groups.pdf'
            with pymupdf.open() as doc:
                # Two separately titled contents pages followed by a common body folio sequence.
                for title,rows in [('Contents',['Anchor.....1']),('Table of contents',['Target.....8','Other title.....9'])]:
                    page=doc.new_page(width=400,height=600)
                    page.insert_text((45,40),title)
                    for i,entry in enumerate(rows):
                        page.insert_text((45,80+25*i),entry)
                for i,title in enumerate(('Anchor','Target','Summary of Other title resources'),1):
                    page=doc.new_page(width=400,height=600)
                    page.insert_text((45,70),title)
                    page.insert_text((190,560),f'- {i} -')
                doc.save(path)
            entries=toc.toc_links(path)
            self.assertEqual([e['status'] for e in entries],['MATCH','MISMATCH','UNKNOWN'])
            self.assertFalse(any(e['sameNumbering'] for e in entries))

    def test_failed_second_publication_restores_the_complete_first_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            targets=(root/'public.hwpx',root/'public.pdf')
            candidates=(root/'new.hwpx',root/'new.pdf')
            for n,p in enumerate((*targets,*candidates)):
                p.write_bytes(bytes([n]))
            replace=toc.os.replace
            def locked(src,dst):
                if dst==targets[1]:
                    raise PermissionError('locked PDF')
                return replace(src,dst)
            with patch.object(toc.os,'replace',side_effect=locked),self.assertRaises(PermissionError):
                toc.publish_pair(candidates,targets,root/'before')
            self.assertEqual(tuple(p.read_bytes() for p in targets),(bytes([0]),bytes([1])))

    def test_grid_highlights_fixed_spaces_and_native_slot_merges(self):
        table=etree.fromstring(f'''<h:tbl xmlns:h="{HP[1:-1]}"><h:tr><h:tc><h:subList><h:p><h:run>
            <h:t>A<h:markpenBegin color="#FFFFFF"/>BC<h:markpenEnd/>D<h:fwSpace/>E</h:t>
            </h:run></h:p></h:subList></h:tc></h:tr></h:tbl>''')
        self.assertEqual(grid.cell_value(next(table.iter(HP+'tc'))),'ABCD E')
        saved=[getattr(el,key) for el,key in grid.slots(table)]
        self.assertEqual(saved,['A','BC','D','E'])
        groups=[1,2,1,1]
        self.assertEqual(grid.fingerprint(saved),grid.fingerprint(list(grid.join_slots(['A','B','C','D','E'],groups))))
        self.assertEqual(list(grid.join_slots(['one','two','three','four','five'],groups)),['one','twothree','four','five'])

    def test_formatted_output_matches_distinct_ordered_body_paragraphs(self):
        def checked(actual,expected):
            container = BytesIO()
            with zipfile.ZipFile(container,'w') as package:
                for n,paragraphs in actual:
                    package.writestr(f'Contents/section{n}.xml',f'<sec xmlns:h="{HP[1:-1]}">{paragraphs}</sec>')
            steps = [dict(op='insert',expect=dict(texts=[v],formattedParagraph=True)) for v in expected]
            return check_output(container,{'steps':steps})
        para = lambda text: f'<h:p><h:run><h:t>{text}</h:t></h:run></h:p>'
        missing = checked([(0,para('same')+para('[1]'))],['same','same'])
        self.assertFalse(missing['ok'])
        self.assertEqual(missing['missingOrMisorderedFormattedParagraphs'],[2])
        self.assertFalse(checked([(0,para('end')+para('begin'))],['begin','end'])['ok'])
        split = '<h:p><h:run><h:t>sa</h:t></h:run><h:run><h:t>me</h:t></h:run></h:p>'
        self.assertTrue(checked([(10,para('[1]')),(2,split+para('same'))],['same','same','[1]'])['ok'])
        nested = '<h:p><h:run><h:tbl>'+para('missing')+'</h:tbl></h:run></h:p>'
        self.assertFalse(checked([(0,nested)],['missing'])['ok'])

    def test_weighted_columns_are_opt_in_and_preserve_the_table_width(self):
        manifest = load_template(CATALOG,'plan-official')
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            def instance(name, **options):
                table = dict(t='table',part='schedule',rows=[['3. 15.','A','B']],**options)
                outline = dict(cover={'title':'Example','date':'2032. 1.'},nodes=[dict(t='chapter',text='Opening'),table])
                plan = build_plan(manifest,outline,folder/name)
                key = next(s['part'] for s in plan['steps'] if 'tableRows' in s.get('expect',{}))
                with zipfile.ZipFile(plan['parts'][key]['path']) as package:
                    return next(etree.fromstring(package.read('Contents/section0.xml')).iter(HP+'tbl'))
            def widths(table):
                return [[int(c.find(HP+'cellSz').get('width')) for c in row.findall(HP+'tc')] for row in table.findall(HP+'tr')]
            original=instance('original')
            weighted=instance('weighted',columnWeights=[3,1,.5])
            total=sum(widths(original)[0])
            self.assertEqual(original.find(HP+'sz').get('width'),weighted.find(HP+'sz').get('width'))
            for row in widths(weighted):
                self.assertEqual(sum(row),total)
                self.assertTrue(all(abs(w-total*r/4.5)<=1 for w,r in zip(row,[3,1,.5])))
            for index,bad in enumerate(([1,2], [1,0,1], [True,1,1], [1,float('nan'),2], [1,float('inf'),2], None)):
                with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,'columnWeights'):
                    instance(f'invalid-{index}',columnWeights=bad)
            with self.assertRaisesRegex(ValueError,'sourceGrid'):
                instance('conflict',columnWeights=[1,1,1],sourceGrid={})
            next(weighted.iter(HP+'cellSpan')).set('rowSpan','2')
            with self.assertRaisesRegex(ValueError,'병합'):
                set_column_weights(weighted,[1,1,1])


if __name__ == '__main__':
    unittest.main()
