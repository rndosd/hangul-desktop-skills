"""Source-derived multisection reports, without starting Hancom."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

from lxml import etree
import pymupdf

SKILLS=Path(__file__).resolve().parents[1]/'plugins/hancom-desktop/skills'
sys.path.insert(0,str(SKILLS/'hwpx/scripts'))
import section_assembly as sa

HP=sa.HP


def png(color):
    pic=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,9,5),False)
    pic.clear_with(color)
    return pic.tobytes('png')


def replace_section(source,target,change):
    with zipfile.ZipFile(source) as old,zipfile.ZipFile(target,'x') as new:
        for info in old.infolist():
            payload=old.read(info)
            if info.filename=='Contents/section0.xml':
                root=etree.fromstring(payload)
                change(root)
                payload=sa.serialized(root)
            new.writestr(info,payload)


def source_fixture(directory):
    seed=sa.selected.SEED.with_name('schedule.hwpx')
    with zipfile.ZipFile(seed) as z:
        data={n:z.read(n) for n in z.namelist()}
    section=etree.fromstring(data['Contents/section0.xml'])
    paragraph=deepcopy(next(next(section.iter(HP+'tbl')).iter(HP+'p')))
    section.append(paragraph)
    first=next(paragraph.iter(HP+'t'))
    first.text='SOURCE_ONLY_TITLE'
    tab=etree.SubElement(first,HP+'tab',width='1500',type='2',leader='1')
    tab.tail=' 987'
    setup=section[0].find(HP+'run')
    head=etree.SubElement(etree.SubElement(setup,HP+'ctrl'),HP+'header',id='4',applyPageType='BOTH')
    sub=etree.SubElement(head,HP+'subList')
    hp=deepcopy(paragraph)
    t=next(hp.iter(HP+'t'))
    t.remove(t[0]);t.text='SOURCE_ONLY_HEADER'
    run=t.getparent()
    etree.SubElement(etree.SubElement(run,HP+'ctrl'),HP+'autoNum',num='1',numType='PAGE')
    sub.append(hp)
    picture=deepcopy(paragraph)
    r=picture.find(HP+'run')
    r.remove(r.find(HP+'t'))
    frame=etree.SubElement(r,HP+'container',id='22')
    box=etree.SubElement(frame,HP+'rect',id='23')
    etree.SubElement(box,HP+'shapeComment').text='SOURCE_ONLY_NOTE'
    dt=etree.SubElement(box,HP+'drawText',name='SOURCE_ONLY_OBJECT_NAME')
    etree.SubElement(dt,HP+'subList').append(deepcopy(paragraph))
    pic=etree.SubElement(frame,HP+'pic',id='24')
    for tag in ('orgSz','curSz'):
        etree.SubElement(pic,HP+tag,width='675',height='375')
    rect=etree.SubElement(pic,HP+'imgRect')
    for i,(x,y) in enumerate([(0,0),(675,0),(675,375),(0,375)]):
        etree.SubElement(rect,sa.HC+f'pt{i}',x=str(x),y=str(y))
    etree.SubElement(pic,HP+'imgClip',left='0',top='0',right='675',bottom='375')
    etree.SubElement(pic,HP+'imgDim',dimwidth='675',dimheight='375')
    etree.SubElement(pic,'{http://www.hancom.co.kr/hwpml/2011/core}img',binaryItemIDRef='source_image')
    etree.SubElement(pic,HP+'sz',width='675',height='375',widthRelTo='ABSOLUTE',heightRelTo='ABSOLUTE')
    etree.SubElement(pic,HP+'shapeComment').text='SOURCE_ONLY_IMAGE_ALT'
    section.append(picture)
    hpf=etree.fromstring(data['Contents/content.hpf'])
    hpf.find('.//'+sa.OPF+'title').text='SOURCE_ONLY_METADATA'
    manifest=hpf.find(sa.OPF+'manifest')
    etree.SubElement(manifest,sa.OPF+'item',id='section1',href='Contents/section1.xml')
    etree.SubElement(manifest,sa.OPF+'item',id='source_image',href='BinData/source.png')
    etree.SubElement(hpf.find(sa.OPF+'spine'),sa.OPF+'itemref',idref='section1',linear='yes')
    data['Contents/content.hpf']=sa.serialized(hpf)
    data['Contents/section0.xml']=sa.serialized(section)
    wide=deepcopy(section)
    next(wide.iter(HP+'pagePr')).set('landscape','NARROWLY')
    data['Contents/section1.xml']=sa.serialized(wide)
    data['BinData/source.png']=png(19)
    data['BinData/private.bin']=b'SOURCE_ONLY_UNUSED'
    data['Preview/PrvText.txt']=b'SOURCE_ONLY_PREVIEW'
    file=directory/'original.hwpx'
    with zipfile.ZipFile(file,'x') as z:
        for key,value in data.items():
            z.writestr(key,value)
    (directory/'new.png').write_bytes(png(46))
    return file


class SectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.src=source_fixture(self.root)
        self.model=dict(sourceSha256=sa.B.sha(self.src),sections={'front':{'sourceSection':0},
             'wide':{'sourceSection':1,'header':{'paragraph':0}}},parts={
             'heading':dict(kind='text',section=0,paragraph=2),'toc':dict(kind='toc',section=0,paragraph=2),
             'table':dict(kind='table',section=1,paragraph=0,caption=True),
             'frame':dict(kind='frame',section=0,paragraph=3),'space':dict(kind='spacer',section=0,paragraph=1)})
        self.outline={'sections':[
            {'layout':'front','nodes':[{'part':'heading','text':'Contents'},{'part':'toc','target':'appendix','page':2},
                                       {'part':'frame','texts':['New box','New tail'],'images':[{'file':'new.png','description':'New image'}],
                                        'comments':['New shape']}]},
            {'layout':'wide','header':['New running header'],'nodes':[{'part':'heading','id':'appendix','text':'New appendix'},
              {'part':'space'},{'part':'table','header':['One','Two','Three'],'rows':[['A','B','C'],['D','E','F']], 'caption':'New caption'}]}]}
        self.dest=self.root/'result.hwpx'

    def build(self):
        return sa.build(self.src,self.model,self.outline,self.dest,self.root)

    def test_new_sections_sources_scope_and_editable_objects(self):
        desc=sa.build(self.src,self.model)
        self.assertEqual(desc['parts']['frame'],{'kind':'frame','texts':2,'images':1,'comments':1})
        self.assertEqual(desc['layouts']['wide']['header']['texts'],1)
        report=self.build()
        self.assertEqual(report['status'],'BUILT_FOR_REVIEW')
        self.assertEqual(report['tocStatus'],'REQUIRES_PRINT')
        self.assertEqual(report['contentAudit']['binaryReferences'],1)
        with zipfile.ZipFile(self.dest) as z:
            self.assertFalse(any(b'SOURCE_ONLY' in z.read(n) for n in z.namelist()))
            self.assertEqual([n for n in z.namelist() if n.startswith('BinData/')],['BinData/picture1.png'])
            hpf=etree.fromstring(z.read('Contents/content.hpf'))
            self.assertEqual([x.get('idref') for x in hpf.iter(sa.OPF+'itemref')],['header','section0','section1'])
            roots=[etree.fromstring(z.read(f'Contents/section{i}.xml')) for i in (0,1)]
            self.assertNotEqual(*[next(r.iter(HP+'pagePr')).get('landscape') for r in roots])
            self.assertEqual(next(roots[1].iter(HP+'tbl')).get('rowCnt'),'3')
            self.assertEqual(next(roots[1].iter(HP+'autoNum')).get('numType'),'PAGE')
            self.assertEqual([el.text for el in roots[0].iter(HP+'shapeComment')],['New shape','New image','그림 1. New image'])
            self.assertEqual(next(roots[0].iter(HP+'tab')).get('leader'),'1')
            self.assertEqual(next(roots[0].iter(HP+'tab')).tail,'2')
            self.assertEqual(z.read('Preview/PrvText.txt'),b'')

    def test_native_picture_location_is_distinguished_from_group_fallback(self):
        from section_picture_check import check
        self.build()
        def drop_child(root):
            pic=next(root.iter(HP+'pic'))
            pic.remove(pic.find(HP+'shapeComment'))
        saved=self.root/'saved.hwpx'
        replace_section(self.dest,saved,drop_child)
        self.assertEqual(check(self.dest,saved)['status'],'VERIFIED_GROUP_DESCRIPTION')
        self.assertEqual(check(self.dest,saved,True)['status'],'REVIEW')
        def change_group(root):
            next(root.iter(HP+'container')).find(HP+'shapeComment').text='Different'
        wrong=self.root/'wrong.hwpx'
        replace_section(saved,wrong,change_group)
        self.assertEqual(check(self.dest,wrong)['status'],'REVIEW')

    def test_master_page_omission_requires_all_refs_and_retains_page_dimensions(self):
        report=sa.Report(self.src,self.model,self.outline,self.root)
        sp=next(report.source.sections[0].iter(HP+'secPr'))
        sp.set('masterPageCnt','2')
        for key in ('masterpage1','masterpage2'):
            etree.SubElement(sp,HP+'masterPage',idRef=key)
            report.source.master_items.add(key)
        entry=self.outline['sections'][0]
        layout=self.model['sections']['front']
        for invalid in [None,['masterpage1'],['masterpage2','masterpage1']]:
            if invalid is not None:
                layout['reviewOmitMasterPages']=invalid
            with self.assertRaisesRegex(ValueError,'바탕쪽'):
                report.section(entry)
        layout['reviewOmitMasterPages']=['masterpage1','masterpage2']
        section=report.section(entry)
        self.assertFalse(list(section.iter(HP+'masterPage')))
        self.assertEqual(dict(next(section.iter(HP+'margin')).attrib),dict(next(sp.iter(HP+'margin')).attrib))

    def test_master_rebuild_keeps_page_field_and_binds_replacement_image(self):
        from section_picture_check import pictures
        with zipfile.ZipFile(self.src) as z:
            data={n:z.read(n) for n in z.namelist()}
        source=etree.fromstring(data['Contents/section0.xml'])
        prop=next(source.iter(HP+'secPr'))
        prop.set('masterPageCnt','1')
        etree.SubElement(prop,HP+'masterPage',idRef='original')
        master=etree.Element('masterPage',id='original',type='BOTH',pageNumber='0',pageDuplicate='0',pageFront='0')
        p=deepcopy(source[3])
        etree.SubElement(master,HP+'subList').append(p)
        group=next(p.iter(HP+'container'))
        run=group.getparent()
        for shape in list(group):
            run.append(shape)
            etree.SubElement(shape,HP+'pos',vertRelTo='PAPER',horzRelTo='PAPER')
        run.remove(group)
        next(p.iter(HP+'pic')).set('textWrap','BEHIND_TEXT')
        number_run=next(next(p.iter(HP+'drawText')).iter(HP+'run'))
        number=etree.SubElement(etree.SubElement(number_run,HP+'ctrl'),HP+'autoNum',numType='PAGE',num='1')
        etree.SubElement(number,HP+'autoNumFormat',type='DIGIT',supscript='0')
        manifest=etree.fromstring(data['Contents/content.hpf'])
        etree.SubElement(manifest.find(sa.OPF+'manifest'),sa.OPF+'item',id='original',href='Contents/masterpage9.xml')
        for path,root in [('Contents/content.hpf',manifest),('Contents/section0.xml',source),('Contents/masterpage9.xml',master)]:
            data[path]=sa.serialized(root)
        file=self.root/'with-master.hwpx'
        with zipfile.ZipFile(file,'x') as z:
            for path,payload in data.items():
                z.writestr(path,payload)
        self.model['sourceSha256']=sa.B.sha(file)
        self.model['sections']['front']['masterPages']=['original']
        self.outline['sections'][0]['masterPages']=[dict(texts=['New title','new tail'],comments=['New note'],
                images=[{'file':'new.png','description':'New paper'}])]
        result=sa.build(file,self.model,self.outline,self.dest,self.root)
        self.assertEqual(result['masterPages'][0]['type'],'BOTH')
        self.assertEqual([row[3] for row in pictures(self.dest)],['New image','New paper'])
        with zipfile.ZipFile(self.dest) as z:
            page=etree.fromstring(z.read('Contents/masterpage0.xml'))
            self.assertEqual(next(page.iter(HP+'autoNum')).get('numType'),'PAGE')
            self.assertNotIn(b'SOURCE_ONLY',z.read('Contents/masterpage0.xml'))

    def test_complex_contents_requires_divider_at_the_declared_position(self):
        from assembly_toc import toc_links
        path=self.root/'toc.pdf'
        with pymupdf.open() as doc:
            page=doc.new_page()
            for y,word in ((50,'Reading plan'),(100,'Alpha section....1'),(140,'Appendices'),(180,'Beta section....2')):
                page.insert_text((80,y),word)
            doc.save(path)
        signature=[('alphasection',1),('betasection',2)]
        def read(dividers):
            return toc_links(path,declared_groups=[('readingplan',signature,dividers)])
        self.assertEqual(len(read([(1,'appendices')])),2)
        self.assertEqual(read([(1,'readingplan')]),[])
        self.assertEqual(read([(1,'notpresent')]),[])

    def test_one_sided_text_header_cannot_inherit_an_unrequested_other_side(self):
        report=sa.Report(self.src,self.model,self.outline,self.root)
        wide=self.model['sections']['wide']
        header=report.control(wide,'header')
        header.set('applyPageType','ODD')
        for ctrl in list(header.iter(HP+'ctrl')):
            ctrl.getparent().remove(ctrl)
        sec=report.section(self.outline['sections'][1])
        self.assertEqual(next(sec.iter(HP+'header')).get('applyPageType'),'ODD')
        self.model['sections']['front']['header']={'section':0,'paragraph':0}
        self.outline['sections'][0]['header']=['New header']
        with self.assertRaisesRegex(ValueError,'암묵적으로'):
            report.write(self.dest)

    def test_missing_slots_duplicate_anchor_existing_output_are_blocked(self):
        frame=self.outline['sections'][0]['nodes'][2]
        for k in ('texts','comments','images'):
            saved=frame.pop(k)
            with self.assertRaises(ValueError): self.build()
            self.assertFalse(self.dest.exists())
            frame[k]=saved
        nodes=self.outline['sections'][1]['nodes']
        nodes.append(deepcopy(nodes[0]))
        with self.assertRaises(ValueError): self.build()
        nodes.pop()
        self.dest.write_bytes(b'untouched')
        with self.assertRaises(ValueError): self.build()
        self.assertEqual(self.dest.read_bytes(),b'untouched')

    def test_unexpected_source_field_and_source_image_are_blocked(self):
        with zipfile.ZipFile(self.src) as z:
            (self.root/'new.png').write_bytes(z.read('BinData/source.png'))
        with self.assertRaisesRegex(ValueError,'원본 그림'): self.build()
        self.assertFalse(self.dest.exists())
        report=sa.Report(self.src,self.model,self.outline,self.root)
        frame=report.source.paragraph(self.model['parts']['frame'])
        etree.SubElement(frame.find(HP+'run'),HP+'fieldBegin',type='HYPERLINK')
        with self.assertRaisesRegex(ValueError,'fieldBegin'): report.describe()

    def test_gradient_keeps_geometry_and_rgb_but_rejects_extra_payload(self):
        def candidate():
            report=sa.Report(self.src,self.model,self.outline,self.root)
            table=sa.selected.only_table(report.source.paragraph(self.model['parts']['table']))
            border_id=table.get('borderFillIDRef')
            border=report.source.header.find(f'.//{sa.HH}borderFill[@id="{border_id}"]')
            for old in border.findall(sa.HC+'fillBrush'):
                border.remove(old)
            fill=etree.SubElement(border,sa.HC+'fillBrush')
            grad=etree.SubElement(fill,sa.HC+'gradation',type='LINEAR',angle='90',step='50',colorNum='2',alpha='0')
            for color in ('#102030','#DDEEFF'):
                etree.SubElement(grad,sa.HC+'color',value=color)
            return report,grad
        report,grad=candidate()
        report.write(self.dest)
        with zipfile.ZipFile(self.dest) as z:
            header=etree.fromstring(z.read('Contents/header.xml'))
            saved=next(g for g in header.iter(sa.HC+'gradation') if g.get('step')=='50')
            self.assertEqual(dict(saved.attrib),dict(grad.attrib))
            self.assertEqual([c.get('value') for c in saved],['#102030','#DDEEFF'])
        for change in (lambda g:g.set('angle','OriginalNote'),lambda g:g.set('type','https://example.invalid'),
                       lambda g:g[0].set('value','not-a-color'),lambda g:g[1].set('href','secret'),
                       lambda g:g.set('colorNum','3'),lambda g:setattr(g[0],'tail','private')):
            report,grad=candidate()
            change(grad)
            with self.assertRaises(ValueError):
                report.write(self.root/'invalid.hwpx')
            self.assertFalse((self.root/'invalid.hwpx').exists())

    def test_fixed_sum_grid_uses_explicit_operands_and_replaces_all_caches(self):
        file=self.root/'formulas.hwpx'
        with zipfile.ZipFile(self.src) as z:
            data={k:z.read(k) for k in z.namelist()}
        root=etree.fromstring(data['Contents/section0.xml'])
        table=sa.selected.only_table(root[0])
        for row_index in (2,3):
            row=deepcopy(table.findall(HP+'tr')[1])
            for addr in row.iter(HP+'cellAddr'):
                addr.set('rowAddr',str(row_index))
            table.append(row)
        table.set('rowCnt','4')
        source_cells=sa.selected.cells(table)
        formulas=('=sum(BeLoW)','=SuM(a2:a3)')
        for i,(target,formula) in enumerate(zip(((0,1),(3,2)),formulas)):
            cell=source_cells[target]
            sa.selected.clear_cell(cell)
            run=next(cell.iter(HP+'run'))
            for old in list(run):
                run.remove(old)
            ctrl=etree.SubElement(run,HP+'ctrl')
            field=etree.SubElement(ctrl,HP+'fieldBegin',id=str(i+100),fieldid=str(i+200),type='FORMULA',name='')
            parms=etree.SubElement(field,HP+'parameters',cnt='5',name='')
            etree.SubElement(parms,HP+'integerParam',name='Prop').text='8'
            for key,value in [('Command',formula+'??%g,;;98,765'),('Formula',formula),('ResultFormat','%g,'),('LastResult','98,765')]:
                etree.SubElement(parms,HP+'stringParam',name=key).text=value
            etree.SubElement(run,HP+'t').text='98,765'
            etree.SubElement(etree.SubElement(run,HP+'ctrl'),HP+'fieldEnd',beginIDRef=str(i+100),fieldid=str(i+200))
            etree.SubElement(run,HP+'t').text='OLD_UNIT'
        data['Contents/section0.xml']=sa.serialized(root)
        with zipfile.ZipFile(file,'x') as z:
            for name,value in data.items():
                z.writestr(name,value)
        specs=[{'cell':[0,1],'from':[1,1],'to':[3,1]},{'cell':[3,2],'from':[1,0],'to':[2,0]}]
        model=dict(sourceSha256=sa.B.sha(file),sections={'plain':{'sourceSection':0}},parts={
            'fixed':dict(kind='grid',section=0,paragraph=0,sums=specs)})
        values=['2,000' if cell not in ((0,1),(3,2)) else {'sum':True,'suffix':' new units'} for cell in source_cells]
        outline={'sections':[{'layout':'plain','nodes':[{'part':'fixed','cells':values}]}]}
        result=sa.build(file,model,outline,self.dest,self.root)
        self.assertEqual([f['display'] for f in result['formulaAudit']],['6,000','4,000'])
        with zipfile.ZipFile(self.dest) as z:
            raw=z.read('Contents/section0.xml')
            self.assertNotIn(b'98,765',raw)
            self.assertNotIn(b'OLD_UNIT',raw)
            saved=etree.fromstring(raw)
            for f,expected,formula in zip(saved.iter(HP+'fieldBegin'),('6,000','4,000'),formulas):
                ps={x.get('name'):x.text for x in f[0]}
                self.assertEqual(ps['Formula'],formula)
                self.assertEqual(ps['LastResult'],expected)
                self.assertEqual(ps['Command'],ps['Formula']+'??%g,;;'+expected)
                run=f.getparent().getparent()
                self.assertEqual([t.text for t in run.findall(HP+'t')],[expected,' new units'])
                end=next(run.iter(HP+'fieldEnd'))
                self.assertEqual([end.get('beginIDRef'),end.get('fieldid')],[f.get('id'),f.get('fieldid')])
        pos=list(source_cells).index((1,1))
        from section_sums_finish import finish
        edited=self.root/'edited.hwpx'
        def new_operand(root):
            find=sa.selected.cells(next(root.iter(HP+'tbl')))[1,1]
            next(find.iter(HP+'t')).text='2,006'
        replace_section(self.dest,edited,new_operand)
        corrected=self.root/'corrected.hwpx'
        update=finish(self.dest,edited,corrected)
        self.assertEqual((update['status'],update['fields'][0]['expected']),('REPRINT_REQUIRED','6,006'))
        self.assertEqual(finish(self.dest,edited,corrected)['status'],'REVIEW')
        def print_sum(name,total,side='unchanged'):
            path=self.root/name
            with pymupdf.open() as doc:
                page=doc.new_page()
                for y,value in ((40,total),(64,'2,006'),(100,side)):
                    page.insert_text((45,y),value)
                doc.save(path)
            return path
        initial=print_sum('original.pdf','6,000')
        final=print_sum('final.pdf','6,006')
        self.assertEqual(finish(self.dest,edited,reopened=corrected,before_pdf=initial,pdf=final)['status'],'VERIFIED')
        self.assertEqual(finish(self.dest,edited,reopened=edited,before_pdf=initial,pdf=final)['status'],'REVIEW')
        wrong=print_sum('wrong.pdf','6,006','unexpected')
        self.assertEqual(finish(self.dest,edited,reopened=corrected,before_pdf=initial,pdf=wrong)['status'],'REVIEW')
        for invalid in ('','3 kg','1000000','1.2','2,00','12+3'):
            values[pos]=invalid
            with self.assertRaises(ValueError):
                sa.build(file,model,outline,self.root/'invalid.hwpx',self.root)
        values[pos]='7'
        specs[0]['to']=[2,1]
        with self.assertRaisesRegex(ValueError,'범위'):
            sa.build(file,model,outline,self.root/'invalid.hwpx',self.root)
        self.assertFalse((self.root/'invalid.hwpx').exists())
        for expr,bounds,error in [('=sum(h4:h7)',([3,7],[6,7]),'표 밖'),('=ſum(a2:a3)',([1,0],[2,0]),'ASCII')]:
            changed=deepcopy(table)
            calc=sa.selected.cells(changed)[3,2]
            for tag in calc.iter(HP+'stringParam'):
                if tag.get('name')=='Formula':
                    tag.text=expr
                elif tag.get('name')=='Command':
                    tag.text=expr+'??%g,;;98,765'
            with self.assertRaisesRegex(ValueError,error):
                sa.section_sum.prepare(changed,[dict(cell=[3,2],**{'from':bounds[0],'to':bounds[1]})])

    def test_above_checks_header_and_counts_each_vertical_cell_once(self):
        table=etree.Element(HP+'tbl',rowCnt='5',colCnt='2')
        for r in range(5):
            row=etree.SubElement(table,HP+'tr')
            for c in range(2):
                if (r,c)==(2,1):
                    continue
                cell=etree.SubElement(row,HP+'tc')
                etree.SubElement(cell,HP+'cellAddr',rowAddr=str(r),colAddr=str(c))
                etree.SubElement(cell,HP+'cellSpan',rowSpan='2' if (r,c)==(1,1) else '1',colSpan='1')
                sub=etree.SubElement(cell,HP+'subList')
                run=etree.SubElement(etree.SubElement(sub,HP+'p'),HP+'run')
                etree.SubElement(run,HP+'t').text=('Count','3','','6','9')[r] if c else 'Label'
        target=(4,1)
        physical=sa.selected.cells(table)
        sa.section_sum.install(physical[target],dict(value='9',formula='=sum(Above)',fmt='%g',suffix=''),'1','2')
        spec={'cell':[4,1],'from':[1,1],'to':[3,1],'header':[0,1]}
        _,contracts=sa.section_sum.prepare(table,[spec])
        self.assertEqual(contracts[target]['operands'],[(1,1),(3,1)])
        inputs=['문항 합계' if pos==(0,1) else {'sum':True} if pos==target else '7' for pos in physical]
        _,sums=sa.section_sum.values(physical,inputs,contracts)
        self.assertEqual((sums[target]['value'],sums[target]['formula']),('14','=sum(Above)'))
        for addr,value in [((0,1),'42'),((0,1),'4e2'),((3,1),'미확인')]:
            invalid=inputs.copy()
            invalid[list(physical).index(addr)]=value
            with self.assertRaises(ValueError):
                sa.section_sum.values(physical,invalid,contracts)
        for addr,tag,key,value in [((0,0),'cellSpan','colSpan','2'),((1,1),'cellSpan','rowSpan','1'),
                                   ((1,1),'cellSpan','rowSpan','3'),((3,1),'t',None,'text'),
                                   ((3,1),'t',None,'8'),((0,1),'t',None,'200')]:
            broken=deepcopy(table)
            elem=next(sa.selected.cells(broken)[addr].iter(HP+tag))
            if key:
                elem.set(key,value)
            else:
                elem.text=value
            with self.assertRaises(ValueError):
                sa.section_sum.prepare(broken,[spec])
        for change in [{'header':[1,1]},{'from':[2,1]},{'to':[4,1]}]:
            with self.assertRaises(ValueError):
                sa.section_sum.prepare(table,[dict(spec,**change)])

    def test_native_and_frame_contents_only_patch_input_then_require_second_print(self):
        sections=self.outline['sections']
        normal=sections[0]['nodes'][1]
        normal.update(target='alpha',page=2)
        frame=sections[0]['nodes'][2]
        frame.update(texts=['Beta appendix','2'],tocRows=[{'target':'beta','slots':[0,1]}])
        sections[1]['nodes']=[{'part':'heading','id':'alpha','text':'Alpha schedule'},
                              {'part':'heading','id':'beta','text':'Beta appendix','pageBreakBefore':True}]
        self.build()
        def print_fixture(path,page_number,duplicate=False):
            with pymupdf.open() as pdf:
                page=pdf.new_page(width=400,height=600)
                for pos,text in [((45,40),'Contents'),((45,80),'Alpha schedule.....2'),
                                 ((45,105),'Beta appendix'),((300,105),str(page_number))]:
                    page.insert_text(pos,text)
                for i,title in enumerate(('Alpha schedule','Beta appendix'),2):
                    page=pdf.new_page(width=400,height=600)
                    page.insert_text((45,70),title)
                    page.insert_text((192,572),f'- {i} -')
                    if i==2 and duplicate:
                        page.insert_text((45,210),'Beta appendix')
                pdf.save(path)
        printed=self.root/'first.pdf'
        print_fixture(printed,2)
        corrected=self.root/'second.json'
        check=sa.section_toc.check
        first=check(self.model,self.outline,self.dest,printed,corrected,self.root)
        self.assertEqual((first['status'],first['corrections']),('REPRINT_REQUIRED',1))
        changed=json.loads(corrected.read_text(encoding='utf-8'))
        expected=deepcopy(self.outline)
        expected['sections'][0]['nodes'][2]['texts'][1]='3'
        self.assertEqual(changed,expected)
        self.assertEqual(check(self.model,changed,self.dest,printed)['status'],'REVIEW')
        final=self.root/'final.hwpx'
        sa.build(self.src,self.model,changed,final,self.root)
        second=self.root/'second.pdf'
        print_fixture(second,3)
        self.assertEqual(check(self.model,changed,final,second)['status'],'VERIFIED')
        dup=self.root/'ambiguous.pdf'
        print_fixture(dup,2,True)
        bad=self.root/'ambiguous.json'
        self.assertEqual(check(self.model,self.outline,self.dest,dup,bad,self.root)['status'],'REVIEW')
        self.assertFalse(bad.exists())

    def test_fixed_zone_and_label_geometry_are_remapped_with_no_free_text(self):
        report=sa.Report(self.src,self.model,self.outline,self.root)
        table=sa.selected.only_table(report.source.paragraph(self.model['parts']['table']))
        zones=etree.Element(HP+'cellzoneList')
        table.insert(table.index(table.find(HP+'tr')),zones)
        border=deepcopy(report.source.header.find(f'.//{sa.HH}borderFill[@id="{table.get("borderFillIDRef")}"]'))
        ref='900001'
        border.set('id',ref)
        report.source.header.find(f'.//{sa.HH}borderFills').append(border)
        zone=etree.SubElement(zones,HP+'cellzone',startRowAddr='0',startColAddr='1',endRowAddr='0',endColAddr='2',borderFillIDRef=ref)
        label=etree.SubElement(table,HP+'label',landscape='WIDELY',labelrows='2',boxwidth='2250')
        self.assertEqual(dict(sa.fixed_table(table).find(HP+'label').attrib),dict(label.attrib))
        clean=report.remap(sa.fixed_table(table))
        final_zone=next(clean.iter(HP+'cellzone'))
        self.assertNotEqual(final_zone.get('borderFillIDRef'),ref)
        self.assertIsNotNone(report.header.find(f'.//{sa.HH}borderFill[@id="{final_zone.get("borderFillIDRef")}"]'))
        cells=sa.selected.cells(table)
        cells[0,0].find(HP+'cellSpan').set('colSpan','2')
        with self.assertRaisesRegex(ValueError,'겹친 셀'):
            sa.fixed_table(table)
        duplicate=cells[0,1]
        duplicate.getparent().remove(duplicate)
        preserved=sa.fixed_table(table)
        self.assertEqual(dict(next(preserved.iter(HP+'cellzone')).attrib),dict(zone.attrib))
        self.assertEqual(sa.selected.cells(preserved)[0,0].find(HP+'cellSpan').get('colSpan'),'2')
        sa.attributes(preserved,sa.TABLE_ATTRS,fixed_grid=True)
        with self.assertRaisesRegex(ValueError,'일부만'):
            sa.check_zone(zone)
        zone.set('endColAddr','9')
        with self.assertRaises(ValueError): sa.fixed_table(table)
        zone.set('endColAddr','2');label.set('boxwidth','secret')
        with self.assertRaises(ValueError): sa.fixed_table(table)

    def test_hide_only_at_page_boundary_and_equivalent_native_page_numbers(self):
        entry=self.outline['sections'][0]
        one=entry['nodes'][2]
        entry['nodes']=[one]
        model=self.model['sections']['front']
        model.update(pageNumber={'paragraph':3},pageHiding={'paragraph':3})
        report=sa.Report(self.src,self.model,self.outline,self.root)
        source=report.source.paragraph(self.model['parts']['frame'])
        run=source.find(HP+'run')
        hide=etree.SubElement(etree.SubElement(run,HP+'ctrl'),HP+'pageHiding',
                              attrib={k:'1' if k=='hidePageNum' else '0' for k in sa.HIDING_ATTRS})
        for i in range(2):
            ctrl=etree.SubElement(run,HP+'ctrl')
            num=etree.SubElement(ctrl,HP+'pageNum',pos='BOTTOM_CENTER',formatType='DIGIT',sideChar='-')
        built=report.section(entry)
        self.assertEqual(len(list(built.iter(HP+'pageHiding'))),1)
        self.assertEqual(len(list(built.iter(HP+'pageNum'))),1)
        num.set('sideChar','')
        with self.assertRaisesRegex(ValueError,'표시 정의'): report.section(entry)
        num.set('sideChar','-')
        entry['nodes'].insert(0,{'part':'heading','text':'Earlier body'})
        with self.assertRaisesRegex(ValueError,'첫 문단'): report.section(entry)
        one['pageBreakBefore']=True
        del model['pageHiding']
        self.assertEqual(len(list(report.section(entry).iter(HP+'pageHiding'))),1)
        hide.set('hidePageNum','other')
        with self.assertRaisesRegex(ValueError,'플래그'): report.section(entry)

    def test_custom_contents_heading_requires_whole_dedicated_group(self):
        front,body=self.outline['sections']
        front['nodes']=[dict(part='heading',text='Reading order'),dict(part='toc',target='a',page=2),
                         dict(part='toc',target='b',page=2)]
        body['nodes']=[dict(part='heading',id='a',text='Room schedules'),dict(part='heading',id='b',text='Archive work')]
        self.build()
        for extra in (False,True):
            path=self.root/f'{extra}.pdf'
            with pymupdf.open() as doc:
                page=doc.new_page(width=400,height=600)
                for y,label in [(40,'Reading order'),(80,'Room schedules.....2'),(105,'Archive work.....2')]:
                    page.insert_text((40,y),label)
                if extra:
                    page.insert_text((40,125),'Operating fees.....7')
                for i,title in enumerate(('Room schedules','Archive work'),2):
                    page=doc.new_page(width=400,height=600)
                    page.insert_text((40,60),title)
                    page.insert_text((180,570),f'- {i} -')
                doc.save(path)
            checked=sa.section_toc.check(self.model,self.outline,self.dest,path)
            self.assertEqual((checked['status'],checked['corrections']),('REVIEW',0) if extra else ('REPRINT_REQUIRED',1))

    def test_new_image_full_extent_preserves_box_rotation_and_corner_pixels(self):
        pic=etree.Element(HP+'pic')
        etree.SubElement(pic,HP+'orgSz',width='200',height='200')
        cur=etree.SubElement(pic,HP+'curSz',width='800',height='400')
        size=etree.SubElement(pic,HP+'sz',width='800',height='400',widthRelTo='ABSOLUTE',heightRelTo='ABSOLUTE')
        rotate=etree.SubElement(pic,HP+'rotationInfo',angle='90')
        flip=etree.SubElement(pic,HP+'flip',horizontal='1',vertical='0')
        rect=etree.SubElement(pic,HP+'imgRect')
        for i,(x,y) in enumerate([(0,0),(200,0),(200,200),(0,200)]):
            etree.SubElement(rect,sa.HC+f'pt{i}',x=str(x),y=str(y))
        clip=etree.SubElement(pic,HP+'imgClip',left='90',top='75',right='170',bottom='125')
        dim=etree.SubElement(pic,HP+'imgDim',dimwidth='200',dimheight='200')
        geometries=[etree.tostring(n) for n in (cur,size,rotate,flip,rect)]
        src=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,4,4),False)
        src.clear_with(25)
        src.set_pixel(0,0,(255,0,0));src.set_pixel(3,3,(0,255,0))
        out,info=sa.fit_replacement(pic,src)
        self.assertEqual(info['contentPixels'],[2,0,6,4])
        self.assertEqual(out.pixel(2,0),(255,0,0,255));self.assertEqual(out.pixel(5,3),(0,255,0,255))
        self.assertEqual(out.pixel(0,0),(0,0,0,0))
        self.assertEqual((clip.get('top'),clip.get('left'),clip.get('right'),clip.get('bottom')),('0','0',dim.get('dimwidth'),dim.get('dimheight')))
        self.assertEqual([etree.tostring(n) for n in (cur,size,rotate,flip,rect)],geometries)
        clip.set('top','90');cur.set('width','0')
        with self.assertRaisesRegex(ValueError,'시각 검토'): sa.fit_replacement(pic,src)

    def test_uncropped_landscape_chart_in_portrait_box_keeps_all_pixels(self):
        report=sa.Report(self.src,self.model,self.outline,self.root)
        pic=deepcopy(next(report.source.paragraph(self.model['parts']['frame']).iter(HP+'pic')))
        cur=pic.find(HP+'curSz');size=pic.find(HP+'sz')
        for n in (cur,size):
            n.set('width','48190');n.set('height','69910')
        chart=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,800,310),False)
        chart.clear_with(175)
        chart.set_pixel(799,309,(5,6,7))
        out,info=sa.fit_replacement(pic,chart)
        self.assertEqual(info['boxHwp'],[48190,69910])
        left,top,right,bottom=info['contentPixels']
        self.assertEqual((right-left,bottom-top),(800,310))
        self.assertLessEqual(abs(out.height-out.width*69910/48190),1)
        self.assertEqual(out.pixel(left,top-1),(0,0,0,0))
        self.assertEqual(out.pixel(right-1,bottom-1),(5,6,7,255))
        for n in (cur,size):
            n.set('width','800');n.set('height','310')
        same,info=sa.fit_replacement(pic,chart)
        self.assertIsNone(info)
        self.assertIs(same,chart)
        pic.remove(pic.find(HP+'imgClip'))
        for n in (cur,size): n.set('height','800')
        padded,info=sa.fit_replacement(pic,chart)
        self.assertEqual((padded.width,padded.height),(800,800))
        self.assertIsNone(info['newClip'])

    def test_group_scaling_requires_consistent_outer_box_and_axis_transforms(self):
        group=etree.Element(HP+'container')
        etree.SubElement(group,HP+'orgSz',width='100',height='50')
        outside=etree.SubElement(group,HP+'sz',width='200',height='150',widthRelTo='ABSOLUTE',heightRelTo='ABSOLUTE')
        rendering=etree.SubElement(group,HP+'renderingInfo')
        matrix=etree.SubElement(rendering,sa.HC+'scaMatrix',e1='2',e2='0',e3='10',e4='0',e5='3',e6='-5')
        pic=etree.SubElement(group,HP+'pic')
        child=etree.SubElement(pic,HP+'renderingInfo')
        child.append(deepcopy(matrix))
        local=etree.SubElement(child,sa.HC+'scaMatrix',e1='1.5',e2='0',e3='0',e4='0',e5='2',e6='0')
        self.assertEqual(sa.grouped_picture_box(pic,50,10),(150,60))
        local.set('e2','0.5')
        with self.assertRaisesRegex(ValueError,'시각 검토'): sa.grouped_picture_box(pic,50,10)
        local.set('e2','0');outside.set('height','175')
        with self.assertRaisesRegex(ValueError,'물리 박스'): sa.grouped_picture_box(pic,50,10)


if __name__=='__main__':
    unittest.main()
