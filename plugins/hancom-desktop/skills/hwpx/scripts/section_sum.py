"""Checked SUM fields for a fixed source HWPX grid with new integer operands."""
from copy import deepcopy
import re

from lxml import etree
from selected_assembly import HP, address, cells, need

INTEGER=re.compile(r'-?(?:0|[1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3})')
SOURCE_RESULT=re.compile(r'-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?')
CELL=re.compile(r'([A-Z]{1,3}|\?)([1-9][0-9]{0,4}|\?)')
PARAM_NAMES=('Prop','Command','Formula','ResultFormat','LastResult')


def reference(value,location):
    match=CELL.fullmatch(value)
    need(match is not None,'SUM의 셀 주소가 유효하지 않습니다.')
    letters,row=match.groups()
    col=0
    for letter in letters:
        col=col*26+ord(letter)-64
    return (location[0] if row=='?' else int(row)-1,location[1] if letters=='?' else col-1)


def read_field(cell):
    pars=cell.findall(f'{HP}subList/{HP}p')
    need(len(pars)==1,'SUM은 한 문단의 독립 계산칸이어야 합니다.')
    children=[e for r in pars[0].findall(HP+'run') for e in r]
    controls=[e for e in children if e.tag==HP+'ctrl']
    need(len(controls)==2 and all(len(c)==1 for c in controls),'SUM 필드의 시작·끝 제어가 필요합니다.')
    begin,end=(c[0] for c in controls)
    need(begin.tag==HP+'fieldBegin' and begin.get('type')=='FORMULA' and end.tag==HP+'fieldEnd' and
         (begin.get('id') or '').isdigit() and begin.get('id')==end.get('beginIDRef') and
         (begin.get('fieldid') or '').isdigit() and begin.get('fieldid')==end.get('fieldid'),
         'SUM 계산 필드의 식별자 쌍을 확인할 수 없습니다.')
    need(set(begin.attrib)<={'id','type','name','editable','dirty','zorder','fieldid','metaTag'} and
         not begin.get('name') and not begin.get('metaTag') and set(end.attrib)=={'beginIDRef','fieldid'},
         '명명되거나 확장된 계산 필드는 지원하지 않습니다.')
    a,b=(children.index(c) for c in controls)
    need(a<b and all(e.tag==HP+'t' and not len(e) for e in children if e not in controls)
         and not any((e.text or '').strip() for e in children[:a]),'다른 제어가 포함된 계산칸입니다.')
    need(len(begin)==1 and begin[0].tag==HP+'parameters' and begin[0].get('cnt')=='5' and not begin[0].get('name'),
         '지원하는 SUM 필드 매개변수 구조가 아닙니다.')
    params=begin[0]
    need(len(params)==5 and {x.get('name') for x in params}==set(PARAM_NAMES)
         and all(not len(x) and set(x.attrib)=={'name'} and x.tag==HP+('integerParam' if x.get('name')=='Prop' else 'stringParam')
                 for x in params),'계산 필드의 매개변수를 확인할 수 없습니다.')
    data={x.get('name'):x.text for x in params}
    formula,fmt,last=data['Formula'],data['ResultFormat'],data['LastResult']
    need(data['Prop']=='8' and fmt in ('%g','%g,') and isinstance(formula,str) and SOURCE_RESULT.fullmatch(last or '')
         and data['Command']==f'{formula}??{fmt};;{last}' and ''.join(e.text or '' for e in children[a+1:b])==last,
         '원본 SUM 명령과 캐시·표시값의 관계를 확인할 수 없습니다.')
    return formula,fmt


def above_header(value):
    return isinstance(value,str) and bool(value.strip()) and all((c.isalpha() and not c.isnumeric()) or c==' ' for c in value)


def above_operands(physical,rectangles,target,first,last,header):
    row,col=target
    need(header==(0,col) and first==(1,col) and last==(row-1,col) and row>=2,
         'SUM(ABOVE)는 첫 행 머리글과 바로 아래부터 결과 직전까지의 한 열을 명시해야 합니다.')
    spans=sorted((r,c,b,right) for r,c,b,right in rectangles if c<=col<right and r<=row)
    next_row=0
    operands=[]
    original_total=0
    for r,c,bottom,right in spans:
        need(r==next_row and c==col and right==col+1 and bottom<=row+1,
             'SUM(ABOVE) 열에 가로 병합·겹침·빈 주소 또는 범위 밖 병합이 있습니다.')
        next_row=bottom
        if r in (0,row):
            need(bottom==r+1,'SUM(ABOVE) 머리글과 결과칸은 비병합이어야 합니다.')
        if r==row:
            continue
        cell=physical[r,c]
        paragraphs=cell.findall(f'{HP}subList/{HP}p')
        need(len(paragraphs)==1 and all(e.tag==HP+'t' and not len(e)
             for run in paragraphs[0].findall(HP+'run') for e in run),'SUM(ABOVE) 머리글·참조칸은 일반 텍스트여야 합니다.')
        value=''.join(e.text or '' for e in paragraphs[0].findall(f'{HP}run/{HP}t'))
        if r==0:
            need(above_header(value),'SUM(ABOVE) 첫 칸에 문자 머리글이 필요합니다.')
        else:
            need(INTEGER.fullmatch(value),'SUM(ABOVE) 원본 참조칸에 정수가 아닌 값이 있습니다.')
            operands.append((r,c))
            original_total+=int(value.replace(',',''))
    cache=physical[target].find(f'.//{HP}stringParam[@name="LastResult"]').text
    need(next_row==row+1 and operands and INTEGER.fullmatch(cache) and int(cache.replace(',',''))==original_total,
         'SUM(ABOVE) 원본 표시 합계와 실제 병합 시작칸의 합이 다릅니다.')
    return operands


def prepare(original,declarations):
    """Remove verified old field pairs before the ordinary grid sanitizer handles nonformula material."""
    need(isinstance(declarations,list) and declarations,'sums는 비어 있지 않은 합계칸 목록입니다.')
    table=deepcopy(original)
    physical=cells(table)
    rows=table.findall(HP+'tr')
    row_count,col_count=int(table.get('rowCnt')),int(table.get('colCnt'))
    need(len(rows)==row_count and sum(len(r.findall(HP+'tc')) for r in rows)==len(physical),
         'SUM 표에 중복 주소 또는 누락된 행이 있습니다.')
    rectangles=[]
    for row_index,row in enumerate(rows):
        for cell in row.findall(HP+'tc'):
            addr,span=cell.find(HP+'cellAddr'),cell.find(HP+'cellSpan')
            r,c,h,w=[int(e.get(k)) for e,k in ((addr,'rowAddr'),(addr,'colAddr'),(span,'rowSpan'),(span,'colSpan'))]
            need(r==row_index and c>=0 and h>0 and w>0 and r+h<=row_count and c+w<=col_count,'SUM 표의 셀 주소·병합 범위가 유효하지 않습니다.')
            rectangles.append((r,c,r+h,c+w))
    contracts={}
    for declaration in declarations:
        need(isinstance(declaration,dict) and set(declaration) in ({'cell','from','to'},{'cell','from','to','header'}),
             '합계칸·첫칸·끝칸을 명시하세요.')
        target,first,last=(address(declaration[k]) for k in ('cell','from','to'))
        need(target in physical and target not in contracts,'합계칸 주소가 없거나 중복됩니다.')
        formula,fmt=read_field(physical[target])
        need(formula.isascii(),'SUM 수식에는 ASCII 함수명·셀 주소만 쓸 수 있습니다.')
        normalized=formula.upper()
        if normalized=='=SUM(ABOVE)':
            header=address(declaration.get('header'))
            operands=above_operands(physical,rectangles,target,first,last,header)
            contracts[target]=dict(formula=formula,fmt=fmt,operands=operands,header=header)
            continue
        need('header' not in declaration,'header는 SUM(ABOVE)에만 지정합니다.')
        match=re.fullmatch(r'=SUM\(([^():]+):([^():]+)\)',normalized)
        if match:
            bounds=tuple(reference(v,target) for v in match.groups())
        else:
            need(normalized=='=SUM(BELOW)','단일 SUM 주소 범위 또는 SUM(BELOW)만 지원합니다.')
            bounds=((target[0]+1,target[1]),(int(table.get('rowCnt'))-1,target[1]))
        need(bounds==(first,last) and first[0]<=last[0] and first[1]<=last[1] and
             (first[0]==last[0] or first[1]==last[1]),'명시한 합계 범위가 원본의 한 행·한 열 SUM과 다릅니다.')
        need(first in physical and last in physical,'합계 범위가 표 밖입니다.')
        need((last[0]-first[0]+1)*(last[1]-first[1]+1)<=len(physical),'합계 범위에 없는 셀이 포함되어 있습니다.')
        operands=[(r,c) for r in range(first[0],last[0]+1) for c in range(first[1],last[1]+1)]
        for a in [target,*operands]:
            need(a in physical and all(physical[a].find(HP+'cellSpan').get(k)=='1' for k in ('rowSpan','colSpan')) and
                 sum(r<=a[0]<bottom and c<=a[1]<right for r,c,bottom,right in rectangles)==1,
                 '합계칸·참조칸은 겹치지 않는 비병합 칸이어야 합니다.')
        need(target not in operands,'자기 참조 SUM은 지원하지 않습니다.')
        contracts[target]=dict(formula=formula,fmt=fmt,operands=operands)
    need(not any(set(c['operands'])&set(contracts) for c in contracts.values()),'합계 결과를 참조하는 계산은 지원하지 않습니다.')
    for target in contracts:
        for ctrl in list(physical[target].iter(HP+'ctrl')):
            ctrl.getparent().remove(ctrl)
    return table,contracts


def values(physical,raw,contracts):
    need(isinstance(raw,list) and len(raw)==len(physical),'cells에는 모든 실제 셀의 새 값을 넣으세요.')
    inputs=dict(zip(physical,raw))
    filled=inputs.copy()
    sums={}
    for target,contract in contracts.items():
        if 'header' in contract:
            need(above_header(inputs[contract['header']]),'SUM(ABOVE) 새 머리글에는 문자만 입력하세요.')
        marker=inputs[target]
        need(isinstance(marker,dict) and set(marker)<= {'sum','suffix'} and marker.get('sum') is True,
             '합계칸의 새 입력은 {"sum":true}와 선택 suffix입니다.')
        suffix=marker.get('suffix','')
        need(isinstance(suffix,str) and not any(c in suffix for c in '\r\n\t'),'합계칸 단위는 한 줄 새 문자입니다.')
        numbers=[inputs[a] for a in contract['operands']]
        need(all(isinstance(n,str) and INTEGER.fullmatch(n) for n in numbers),'SUM 참조칸에는 6자리 이하의 새 정수만 넣으세요.')
        total=sum(int(n.replace(',','')) for n in numbers)
        need(abs(total)<=999999,'SUM 합계는 표시 형식에서 정확히 표현할 6자리 이하여야 합니다.')
        display=format(total,',' if contract['fmt']=='%g,' else 'd')
        sums[target]=dict(value=display,suffix=suffix,formula=contract['formula'],fmt=contract['fmt'])
        filled[target]=display
    return list(filled.values()),sums


def install(cell,record,identifier,field_id):
    """Create fresh field parameters, references and displayed text from the verified expression."""
    run=cell.find(f'{HP}subList/{HP}p/{HP}run')
    text=run.find(HP+'t')
    need(text is not None and text.text==record['value'],'합계 표시칸 준비에 실패했습니다.')
    ctrl=etree.Element(HP+'ctrl')
    begin=etree.SubElement(ctrl,HP+'fieldBegin',id=identifier,type='FORMULA',name='',editable='0',dirty='0',
                           zorder='-1',fieldid=field_id,metaTag='')
    params=etree.SubElement(begin,HP+'parameters',cnt='5',name='')
    value,expr,fmt=record['value'],record['formula'],record['fmt']
    for key,data in zip(PARAM_NAMES,('8',f'{expr}??{fmt};;{value}',expr,fmt,value)):
        etree.SubElement(params,HP+('integerParam' if key=='Prop' else 'stringParam'),name=key).text=data
    run.insert(run.index(text),ctrl)
    etree.SubElement(etree.SubElement(run,HP+'ctrl'),HP+'fieldEnd',beginIDRef=identifier,fieldid=field_id)
    etree.SubElement(run,HP+'t').text=record['suffix']
