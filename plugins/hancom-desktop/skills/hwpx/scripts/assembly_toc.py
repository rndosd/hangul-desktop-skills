"""Verify printed contents entries and correct only an unambiguous static HWPX number."""
from collections import Counter
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
import os
import re
import hashlib
import shutil
import tempfile
import unicodedata
import zipfile

from lxml import etree
import pymupdf

HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
LEADER = re.compile(r'(.+?)[.·․…⋯]{2,}\s*([0-9]+)\s*$')
OTHER_LEADER = re.compile(r'(.+?)[.·․…⋯]{2,}\s*([^\s.·․…⋯]{1,32})\s*$')
SHORT_LEADER = re.compile(r'(.+?)[.·․…⋯]\s*([0-9]+)\s*$')
GLYPH_LEADER = re.compile(r'(.+?)([.·․…⋯]+)\s*([0-9]+)\s*$')
FOLIO = re.compile(r'([-–]?)([0-9]+)([-–]?)')
TOC_TITLES = {'목차', '차례', '순서', 'contents', 'tableofcontents'}
CONTINUED_TITLES = {name+'계속' for name in ('목차','차례','순서')} | {'contentscontinued','tableofcontentscontinued'}


def title_key(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())


def toc_links(path, hwpx=None, declared_titles=(), declared_groups=()):
    """One exact, standalone destination line. The text in an overview paragraph is insufficient."""
    entries, footer, headings = [], [], {}
    previous_group = None
    tab_rows = None
    declared={title_key(t) for t in declared_titles}
    group_labels={g[0] for g in declared_groups}
    with pymupdf.open(path) as document:
        for number, page in enumerate(document, 1):
            rows = []
            for word in sorted(page.get_text('words'), key=lambda w: ((w[1]+w[3])/2, w[0])):
                y = (word[1]+word[3])/2
                if not rows or abs(y - rows[-1][0]) > 3:
                    rows.append((y, []))
                rows[-1][1].append(word)
            folios, page_entries, labels, bound_labels, plain_lines = [], [], [], [], []
            for y, words in rows:
                words.sort(key=lambda w: w[0])
                line = ''.join(w[4] for w in words)
                match = LEADER.fullmatch(line) or OTHER_LEADER.fullmatch(line)
                if (not match and declared and len(words)>1 and re.fullmatch(r'[1-9][0-9]{0,4}',words[-1][4]) and
                    words[-1][0]-words[-2][2]>=6):
                    # An explicitly modeled, separate printed page-number cell. The TOC-page,
                    # unique destination, printed-folio and same-numbering checks below still apply.
                    label=''.join(w[4] for w in words[:-1])
                    if title_key(label) in declared:
                        match=LEADER.fullmatch(label+'··'+words[-1][4])
                if not match and hwpx is not None:
                    short = SHORT_LEADER.fullmatch(line)
                    if short:
                        if tab_rows is None:
                            with zipfile.ZipFile(hwpx) as z:
                                tab_rows = xml_slots(read_sections(z))
                        choices = tab_rows.get(title_key(short[1]),[])
                        if len(choices)==1 and choices[0][-1]==int(short[2]) and leader_tab(choices[0]):
                            match = short
                if match and title_key(match[1]):
                    # Derive the rectangle of the digits even if their PDF word includes the leader.
                    last = pymupdf.Rect(words[-1][:4])
                    arabic = match.re in (LEADER,SHORT_LEADER)
                    digits = [r for r in page.search_for(match[2], clip=last + (-2,-2,2,2))
                              if abs(r.x1-last.x1) < 2] if arabic else []
                    page_entries.append((y,dict(tocPage=number, title=match[1], listed=int(match[2]) if arabic else match[2],
                                                **({'shortLeader':True} if match.re is SHORT_LEADER else {}),
                                                digitBox=list(digits[0]) if len(digits)==1 else None)))
                    continue
                folio = FOLIO.fullmatch(line)
                if y > page.rect.height*.87 and folio and folio[1] == folio[3]:
                    folios.append((int(folio[2]), folio[1]))
                elif y < page.rect.height*.87:
                    plain_lines.append((y,title_key(line)))
                    headings.setdefault(title_key(line), []).append((number, y/page.rect.height))
                    if y <= page.rect.height*.40 and title_key(line) in TOC_TITLES | CONTINUED_TITLES:
                        labels.append((y,title_key(line)))
                    if y<=page.rect.height*.40 and title_key(line) in group_labels:
                        bound_labels.append((y,title_key(line)))
            group = None
            if page_entries and not bound_labels and len(labels)==1 and labels[0][0]<page_entries[0][0]:
                group = previous_group if labels[0][1] in CONTINUED_TITLES else number
            elif page_entries and len(bound_labels)==1 and bound_labels[0][0]<page_entries[0][0]:
                signature=[(title_key(e['title']),e['listed']) for _,e in page_entries]
                for g in declared_groups:
                    if g[0]!=bound_labels[0][1] or g[1]!=signature:
                        continue
                    dividers=g[2] if len(g)>2 else []
                    if all(0<i<len(page_entries) and sum(k==v for _,k in plain_lines)==1
                           and any(k==v and page_entries[i-1][0]<y<page_entries[i][0] for y,k in plain_lines)
                           for i,v in dividers):
                        group=number
            if group is not None:
                entries.extend(dict(e,tocGroup=group) for _,e in page_entries)
            previous_group = group
            footer.append(folios[0] if len(folios)==1 else None)
    multiplicity = Counter(title_key(e['title']) for e in entries)
    for e in entries:
        key = title_key(e['title'])
        hits = [(n,y) for n,y in headings.get(key,[]) if n>e['tocPage']]
        # Multiple occurrences, including another occurrence lower down, require a human decision.
        number = (hits[0][0] if type(e['listed']) is int and len(key)>=4 and len(hits)==1
                  and hits[0][1] <= .40 and multiplicity[key]==1 else None)
        folio = footer[number-1] if number else None
        e.update(physicalPages=[n for n,_ in hits], printed=folio[0] if folio else None,
                 status='UNKNOWN' if folio is None else 'MATCH' if e['listed']==folio[0] else 'MISMATCH')
    anchors = [e for e in entries if e['status']=='MATCH']
    for e in entries:
        e['sameNumbering'] = False
        if e['status'] != 'MISMATCH' or not e['digitBox']:
            continue
        target = e['physicalPages'][0]
        for other in anchors:
            anchor = other['physicalPages'][0]
            if (other['tocGroup']!=e['tocGroup'] or anchor == target
                    or anchor - other['printed'] != target - e['printed']):
                continue
            lo, hi = sorted((anchor,target))
            if all(footer[n-1] == (e['printed'] + n-target, footer[target-1][1]) for n in range(lo,hi+1)):
                e['sameNumbering'] = True
                break
    return entries


def xml_slots(sections):
    """Locate the complete row title, leader and literal suffix. Keep native run/inline boundaries."""
    found = {}
    for name, root in sections.items():
        protected, depth = set(), 0
        for el in root.iter():
            if el.tag==HP+'fieldBegin':
                depth+=1
            elif el.tag==HP+'fieldEnd':
                depth=max(0,depth-1)
            elif depth and el.tag==HP+'t':
                owner=next(el.iterancestors(HP+'p'),None)
                if owner is not None:
                    protected.add(owner)
        for paragraph in root.iter(HP+'p'):
            if paragraph in protected:
                continue
            if any(c.tag not in (HP+'run', HP+'linesegarray') for c in paragraph):
                continue
            forbidden = (HP+'header', HP+'footer', HP+'footNote', HP+'endNote')
            if any(a.tag in forbidden for a in paragraph.iterancestors()):
                continue
            runs = paragraph.findall(HP+'run')
            if any(c.tag != HP+'t' for run in runs for c in run):
                continue
            fragments = []
            for run in runs:
                for text in run:
                    fragments.append((text, 'text', text.text or ''))
                    for inline in text:
                        # A real leader tab is rendered as dots; an ordinary tab cannot identify a TOC.
                        leader = inline.tag == HP+'tab' and inline.get('leader','0') != '0'
                        fragments.append((None, None, '··' if leader else '\x00'))
                        fragments.append((inline, 'tail', inline.tail or ''))
            joined = ''.join(v for _,_,v in fragments)
            match = LEADER.fullmatch(joined)
            if not match or '\x00' in joined:
                continue
            start, end = match.span(2)
            pos = 0
            for el, attr, value in fragments:
                if el is not None and pos <= start and end <= pos+len(value):
                    key = title_key(match[1])
                    found.setdefault(key, []).append((name, el, attr, start-pos, end-pos, int(match[2])))
                    break
                pos += len(value)
    return found


def read_sections(package):
    return {n:etree.fromstring(package.read(n)) for n in package.namelist() if re.fullmatch(r'Contents/section\d+\.xml',n)}


def leader_tab(slot):
    paragraph = next(slot[1].iterancestors(HP+'p'),None)
    tabs = paragraph.findall(f'{HP}run/{HP}t/{HP}tab') if paragraph is not None else []
    if len(tabs)!=1 or tabs[0].get('leader','0')=='0':
        return None
    suffix=None
    for text in paragraph.findall(f'{HP}run/{HP}t'):
        if suffix is not None:
            suffix+=text.text or ''
        for inline in text:
            if inline is tabs[0]:
                suffix=inline.tail or ''
            elif suffix is not None:
                return None
    if suffix is not None and re.fullmatch(r'\s*[0-9]+\s*',suffix) and int(suffix)==slot[-1]:
        return tabs[0].get('type'),tabs[0].get('leader')


def patch_copy(source, target, entries):
    """Update the unique literal number. Preserve every unrelated ZIP member byte-for-byte."""
    applied = []
    with zipfile.ZipFile(source) as package:
        sections = read_sections(package)
        slots = xml_slots(sections)
        changed = set()
        for entry in entries:
            if entry['status']!='MISMATCH' or not entry['sameNumbering']:
                continue
            choices = slots.get(title_key(entry['title']),[])
            if len(choices)!=1 or choices[0][-1]!=entry['listed']:
                continue
            name, el, attr, begin, end, _ = choices[0]
            value = getattr(el,attr)
            setattr(el,attr,value[:begin]+str(entry['printed'])+value[end:])
            changed.add(name)
            applied.append(entry)
        if applied:
            with zipfile.ZipFile(target, 'x') as out:
                for item in package.infolist():
                    value = (etree.tostring(sections[item.filename],encoding='UTF-8',xml_declaration=True,standalone=True)
                             if item.filename in changed else package.read(item))
                    out.writestr(item,value)
    return applied


def saved_contents(path):
    """Ordered editable body contents, independent of run splitting and unused style definitions."""
    structural = {
        'p':(), 'tbl':('rowCnt','colCnt'), 'tr':(), 'tc':(), 'cellAddr':('colAddr','rowAddr'),
        'cellSpan':('colSpan','rowSpan'), 'caption':(), 'pic':(), 'ole':(), 'header':(), 'footer':(),
        'footNote':(), 'endNote':(), 'newNum':('num','numType'), 'fieldBegin':('type','name'), 'fieldEnd':(),
    }
    events = []
    def text(value):
        if value:
            if events and events[-1][0]=='text':
                events[-1]=('text',events[-1][1]+value)
            else:
                events.append(('text',value))

    with zipfile.ZipFile(path) as package:
        images = {}
        if 'Contents/content.hpf' in package.namelist():
            manifest=etree.fromstring(package.read('Contents/content.hpf'))
            images={e.get('id'):e.get('href') for e in manifest.iter() if e.get('id') and e.get('href')}
        digests={}
        def collect(el):
            tag=etree.QName(el).localname
            if el.tag==HP+'t':
                text(el.text)
                for inline in el:
                    events.append(('inline',inline.tag))
                    text(inline.tail)
                return
            if el.tag==HP+'shapeComment':
                events.append(('picture description',''.join(el.itertext())))
            if tag in structural and el.tag==HP+tag:
                events.append(('open',tag,tuple(el.get(k) for k in structural[tag])))
            if tag=='parameters':
                events.append(('field parameters',tuple((n.tag,n.get('name'),n.text) for n in el.iter())))
            if el.get('binaryItemIDRef'):
                ref=el.get('binaryItemIDRef')
                image=images.get(ref)
                if ref not in digests:
                    digests[ref]=(hashlib.sha256(package.read(image)).digest()
                                  if image in package.namelist() else ('missing',ref))
                events.append(('binary object',digests[ref]))
            for child in el:
                collect(child)
            if tag in structural and el.tag==HP+tag:
                events.append(('close',tag))
        for name,root in sorted(read_sections(package).items(),key=lambda pair:int(re.search(r'\d+',pair[0]).group())):
            events.append(('section',name))
            collect(root)
    return events


def leader_ink(page, pix, entry):
    """Measure disconnected ink marks strictly between the title's last glyph and the number."""
    import math
    digit=pymupdf.Rect(entry['digitBox'])
    matches=[]
    clip=pymupdf.Rect(page.rect.x0,digit.y0-2,page.rect.x1,digit.y1+2)
    for block in page.get_text('rawdict',clip=clip)['blocks']:
        for line in block.get('lines',[]):
            chars=[c for span in line['spans'] for c in span['chars']]
            match=GLYPH_LEADER.fullmatch(''.join(c['c'] for c in chars))
            if (match and title_key(match[1])==title_key(entry['title']) and int(match[3])==entry['listed']
                    and len(set(match[2]))==1 and line.get('dir')==(1.,0.)):
                matches.append((match,chars))
    if len(matches)!=1 or pix.n!=3:
        return None
    match,chars=matches[0]
    title_end=max(c['bbox'][2] for c in chars[:match.end(1)])
    columns=[]
    samples=pix.samples_mv
    for x in range(max(0,math.ceil(title_end)),min(pix.width,int(digit.x0))):
        ys=[]
        for y in range(max(0,int(digit.y0)),min(pix.height,math.ceil(digit.y1))):
            i=(y*pix.width+x)*3
            if samples[i:i+3]!=b'\xff\xff\xff':
                ys.append(y)
        if ys:
            columns.append((x,min(ys),max(ys)))
    marks=[]
    for x,y0,y1 in columns:
        if marks and marks[-1].x1==x:
            r=marks[-1]
            marks[-1]=pymupdf.IRect(r.x0,min(r.y0,y0),x+1,max(r.y1,y1+1))
        else:
            marks.append(pymupdf.IRect(x,y0,x+1,y1+1))
    if len(marks)!=len(match[2]):
        return None
    return match[1],match[2][0],marks


def shortened_leader(before_page,after_page,left,right,old,new):
    first=leader_ink(before_page,left,old)
    last=leader_ink(after_page,right,new)
    if not first or not last or first[:2]!=last[:2]:
        return []
    old_marks,new_marks=first[2],last[2]
    if len(old_marks)<=len(new_marks) or old_marks[:len(new_marks)]!=new_marks:
        return []
    old_digits,new_digits=pymupdf.Rect(old['digitBox']),pymupdf.Rect(new['digitBox'])
    delta=old_digits.x0-new_digits.x0
    if delta<=0 or abs(old_digits.x1-new_digits.x1)>1:
        return []
    removed=old_marks[len(new_marks):]
    last_kept=new_marks[-1]
    pitch=old_marks[-1].x0-old_marks[-2].x0
    if (pitch<=0 or abs(old_marks[-1].x0-last_kept.x0-delta)>pitch
            or any(abs(r.width-last_kept.width)>1 or abs(r.y0-last_kept.y0)>1
                   or abs(r.y1-last_kept.y1)>1 for r in removed)):
        return []
    return removed


def confirm(edited_hwpx, hwpx, before_pdf, after_pdf, before, after, applied):
    """Verify the saved XML, printed destinations and unchanged pixels outside the edited digits."""
    def row(e):
        return e['tocPage'],title_key(e['title'])
    if saved_contents(edited_hwpx) != saved_contents(hwpx) or [row(e) for e in before] != [row(e) for e in after]:
        return False
    changed = {row(e) for e in applied}
    masks,tab_changes = {},{}
    with zipfile.ZipFile(edited_hwpx) as edited:
        pre_slots=xml_slots(read_sections(edited))
    with zipfile.ZipFile(hwpx) as saved:
        slots = xml_slots(read_sections(saved))
    for old, new in zip(before,after):
        if row(old) not in changed:
            if any(old[k]!=new[k] for k in ('listed','printed','physicalPages','status')):
                return False
            continue
        choices = slots.get(title_key(old['title']),[])
        if (len(choices)!=1 or choices[0][-1]!=old['printed'] or new['status']!='MATCH' or new['listed']!=old['printed']
                or new['physicalPages']!=old['physicalPages'] or not new['digitBox']):
            return False
        a,b=pymupdf.Rect(old['digitBox']),pymupdf.Rect(new['digitBox'])
        if abs(a.y0-b.y0)>1 or abs(a.y1-b.y1)>1 or abs(a.x1-b.x1)>max(a.width,b.width)+1:
            return False
        masks.setdefault(old['tocPage'],[]).extend((r+(-1,-1,1,1)).irect for r in (a,b))
        initial=pre_slots.get(title_key(old['title']),[])
        tab=leader_tab(initial[0]) if len(initial)==1 else None
        same_tab=tab is not None and tab==leader_tab(choices[0])
        if (old.get('shortLeader') or new.get('shortLeader')) and not same_tab:
            return False
        if same_tab and b.width>a.width+1:
            tab_changes.setdefault(old['tocPage'],[]).append((old,new))
    with pymupdf.open(before_pdf) as left, pymupdf.open(after_pdf) as right:
        if len(left)!=len(right):
            return False
        for n,(a,b) in enumerate(zip(left,right),1):
            if a.rect != b.rect:
                return False
            x,y = a.get_pixmap(),b.get_pixmap()
            erased=[r for old,new in tab_changes.get(n,[]) for r in shortened_leader(a,b,x,y,old,new)]
            for box in masks.get(n,[]):
                x.clear_with(255,box)
                y.clear_with(255,box)
            for r in erased:
                # The allowed difference is only the old dot's actual ink disappearing to white.
                if any(y.pixel(col,row)!=(255,255,255) for col in range(r.x0,r.x1) for row in range(r.y0,r.y1)):
                    return False
                x.clear_with(255,r)
            if x.digest != y.digest:
                return False
    return True


def publish_pair(candidates, targets, before_dir):
    """Stage beside each target for same-volume rename. Restore the first if publishing the second fails."""
    targets = tuple(map(Path,targets))
    before_dir.mkdir()
    with ExitStack() as cleanup:
        staged, backups = [], []
        for index,(src,target) in enumerate(zip(candidates,targets)):
            backup = before_dir/f'original-{index}{target.suffix}'
            shutil.copy2(target,backup)
            backups.append(backup)
            with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.'+target.name+'-',delete=False) as temp:
                path=Path(temp.name)
            cleanup.callback(path.unlink,missing_ok=True)
            shutil.copy2(src,path)
            staged.append(path)
        os.replace(staged[0],targets[0])
        try:
            os.replace(staged[1],targets[1])
        except OSError:
            try:
                shutil.copy2(backups[0],staged[0])
                os.replace(staged[0],targets[0])
            except OSError as rollback_error:
                raise RuntimeError(f'출력 쌍을 복구하지 못했습니다. 두 원본의 보관 위치: {before_dir}') from rollback_error
            raise


def correct(output, pdf, run_dir, render, verify_assembly):
    """Return the actual state of the requested output pair. Preserve the first print on any failed check."""
    output,pdf = Path(output),Path(pdf)
    before = toc_links(pdf,output)
    pending = [e for e in before if e['status']!='MATCH']
    result = dict(status='REVIEW' if pending else 'VERIFIED' if before else 'NO_ENTRIES', entries=before, changed=[])
    if not any(e['sameNumbering'] for e in pending):
        return result
    work=Path(run_dir)/'toc-correction'
    work.mkdir()
    source,hwpx,printed = work/'edited.hwpx',work/'saved.hwpx',work/'printed.pdf'
    applied=patch_copy(output,source,before)
    if not applied:
        return result
    try:
        native=render(source,hwpx,printed,work/'native-run')
    except (OSError, ValueError) as err:
        result['reason']=f'목차 교정본을 재출력할 수 없습니다: {err}'
        return result
    result['nativeStatus']=native['status']
    if native.get('receiptPath'):
        result['receiptPath']=native['receiptPath']
    if native['status']!='PASS_NATIVE':
        result['reason']='목차 교정본의 한글 재출력 실패'
        return result
    after=toc_links(printed,hwpx)
    # An explicit formatted paragraph/table cell in the plan may still name the old TOC folio.
    # Project only the proven TOC digits back in an in-memory copy for the original assembly
    # expectations. The actual saved HWPX and PDF must independently contain the new numbers.
    original_numbers=[dict(e,listed=e['printed'],printed=e['listed']) for e in applied]
    comparison=BytesIO()
    restored=patch_copy(hwpx,comparison,original_numbers)
    if (len(restored)!=len(applied) or not verify_assembly(comparison)
            or not confirm(source,hwpx,pdf,printed,before,after,applied)):
        result['reason']='목차 교정본의 본문·쪽·번호 또는 비대상 지면이 달라짐'
        return result
    try:
        publish_pair((hwpx,printed),(output,pdf),work/'before')
    except OSError as err:
        result['reason']=f'교정본 파일 쌍을 반영할 수 없어 기존 출력을 유지했습니다: {err}'
        return result
    result.update(entries=after, changed=[dict(tocPage=e['tocPage'],title=e['title'],old=e['listed'],new=e['printed'])
                                         for e in applied],status='VERIFIED' if all(e['status']=='MATCH' for e in after) else 'REVIEW')
    return result
