"""Read-only evidence inventory. A candidate boundary never authorizes deletion."""
import json, re, subprocess, zipfile, tempfile
from hashlib import sha256
from pathlib import Path
from lxml import etree as ET

def digest(p):
    h=sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

from crb_intent import route
from crb_segments import WRAPPED,split_columns

def numbering(z):
    if 'word/numbering.xml' not in z.namelist():return {}
    root=xml(z.read('word/numbering.xml'))
    def attr(el,name):return next((v for k,v in el.attrib.items() if k.endswith('}'+name)),'') if el is not None else ''
    formats={attr(n,'abstractNumId'):{attr(t,'ilvl'):attr(t.find('{*}numFmt'),'val')
             for t in n.findall('{*}lvl')} for n in root.findall('{*}abstractNum')}
    return {attr(e,'numId'):formats.get(attr(e.find('{*}abstractNumId'),'val'),{}) for e in root.findall('{*}num')}

def location(p):
    cells=[]
    for e in p.iterancestors():
        if ET.QName(e).localname!='tc':continue
        row=e.getparent()
        cells.append([row.getparent().findall('{*}tr').index(row)+1,row.findall('{*}tc').index(e)+1])
    return cells[::-1]

def xml(data):
    if re.search(br'<!\s*(?:DOCTYPE|ENTITY)', data, re.I):
        raise ValueError('不支持带外部声明的 XML')
    return ET.fromstring(data,ET.XMLParser(resolve_entities=False,no_network=True))

def reading(node):
    """Keep fraction boundaries and exponents visible. The full XML remains authoritative."""
    tag=ET.QName(node).localname
    if tag=='t':return node.text or ''
    if tag in ('br','cr'):return '\n'
    if tag=='tab':return '\t'
    if tag=='object':return '【嵌入对象待核】'
    if tag in ('pict','drawing'):return ''
    def child(key):
        e=node.find('{*}'+key)
        return reading(e) if e is not None else ''
    if tag=='f':return '('+child('num')+')/('+child('den')+')'
    if tag in ('sSup','sSub','sSubSup'):
        return child('e')+('_{'+child('sub')+'}' if child('sub') else '')+('^{'+child('sup')+'}' if child('sup') else '')
    if tag=='rad':return ('√' if not child('deg') else 'root['+child('deg')+']')+'('+child('e')+')'
    if tag=='nary':
        symbol=node.find('{*}naryPr/{*}chr')
        sign=next(iter(symbol.attrib.values()),'?') if symbol is not None else '?'
        return sign+'_{'+child('sub')+'}^{'+child('sup')+'}('+child('e')+')'
    if tag=='r':
        role=node.find('{*}rPr/{*}vertAlign')
        value=''.join(reading(e) for e in node if isinstance(e.tag,str))
        if role is not None:
            marker={'superscript':'^','subscript':'_'}.get(next(iter(role.attrib.values()),''))
            if marker:return marker+'{'+value+'}'
        return value
    if tag=='d':return '('+child('e')+')'
    if tag=='m':return '['+'; '.join(','.join(reading(c) for c in row.findall('{*}e')) for row in node.findall('{*}mr'))+']'
    return ''.join(reading(e) for e in node if isinstance(e.tag,str))

def recognize(path,row):
    try:
        proc=subprocess.run(['swift',str(Path(__file__).with_name('read_image.swift')),str(path.resolve())],
                            capture_output=True,timeout=90,text=True)
        if proc.returncode:raise ValueError(proc.stderr[-200:])
        row['boxes']=json.loads(proc.stdout)
        row['text']='\n'.join(b['text'] for b in row['boxes'])
        if not row['text'].strip():row['ocr_error']='没有可辨文字，保留原件'
    except (OSError,ValueError,subprocess.TimeoutExpired) as e:row['ocr_error']=str(e)

def units(path, ocr=False):
    ext=path.suffix.lower()
    if ext in ('.docx','.pptx'):
        with zipfile.ZipFile(path) as z:
            if len(z.namelist())!=len(set(z.namelist())):raise ValueError('压缩包中存在重复部件')
            if sum(x.file_size for x in z.infolist())>256*1024**2:
                raise ValueError('大包需分段核对')
            parts=['word/document.xml'] if ext=='.docx' else sorted(
                [n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+.xml',n)],
                key=lambda x:int(re.search(r'\d+',x)[0]))
            nums=numbering(z)
            indices={}
            styles={}
            if 'word/styles.xml' in z.namelist():
                styles={n.get('{'+n.nsmap['w']+'}styleId'):n.find('{*}pPr/{*}numPr') for n in xml(z.read('word/styles.xml')).findall('{*}style') if 'w' in n.nsmap}
            if ext=='.pptx' and 'ppt/presentation.xml' in z.namelist():
                rels=xml(z.read('ppt/_rels/presentation.xml.rels'))
                refs={r.get('Id'):'ppt/'+r.get('Target','') for r in rels if r.get('TargetMode')!='External'}
                slides=xml(z.read('ppt/presentation.xml')).findall('.//{*}sldIdLst/{*}sldId')
                order=[refs.get(v) for s in slides for k,v in s.attrib.items() if k.endswith('}id')]
                if set(order)==set(parts):parts=order
            for seq,part in enumerate(parts,1):
                doc=xml(z.read(part))
                rel=Path(part).parent/'_rels'/(Path(part).name+'.rels')
                refs={e.get('Id'):e.get('Target') for e in xml(z.read(str(rel))) if e.get('TargetMode')!='External'} if str(rel) in z.namelist() else {}
                timeline=[dict(e.attrib) for e in doc.findall('.//{*}timing//{*}spTgt')]
                for i,p in enumerate(doc.iter('{*}p'),1):
                    text=''.join(e.text or '' for e in p.iter('{*}t')).strip()
                    fig=[refs.get(v,'待核') for e in p.iter() if ET.QName(e).localname in ['blip','imagedata'] for k,v in e.attrib.items() if k.endswith(('}embed','}id'))]
                    math=[ET.tostring(e,encoding='unicode') for e in p.iter('{*}oMath')]
                    objects=list(p.iter('{*}object'))
                    n=p.find('{*}pPr/{*}numPr')
                    fmt=num=depth=ordinal=None
                    sty=p.find('{*}pPr/{*}pStyle')
                    if n is None and sty is not None:n=styles.get(next(iter(sty.attrib.values()),''))
                    shape=next((t.find('.//{*}cNvPr') for t in p.iterancestors() if ET.QName(t).localname=='sp'),None)
                    if n is not None:
                        key=n.find('{*}numId');level=n.find('{*}ilvl')
                        num=next(iter(key.attrib.values()),'') if key is not None else ''
                        depth=next(iter(level.attrib.values()),'0') if level is not None else '0'
                        fmt=nums.get(num,{}).get(depth)
                        indices[num,depth]=ordinal=indices.get((num,depth),0)+1
                    if text or fig or math or objects:
                        yield dict(loc=f'{part}#p{i}',text=text,reading=reading(p).strip(),images=fig,math=math,
                                   table=bool(location(p)),cells=location(p),number_format=fmt,
                                   list_number=ordinal,list_level=depth,list_key=num,shape=shape.get('id') if shape is not None else None,
                                   timing=timeline if timeline else None,
                                   slide=seq if ext=='.pptx' else None,objects=len(objects),
                                   review=bool(fig or math or objects or timeline))
                if ext=='.pptx':
                    for n,pic in enumerate(doc.iter('{*}pic'),1):
                        images=[refs.get(v,'待核') for e in pic.iter('{*}blip') for k,v in e.attrib.items() if k.endswith('}embed')]
                        yield dict(loc=f'{part}#pic{n}',text='',images=images,slide=seq,review=True)
                if ext=='.pptx':
                    import posixpath
                    for target in refs.values():
                        if 'notesSlides/' not in target:continue
                        note=posixpath.normpath(posixpath.join(str(Path(part).parent),target))
                        if note in z.namelist():
                            yield dict(loc=note+'#notes',text='',annotations=[reading(t) for t in xml(z.read(note)).iter('{*}p')],slide=seq,review=True)
            if ext=='.docx' and 'word/comments.xml' in z.namelist():
                for i,com in enumerate(xml(z.read('word/comments.xml')).iter('{*}comment'),1):
                    yield dict(loc=f'word/comments.xml#c{i}',text='',annotations=[reading(com)],review=True)
    elif ext=='.pdf':
        import pdfplumber
        with pdfplumber.open(path) as doc:
            for i,p in enumerate(doc.pages,1):
                text=p.extract_text() or ''
                annotations=[{k:str(a.get(k,'')) for k in ('x0','x1','top','bottom','contents')} for a in p.annots]
                row=dict(loc=f'page:{i}',page=i,text=text,images=len(p.images),annotations=annotations,
                         review=not text.strip() or bool(p.images or p.curves or p.lines or annotations))
                cols=split_columns(p) if text.strip() else []
                if cols:
                    for col in cols:
                        yield dict(row,**col,loc=f"page:{i}#col{col['column']}",review=True)
                    p.close();continue
                if ocr and (not text.strip() or (p.images and len(text.strip())<30)):
                    # Keep any existing page label. OCR never authorizes an answer or overrides the source.
                    row.update(text_layer=text,review=True)
                    with tempfile.TemporaryDirectory() as tmp:
                        image=Path(tmp)/'page.png'
                        p.to_image(resolution=190).original.save(image)
                        recognize(image,row)
                        if not row['text'].strip():row['text']=text
                yield row
                p.close()
    elif ext in ('.txt','.md','.tsv','.csv'):
        for i,line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(),1):
            if line.strip():yield dict(loc=f'L{i}',text=line.strip())
    elif ext in ('.jpg','.jpeg','.png','.heic','.tif','.tiff','.webp','.heif'):
        row=dict(loc='image:1',text='',review=True)
        if ocr:recognize(path,row)
        yield row
    else:
        raise ValueError('旧格式或未知格式，保留原件并在获准副本上转为可读格式')

def inventory(path,ocr=False):
    if path.is_symlink() or not path.is_file():raise ValueError('输入须为普通文件')
    before=digest(path)
    rows=list(units(path,ocr))
    if digest(path)!=before:raise ValueError('读取时来源已变化')
    hints=[]
    kind=None
    for row in rows:
        for j,line in enumerate(row['text'].splitlines(),1):
            m=re.match(r'^(?:[一二三四五六七八九十]+[、. ])?(填空|选择|单项选择|判断|简答|程序设计|计算|名词解释|综合应用|作图)题',line.strip())
            if m:kind=m[1].replace('单项选择','选择')
            elif not WRAPPED.match(line.strip()) and re.match(r'^\s*(?:第\s*)?\d{1,3}(?:[、．)]|\.(?!\d)|题|\s{1,})',line):
                hints.append(dict(loc=row['loc'],line=j,kind=kind,text=line))
    return dict(name=path.name,sha256=before,units=rows,boundary_hints=hints,review_required=True)

def norm(s):
    return re.sub(r'\s+','',s).replace('−','-')

def compare(left,right):
    from crb_delta import compare as identify
    return identify(left,right)
