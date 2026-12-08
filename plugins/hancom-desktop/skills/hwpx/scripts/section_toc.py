"""Resolve explicitly bound section-build contents rows against the saved HWPX and its printed PDF."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile

from lxml import etree
from assembly_toc import HP, read_sections, title_key, toc_links
from selected_assembly import need


def slots(node,indices):
    values=node.get('texts',[])
    need(isinstance(indices,list) and indices and all(type(i) is int and 0<=i<len(values) for i in indices)
         and indices==list(range(indices[0],indices[-1]+1)) and all(isinstance(values[i],str) for i in indices),
         '목차 행이나 장 제목은 연속된 유효 texts 슬롯을 지정하세요.')
    return [values[i] for i in indices]


def bindings(model,sections):
    anchors={}
    rows=[]
    for s,section in enumerate(sections):
        for n,node in enumerate(section['nodes']):
            kind=model['parts'][node['part']]['kind']
            if 'id' in node:
                key=node['id']
                need(isinstance(key,str) and key and key not in anchors,'장 목적지의 ID가 중복되거나 유효하지 않습니다.')
                if kind=='frame':
                    title=''.join(slots(node,node.get('titleSlots')))
                else:
                    need(kind=='text','목적지 ID는 제목 문단 또는 명시한 틀의 제목에만 쓸 수 있습니다.')
                    title=node.get('text')
                need(isinstance(title,str) and title.strip(),'장 제목에 새 문구가 필요합니다.')
                anchors[key]=title
            if kind=='toc':
                rows.append(dict(section=s,node=n,target=node.get('target'),listed=node.get('page')))
            used=set()
            for row in node.get('tocRows',[]):
                need(kind=='frame' and isinstance(row,dict) and set(row)=={'target','slots'},'틀의 목차 행에는 target과 slots가 필요합니다.')
                ix=row['slots']
                parts=slots(node,ix)
                need(not used.intersection(ix),'같은 틀의 목차 슬롯이 겹칩니다.')
                used.update(ix)
                digits=re.search(r'([1-9][0-9]{0,4})(\s*)$',parts[-1])
                need(digits is not None and (not parts[-1][:digits.start()].strip() or
                     re.search(r'[.·․…⋯]{2,}\s*$',parts[-1][:digits.start()])),
                     '틀의 쪽 번호는 독립 숫자 슬롯 또는 리더 뒤의 숫자여야 합니다.')
                title=''.join(parts[:-1])+parts[-1][:digits.start()]
                rows.append(dict(section=s,node=n,target=row['target'],slot=ix[-1],start=digits.start(1),
                                 end=digits.end(1),label=title,listed=int(digits[1])))
    counts=Counter(title_key(v) for v in anchors.values())
    seen=set()
    for row in rows:
        target=row['target']
        need(target in anchors and target not in seen and type(row['listed']) is int and 1<=row['listed']<=99999,
             '목차의 쪽 번호와 고유한 장 목적지 ID를 확인하세요.')
        seen.add(target)
        row['title']=anchors[target]
        key=title_key(row['title'])
        need(key and counts[key]==1 and ('label' not in row or title_key(row['label'])==key),
             '목차 슬롯의 제목과 고유 장 목적지가 일치하지 않습니다.')
    return anchors,rows


def xml_evidence(path):
    with zipfile.ZipFile(path) as z:
        sections=read_sections(z)
        manifest=etree.fromstring(z.read('Contents/content.hpf'))
        items={el.get('id'):el.get('href') for el in manifest.iter() if el.get('id') and el.get('href')}
        names=[items.get(el.get('idref')) for el in manifest.iter() if el.get('idref')]
        ordered=[sections[name] for name in names if name in sections]
    groups=[]
    for sec in ordered:
        paragraphs=[]
        for p in sec.findall(HP+'p'):
            pieces=[]
            for t in p.iter(HP+'t'):
                if any(a.tag in (HP+'header',HP+'footer',HP+'footNote',HP+'endNote') for a in t.iterancestors()):
                    continue
                pieces.extend(k for k in (title_key(v) for v in [t.text or '',*(c.tail or '' for c in t)]) if k)
            paragraphs.append(pieces)
        groups.append(paragraphs)
    return groups


def occurrences(paragraphs,key):
    hits=0
    for pieces in paragraphs:
        for start,part in enumerate(pieces):
            if not key.startswith(part):
                continue
            joined=part
            for i in range(start+1,len(pieces)):
                if len(joined)>=len(key):
                    break
                joined+=pieces[i]
            if joined==key:
                hits+=1
    return hits


def write_outline(target,content,original_dir):
    # Relative image inputs remain bound to the original outline folder.
    def relative_image(value):
        if isinstance(value,dict):
            return (isinstance(value.get('file'),str) and not Path(value['file']).is_absolute()) or any(relative_image(v) for v in value.values())
        return isinstance(value,list) and any(relative_image(v) for v in value)
    target=Path(target).resolve()
    need(not target.exists() and target.suffix.lower()=='.json','기존 파일을 덮지 않는 새 JSON 경로가 필요합니다.')
    need(not relative_image(content) or target.parent==Path(original_dir).resolve(),'상대 그림 경로를 유지하도록 원래 개요와 같은 폴더에 저장하세요.')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.section-toc-') as tmp:
        source=Path(tmp)/'corrected.json'
        source.write_text(json.dumps(content,ensure_ascii=False,indent=2),encoding='utf-8')
        if os.name=='nt':
            os.rename(source,target)
        else:
            os.link(source,target)


def check(model,outline,saved,pdf,output=None,outline_dir='.'):
    _,rows=bindings(model,outline['sections'])
    groups=xml_evidence(saved)
    dedicated=[]
    if len(groups)==len(outline['sections']):
        for i,section in enumerate(outline['sections']):
            local_rows=[r for r in rows if r['section']==i]
            if len(local_rows)<2:
                continue
            nodes=section['nodes']
            dividers=[]
            if len(nodes)==1 and model['parts'][nodes[0]['part']]['kind']=='frame':
                node=nodes[0]
                spans=[r['slots'] for r in node['tocRows']]
                texts=node['texts']
                if spans!=sorted(spans) or any(title_key(v) for v in texts[spans[-1][-1]+1:]):
                    continue
                label=title_key(''.join(texts[:spans[0][0]]))
                for j,(prev,after) in enumerate(zip(spans,spans[1:]),1):
                    divider=title_key(''.join(texts[prev[-1]+1:after[0]]))
                    if divider:
                        dividers.append((j,divider))
                if any(occurrences(groups[i],v)!=1 for _,v in dividers):
                    continue
            elif [model['parts'][n['part']]['kind'] for n in nodes]==['text']+['toc']*len(local_rows):
                label=title_key(nodes[0]['text'])
            else:
                continue
            signature=[(title_key(r['title']),r['listed']) for r in local_rows]
            if label and occurrences(groups[i],label)==1 and all(occurrences(groups[i],k+str(v))==1 for k,v in signature):
                dedicated.append((label,signature,dividers))
    printed=toc_links(pdf,saved,declared_titles=[r['title'] for r in rows if 'slot' in r],declared_groups=dedicated)
    corrected=deepcopy(outline)
    findings=[]
    changed=0
    for row in rows:
        key=title_key(row['title'])
        result=dict(target=row['target'],title=row['title'],listed=row['listed'],status='REVIEW')
        choices=[p for p in printed if title_key(p['title'])==key]
        if len(choices)!=1 or choices[0]['listed']!=row['listed']:
            result['reason']='실제 목차 행·현재 번호를 한 곳으로 확정할 수 없습니다.'
        elif len(groups)!=len(outline['sections']) or occurrences(groups[row['section']],key+str(row['listed']))!=1:
            result['reason']='저장된 HWPX의 해당 구역에서 같은 목차 행을 한 곳으로 확정할 수 없습니다.'
        else:
            entry=choices[0]
            result.update(printed=entry['printed'],physicalPages=entry['physicalPages'],tocPage=entry['tocPage'])
            if entry['status']=='MATCH':
                result['status']='VERIFIED'
            elif entry['status']=='MISMATCH' and entry['sameNumbering']:
                node=corrected['sections'][row['section']]['nodes'][row['node']]
                if 'slot' in row:
                    old=node['texts'][row['slot']]
                    node['texts'][row['slot']]=old[:row['start']]+str(entry['printed'])+old[row['end']:]
                else:
                    node['page']=entry['printed']
                changed+=1
                result['status']='REPRINT_REQUIRED'
            else:
                result['reason']='고유 장 제목·인쇄 번호·같은 번호 체계를 확정할 수 없습니다.'
        findings.append(result)
    modeled={title_key(r['title']) for r in rows}
    unmatched=[e['title'] for e in printed if title_key(e['title']) not in modeled]
    review=not rows or unmatched or any(f['status']=='REVIEW' for f in findings)
    status='REVIEW' if review else 'REPRINT_REQUIRED' if changed else 'VERIFIED'
    result=dict(status=status,rows=findings,unboundPrintedRows=unmatched,corrections=changed,modelRows=len(rows))
    if changed and output is not None:
        write_outline(output,corrected,outline_dir)
        result['outputOutline']=str(Path(output).resolve())
    return result
