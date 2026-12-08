"""Compare the accessible descriptions and ordered image pixels across a native HWPX save."""
from pathlib import Path
import zipfile

from lxml import etree
import pymupdf

from assembly_toc import read_sections
from selected_assembly import HP, need


def caption(node):
    el=node.find(HP+'shapeComment')
    if el is None:
        return ''
    need(not len(el),'복합 설명은 자동 대조할 수 없습니다.')
    return (el.text or '').replace('\r\n','\n')


def group_note(descriptions):
    return '\n'.join(f'그림 {i}. {text}' for i,text in enumerate(descriptions,1))


def pictures(path):
    entries=[]
    with zipfile.ZipFile(path) as package:
        manifest=etree.fromstring(package.read('Contents/content.hpf'))
        items={e.get('id'):e.get('href') for e in manifest.iter() if e.get('id') and e.get('href')}
        sections=read_sections(package)
        order=[items.get(e.get('idref')) for e in manifest.iter() if e.get('idref')]
        names=[name for name in order if name in sections]
        need(len(names)==len(set(names))==len(sections),'저장된 구역 순서가 모호합니다.')
        digests={}
        surfaces=[]
        for section,name in enumerate(names):
            root=sections[name]
            surfaces.append((section,root,('body',)))
            for ordinal,ref in enumerate(root.iter(HP+'masterPage')):
                uri=items.get(ref.get('idRef'))
                need(uri in package.namelist(),'바탕쪽 참조가 끊어졌습니다.')
                master=etree.fromstring(package.read(uri))
                numbers=tuple((x.get('numType'),tuple(tuple(sorted(c.attrib.items())) for c in x)) for x in master.iter(HP+'autoNum'))
                contents=tuple(t.text for t in master.iter(HP+'t') if t.text)
                surfaces.append((section,master,('master',ordinal,master.get('type'),numbers,contents)))
        for section,root,scope in surfaces:
            groups=list(root.iter(HP+'container'))
            for pic in root.iter(HP+'pic'):
                parents=list(pic.iterancestors(HP+'container'))
                refs=[el.get('binaryItemIDRef') for el in pic.iter() if el.get('binaryItemIDRef')]
                need(len(refs)==1 and refs[0] in items,'그림의 바이너리 연결이 모호합니다.')
                item=items[refs[0]]
                if item not in digests:
                    pix=pymupdf.Pixmap(package.read(item))
                    digests[item]=(pix.width,pix.height,pix.n,pix.digest)
                entries.append((section,tuple(groups.index(g) for g in reversed(parents)),(scope,digests[item]),
                                caption(pic),caption(parents[-1]) if parents else ''))
    return entries


def check(expected,saved,require_individual=False):
    try:
        need(Path(expected).resolve()!=Path(saved).resolve(),'조립본과 별도의 한글 재저장본을 지정하세요.')
        before,after=pictures(expected),pictures(saved)
        need(before and len(before)==len(after),'그림 개수가 다르거나 대조할 그림이 없습니다.')
        group_text={}
        for sec,groups,pixels,text,_ in before:
            need(bool(text.strip()),'조립본에 비어 있는 그림 설명이 있습니다.')
            if groups:
                group_text.setdefault((sec,pixels[0],groups[0]),[]).append(text)
        rows=[]
        for index,(old,new) in enumerate(zip(before,after),1):
            sec,groups,pixels,text,group=old
            present=''
            if old[:3]==new[:3] and new[4]==group:
                if new[3]==text:
                    present='PICTURE'
                elif not new[3] and groups:
                    note=group_note(group_text[sec,pixels[0],groups[0]])
                    if group==note or group.endswith('\n'+note):
                        present='GROUP'
            rows.append(dict(picture=index,section=sec+1,storedAt=present or 'MISSING_OR_CHANGED'))
        ok=all(row['storedAt'] in (('PICTURE',) if require_individual else ('PICTURE','GROUP')) for row in rows)
        status=('VERIFIED_GROUP_DESCRIPTION' if any(r['storedAt']=='GROUP' for r in rows) else 'VERIFIED') if ok else 'REVIEW'
        return dict(status=status,pictures=rows)
    except (ValueError,KeyError,OSError,RuntimeError,zipfile.BadZipFile,etree.XMLSyntaxError) as exc:
        return dict(status='REVIEW',reason=str(exc))
