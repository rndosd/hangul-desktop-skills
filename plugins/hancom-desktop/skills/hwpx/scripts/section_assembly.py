"""Build independent report sections from named source layouts and new content."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import math
from pathlib import Path
import os
import re
import sys
import tempfile
import zipfile

from lxml import etree
import pymupdf
import selected_assembly as selected
import section_sum
import section_toc

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'hwpx-windows-finalize/scripts'))
from native_assembly import _cell, _set_cell, fill_table

HP,HH,need=selected.HP,selected.HH,selected.need
B=selected.builder
OPF='{http://www.idpf.org/2007/opf/}'
HC='{http://www.hancom.co.kr/hwpml/2011/core}'
REVISION={'insertBegin','insertEnd','deleteBegin','deleteEnd'}
PICTURE={'pic','offset','orgSz','curSz','flip','rotationInfo','renderingInfo','transMatrix','scaMatrix','rotMatrix',
         'imgRect','pt0','pt1','pt2','pt3','imgClip','inMargin','imgDim','img','effects','sz','pos','outMargin','shapeComment'}
GEOMETRY_ATTRS=set('id zOrder numberingType textWrap textFlow lock dropcapstyle href groupLevel instid reverse x y width height horizontal vertical angle centerX centerY rotateimage e1 e2 e3 e4 e5 e6 left right top bottom dimwidth dimheight binaryItemIDRef bright contrast effect alpha widthRelTo heightRelTo protect treatAsChar affectLSpacing flowWithText allowOverlap holdAnchorAndSO vertRelTo horzRelTo vertAlign horzAlign vertOffset horzOffset'.split())
TABLE_ATTRS=GEOMETRY_ATTRS|set('pageBreak repeatHeader rowCnt colCnt cellSpacing borderFillIDRef noAdjust header hasMargin editable dirty textDirection lineWrap linkListIDRef linkListNextIDRef textWidth textHeight hasTextRef hasNumRef paraPrIDRef styleIDRef columnBreak merged charPrIDRef colAddr rowAddr colSpan rowSpan side fullSz gap lastWidth'.split())
FRAME_TAGS=PICTURE|selected.TABLE_TAGS|set('container rect ellipse line drawText textMargin lineShape shadow fillBrush winBrush startPt endPt fillColor center ax1 ax2 start1 start2 end1 end2 ctrl autoNum autoNumFormat'.split())
FRAME_ATTRS=TABLE_ATTRS|set('ratio endCap headStyle headSz headfill outlineStyle style tailStyle tailSz tailfill color offsetX offsetY type faceColor hatchColor hatchStyle isReverseHV hasArcPr arcType intervalDirty num numType formatType superscript prefixChar suffixChar userChar leader'.split())
PAGE_ATTRS=set('landscape width height gutterType left right top bottom header footer gutter hideFirstHeader hideFirstFooter hideFirstMasterPage border fill hideFirstPageNum hideFirstEmptyLine showLineNumber type borderFillIDRef textBorder headerInside footerInside fillArea'.split())


def keys(value,allowed,required=()):
    need(isinstance(value,dict) and set(required)<=set(value)<=set(allowed),
         f'필수/지원 키를 확인하세요: {", ".join(sorted(allowed))}')


def index(items,n,where):
    need(type(n) is int and 0<=n<len(items),f'{where}: 원본 위치가 범위를 벗어났습니다.')
    return items[n]


def wording(v):
    need(isinstance(v,str) and v.strip() and not any(c in v for c in '\t\r\n'),'한 문단의 새 문구가 필요합니다.')
    return v


def serialized(node):
    return etree.tostring(node,xml_declaration=True,encoding='UTF-8',standalone=True)


def local(el):
    return etree.QName(el).localname


def gradient_element(el):
    return el.tag==HC+'gradation' or (el.tag==HC+'color' and el.getparent() is not None and el.getparent().tag==HC+'gradation')


def check_gradient(el):
    if el.tag==HC+'color':
        need(not len(el) and set(el.attrib)=={'value'} and re.fullmatch(r'#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?',el.get('value','')),
             '그라데이션 색은 6자리 또는 8자리 16진 색상이어야 합니다.')
    else:
        limits={'angle':(-360,360),'centerX':(0,100),'centerY':(0,100),'step':(0,255),'stepCenter':(0,100),'alpha':(0,255)}
        need(el.getparent() is not None and el.getparent().tag==HC+'fillBrush' and
             set(el.attrib)<=set(limits)|{'type','colorNum'} and el.get('type') in ('LINEAR','RADIAL','CONICAL','SQUARE')
             and len(el)>=2 and el.get('colorNum',str(len(el)))==str(len(el)) and all(c.tag==HC+'color' for c in el),
             '그라데이션 종류·색 수·채우기 구조를 확인할 수 없습니다.')
        for key,(low,high) in limits.items():
            if key in el.attrib:
                value=el.get(key)
                need(re.fullmatch(r'-?[0-9]{1,4}',value) and low<=int(value)<=high,f'그라데이션 {key}의 수치가 유효하지 않습니다.')
    need(not (el.text or '').strip() and not (el.tail or '').strip(),'그라데이션 안에 서식 이외의 문구가 있습니다.')


ZONE_ATTRS=('startRowAddr','startColAddr','endRowAddr','endColAddr','borderFillIDRef')
LABEL_INT_ATTRS=set('topmargin leftmargin boxwidth boxlength boxmarginhor boxmarginver labelcols labelrows pagewidth pageheight'.split())
HIDING_ATTRS=set('hideHeader hideFooter hideMasterPage hideBorder hideFill hidePageNum'.split())


def check_hiding(el):
    ctrl=el.getparent()
    need(ctrl is not None and ctrl.tag==HP+'ctrl' and len(ctrl)==1 and not ctrl.attrib and
         not len(el) and set(el.attrib)==HIDING_ATTRS and all(v in ('0','1') for v in el.attrib.values())
         and not (el.text or '').strip() and not (el.tail or '').strip(),'쪽 숨김은 단독 제어와 6개의 0/1 플래그여야 합니다.')


def page_number_at_one_paragraph(candidates):
    need(candidates,'원본 루트 문단에서 쪽 번호 제어가 확인되지 않습니다.')
    first=candidates[0]
    host=first.getparent().getparent().getparent()
    need(all(el.getparent().getparent().getparent() is host and host.tag==HP+'p' and
             all(c.tag==HP+'pageNum' for c in el.getparent()) and not len(el) and not (el.text or '').strip() and not (el.tail or '').strip()
             and set(el.attrib)<={'pos','formatType','sideChar'} and re.fullmatch(r'(?:TOP|BOTTOM)_(?:LEFT|CENTER|RIGHT|INSIDE|OUTSIDE)|(?:INSIDE|OUTSIDE)_(?:TOP|BOTTOM)',el.get('pos','')) and
             dict(el.attrib)==dict(first.attrib) for el in candidates),
         '원본 쪽 번호 위치·표시 정의가 서로 다르거나 지원하지 않는 제어가 있습니다.')
    return first


def check_table_label(el):
    table=el.getparent()
    need(table is not None and table.tag==HP+'tbl' and table[-1] is el and not len(el)
         and not (el.text or '').strip() and not (el.tail or '').strip() and set(el.attrib)<=LABEL_INT_ATTRS|{'landscape'}
         and el.get('landscape','WIDELY') in ('WIDELY','NARROWLY') and
         all(re.fullmatch(r'[0-9]{1,10}',v) for k,v in el.attrib.items() if k!='landscape'),
         '표 라벨은 표 마지막에 놓인 숫자 용지 기하·방향이어야 합니다.')


def check_zone(el,*,fixed_grid=False):
    if el.tag==HP+'cellzoneList':
        need(el.getparent() is not None and el.getparent().tag==HP+'tbl' and not el.attrib and
             all(c.tag==HP+'cellzone' for c in el),'표 영역 목록의 위치·속성을 확인할 수 없습니다.')
    else:
        parent=el.getparent()
        need(parent is not None and parent.tag==HP+'cellzoneList' and parent.getparent() is not None and
             parent.getparent().tag==HP+'tbl' and not len(el) and set(el.attrib)==set(ZONE_ATTRS) and
             all(re.fullmatch(r'[0-9]{1,9}',el.get(k)) for k in ZONE_ATTRS),'표 영역은 숫자 좌표와 채우기 서식 ID만 사용할 수 있습니다.')
        table=parent.getparent()
        r,c,r2,c2,border=(int(el.get(k)) for k in ZONE_ATTRS)
        rows=table.findall(HP+'tr')
        need(border>0 and len(rows)==int(table.get('rowCnt')) and 0<=r<=r2<len(rows) and 0<=c<=c2<int(table.get('colCnt')),
             '표 영역의 셀 좌표·서식 참조가 유효하지 않습니다.')
        bands={i:[] for i in range(r,r2+1)}
        for row_num,row in enumerate(rows):
            for cell in row.findall(HP+'tc'):
                addr,span=cell.find(HP+'cellAddr'),cell.find(HP+'cellSpan')
                y,x=int(addr.get('rowAddr')),int(addr.get('colAddr'))
                h,w=int(span.get('rowSpan')),int(span.get('colSpan'))
                need(y==row_num and h>0 and w>0 and x>=0 and x+w<=int(table.get('colCnt')) and y+h<=len(rows),
                     '표 영역의 셀 구조가 유효하지 않습니다.')
                if y<=r2 and y+h>r and x<=c2 and x+w>c:
                    need(fixed_grid or (r<=y and y+h<=r2+1 and c<=x and x+w<=c2+1),'표 영역이 병합 셀의 일부만 포함합니다.')
                    for i in range(max(y,r),min(y+h,r2+1)):
                        bands[i].append((max(x,c),min(x+w,c2+1)))
        for intervals in bands.values():
            cursor=c
            for left,right in sorted(intervals):
                need(left==cursor,'표 영역에 빈 주소 또는 겹친 셀이 있습니다.')
                cursor=right
            need(cursor==c2+1,'표 영역이 실제 셀을 모두 덮지 않습니다.')
    need(not (el.text or '').strip() and not (el.tail or '').strip(),'표 영역 정의에 서식 이외의 문구가 있습니다.')


def fixed_table(source):
    table=deepcopy(source)
    zones=[]
    for child in list(table):
        if child.tag==HP+'cellzoneList':
            for el in child.iter():
                check_zone(el,fixed_grid=True)
            zones.append((table.index(child),child))
        elif child.tag==HP+'label':
            check_table_label(child)
            zones.append((table.index(child),child))
    for _,child in zones:
        table.remove(child)
    table=selected.safe_table(table)
    for position,child in zones:
        table.insert(position,child)
    return table


def attributes(root,allowed,*,fixed_grid=False):
    for el in root.iter():
        element_allowed=allowed
        if el.tag==HP+'autoNumFormat' and 'supscript' in el.attrib:
            need(allowed>=FRAME_ATTRS and el.get('supscript') in ('0','1'),'자동 번호의 위 첨자 표시가 유효하지 않습니다.')
            element_allowed=allowed|{'supscript'}
        if el.tag==HP+'pageHiding':
            check_hiding(el)
            continue
        if el.tag==HP+'label':
            check_table_label(el)
            continue
        if gradient_element(el):
            check_gradient(el)
            continue
        if el.tag in (HP+'cellzoneList',HP+'cellzone'):
            check_zone(el,fixed_grid=fixed_grid)
            continue
        need(set(el.attrib)<=element_allowed,f'{local(el)}: 선택한 형식에 미지원 속성이 있습니다.')
        for k,v in el.attrib.items():
            if k in ('linkListIDRef','linkListNextIDRef','hasTextRef','hasNumRef'):
                need(v in ('','0'),'다른 본문을 참조하는 연결 셀입니다.')
            need(not (k=='href' and v),'외부 연결은 지원하지 않습니다.')
            if k not in ('prefixChar','suffixChar','userChar'):
                need(not v or re.fullmatch(r'[#A-Za-z0-9_.+\-]+(?: mm)?',v),f'{k}: 서식 속성에 자유 문구가 있습니다.')


def checked_cells(values,n,where):
    need(isinstance(values,list) and len(values)==n,f'{where}: 실제 셀 {n}개의 새 값이 필요합니다.')
    return [_cell(v,where,()) for v in values]


def grouped_picture_box(pic,ow,oh):
    """Only a directly nested group with an absolute outer box and unambiguous axis scales."""
    chain=[]
    owner=pic.getparent()
    while owner is not None and owner.tag==HP+'container':
        chain.append(owner)
        owner=owner.getparent()
    need(chain,'묶은 그림의 물리 박스는 시각 검토가 필요합니다.')
    outer=chain[-1]
    outside=outer.find(HP+'sz')
    original=outer.find(HP+'orgSz')
    need(outside is not None and original is not None and all(outside.get(k)=='ABSOLUTE' for k in ('widthRelTo','heightRelTo')),
         '묶음 바깥의 절대 크기가 필요합니다.')
    prefix=[]
    for shape in [*reversed(chain),pic]:
        rendering=shape.find(HP+'renderingInfo')
        need(rendering is not None,'묶음 좌표 변환이 없습니다.')
        scales=[]
        for matrix in rendering:
            kind=local(matrix)
            a,b,tx,c,d,ty=[float(matrix.get(f'e{i}')) for i in range(1,7)]
            need(all(map(math.isfinite,(a,b,tx,c,d,ty))) and b==0 and c==0 and a!=0 and d!=0 and
                 (kind=='scaMatrix' or (kind in ('transMatrix','rotMatrix') and abs(a)==abs(d)==1)),
                 '회전·기울임이 결합된 묶음 박스는 시각 검토가 필요합니다.')
            if kind=='scaMatrix':
                scales.append((abs(a),abs(d)))
        need(scales and scales[:len(prefix)]==prefix,'묶음 좌표 변환의 상속 순서를 확인할 수 없습니다.')
        prefix=scales
        sx,sy=(math.prod(v[i] for v in scales) for i in (0,1))
        if shape is outer:
            for key,factor in (('width',sx),('height',sy)):
                extent=int(outside.get(key))
                need(extent>0 and abs(int(original.get(key))*factor-extent)<=max(2,extent*.0005),
                     '묶음의 계산 크기와 바깥 물리 박스가 다릅니다.')
    return round(ow*sx),round(oh*sy)


def fit_replacement(pic,bitmap):
    """Fit all replacement pixels to the physical picture box, independent of the old photo's crop."""
    clip=pic.find(HP+'imgClip')
    dim=pic.find(HP+'imgDim')
    before=None
    cropped=False
    if clip is not None:
        need(dim is not None,'그림 자르기의 원본 좌표계를 확인할 수 없습니다.')
        iw,ih=int(dim.get('dimwidth')),int(dim.get('dimheight'))
        before=[int(clip.get(k)) for k in ('left','top','right','bottom')]
        need(iw>0 and ih>0 and 0<=before[0]<before[2]<=iw and 0<=before[1]<before[3]<=ih,
             '그림 자르기의 유효 범위를 확인할 수 없습니다.')
        cropped=before!=[0,0,iw,ih]
    rect=pic.find(HP+'imgRect')
    orig=pic.find(HP+'orgSz')
    cur=pic.find(HP+'curSz')
    size=pic.find(HP+'sz')
    need(rect is not None and orig is not None,
         '새 그림 비율을 맞출 원본의 물리 박스를 확인할 수 없어 시각 검토가 필요합니다.')
    ow,oh=int(orig.get('width')),int(orig.get('height'))
    pts=[(int(c.get('x')),int(c.get('y'))) for c in rect]
    need(ow>0 and oh>0 and pts==[(0,0),(ow,0),(ow,oh),(0,oh)],'그림의 비직사각 좌표는 시각 검토가 필요합니다.')
    if size is None:
        bw,bh=grouped_picture_box(pic,ow,oh)
    else:
        need(cur is not None and size.get('widthRelTo')=='ABSOLUTE' and size.get('heightRelTo')=='ABSOLUTE',
             '그림의 상대 물리 박스는 시각 검토가 필요합니다.')
        bw,bh=int(cur.get('width')),int(cur.get('height'))
    need(bw>0 and bh>0,'그림의 유효 크기가 없어 시각 검토가 필요합니다.')
    w,h=bitmap.width,bitmap.height
    if not cropped and w*bh==h*bw:
        return bitmap,None
    width=max(w,(h*bw+bh-1)//bh)
    height=max(h,(w*bh+bw-1)//bw)
    left,top=(width-w)//2,(height-h)//2
    if (width,height)!=(w,h):
        need(width*height<=32000000,'새 그림의 무손실 여백 캔버스가 너무 큽니다. 물리 박스 비율에 맞는 새 그림이 필요합니다.')
        rgb=bitmap if bitmap.colorspace and bitmap.colorspace.n==3 else pymupdf.Pixmap(pymupdf.csRGB,bitmap)
        rgba=rgb if rgb.alpha else pymupdf.Pixmap(rgb,1)
        padded=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,width,height),True)
        padded.clear_with()
        rgba.set_origin(left,top)
        padded.copy(rgba,rgba.irect)
        bitmap=padded
    # Both imgDim and imgClip use the embedded image coordinate system. imgRect,
    # object size/position, rotation, flip and the rendering matrices remain the original box.
    full=[0,0,width*75,height*75]
    if clip is not None:
        for k,v in zip(('left','top','right','bottom'),full):
            clip.set(k,str(v))
    if dim is not None:
        dim.set('dimwidth',str(full[2]))
        dim.set('dimheight',str(full[3]))
    return bitmap,dict(sourceClip=before,newClip=full if clip is not None else None,boxHwp=[bw,bh],
                       canvasPixels=[width,height],contentPixels=[left,top,left+w,top+h])


class SourceModel:
    def __init__(self,source,model):
        keys(model,('sourceSha256','sections','parts'),('sourceSha256','sections','parts'))
        need(B.sha(source)==model['sourceSha256'],'모델에 기록한 원본 SHA-256이 일치하지 않습니다.')
        self.layouts,self.parts=model['sections'],model['parts']
        for mapping in (self.layouts,self.parts):
            need(isinstance(mapping,dict) and mapping and all(re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',k) for k in mapping),
                 '구역과 부품에 고유한 영문 이름을 지정하세요.')
        with zipfile.ZipFile(source) as z:
            hpf=etree.fromstring(z.read('Contents/content.hpf'))
            items={el.get('id'):el.get('href') for el in hpf.iter(OPF+'item')}
            names=[items.get(el.get('idref'),'') for el in hpf.iter(OPF+'itemref')]
            names=[n for n in names if re.fullmatch(r'Contents/section\d+\.xml',n)]
            need(names and len(set(names))==len(names),'구역 spine을 확인할 수 없습니다.')
            self.sections=[etree.fromstring(z.read(n)) for n in names]
            self.header=etree.fromstring(z.read('Contents/header.xml'))
            self.image_items={i:p for i,p in items.items() if p and p.startswith('BinData/')}
            self.master_items={i for i,p in items.items() if re.fullmatch(r'Contents/masterpage\d+\.xml',p or '') and p in z.namelist()}
            self.master_paths={i:items[i] for i in self.master_items}
        self.file=source
        self.paragraphs=[root.findall(HP+'p') for root in self.sections]
        self.inventory=[]
        for sec,top in zip(self.sections,self.paragraphs):
            count=Counter(local(el) for el in sec.iter())
            need(not set(count)&REVISION,'원본에 미해결 변경 추적이 있습니다.')
            self.inventory.append(dict(topParagraphs=len(top),**{k:count[k] for k in
                ('p','tbl','pic','header','footer','fieldBegin','rect','container','masterPage','pageNum')}))
        for spec in self.layouts.values():
            keys(spec,('sourceSection','pageNumber','numberStart','header','footer','pageHiding','reviewOmitMasterPages','masterPages'),('sourceSection',))
            need(not ('masterPages' in spec and 'reviewOmitMasterPages' in spec),'바탕쪽 재구성과 생략 중 하나만 지정하세요.')
            index(self.sections,spec['sourceSection'],'section')
        for spec in self.parts.values():
            kind=spec.get('kind')
            options={'text':{'cell','innerParagraph'},'toc':{'cell','innerParagraph'},'grid':{'caption','sums'},
                     'table':{'headerRows','unitRows','unitStart','footerRows','caption'},'picture':set(),'frame':set(),'spacer':set()}
            need(kind in options,'지원하지 않는 부품 종류입니다.')
            keys(spec,{'kind','section','paragraph'}|options[kind],('kind','section','paragraph'))
            self.paragraph(spec)

    def paragraph(self,spec):
        return index(index(self.paragraphs,spec['section'],'section'),spec['paragraph'],'paragraph')


class Report:
    def __init__(self,source,model,outline,asset_folder):
        self.source=SourceModel(source,model)
        self.sections=[]
        if outline is not None:
            keys(outline,('sections',),('sections',))
            self.sections=outline['sections']
            need(isinstance(self.sections,list) and self.sections,'새 구역 목록이 필요합니다.')
        self.asset_folder=Path(asset_folder)
        self.seed,self.header=B.load(selected.SEED)
        self.shape_attributes={}
        for el in self.header.iter():
            self.shape_attributes.setdefault(el.tag,set()).update(el.attrib)
        for tag in ('italic','bold','supscript','subscript','emboss','engrave'):
            self.shape_attributes.setdefault(HH+tag,set())
        self.styles=selected.StyleImports(self.source.header,self.header)
        self.assets={}
        self.masters={}
        self.master_audit=[]
        self.picture_fits=[]
        self.anchors,self.toc_rows=section_toc.bindings(model,self.sections)
        self.targets=[r['target'] for r in self.toc_rows]
        self.formula_audit=[]
        self.used=Counter()
        self.modeled=[set() for _ in self.source.sections]
        self.expected_text=Counter()
        self.expected_comments=Counter()
        self.serial=100000
        for section in self.sections:
            keys(section,('layout','header','footer','nodes','masterPages'),('layout','nodes'))
            need(section['layout'] in self.source.layouts,'정의하지 않은 구역입니다.')
            need(isinstance(section['nodes'],list) and section['nodes'],'각 구역에는 본문이 필요합니다.')

    def next_id(self):
        self.serial+=1
        return str(self.serial)

    def count_modeled(self,root,section):
        types={'tbl','pic','header','footer','fieldBegin','rect','container','masterPage','pageNum'}
        for el in root.iter():
            if local(el) not in types:
                continue
            if root.tag==HP+'p' and any(a.tag in (HP+'ctrl',HP+'secPr') for a in el.iterancestors() if a is not root):
                continue
            self.modeled[section].add(el)

    def remap(self,root):
        for el in root.iter():
            self.styles.remap(el)
        return root

    def holder(self,p,obj):
        host=etree.Element(HP+'p',id='0',paraPrIDRef=self.styles.import_id('paraPr',p.get('paraPrIDRef')),
                           styleIDRef='0',pageBreak='0',columnBreak='0',merged='0')
        etree.SubElement(host,HP+'run',charPrIDRef='0').append(obj)
        return host

    def check_style_definitions(self):
        for (kind,_,lang),new in self.styles.ids.items():
            group=f'{HH}fontfaces/{HH}fontface[@lang="{lang}"]' if lang else HH+self.styles.groups[kind]
            root=self.styles.dest.find(f'{group}/{HH}{kind}[@id="{new}"]')
            for el in root.iter():
                if gradient_element(el):
                    check_gradient(el)
                    continue
                need(el.tag in self.shape_attributes and set(el.attrib)<=self.shape_attributes[el.tag] and
                     not (el.text or '').strip() and not (el.tail or '').strip(),
                     f'{local(el)}: 선택한 서식 정의의 미지원 속성·문구입니다.')
                for key,value in el.attrib.items():
                    if key=='face':
                        need(bool(re.fullmatch(r'[^/\\:\r\n]{1,100}',value)),'글꼴 이름에 경로·줄바꿈이 있습니다.')
                    elif key==HP+'required-namespace':
                        need(bool(re.fullmatch(r'http://www\.hancom\.co\.kr/hwpml/\d+/\w+',value)),'지원하지 않는 서식 네임스페이스입니다.')
                    else:
                        need(not value or re.fullmatch(r'[#A-Za-z0-9_.+\-]+(?: mm)?',value),'서식 정의에 자유 문구가 있습니다.')

    def replace_picture(self,pic,node,in_frame=False):
        cap=pic.find(HP+'caption')
        if cap is not None:
            cap_position=pic.index(cap)
            pic.remove(cap)
            if not in_frame:
                need('caption' in node,'원본 그림 캡션에 새 문구 또는 명시적인 빈 문자열이 필요합니다.')
                need(all(local(el) in selected.TABLE_TAGS and local(el) not in ('tbl','tr','tc') for el in cap.iter()),
                     '복합 그림 캡션은 별도 검토가 필요합니다.')
                selected.clear_cell(cap)
                attributes(cap,TABLE_ATTRS)
                if node['caption']!='':
                    value=wording(node['caption'])
                    _set_cell(cap,value)
                    self.remap(cap)
                    self.expected_text[value]+=1
                else:
                    cap=None
        else:
            need('caption' not in node,'원본 그림에 캡션 자리가 없습니다.')
        need(all(local(el) in PICTURE for el in pic.iter()),'캡션·도형·효과가 복합된 그림은 별도 검토가 필요합니다.')
        attributes(pic,GEOMETRY_ATTRS)
        refs=[el for el in pic.iter() if 'binaryItemIDRef' in el.attrib]
        need(len(refs)==1 and refs[0].get('binaryItemIDRef') in self.source.image_items,'원본 그림 참조를 확인할 수 없습니다.')
        path=self.asset_folder/wording(node.get('file'))
        raw=path.read_bytes()
        need(raw.startswith((b'\x89PNG\r\n\x1a\n',b'\xff\xd8\xff')),'새 그림은 PNG 또는 JPEG입니다.')
        bitmap=pymupdf.Pixmap(raw)
        original=self.source.image_items[refs[0].get('binaryItemIDRef')]
        with zipfile.ZipFile(self.source.file) as z:
            old=z.read(original)
        need(sha256(old).digest()!=sha256(raw).digest(),'원본 그림의 재사용은 새 그림 입력이 아닙니다.')
        if old.startswith((b'\x89PNG\r\n\x1a\n',b'\xff\xd8\xff')):
            previous=pymupdf.Pixmap(old)
            need((bitmap.width,bitmap.height,bitmap.digest)!=(previous.width,previous.height,previous.digest),
                 '새 그림의 픽셀이 원본과 같습니다.')
        if bitmap.colorspace and bitmap.colorspace.n>3:
            bitmap=pymupdf.Pixmap(pymupdf.csRGB,bitmap)
        item='picture'+str(len(self.assets)+1)
        bitmap,fit=fit_replacement(pic,bitmap)
        if fit is not None:
            self.picture_fits.append(dict(item=item,**fit))
        self.assets[item]=bitmap.tobytes('png')
        refs[0].set('binaryItemIDRef',item)
        comment=pic.find(HP+'shapeComment')
        if comment is None:
            comment=etree.SubElement(pic,HP+'shapeComment')
        comment.text=wording(node.get('description'))
        self.expected_comments[comment.text]+=1
        for el in pic.iter():
            need((el is comment or not (el.text or '').strip()) and not (el.tail or '').strip(),'그림에 추가 원문이 있습니다.')
        if cap is not None:
            pic.insert(cap_position,cap)
        pic.set('id',self.next_id())
        if 'instid' in pic.attrib:
            pic.set('instid',self.next_id())
        return pic

    def frame_base(self,p,control=None):
        obj=deepcopy(p)
        for el in list(obj.iter()):
            if el is not obj and el.getparent() is None:
                continue
            parent=el.getparent()
            is_setup=(not control and parent is not None and parent.tag==HP+'run' and parent.getparent() is obj)
            if el.tag==HP+'linesegarray' or (is_setup and (el.tag==HP+'secPr' or
               (el.tag==HP+'ctrl' and all(local(c) in ('colPr','header','footer','pageNum') or
                                           (c.tag==HP+'newNum' and c.get('numType')=='PAGE') for c in el)))):
                el.getparent().remove(el)
            elif el.tag in (HP+'tc',HP+'drawText'):
                el.attrib.pop('name',None)
        # Exact slot traversal below depends on this whitelist. A field, attachment, hyperlink,
        # external fill or unsupported control cannot silently enter a new document.
        for el in obj.iter():
            nm=local(el)
            if el.tag==HP+'pageHiding':
                check_hiding(el)
                need(obj.tag==HP+'p' and el.getparent().getparent().tag==HP+'run' and
                     el.getparent().getparent().getparent() is obj,'표·도형·머리말 안의 쪽 숨김은 지원하지 않습니다.')
                continue
            need(etree.QName(el).namespace in (HP[1:-1],'http://www.hancom.co.kr/hwpml/2011/core') and
                 (nm in FRAME_TAGS or gradient_element(el) or el.tag in (HP+'cellzoneList',HP+'cellzone',HP+'label') or
                  (el is obj and nm==control)),f'선택한 틀에 미지원 요소 {nm}가 있습니다.')
            if nm=='autoNum':
                need(el.get('numType')=='PAGE','쪽 이외의 자동 번호는 지원하지 않습니다.')
            if nm=='autoNumFormat':
                need(all(not any(c.isalnum() for c in el.get(k,'')) for k in ('prefixChar','suffixChar','userChar')),
                     '자동 번호에 원문 문자가 있습니다.')
            if nm=='img':
                need(any(a.tag==HP+'pic' for a in el.iterancestors()),'그림 채우기는 지원하지 않습니다.')
            if 'binaryItemIDRef' in el.attrib:
                need(nm=='img' and el.get('binaryItemIDRef') in self.source.image_items,'해결할 수 없는 바이너리 참조입니다.')
            if el.text and el.text.strip():
                need(nm in ('t','shapeComment'),'틀의 미지원 위치에 원문이 있습니다.')
            if el.tail and el.tail.strip():
                need(el.getparent() is not None and el.getparent().tag==HP+'t','틀의 미지원 위치에 후속 문구가 있습니다.')
        attributes(obj,FRAME_ATTRS|({'applyPageType'} if control else set()),fixed_grid=True)
        return obj

    @staticmethod
    def slots(root):
        texts=[]
        for t in root.iter(HP+'t'):
            if (t.text or '').strip():
                texts.append((t,'text'))
            texts.extend((c,'tail') for c in t if (c.tail or '').strip())
        pictures=list(root.iter(HP+'pic'))
        comments=[c for c in root.iter(HP+'shapeComment') if c.getparent().tag!=HP+'pic' and (c.text or '').strip()]
        return texts,pictures,comments

    def frame(self,p,node,control=None):
        obj=self.frame_base(p,control)
        texts,pictures,comments=self.slots(obj)
        def values(key,count):
            result=node.get(key,[])
            need(isinstance(result,list) and len(result)==count,f'{key}: 새 값 {count}개가 필요합니다.')
            return result
        for (el,where),v in zip(texts,values('texts',len(texts))):
            need(isinstance(v,str) and not any(c in v for c in '\r\n\t'),'틀 문구는 한 줄입니다.')
            setattr(el,where,v)
            if v.strip():
                self.expected_text[v]+=1
        for pic,v in zip(pictures,values('images',len(pictures))):
            keys(v,('file','description'),('file','description'))
            self.replace_picture(pic,v,in_frame=True)
        for comment,v in zip(comments,values('comments',len(comments))):
            need(isinstance(v,str),'개체 설명은 새 문자열입니다.')
            comment.text=v
            if v.strip():
                self.expected_comments[v]+=1
        from section_picture_check import group_note
        for group in obj.iter(HP+'container'):
            members=list(group.iter(HP+'pic'))
            if not members or list(group.iterancestors(HP+'container')):
                continue
            comment=group.find(HP+'shapeComment')
            if comment is None:
                comment=etree.SubElement(group,HP+'shapeComment')
            previous=comment.text or ''
            if previous.strip():
                self.expected_comments[previous]-=1
            note=group_note([pic.find(HP+'shapeComment').text for pic in members])
            comment.text=previous+'\n'+note if previous.strip() else note
            self.expected_comments[comment.text]+=1
        for el in obj.iter():
            if local(el) in ('container','rect','tbl','line','ellipse'):
                el.set('id',self.next_id())
                if 'instid' in el.attrib:
                    el.set('instid',self.next_id())
        return self.remap(obj)

    def node(self,node):
        name=node.get('part')
        need(name in self.source.parts,'정의하지 않은 부품입니다.')
        self.used[name]+=1
        spec=self.source.parts[name]
        p=self.source.paragraph(spec)
        kind=spec['kind']
        options={'text':('id','text'),'toc':('target','page'),'spacer':(),'frame':('texts','images','comments','tocRows','id','titleSlots'),
                 'grid':('cells','caption'),'table':('header','rows','footer','caption','columnWeights'),
                 'picture':('file','description','caption')}
        keys(node,{'part','pageBreakBefore'}|set(options[kind]),('part',))
        if kind in ('text','toc'):
            sample=selected.sample_paragraph(p,spec)
            if kind=='text':
                value=wording(node.get('text'))
            else:
                target,page=node.get('target'),node.get('page')
                value=self.anchors[target]+' ······ '+str(page)
            host=self.remap(selected.plain_style(sample,value))
            attributes(host,TABLE_ATTRS)
            tabs=sample.findall(f'{HP}run/{HP}t/{HP}tab') if kind=='toc' else []
            if len(tabs)==1 and tabs[0].get('leader','0')!='0':
                tab=etree.Element(HP+'tab',attrib={k:v for k,v in tabs[0].attrib.items() if k in ('width','type','leader')})
                attributes(tab,{'width','type','leader'})
                text=next(host.iter(HP+'t'))
                text.text=self.anchors[target]
                tab.tail=str(page)
                text.append(tab)
                self.expected_text.update([text.text,tab.tail])
            else:
                self.expected_text[value]+=1
        elif kind in ('frame','spacer'):
            host=self.frame(p,node)
            self.count_modeled(p,spec['section'])
            if kind=='spacer':
                need(not any(local(el) in ('tbl','pic','rect','ellipse','container','line','autoNum','drawText') for el in host.iter()),
                     '빈 문단에 개체가 있습니다.')
        elif kind=='picture':
            pics=p.findall(f'{HP}run/{HP}pic')
            need(len(pics)==1,'그림 부품은 직접 포함된 단독 그림 하나가 필요합니다.')
            host=self.holder(p,self.replace_picture(deepcopy(pics[0]),node))
            self.count_modeled(pics[0],spec['section'])
        else:
            original=selected.only_table(p)
            self.count_modeled(original,spec['section'])
            sums={}
            if kind=='grid':
                raw_cells=node.get('cells')
                if 'sums' in spec:
                    original,contracts=section_sum.prepare(original,spec['sums'])
                    raw_cells,sums=section_sum.values(selected.cells(original),raw_cells,contracts)
                obj=fixed_table(original)
                cells=list(obj.iter(HP+'tc'))
                cap=obj.find(HP+'caption')
                if cap is None and spec.get('caption'):
                    cap=selected.new_caption(obj,cells[0])
                need(cap is not None or 'caption' not in node,'모델에 캡션 자리가 없습니다.')
                if cap is not None:
                    if 'caption' in node:
                        selected.clear_cell(cap)
                        _set_cell(cap,wording(node['caption']))
                    else:
                        obj.remove(cap)
                input_cells=checked_cells(raw_cells,len(cells),'cells')
                for cell,value in zip(cells,input_cells):
                    selected.clear_cell(cell)
                    _set_cell(cell,value)
                host=self.holder(p,self.remap(obj))
            else:
                obj,settings=selected.selected_table(original,spec)
                host=self.holder(p,self.remap(obj))
                contract=B.normalize_table(host,self.header,settings)
                heads=checked_cells(node.get('header'),contract['headerCells'],'header')
                rows=node.get('rows')
                need(isinstance(rows,list) and rows,'반복할 새 행 묶음이 필요합니다.')
                units=[checked_cells(row,contract['unitCells'],'rows') for row in rows]
                foot=checked_cells(node.get('footer',[]),contract.get('footerCells',0),'footer')
                input_cells=[*heads,*(v for row in units for v in row),*foot]
                caption=wording(node['caption']) if 'caption' in node else None
                need(caption is None or contract.get('caption'),'모델에 캡션 자리가 없습니다.')
                fill_table(host,self.header,contract,heads,units,foot,caption,node.get('columnWeights'))
            obj.set('id',self.next_id())
            attributes(obj,TABLE_ATTRS,fixed_grid=kind=='grid')
            if sums:
                physical=selected.cells(obj)
                for addr,record in sums.items():
                    section_sum.install(physical[addr],record,self.next_id(),self.next_id())
                    if record['suffix'].strip():
                        self.expected_text[record['suffix']]+=1
                    self.formula_audit.append(dict(part=name,cell=list(addr),formula=record['formula'],display=record['value'],
                                                   fromCell=list(contracts[addr]['operands'][0]),toCell=list(contracts[addr]['operands'][-1])))
                    if 'header' in contracts[addr]:
                        self.formula_audit[-1].update(header=list(contracts[addr]['header']),toCell=[addr[0]-1,addr[1]],
                                                     operandCells=[list(a) for a in contracts[addr]['operands']])
            for value in input_cells+([node['caption']] if 'caption' in node else []):
                self.expected_text.update(t for t in (value if isinstance(value,list) else [value]) if t.strip())
        need(type(node.get('pageBreakBefore',False)) is bool,'pageBreakBefore에는 true/false를 사용하세요.')
        host.set('pageBreak','1' if node.get('pageBreakBefore') else '0')
        return host

    def control(self,layout,kind):
        spec=layout[kind]
        keys(spec,('section','paragraph'),('paragraph',))
        p=self.source.paragraph(dict(section=spec.get('section',layout['sourceSection']),paragraph=spec['paragraph']))
        found=p.findall(f'{HP}run/{HP}ctrl/{HP}'+kind)
        need(len(found)==1,f'{kind}: 원본 문단에서 하나의 해당 제어를 선택하세요.')
        return found[0]

    def master_source(self,ref):
        need(ref in self.source.master_paths,'해결할 수 없는 바탕쪽 참조입니다.')
        with zipfile.ZipFile(self.source.file) as z:
            master=etree.fromstring(z.read(self.source.master_paths[ref]))
        need(master.tag=='masterPage' and set(master.attrib)=={'id','type','pageNumber','pageDuplicate','pageFront'} and
             master.get('id')==ref and master.get('type') in ('EVEN','ODD','BOTH') and
             all(master.get(k)=='0' for k in ('pageNumber','pageDuplicate','pageFront')) and
             len(master)==1 and master[0].tag==HP+'subList' and len(master[0])==1 and master[0][0].tag==HP+'p',
             '단일 문단·기본 홀짝 바탕쪽 형태만 지원합니다.')
        sub=master[0]
        attributes(etree.Element(HP+'subList',attrib=dict(sub.attrib)),TABLE_ATTRS)
        need(not any((e.text or '').strip() or (e.tail or '').strip() for e in (master,sub)), '바탕쪽 머리에 원문이 있습니다.')
        p=sub[0]
        shapes=[el for run in p.findall(HP+'run') for el in run if el.tag!=HP+'t']
        pictures=p.findall(f'{HP}run/{HP}pic')
        numbers=list(p.iter(HP+'autoNum'))
        need(len(pictures)==1 and pictures[0].get('textWrap')=='BEHIND_TEXT' and
             2<=len(shapes)<=3 and all(e.tag in (HP+'rect',HP+'pic') and e.find(HP+'pos') is not None and
             all(e.find(HP+'pos').get(k)=='PAPER' for k in ('vertRelTo','horzRelTo')) for e in shapes)
             and all(el.tag in (HP+'run',HP+'linesegarray') for el in p) and
             not any(el.tag in (HP+'secPr',HP+'fieldBegin',HP+'tbl',HP+'container') for el in p.iter()) and
             len(numbers)==1 and numbers[0].get('numType')=='PAGE' and next(numbers[0].iterancestors(HP+'rect'),None) in shapes
             and len(numbers[0])==1 and numbers[0][0].get('type')=='DIGIT','배경 그림 하나와 글상자의 숫자 쪽번호가 있는 바탕쪽만 지원합니다.')
        return master

    def section(self,entry):
        layout=self.source.layouts[entry['layout']]
        source=self.source.sections[layout['sourceSection']]
        sec=deepcopy(self.seed)
        setup=deepcopy(sec[0].find(HP+'run'))
        for child in list(sec):
            sec.remove(child)
        prop=setup.find(HP+'secPr')
        src=next(source.iter(HP+'secPr'),None)
        need(src is not None,'구역 설정이 없습니다.')
        need(src.get('textDirection','HORIZONTAL')=='HORIZONTAL','세로쓰기 구역은 별도 검토가 필요합니다.')
        refs=src.findall(HP+'masterPage')
        ids=[ref.get('idRef') for ref in refs]
        need((src.get('masterPageCnt','0') or '0')==str(len(refs)) and len(list(source.iter(HP+'masterPage')))==len(refs),
             '바탕쪽 개수와 구역 참조가 맞지 않습니다.')
        if refs or 'reviewOmitMasterPages' in layout or 'masterPages' in layout:
            request=layout.get('masterPages',layout.get('reviewOmitMasterPages'))
            need(ids and request==ids and len(set(ids))==len(ids)
                 and all(set(ref.attrib)=={'idRef'} and not len(ref) and not (ref.text or '').strip() for ref in refs)
                 and all(i in self.source.master_items for i in ids),'바탕쪽 생략은 원본 참조 ID 전부를 순서대로 명시한 검토용 모델에서만 허용합니다.')
        if 'masterPages' in layout:
            inputs=entry.get('masterPages')
            need(isinstance(inputs,list) and len(inputs)==len(ids),'각 바탕쪽에 새 그림·문구를 명시하세요.')
            originals=[self.master_source(i) for i in ids]
            types=[m.get('type') for m in originals]
            need(len(types)==1 or sorted(types)==['EVEN','ODD'],'홀짝 바탕쪽 적용 면이 겹칩니다.')
            if len(types)==1 and types[0]!='BOTH':
                at=next(i for i,s in enumerate(self.sections) if s is entry)
                need(at==layout['sourceSection'],'단면 바탕쪽의 앞선 원본 구역과 적용 순서를 확인할 수 없습니다.')
                for i,previous in enumerate(self.sections[:at]):
                    prior=self.source.layouts[previous['layout']]
                    original=[el.get('idRef') for el in self.source.sections[i].iter(HP+'masterPage')]
                    need(prior['sourceSection']==i and prior.get('masterPages',[])==original,
                         '단면 바탕쪽 앞의 모든 원본 구역과 바탕쪽 참조를 순서대로 재구성해야 합니다.')
            prop.set('masterPageCnt',str(len(ids)))
            for old,master,values,source_ref in zip(refs,originals,inputs,ids):
                keys(values,('texts','images','comments'))
                sub=master[0]
                old_p=sub[0]
                sub.replace(old_p,self.frame(old_p,values))
                new_id='masterpage'+str(len(self.masters))
                master.set('id',new_id)
                self.masters[new_id]=master
                etree.SubElement(prop,HP+'masterPage',idRef=new_id)
                self.count_modeled(old,layout['sourceSection'])
                self.master_audit.append(dict(layout=entry['layout'],sourceId=source_ref,outputId=new_id,type=master.get('type')))
        else:
            need('masterPages' not in entry,'모델에 바탕쪽 참조를 명시하세요.')
        for tag in ('pagePr','visibility','pageBorderFill'):
            old=prop.findall(HP+tag)
            incoming=src.findall(HP+tag)
            need(tag!='pagePr' or len(incoming)==1,'구역 용지 설정이 확인되지 않습니다.')
            if not incoming:
                continue
            position=prop.index(old[0]) if old else len(prop)
            for el in old:
                prop.remove(el)
            for offset,el in enumerate(incoming):
                clone=deepcopy(el)
                need(all(local(c) in ('pagePr','visibility','pageBorderFill','margin','offset') and not (c.text or '').strip()
                         for c in clone.iter()),'구역 용지·쪽 테두리의 미지원 요소입니다.')
                attributes(clone,PAGE_ATTRS)
                prop.insert(position+offset,self.remap(clone))
        need(all(col.get('colCount')=='1' for col in source.iter(HP+'colPr')),'다단 구역은 지원하지 않습니다.')
        for attr in ('tabStop','tabStopVal','tabStopUnit','spaceColumns'):
            if src.get(attr) is not None:
                prop.set(attr,src.get(attr))
        start=layout.get('numberStart',0)
        need(type(start) is int and 0<=start<=99999,'numberStart는 0(이어짐) 또는 새 쪽 번호입니다.')
        prop.find(HP+'startNum').set('page',str(start))
        pn=layout.get('pageNumber',False)
        if pn is True:
            nums=list(source.findall(f'{HP}p/{HP}run/{HP}ctrl/{HP}pageNum'))
            num=page_number_at_one_paragraph(nums)
        elif isinstance(pn,dict):
            keys(pn,('section','paragraph'),('paragraph',))
            sample=self.source.paragraph(dict(section=pn.get('section',layout['sourceSection']),paragraph=pn['paragraph']))
            nums=sample.findall(f'{HP}run/{HP}ctrl/{HP}pageNum')
            num=page_number_at_one_paragraph(nums)
        else:
            need(pn is False,'pageNumber는 true/false 또는 위치입니다.')
            num=None
        if num is not None:
            need(num.get('formatType')=='DIGIT' and not any(c.isalnum() for c in num.get('sideChar','')),'일반 숫자 쪽 번호만 지원합니다.')
            etree.SubElement(setup,HP+'ctrl').append(etree.Element(HP+'pageNum',pos=num.get('pos'),formatType='DIGIT',sideChar=num.get('sideChar','')))
            for definition in nums:
                self.count_modeled(definition,pn.get('section',layout['sourceSection']) if isinstance(pn,dict) else layout['sourceSection'])
        for kind in ('header','footer'):
            if kind in layout:
                source_control=self.control(layout,kind)
                self.count_modeled(source_control,layout[kind].get('section',layout['sourceSection']))
                side=source_control.get('applyPageType','BOTH')
                need(side in ('BOTH','ODD','EVEN'),'머리말·꼬리말 적용 면을 확인할 수 없습니다.')
                if side!='BOTH':
                    sampled=self.source.sections[layout[kind].get('section',layout['sourceSection'])]
                    need(list(sampled.iter(HP+kind))==[source_control] and
                         all(x is source_control or x.get('applyPageType')==side for x in source.iter(HP+kind)) and
                         not set(local(x) for x in source_control.iter())-{
                            kind,'subList','p','run','t','linesegarray','lineseg'},
                         '홀짝 머리말·꼬리말은 원본의 단일 면·일반 문구 제어만 가능합니다.')
                data=entry.get(kind)
                if isinstance(data,list):
                    data={'texts':data}
                keys(data,('texts','images','comments'))
                frame=self.frame(source_control,data,kind)
                frame.set('id',self.next_id())
                etree.SubElement(setup,HP+'ctrl').append(frame)
            else:
                need(kind not in entry,f'{kind}: 원본 제어를 모델에 지정하세요.')
        for i,value in enumerate(entry['nodes']):
            paragraph=self.node(value)
            hiding=paragraph.findall(f'{HP}run/{HP}ctrl/{HP}pageHiding')
            need(len(hiding)<=1 and (not hiding or i==0 or value.get('pageBreakBefore') is True),
                 '쪽 숨김 문단은 구역 첫 문단 또는 명시적인 새 쪽 첫 문단에 놓으세요.')
            sec.append(paragraph)
        if 'pageHiding' in layout:
            hiding=self.control(layout,'pageHiding')
            check_hiding(hiding)
            existing=sec[0].find(f'{HP}run/{HP}ctrl/{HP}pageHiding')
            if existing is None:
                etree.SubElement(setup,HP+'ctrl').append(deepcopy(hiding))
            else:
                need(dict(existing.attrib)==dict(hiding.attrib),'구역 첫 쪽의 숨김 설정이 충돌합니다.')
        sec[0].insert(0,setup)
        return sec

    def describe(self):
        parts={}
        for name,spec in self.source.parts.items():
            kind=spec['kind']
            p=self.source.paragraph(spec)
            shape={'kind':kind}
            if kind in ('frame','spacer'):
                texts,pics,comments=self.slots(self.frame_base(p))
                shape.update(texts=len(texts),images=len(pics),comments=len(comments))
            elif kind in ('grid','table'):
                table=selected.only_table(p)
                if kind=='table':
                    obj,_=selected.selected_table(table,spec)
                    rows=obj.findall(HP+'tr')
                    h=spec.get('headerRows',1);u=spec.get('unitRows',1)
                    shape.update(zip(('header','unit','footer'),(sum(len(r.findall(HP+'tc')) for r in group)
                                 for group in (rows[:h],rows[h:h+u],rows[h+u:]))))
                else:
                    if 'sums' in spec:
                        table,contracts=section_sum.prepare(table,spec['sums'])
                        shape['sumCells']=[list(addr) for addr in contracts]
                    shape['cells']=len(selected.cells(fixed_table(table)))
            parts[name]=shape
        layouts={}
        for name,layout in self.source.layouts.items():
            layouts[name]={'sourceSection':layout['sourceSection']}
            if 'masterPages' in layout:
                masters=[]
                for ref in layout['masterPages']:
                    master=self.master_source(ref)
                    counts=self.slots(self.frame_base(master[0][0]))
                    masters.append(dict(id=ref,type=master.get('type'),**dict(zip(('texts','images','comments'),map(len,counts)))))
                layouts[name]['masterPages']=masters
            for kind in ('header','footer'):
                if kind in layout:
                    slots=self.slots(self.frame_base(self.control(layout,kind),kind))
                    layouts[name][kind]=dict(zip(('texts','images','comments'),map(len,slots)))
        return dict(status='DESCRIBED',layouts=layouts,parts=parts,sourceInventory=self.source.inventory)

    def write(self,output):
        output=Path(output).resolve()
        need(output.suffix.lower()=='.hwpx' and not output.exists(),'새 .hwpx 출력 경로가 필요합니다.')
        roots=[]
        previous=set()
        for entry in self.sections:
            layout=self.source.layouts[entry['layout']]
            running={'pageNumber'} if layout.get('pageNumber') else set()
            for kind in ('header','footer'):
                if kind in layout:
                    side=self.control(layout,kind).get('applyPageType','BOTH')
                    running.update((kind,v) for v in (('ODD','EVEN') if side=='BOTH' else (side,)))
            need(previous<=running,'이전 구역의 머리말·꼬리말·쪽 번호를 암묵적으로 해제할 수 없습니다. 새 구역에 적용할 제어를 명시하세요.')
            roots.append(self.section(entry))
            previous=running
        written_text=Counter()
        written_comments=Counter()
        refs=[]
        for root in [*roots,*self.masters.values()]:
            for text in root.iter(HP+'t'):
                written_text.update(v for v in [text.text,*(c.tail for c in text)] if v and v.strip())
            written_comments.update(c.text for c in root.iter(HP+'shapeComment') if (c.text or '').strip())
            refs.extend(el.get('binaryItemIDRef') for el in root.iter() if el.get('binaryItemIDRef'))
        need(written_text==self.expected_text and written_comments==self.expected_comments,'새 입력과 최종 본문·개체 설명의 값/횟수가 다릅니다.')
        need(Counter(refs)==Counter(self.assets.keys()),'새 입력 그림과 문서 자산 참조가 일치하지 않습니다.')
        self.check_style_definitions()
        from assembly_toc import title_key
        counts=Counter(title_key(title) for title in self.anchors.values())
        need(all(counts[title_key(self.anchors[t])]==1 for t in self.targets),'여러 목차 목적지의 제목이 같습니다.')
        self.header.set('secCnt',str(len(roots)))
        with zipfile.ZipFile(selected.SEED) as z:
            data={i.filename:z.read(i) for i in z.infolist()}
        hpf=etree.fromstring(data['Contents/content.hpf'])
        manifest=hpf.find(OPF+'manifest')
        spine=hpf.find(OPF+'spine')
        rdf=etree.fromstring(data['META-INF/container.rdf'])
        rdf_samples=[el for el in rdf if 'Contents/section0.xml' in [v for e in el.iter() for v in e.attrib.values()]]
        data['Contents/header.xml']=serialized(self.header)
        for i,sec in enumerate(roots):
            item='section'+str(i);name='Contents/'+item+'.xml'
            data[name]=serialized(sec)
            if i:
                etree.SubElement(manifest,OPF+'item',id=item,href=name,attrib={'media-type':'application/xml'})
                etree.SubElement(spine,OPF+'itemref',idref=item,linear='yes')
                for original in rdf_samples:
                    clone=deepcopy(original)
                    for el in clone.iter():
                        for k,v in list(el.attrib.items()):
                            if v=='Contents/section0.xml':
                                el.set(k,name)
                    rdf.append(clone)
        for item,master in self.masters.items():
            name='Contents/'+item+'.xml'
            data[name]=serialized(master)
            etree.SubElement(manifest,OPF+'item',id=item,href=name,attrib={'media-type':'application/xml'})
        for item,contents in self.assets.items():
            name=f'BinData/{item}.png'
            data[name]=contents
            etree.SubElement(manifest,OPF+'item',id=item,href=name,attrib={'media-type':'image/png','isEmbeded':'1'})
        data['Contents/content.hpf']=serialized(hpf)
        data['META-INF/container.rdf']=serialized(rdf)
        data['Preview/PrvText.txt']=b''
        data['Preview/PrvImage.png']=B.blank_png()
        output.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent,prefix='.section-build-') as stage:
            scratch=Path(stage)/'new.hwpx'
            with zipfile.ZipFile(scratch,'x',compression=zipfile.ZIP_DEFLATED) as z:
                for name,contents in data.items():
                    z.writestr(name,contents,compress_type=zipfile.ZIP_STORED if name=='mimetype' else zipfile.ZIP_DEFLATED)
            if os.name=='nt':
                os.rename(scratch,output)  # refuses an existing destination on Windows
            else:
                os.link(scratch,output)
        scopes=[]
        for i,objects in enumerate(self.modeled):
            sample_counts=Counter(local(el) for el in objects)
            unselected={k:self.source.inventory[i][k]-sample_counts[k] for k in
                        ('tbl','pic','header','footer','fieldBegin','rect','container','masterPage','pageNum')}
            paragraphs={spec['paragraph'] for name,spec in self.source.parts.items() if name in self.used and spec['section']==i}
            scopes.append(dict(sourceSection=i,sourceTopParagraphs=len(self.source.paragraphs[i]),sampledParagraphs=sorted(paragraphs),
                               sampledObjects=dict(sample_counts),unsampledObjects=unselected))
        omissions=[dict(outputSection=i,sourceSection=self.source.layouts[e['layout']]['sourceSection'],
                        masterPageIds=self.source.layouts[e['layout']]['reviewOmitMasterPages'])
                   for i,e in enumerate(self.sections) if 'reviewOmitMasterPages' in self.source.layouts[e['layout']]]
        return dict(status='BUILT_WITH_OMISSIONS_FOR_REVIEW' if omissions else 'BUILT_FOR_REVIEW',
                    omittedMasterPages=omissions,masterPages=self.master_audit,native='NOT_CHECKED',output=str(output),sections=len(roots),
                    partsUsed=dict(self.used),images=len(self.assets),pictureFits=self.picture_fits,sourceInventory=self.source.inventory,
                    coverage=scopes,formulaAudit=self.formula_audit,sectionLayouts=[dict(layout=e['layout'],sourceSection=self.source.layouts[e['layout']]['sourceSection']) for e in self.sections],
                    contentAudit=dict(textFragments=sum(written_text.values()),descriptions=sum(written_comments.values()),binaryReferences=len(refs)),
                    tocTargets=[dict(id=t,title=self.anchors[t]) for t in self.targets],tocStatus='REQUIRES_PRINT' if self.targets else 'NOT_REQUESTED',
                    scope='명시한 구역·부품만 조립. 최종 한글 저장본·인쇄 쪽 번호·쪽 배치는 실제 출력 검토 필요.')


def build(source,model,outline=None,output=None,asset_folder='.'):
    report=Report(source,model,outline,asset_folder)
    return report.describe() if outline is None else report.write(output)
