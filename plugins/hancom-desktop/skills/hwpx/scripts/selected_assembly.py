"""Register explicitly chosen HWPX styles and table cells for a new, independently written report."""
import copy
import json
from pathlib import Path
import re
import tempfile
import zipfile

from lxml import etree
import build_assembly_template as builder
from assembly_grid import inline_text

HP, HH = builder.HP, builder.HH
need = builder.need
SEED = Path(__file__).resolve().parents[1]/'assets/document-templates/assembly/plan-official/parts/item.hwpx'
TEXT = {'cover':'[제목]', 'subhead':'[소제목]', 'item':'[항목]'}
FIELDS = {'title':'[제목]', 'subtitle':'[부제목]', 'organization':'[기관]', 'date':'[날짜]'}
TABLE_TAGS = {'tbl','sz','pos','outMargin','inMargin','caption','tr','tc','cellAddr','cellSpan','cellSz',
              'cellMargin','subList','p','run','t','lineBreak','markpenBegin','markpenEnd','fwSpace','tab',
              'linesegarray','lineseg'}


class StyleImports:
    """Copy only reachable definitions into a clean carrier, remapping document-local IDs."""
    groups = {'charPr':'charProperties','paraPr':'paraProperties','borderFill':'borderFills','tabPr':'tabProperties'}

    def __init__(self, source, dest):
        self.source=source.find(HH+'refList')
        self.dest=dest.find(HH+'refList')
        self.ids={}

    def import_id(self, kind, old, lang=None):
        key=(kind,old,lang)
        if key in self.ids:
            return self.ids[key]
        group = f'{HH}fontfaces/{HH}fontface[@lang="{lang}"]' if lang else HH+self.groups[kind]
        src, dst = self.source.find(group),self.dest.find(group)
        original = src.find(f'{HH}{kind}[@id="{old}"]') if src is not None else None
        need(original is not None and dst is not None,f'선택 서식에 유효하지 않은 {kind} 참조가 있습니다.')
        new=str(max((int(n.get('id')) for n in dst),default=-1)+1)
        self.ids[key]=new
        shape=copy.deepcopy(original)
        shape.set('id',new)
        for el in shape.iter():
            need(not any(value and key.lower().endswith(('href','binaryitemidref')) for key,value in el.attrib.items()),
                 '그림 채우기 또는 외부 파일을 참조하는 서식은 선택 등록할 수 없습니다.')
            if el.tag==HH+'heading':
                need(el.get('type') in ('NONE','OUTLINE'), '자동 번호·글머리표는 선택 등록 전 검토가 필요합니다.')
                el.set('type','NONE')
                el.set('idRef','0')
            if el.tag==HH+'fontRef':
                for language,font in list(el.attrib.items()):
                    el.set(language,self.import_id('font',font,language.upper()))
            self.remap(el)
        dst.append(shape)
        dst.set('fontCnt' if lang else 'itemCnt',str(len(dst)))
        return new

    def remap(self, el):
        for kind in self.groups:
            attr=kind+'IDRef'
            value=el.get(attr)
            if value is not None and not (kind=='borderFill' and value=='0'):
                el.set(attr,self.import_id(kind,value))
        if 'styleIDRef' in el.attrib:
            el.set('styleIDRef','0')


def address(value):
    need(isinstance(value,list) and len(value)==2 and all(type(v) is int and v>=0 for v in value),
         '셀은 0부터 세는 [행, 열] 주소입니다.')
    return tuple(value)


def only_table(p):
    tables=p.findall(f'{HP}run/{HP}tbl')
    need(len(tables)==1 and sum(1 for _ in tables[0].iter(HP+'tbl'))==1,'직접 포함된 독립 표 하나를 선택하세요.')
    return tables[0]


def cells(table):
    return {(int(a.get('rowAddr')),int(a.get('colAddr'))):cell for cell in table.iter(HP+'tc')
            for a in [cell.find(HP+'cellAddr')]}


def sample_paragraph(paragraph, select):
    if 'cell' not in select:
        return paragraph
    cell=cells(only_table(paragraph)).get(address(select['cell']))
    need(cell is not None,'선택한 셀 주소가 없습니다.')
    paragraphs=cell.findall(f'{HP}subList/{HP}p')
    index=select.get('innerParagraph',0)
    need(type(index) is int and 0<=index<len(paragraphs),'셀 안 문단 번호가 범위를 벗어났습니다.')
    return paragraphs[index]


def plain_style(p, placeholder):
    runs=p.findall(HP+'run')
    samples=[(sum(len(''.join(inline_text(t).split())) for t in run.findall(HP+'t')),run) for run in runs]
    need(samples and max(n for n,_ in samples)>0,'선택한 문단에는 직접 편집 가능한 글자가 없습니다.')
    run=max(samples,key=lambda pair:pair[0])[1]
    fresh=etree.Element(HP+'p',attrib=dict(p.attrib))
    for key in ('id','pageBreak','columnBreak','styleIDRef'):
        fresh.set(key,'0')
    etree.SubElement(etree.SubElement(fresh,HP+'run',charPrIDRef=run.get('charPrIDRef')),HP+'t').text=placeholder
    return fresh


def clear_cell(cell, value=None, index=0):
    sub=cell.find(HP+'subList')
    pars=sub.findall(HP+'p')
    need(pars and 0<=index<len(pars),'선택한 셀의 문단 형식을 확인할 수 없습니다.')
    selected=plain_style(pars[index],value) if any(inline_text(t).strip() for t in pars[index].iter(HP+'t')) else None
    if selected is None:
        selected=etree.Element(HP+'p',attrib=dict(pars[index].attrib))
        r=pars[index].find(HP+'run')
        etree.SubElement(etree.SubElement(selected,HP+'run',charPrIDRef=r.get('charPrIDRef') if r is not None else '0'),HP+'t').text=value
    for child in list(sub):
        sub.remove(child)
    sub.append(selected)


def safe_table(source):
    need(all(el.tag.startswith(HP) and etree.QName(el).localname in TABLE_TAGS for el in source.iter()),
         '표 안의 다른 개체·필드·번호·중첩표는 선택형 가변 표에 넣을 수 없습니다.')
    table=copy.deepcopy(source)
    for el in list(table.iter()):
        need(not any(v and a.lower().endswith(('href','binaryitemidref')) for a,v in el.attrib.items()),'외부 참조가 있는 표입니다.')
        if el.tag==HP+'tc':
            el.attrib.pop('name',None)
        if el.tag==HP+'linesegarray':
            el.getparent().remove(el)
    return table


def new_caption(table, exemplar):
    box=etree.Element(HP+'caption',side='TOP',fullSz='0',width='8504',gap='141',
                      lastWidth=table.find(HP+'sz').get('width'))
    sub=copy.deepcopy(exemplar.find(HP+'subList'))
    for child in list(sub):
        sub.remove(child)
    sub.set('vertAlign','TOP')
    sample=exemplar.find(f'{HP}subList/{HP}p')
    sub.append(copy.deepcopy(sample))
    box.append(sub)
    table.insert(table.index(table.find(HP+'inMargin')),box)
    return box


def selected_table(source, spec):
    table=safe_table(source)
    rows=table.findall(HP+'tr')
    heads=spec.get('headerRows',1)
    units=spec.get('unitRows',1)
    feet=spec.get('footerRows',0)
    start=spec.get('unitStart',heads)
    need(all(type(n) is int for n in (heads,units,start,feet)) and 1<=heads<=start and units>=1 and feet>=0
         and start+units<=len(rows)-feet,
         '머리글·반복 묶음 범위가 원본 표에 맞지 않습니다.')
    width=int(table.get('colCnt'))
    def validate(group,begin):
        occupied=set()
        for row_idx,row in enumerate(group,begin):
            for cell in row.findall(HP+'tc'):
                addr,span=cell.find(HP+'cellAddr'),cell.find(HP+'cellSpan')
                r,c=int(addr.get('rowAddr')),int(addr.get('colAddr'))
                h,w=int(span.get('rowSpan')),int(span.get('colSpan'))
                need(r==row_idx and 0<=c and h>0 and w>0 and r+h<=begin+len(group) and c+w<=width,
                     '병합 셀이 선택한 머리글·반복 묶음 경계를 넘습니다.')
                points={(y,x) for y in range(r,r+h) for x in range(c,c+w)}
                need(not occupied.intersection(points),'선택한 표의 셀 주소가 겹칩니다.')
                occupied.update(points)
        need(len(occupied)==len(group)*width,'위쪽 행에서 이어지는 병합이나 비어 있는 셀 주소가 있습니다.')
    validate(rows[:heads],0)
    need(any(cell.find(HP+'cellSpan').get('rowSpan')=='1' for row in rows[:heads] for cell in row.findall(HP+'tc')),
         '머리글의 한 행 높이를 계산할 독립 셀이 없습니다.')
    validate(rows[start:start+units],start)
    if feet:
        validate(rows[-feet:],len(rows)-feet)
    for index,row in enumerate(rows):
        if index<heads:
            for cell in row.findall(HP+'tc'):
                clear_cell(cell)
                cell.set('header','1')
        elif start<=index<start+units:
            for cell in row.findall(HP+'tc'):
                cell.find(HP+'cellAddr').set('rowAddr',str(heads+index-start))
        elif index>=len(rows)-feet:
            for cell in row.findall(HP+'tc'):
                cell.find(HP+'cellAddr').set('rowAddr',str(heads+units+index-(len(rows)-feet)))
        else:
            table.remove(row)
    table.set('rowCnt',str(heads+units+feet))
    cap=table.find(HP+'caption')
    if cap is None and spec.get('caption'):
        cap=new_caption(table,rows[0].find(HP+'tc'))
    if cap is not None:
        clear_cell(cap)
    return table,dict(headerRows=heads,unitRows=units,footerRows=feet,repeat=True,role='grid',keepWrap=True,headerRequired=True)


def register(source,template_id,work,selection):
    selection=dict(selection)
    need(set(selection)<={'sourceSha256','title','subhead','item','table','tables'} and 'title' in selection,
         'selection에는 sourceSha256, title 및 선택 subhead·item·table 또는 tables를 지정하세요.')
    source=Path(source).resolve(strict=True)
    digest=builder.sha(source)
    need(selection.get('sourceSha256')==digest,'원본 지문이 선택 사양과 다릅니다.')
    need(re.fullmatch('[a-z0-9][a-z0-9-]{1,40}',template_id),'등록 ID는 영문 소문자·숫자·하이픈 2~41자입니다.')
    need(not ('table' in selection and 'tables' in selection),'table과 tables 중 하나를 지정하세요.')
    tables=selection.get('tables',{'table':selection['table']} if 'table' in selection else {})
    need(isinstance(tables,dict) and all(isinstance(k,str) and re.fullmatch('[a-z][a-z0-9-]{0,40}',k)
                 and k not in TEXT for k in tables),'표 부품 이름은 역할과 구분되는 영문 소문자·숫자·하이픈입니다.')
    with zipfile.ZipFile(source) as package:
        names=sorted((n for n in package.namelist() if re.fullmatch(r'Contents/section\d+\.xml',n)),
                     key=lambda n:int(re.search(r'\d+',n).group()))
        sections=[etree.fromstring(package.read(n)) for n in names]
        source_header=etree.fromstring(package.read('Contents/header.xml'))
    need(not any(el.tag in {HP+'insertBegin',HP+'deleteBegin',HP+'insertEnd',HP+'deleteEnd'}
                 for sec in sections for el in sec.iter()),'미해결 변경 추적이 있어 선택 등록할 수 없습니다.')
    top=[(idx,p) for idx,sec in enumerate(sections) for p in sec.findall(HP+'p')]
    specs={'cover':selection['title'],**{k:selection[k] for k in ('subhead','item') if k in selection},**tables}
    selected=[]
    for name,raw in specs.items():
        value={'paragraph':raw} if type(raw) is int else raw
        allowed=({'paragraph','headerRows','unitRows','unitStart','footerRows','caption'} if name in tables
                 else {'paragraph','cell','innerParagraph'} | ({'fields'} if name=='cover' else set()))
        need(isinstance(value,dict) and set(value)<=allowed and type(value.get('paragraph')) is int
             and 0<=value['paragraph']<len(top),f'{name}: 선택한 문단·입력 키를 확인하세요.')
        need('caption' not in value or type(value['caption']) is bool,'caption은 true/false입니다.')
        need('innerParagraph' not in value or 'cell' in value,'innerParagraph는 셀과 함께 지정하세요.')
        idx,p=top[value['paragraph']]
        selected.append((name,value,idx,p))
    chosen_section=selected[0][2]
    need(all(idx==chosen_section for _,_,idx,_ in selected),'서로 다른 구역의 선택은 방향·머리말 검토가 필요합니다.')
    page=next(sections[chosen_section].iter(HP+'pagePr'),None)
    need(page is not None,'선택 구역의 용지 설정이 없습니다.')
    work=Path(work).resolve()
    need(not work.exists(),f'이미 있는 작업 폴더입니다: {work}')
    work.parent.mkdir(parents=True,exist_ok=True)
    source_objects={tag:sum(1 for sec in sections for _ in sec.iter(HP+tag)) for tag in ('header','footer','pic','tbl')}
    notice={'selectedSection':chosen_section,'sourceSections':len(sections),'sourceObjects':source_objects,
            'excluded':['선택 밖 본문·표·도형·그림·머리말·꼬리말·목차 및 다른 구역',
                        '자동 쪽 번호와 다단·인쇄 배율은 선택형이 재현하지 않습니다.'],
            'selection':{k:v for k,v in selection.items() if k!='sourceSha256'},'clearedCoverCells':[],'tableShapes':{}}
    with tempfile.TemporaryDirectory(dir=work.parent,prefix='.selection-') as scratch:
        stage=Path(scratch)/'candidate'
        folder=stage/'catalog'/template_id
        parts={}
        for name,spec,_,p in selected:
            section,header=builder.load(SEED)
            defs=StyleImports(source_header,header)
            base=section.find(HP+'p')
            setup=base.find(HP+'run')
            original_page=next(setup.iter(HP+'pagePr'))
            original_page.getparent().replace(original_page,copy.deepcopy(page))
            for child in list(base):
                if child is not setup:
                    base.remove(child)
            if name in tables or (name=='cover' and 'cell' in spec):
                base.set('paraPrIDRef',defs.import_id('paraPr',p.get('paraPrIDRef')))
                table=only_table(p)
                if name=='cover':
                    obj=safe_table(table)
                    need(obj.find(HP+'caption') is None,'표지 표의 캡션은 선택 등록할 수 없습니다.')
                    grid=cells(obj)
                    extra=spec.get('fields',{})
                    need(isinstance(extra,dict) and set(extra)<=set(FIELDS)-{'title'},'표지 추가 필드를 확인하세요.')
                    mapping={k:address(v) for k,v in {'title':spec['cell'],**extra}.items()}
                    need(len(set(mapping.values()))==len(mapping) and set(mapping.values())<=set(grid),'표지 셀 주소가 없거나 중복됩니다.')
                    for addr,cell in grid.items():
                        field=next((k for k,v in mapping.items() if v==addr),None)
                        if not field and any(inline_text(t).strip() for t in cell.iter(HP+'t')):
                            notice['clearedCoverCells'].append(list(addr))
                        clear_cell(cell,FIELDS[field] if field else None,spec.get('innerParagraph',0) if field=='title' else 0)
                    part=dict(kind='cover',placeholder={k:FIELDS[k] for k in mapping})
                else:
                    obj,table_spec=selected_table(table,spec)
                for node in obj.iter():
                    defs.remap(node)
                holder=etree.SubElement(base,HP+'run',charPrIDRef='0')
                holder.append(obj)
                if name in tables:
                    details=builder.normalize_table(section,header,table_spec)
                    details['columns']=[f'칸 {c+1}' for c in range(details['unitCells'])]
                    notice['tableShapes'][name]=dict(sourceRows=int(table.get('rowCnt')),columns=int(table.get('colCnt')),
                                                     **{k:details[k] for k in ('headerRows','headerCells','unitRows','unitCells',
                                                                                'footerRows','footerCells','caption') if k in details})
                    part=dict(kind='table',table=details)
            else:
                need('fields' not in spec,'표지 추가 필드는 표 안의 셀로 지정하세요.')
                para=plain_style(sample_paragraph(p,spec),TEXT[name])
                for node in para.iter():
                    defs.remap(node)
                base.attrib.update(dict(para.attrib))
                base.append(para.find(HP+'run'))
                part=dict(kind=name,placeholder={'title':TEXT[name]} if name=='cover' else TEXT[name])
            file=folder/'parts'/f'{name}.hwpx'
            builder.write_part(SEED,file,section,header,'')
            allowed=list(part['placeholder'].values()) if name=='cover' else [TEXT[name]] if name in TEXT else []
            need(not builder.leftover_wording(file,allowed),f'{name}: 원문 잔여가 있어 등록을 중단합니다.')
            parts[name]=dict(part,file=f'parts/{name}.hwpx',sha256=builder.sha(file))
        manifest=dict(schema='hwpx.assembly-template.v1',id=template_id,label=template_id,
                      source=dict(sha256=digest,attribution='사용자가 선택한 원본 서식'),
                      rules=dict(spacerBeforeLaterChapters=False,bodyStartsNewSection=False,deepItemsUnderHeadingLevel=9,
                                 textBeforeFirstChapter=True),parts=parts)
        (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        result=dict(status='REVIEW',native='NOT_RUN',nativeChecks='NOT_RUN',approval='PENDING',registrationMode='selected-styles',
                    catalog=str(work/'catalog'),template=template_id,selectionReport=notice,
                    parts=list(parts),report=str(work/'report.json'))
        (stage/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        stage.rename(work)
    return result
