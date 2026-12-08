"""Registration regressions use synthetic HWPX fragments or synthetic printed pages."""
from pathlib import Path
from copy import deepcopy
from io import BytesIO
import json
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from lxml import etree
import pymupdf

SKILLS = Path(__file__).resolve().parents[1] / 'plugins/hancom-desktop/skills'
sys.path[:0] = [str(SKILLS/'hwpx/scripts'), str(SKILLS/'hwpx-windows-finalize/scripts')]
from build_assembly_template import HP, prepare, replace_text
import assembly_grid as grid
import assembly_toc as toc
import hangul_task
import selected_assembly as selected
from native_assembly import _by_label, build_plan, check_output, load_template, set_column_weights
from propose_assembly_map import propose, role_of
from register_assembly_template import empty_blocks, page_boundary_problems, pdf_pages, structural_counts, toc_links

CATALOG = SKILLS/'hwpx/assets/document-templates/assembly'


class RegistrationTests(unittest.TestCase):
    def test_selected_styles_feed_new_merged_table_and_drop_unselected_material(self):
        seed=selected.SEED.with_name('schedule.hwpx')
        section,header=selected.builder.load(seed)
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
            src=work/'original.hwpx'
            selected.builder.write_part(seed,src,section,header)
            with zipfile.ZipFile(src,'a') as z:
                z.writestr('BinData/unselected-note.bin',b'private sample')
            spec=dict(sourceSha256=selected.builder.sha(src),title=dict(paragraph=0,cell=[0,0]),
                      item=dict(paragraph=0,cell=[1,1]),tables=dict(results=dict(paragraph=0,footerRows=1,caption=True)))
            selection=work/'selection.json'
            selection.write_text(json.dumps(spec),encoding='utf-8')
            outcome=hangul_task.register(src,'demo',work/'reg',selection=selection)
            self.assertEqual(outcome['native'],'NOT_RUN')
            self.assertIn([0,1],outcome['selectionReport']['clearedCoverCells'])
            manifest=load_template(Path(outcome['catalog']),'demo')
            for part in manifest['parts'].values():
                with zipfile.ZipFile(part['path']) as z:
                    self.assertNotIn('BinData/unselected-note.bin',z.namelist())
                    self.assertNotIn(b'ORIGINAL',z.read('Contents/section0.xml'))
            node=dict(t='table',part='results',header=['Head','Merged head'],rows=[['A','B','C'],['D','E','F']],
                      footer=['Total','Done'],caption='New caption')
            plan=build_plan(manifest,dict(cover=dict(title='New title'),nodes=[node]),work/'instances')
            ref=next(v for k,v in plan['parts'].items() if k.startswith('results@'))
            actual=next(selected.builder.load(Path(ref['path']))[0].iter(HP+'tbl'))
            self.assertEqual([len(r.findall(HP+'tc')) for r in actual.findall(HP+'tr')],[2,3,3,2])
            self.assertEqual([c.get('colSpan') for c in actual.findall(HP+'tr')[-1].iter(HP+'cellSpan')],['1','2'])
            self.assertEqual(''.join(actual.find(HP+'caption').itertext()),'New caption')
            self.assertEqual([selected.builder.text_of(c) for c in actual.iter(HP+'tc')],
                             ['Head','Merged head','A','B','C','D','E','F','Total','Done'])
            for changes in ({'sourceSha256':'wrong'},{'tables':{'results':{'paragraph':0,'unitRows':3}}}):
                with self.assertRaises(ValueError):
                    selected.register(src,'demo',work/'invalid',dict(spec,**changes))
                self.assertFalse((work/'invalid').exists())

    def test_split_text_stays_inside_one_paragraph(self):
        root = etree.fromstring(f'<sec xmlns:h="{HP[1:-1]}"><h:p><h:run><h:t>A</h:t></h:run><h:run><h:t>B</h:t></h:run></h:p><h:p><h:run><h:t>C</h:t></h:run></h:p></sec>')
        with self.assertRaises(ValueError):
            replace_text(root, 'BC', 'X')
        replace_text(root, 'AB', '[title]')
        self.assertEqual([x.text for x in root.iter(HP+'t')], ['[title]', '', 'C'])

    def test_row_label_whitespace_must_be_unambiguous(self):
        spec = {'rowLabels': [{'label':'NorthWing', 'cells':1}]}
        self.assertEqual(_by_label(spec, {'North Wing':['3']}, 'grid'), ['3'])
        spec['rowLabels'].append({'label':'North  Wing', 'cells':1})
        with self.assertRaises(ValueError):
            _by_label(spec, {'North Wing':['3']}, 'grid')

    def test_unresolved_revisions_block_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/'tracked.hwpx'
            with zipfile.ZipFile(src, 'w') as z:
                z.writestr('Contents/header.xml', '<header/>')
                z.writestr('Contents/section0.xml', f'<sec xmlns:h="{HP[1:-1]}"><h:p><h:run><h:deleteBegin/></h:run></h:p></sec>')
            with self.assertRaisesRegex(ValueError, '변경 추적'):
                propose(src, 'demo')

    def test_physical_pages_and_stale_contents(self):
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
            self.assertEqual([p['orientation'] for p in pdf_pages(path)], ['portrait','landscape'])
            self.assertEqual(toc_links(path)[0]['status'], 'MISMATCH')

    def test_one_missing_or_extra_sheet_needs_review(self):
        self.assertTrue(page_boundary_problems(['A','B'], ['A']))
        self.assertTrue(page_boundary_problems(['A'], ['A','B']))
        self.assertTrue(page_boundary_problems(['A','B'], ['A','C']))
        self.assertEqual(page_boundary_problems(['A','B'], ['A','B']), [])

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
                with patch('run_native_job.run',side_effect=render),patch('native_assembly.check_output',return_value={'ok':True}):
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

    def test_multiple_saved_sections_are_listed_in_order(self):
        source = CATALOG/'plan-official/parts/item.hwpx'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = root/'raw.hwpx'
            first = f'<sec xmlns:h="{HP[1:-1]}"><h:p><h:run/></h:p></sec>'
            later = f'''<sec xmlns:h="{HP[1:-1]}"><h:p><h:run><h:t>2. <h:lineBreak/>Schedule 2032</h:t>
                <h:pic><h:shapeComment>Fictional diagram</h:shapeComment></h:pic>
                <h:ctrl><h:fieldBegin type="FORMULA"/><h:fieldEnd/></h:ctrl></h:run></h:p></sec>'''
            with zipfile.ZipFile(source) as original, zipfile.ZipFile(raw,'w') as package:
                for entry in original.infolist():
                    package.writestr(entry, first if entry.filename=='Contents/section0.xml' else original.read(entry))
                package.writestr('Contents/section1.xml',later)
            spec = dict(kind='block', keepFaces=True, range=[0,2])
            parts = dict(prepare('block',spec,raw,root,0))
            part = parts['block']
            self.assertEqual(part['texts'],['2.','Schedule 2032'])
            self.assertTrue(part['numberedLines'][0].endswith('Schedule 2032'))
            self.assertEqual(part['reviewTexts'],['Schedule 2032'])
            self.assertEqual(part['pictureDescriptions'],['Fictional diagram'])
            self.assertEqual(structural_counts(root/part['file'])['fieldBegin:FORMULA'],1)
            (root/'manifest.json').write_text(json.dumps({'parts':parts}),encoding='utf-8')
            self.assertEqual(empty_blocks(root,{'parts':{'block':spec}}),[])

    def test_numbering_and_fields_in_a_table_select_a_fixed_block(self):
        for node in ('<h:newNum/>','<h:fieldBegin type="FORMULA"/>','<h:fieldEnd/>'):
            with self.subTest(node=node):
                paragraph = etree.fromstring(f'<h:p xmlns:h="{HP[1:-1]}"><h:run><h:tbl><h:tr><h:tc><h:subList>'
                    f'<h:p><h:run><h:ctrl>{node}</h:ctrl></h:run></h:p></h:subList></h:tc></h:tr></h:tbl></h:run></h:p>')
                self.assertEqual(role_of(paragraph,set())['role'],'block')

    def test_boundary_table_removed_only_after_both_selection_and_table_match(self):
        def document(text):
            return etree.fromstring(f'''<sec xmlns:h="{HP[1:-1]}"><h:p><h:run><h:t>Heading</h:t></h:run></h:p>
                <h:p><h:run/></h:p><h:p><h:run><h:tbl rowCnt="1" colCnt="1"><h:tr><h:tc>
                <h:cellAddr colAddr="0" rowAddr="0"/><h:cellSpan colSpan="1" rowSpan="1"/><h:subList><h:p><h:run>
                <h:t>{text}</h:t></h:run></h:p></h:subList></h:tc></h:tr></h:tbl></h:run></h:p></sec>''')
        source = document('next cell')
        prefix = grid.plain_prefix_hash(list(source)[:2])
        boundary = dict(prefix=prefix,table=grid.boundary_table_hash(source[-1]))
        seed = CATALOG/'plan-official/parts/item.hwpx'
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name, original, proof, removed in [('matched',source,boundary,True),
                    ('other-table',document('other cell'),boundary,False),
                    ('changed-prefix',source,dict(boundary,prefix='other'),False)]:
                raw=root/f'{name}.hwpx'
                with zipfile.ZipFile(seed) as old, zipfile.ZipFile(raw,'w') as package:
                    for item in old.infolist():
                        package.writestr(item,etree.tostring(original) if item.filename=='Contents/section0.xml' else old.read(item))
                spec=dict(kind='block',keepFaces=True,range=[20,22],nextTableBoundary=proof)
                part=dict(prepare(name,spec,raw,root,0))[name]
                with zipfile.ZipFile(root/part['file']) as result:
                    made=etree.fromstring(result.read('Contents/section0.xml'))
                self.assertEqual(len(made.findall(HP+'p')),3)
                self.assertEqual(len(list(made.iter(HP+'tbl'))),0 if removed else 1)
                self.assertEqual('rangeReview' in part,not removed)

    def test_grid_highlights_fixed_spaces_and_native_slot_merges(self):
        table=etree.fromstring(f'''<h:tbl xmlns:h="{HP[1:-1]}"><h:tr><h:tc><h:subList><h:p><h:run>
            <h:t>A<h:markpenBegin color="#FFFFFF"/>BC<h:markpenEnd/>D<h:fwSpace/>E</h:t>
            </h:run></h:p></h:subList></h:tc></h:tr></h:tbl>''')
        self.assertTrue(grid.supported(table))
        self.assertEqual(grid.cell_value(next(table.iter(HP+'tc'))),'ABCD E')
        saved=[getattr(el,key) for el,key in grid.slots(table)]
        original=['A','B','C','D','E']
        groups=grid.saved_slot_groups(saved,[1]*5,grid.fingerprint(original))
        self.assertEqual(groups,[1,2,1,1])
        self.assertEqual(list(grid.join_slots(['one','two','three','four','five'],groups)),['one','twothree','four','five'])
        self.assertIsNone(grid.saved_slot_groups(saved,[2,1,1,1],grid.fingerprint(['AB','C','D','E'])))
        self.assertIsNone(grid.saved_slot_groups(saved,[1]*5,grid.fingerprint(['X','B','C','D','E'])))
        next(table.iter(HP+'fwSpace')).set('href','external')
        self.assertFalse(grid.supported(table))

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

    def test_registration_preview_links_exist_on_a_failed_native_run(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = CATALOG/'plan-official/parts/item.hwpx'
            work = folder/'registration'
            def failed_native(*args,**kwargs):
                work.mkdir()
                (work/'source.pdf').touch()
                (work/'report.json').write_text(json.dumps(dict(status='REVIEW',catalog=str(CATALOG),
                    check1=dict(status='FAIL_RUN',ok=False,error='unavailable PDF'))),encoding='utf-8')
                return CompletedProcess([],1,stdout='',stderr='')
            with patch('subprocess.run',side_effect=failed_native):
                result=hangul_task.register(source,'plan-official',work)
            self.assertNotIn('preview',result)
            self.assertTrue(Path(result['sourcePdf']).is_file())
            self.assertIn('unavailable PDF',result['problems'])


if __name__ == '__main__':
    unittest.main()
