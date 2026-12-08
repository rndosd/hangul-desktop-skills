"""Finish supported Hangul table SUM fields after a native operand edit."""
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
import zipfile

from lxml import etree
import pymupdf

from assembly_toc import read_sections, saved_contents
from section_sum import HP, cells, need, prepare, read_field, reference, values


def inventory(package):
    names=package.namelist()
    need(len(names)==len(set(names)) and not any(n.lower().endswith('signatures.xml') or
         'signature' in n.lower() or n.startswith('Scripts/') for n in names),
         '중복 항목·스크립트·서명이 있는 패키지는 지원하지 않습니다.')
    sections=read_sections(package)
    for name in names:
        if name.startswith('Contents/') and name.endswith('.xml') and name not in sections:
            root=etree.fromstring(package.read(name))
            need(not any(e.get('type')=='FORMULA' for e in root.iter(HP+'fieldBegin')),
                 '본문 이외의 계산 필드는 이 마무리 경로에서 지원하지 않습니다.')
    found={}
    for name,root in sections.items():
        tables=list(root.iter(HP+'tbl'))
        for field in root.iter(HP+'fieldBegin'):
            if field.get('type')!='FORMULA':
                continue
            cell=next(field.iterancestors(HP+'tc'),None)
            table=next(field.iterancestors(HP+'tbl'),None)
            need(cell is not None and table is not None and cell.getparent().getparent() is table and
                 not list(table.iterdescendants(HP+'tbl')) and not list(table.iterancestors(HP+'tbl')),
                 '중첩표 또는 독립 표 셀 밖의 계산 필드입니다.')
            found[name,tables.index(table)]=table
    need(found,'검증할 본문 표 SUM 필드가 없습니다.')
    return sections,found


def geometry(table):
    rows=table.findall(HP+'tr')
    return (table.get('rowCnt'),table.get('colCnt'),[
        [(tuple(tc.find(HP+'cellAddr').get(k) for k in ('rowAddr','colAddr')),
          tuple(tc.find(HP+'cellSpan').get(k) for k in ('rowSpan','colSpan'))) for tc in row.findall(HP+'tc')]
        for row in rows])


def declaration(target,formula,row_count):
    need(formula.isascii(),'ASCII SUM만 지원합니다.')
    expr=formula.upper()
    r,c=target
    spec={'cell':list(target)}
    if expr=='=SUM(ABOVE)':
        first,last=(1,c),(r-1,c)
        spec['header']=[0,c]
    elif expr=='=SUM(BELOW)':
        first,last=(r+1,c),(row_count-1,c)
    else:
        match=re.fullmatch(r'=SUM\(([^():]+):([^():]+)\)',expr)
        need(match,'단일 행 또는 열의 SUM만 지원합니다.')
        first,last=(reference(v,target) for v in match.groups())
    return dict(spec,**{'from':list(first),'to':list(last)})


def plain(cell):
    pars=cell.findall(f'{HP}subList/{HP}p')
    need(len(pars)==1 and all(k.tag==HP+'t' and not len(k) for run in pars[0].findall(HP+'run') for k in run),
         '참조칸에 다른 문단·제어·필드가 있습니다.')
    return ''.join(k.text or '' for k in pars[0].findall(f'{HP}run/{HP}t'))


def calculate(table,contracts):
    physical=cells(table)
    members={a for contract in contracts.values() for a in contract['operands']}
    members.update(contract['header'] for contract in contracts.values() if 'header' in contract)
    inputs=[{'sum':True} if a in contracts else plain(cell) if a in members else '' for a,cell in physical.items()]
    return values(physical,inputs,contracts)[1]


def cache_nodes(cell):
    params={e.get('name'):e for e in cell.find(f'.//{HP}parameters')}
    children=[k for run in cell.findall(f'{HP}subList/{HP}p/{HP}run') for k in run]
    begin,end=[i for i,k in enumerate(children) if k.tag==HP+'ctrl']
    displayed=[k for k in children[begin+1:end] if k.text]
    need(len(displayed)==1,'여러 서식으로 나뉜 합계 표시값은 보류합니다.')
    return params['Command'],params['LastResult'],displayed[0]


def reconcile(baseline,edited):
    old_sections,old_tables=inventory(baseline)
    sections,tables=inventory(edited)
    need(old_sections.keys()==sections.keys() and tables.keys()==old_tables.keys(),'구역이나 수식 표 위치가 달라졌습니다.')
    changes=set()
    audit=[]
    for key,table in tables.items():
        original=old_tables[key]
        need(geometry(table)==geometry(original),'편집 전후 수식 표의 행·열·병합이 다릅니다.')
        def fields(t):
            return {a:read_field(cell) for a,cell in cells(t).items() if cell.find(f'.//{HP}fieldBegin[@type="FORMULA"]') is not None}
        fields_before,fields_after=fields(original),fields(table)
        need(fields_before==fields_after,'계산칸·수식·결과 형식이 편집 전과 다릅니다.')
        specs=[declaration(a,formula,int(original.get('rowCnt'))) for a,(formula,_) in fields_before.items()]
        _,contracts=prepare(original,specs)
        prior,latest=calculate(original,contracts),calculate(table,contracts)
        old_cells,new_cells=cells(original),cells(table)
        for a,record in latest.items():
            base=prior[a]['value']
            need(cache_nodes(old_cells[a])[1].text==base,'편집 전 기준본부터 실제 합계와 캐시가 다릅니다.')
            command,cache,display=cache_nodes(new_cells[a])
            current=cache.text
            desired=record['value']
            need(current in (base,desired),'편집 후 캐시가 편집 전 합계와 새 합계 어느 쪽에도 맞지 않습니다.')
            item=dict(section=key[0],table=key[1],cell=list(a),formula=record['formula'],baseline=base,stored=current,expected=desired)
            if desired!=base:
                item['editedOperands']=[dict(cell=list(pos),value=plain(new_cells[pos])) for pos in contracts[a]['operands']
                                        if plain(old_cells[pos])!=plain(new_cells[pos])]
            if desired!=current:
                changes.add(key[0])
                cache.text=display.text=desired
                command.text=f"{record['formula']}??{record['fmt']};;{desired}"
            audit.append(item)
    return {name:etree.tostring(sections[name],encoding='UTF-8',xml_declaration=True) for name in changes},audit


def write_copy(package,changed,stream):
    with zipfile.ZipFile(stream,'w') as output:
        output.comment=package.comment
        for info in package.infolist():
            content=changed[info.filename] if info.filename in changed else package.read(info)
            output.writestr(info,content)


def confirm_pdf(before,after,fields):
    modified=[f for f in fields if f['baseline']!=f['expected']]
    need(modified,'서로 다른 인쇄 합계가 없어 교정 위치를 실측할 수 없습니다.')
    with pymupdf.open(before) as left,pymupdf.open(after) as right:
        need(len(left)==len(right)>0,'인쇄 쪽 수가 다릅니다.')
        words=[p.get_text('words') for p in left]
        final=[p.get_text('words') for p in right]
        masks={}
        for f in modified:
            found=[(i,w) for i,page in enumerate(words) for w in page if w[4]==f['stored']]
            need(len(found)==1,'교정 전 합계의 인쇄 위치가 고유하지 않습니다.')
            i,old=found[0]
            box=pymupdf.Rect(old[:4])
            def aligned_operand(operand):
                r,c=operand['cell']
                row,col=f['cell']
                matches=[w for w in words[i] if w[4]==operand['value'] and
                         ((r==row and abs((w[1]+w[3]-box.y0-box.y1)/2)<=2 and
                           (w[0]+w[2]-box.x0-box.x1)*(c-col)>0) or
                          (c==col and min(abs(w[0]-box.x0),abs(w[2]-box.x1),
                           abs((w[0]+w[2]-box.x0-box.x1)/2))<=2 and (w[1]+w[3]-box.y0-box.y1)*(r-row)>0))]
                return len(matches)==1
            need(any(aligned_operand(operand) for operand in f['editedOperands']),
                 '같은 인쇄 행·열에 편집된 참조값을 고유하게 연결할 수 없습니다.')
            hits=[pymupdf.Rect(w[:4]) for w in final[i] if w[4]==f['expected'] and
                  abs(box.y0-w[1])<=1 and abs(box.y1-w[3])<=1 and min(abs(box.x0-w[0]),abs(box.x1-w[2]),
                  abs((box.x0+box.x1-w[0]-w[2])/2))<=1]
            need(len(hits)==1,'같은 인쇄 행·열에서 새 합계 한 곳을 확정할 수 없습니다.')
            region=box|hits[0]
            need(not any(region.intersects(other) for other in masks.get(i,[])),'합계 인쇄 위치가 겹칩니다.')
            if f['stored']!=f['expected']:
                masks.setdefault(i,[]).append(region)
            f['physicalPage']=i+1
        for i,(p,q) in enumerate(zip(left,right)):
            need(p.rect==q.rect,'재출력 용지 크기가 다릅니다.')
            a,b=p.get_pixmap(),q.get_pixmap()
            for rect in masks.get(i,[]):
                for pix in (a,b):
                    pix.clear_with(255,(rect+(-0.5,-0.5,0.5,0.5)).irect)
            need(a.digest==b.digest,'합계 숫자 이외의 인쇄 내용이 달라졌습니다.')


def finish(baseline,edited,output=None,reopened=None,before_pdf=None,pdf=None):
    try:
        checking=any((reopened,before_pdf,pdf))
        need(not checking or (all((reopened,before_pdf,pdf)) and not output),'재검증에는 재저장본, 교정 전·후 PDF 세 파일이 필요합니다.')
        if checking:
            need(not os.path.samefile(edited,reopened) and not os.path.samefile(before_pdf,pdf),
                 '재저장본과 재출력 PDF는 각각 기존 파일과 별도로 저장하세요.')
        with zipfile.ZipFile(baseline) as base,zipfile.ZipFile(edited) as source:
            changed,audit=reconcile(base,source)
            if checking:
                with zipfile.ZipFile(reopened) as final:
                    masters={n for n in source.namelist() if n.startswith('Contents/masterpage') and n.endswith('.xml')}
                    final_masters={n for n in final.namelist() if n.startswith('Contents/masterpage') and n.endswith('.xml')}
                    need(masters==final_masters and all(source.read(n)==final.read(n) for n in masters),
                         '바탕쪽이 재저장 과정에서 변경되어 대조가 필요합니다.')
                    remaining,again=reconcile(base,final)
                    need(not remaining and [f['expected'] for f in again]==[f['expected'] for f in audit],
                         '한글 재저장본의 실제 참조값·표시·캐시가 예상 합계와 다릅니다.')
                candidate=BytesIO()
                write_copy(source,changed,candidate)
                need(saved_contents(candidate)==saved_contents(reopened),'한글 재저장본의 비대상 텍스트·표·필드·그림이 달라졌습니다.')
                confirm_pdf(before_pdf,pdf,audit)
                return dict(status='VERIFIED',fields=audit)
            result=dict(status='CORRECTION_REQUIRED' if changed else 'CURRENT_XML',fields=audit)
            if output and changed:
                target=Path(output).resolve()
                need(target.suffix.lower()=='.hwpx' and target.parent.is_dir() and not target.exists(),'존재하는 폴더에 새 HWPX 경로를 지정하세요.')
                with tempfile.TemporaryDirectory(dir=target.parent,prefix='.section-sums-') as tmp:
                    staged=Path(tmp)/'corrected.hwpx'
                    write_copy(source,changed,staged)
                    with zipfile.ZipFile(staged) as check:
                        need(not reconcile(base,check)[0],'사본의 합계 재검사가 실패했습니다.')
                    if os.name=='nt':
                        os.rename(staged,target)
                    else:
                        os.link(staged,target)
                result.update(status='REPRINT_REQUIRED',output=str(target))
            return result
    except (ValueError,KeyError,OSError,TypeError,IndexError,AttributeError,zipfile.BadZipFile,etree.XMLSyntaxError,RuntimeError) as exc:
        return dict(status='REVIEW',reason=str(exc))
