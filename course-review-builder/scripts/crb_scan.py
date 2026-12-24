"""Read-only evidence inventory. A candidate boundary never authorizes deletion."""
import json, re, subprocess, zipfile, tempfile
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from lxml import etree as ET

def digest(p):
    h=sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def route(message, context=False, attachment=False):
    msg = re.sub(r'\s+', '', message)
    if re.search(r'(?:请勿|别|不要|无需|不用|不必|不需要|不能|不允许|不许|不想|不打算|暂缓)(?:再|帮我|开始|去)?(?:整理|制作|生成|出稿|写入|写文件|改动|修改|做成|改第|替换|删除|重排|同步|撤销|执行)',msg):return 'inspect'
    if re.search('只读|只查|只检查|仅检查|仅核|不动文件|不改文件|不要(?:生成|做|写)|先别|禁止|先不|只看|仅查|不要改文件|别改文件|暂不',msg):return 'inspect'
    if re.search('为什么|讲解|讲题|怎么做|怎么写|不会|算一下|解释(?:一下|原因|这道|第)|什么意思|帮我讲|说一下原因|讲一下|如何(?:做|解|求)|怎么(?:算|解|求|推)|请讲',msg) or msg.startswith('解释'):return 'explain'
    if re.search('撤销|回退|同步|恢复版本|恢复上|恢复到',msg):return 'sync'
    if re.search('只改|仅改|只替换|只调整|修改|替换|调整|改成|改一下|改为|补充|新增|补入|补齐|补上|删除|删掉|加进|换样张|重排|保留原|只换|换成|换一张|改第|只动',msg) and not re.search('不(?:要|用)?(?:再)?修改|别修改|无需修改',msg):return 'edit'
    if re.search('别动|不要改|不要动|不修改|无需修改|不用修改|不许改|别生成|不生成|不必生成',msg):return 'inspect'
    creating=bool(re.search('整理|制作|生成|做成|帮我做|按以前|按之前|做一份|做一页',msg))
    if re.search('查漏|核[查对]|检查|查重|有没有|不改|别改|找错|对比|比对|哪些问题|有问题吗|对吗|能否|可以吗',msg) and not creating:return 'inspect'
    if not (context or attachment):return 'clarify'
    if not context and not re.search('做|整理|制作|生成|考试用|照旧|压缩|输出|提取|写一|帮我|转成',msg):return 'clarify'
    if not msg or re.fullmatch(r'(?:这是|这有|給你|给你|发你).{0,18}(?:复习题|题集|题库|资料|课件|答案|[pP][dD][fF])[。！]?',msg):
        return 'pair' if context and attachment else 'clarify'
    if re.search('背诵版|无答案|练习版|专项|(?:导出|交付|另外|附上|生成|给我|要|输出)(?:一份)?PDF',msg,re.I):return 'custom'
    sheet=bool(re.search('一页纸|打印版|缩小版|三栏版',msg))
    outline='大纲' in msg
    if sheet and (not outline or re.search('(?:根据|已有|把|从|用).*大纲.*(?:做|整理|转|压缩|生成)|只.*一页纸',msg)):return 'sheet'
    if outline and not sheet:return 'outline'
    if creating or sheet or re.search('考试用|复习资料|按习惯|照旧',msg):return 'pair'
    return 'clarify'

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
            if sum(x.file_size for x in z.infolist())>256*1024**2:
                raise ValueError('大包需分段核对')
            parts=['word/document.xml'] if ext=='.docx' else sorted(
                [n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+.xml',n)],
                key=lambda x:int(re.search(r'\d+',x)[0]))
            nums=numbering(z)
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
                for i,p in enumerate(doc.iter('{*}p'),1):
                    text=''.join(e.text or '' for e in p.iter('{*}t')).strip()
                    fig=[refs.get(v,'待核') for e in p.iter() if ET.QName(e).localname in ['blip','imagedata'] for k,v in e.attrib.items() if k.endswith(('}embed','}id'))]
                    math=[ET.tostring(e,encoding='unicode') for e in p.iter('{*}oMath')]
                    objects=list(p.iter('{*}object'))
                    n=p.find('{*}pPr/{*}numPr')
                    fmt=None
                    if n is not None:
                        key=n.find('{*}numId');level=n.find('{*}ilvl')
                        num=next(iter(key.attrib.values()),'') if key is not None else ''
                        depth=next(iter(level.attrib.values()),'0') if level is not None else '0'
                        fmt=nums.get(num,{}).get(depth)
                    if text or fig or math or objects:
                        yield dict(loc=f'{part}#p{i}',text=text,reading=reading(p).strip(),images=fig,math=math,
                                   table=bool(location(p)),cells=location(p),number_format=fmt,
                                   slide=seq if ext=='.pptx' else None,objects=len(objects),
                                   review=bool(fig or math or objects))
                if ext=='.pptx':
                    for n,pic in enumerate(doc.iter('{*}pic'),1):
                        images=[refs.get(v,'待核') for e in pic.iter('{*}blip') for k,v in e.attrib.items() if k.endswith('}embed')]
                        yield dict(loc=f'{part}#pic{n}',text='',images=images,slide=seq,review=True)
    elif ext=='.pdf':
        import pdfplumber
        with pdfplumber.open(path) as doc:
            for i,p in enumerate(doc.pages,1):
                text=p.extract_text() or ''
                row=dict(loc=f'page:{i}',text=text,images=len(p.images),review=not text.strip() or bool(p.images))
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
            elif re.match(r'^\s*(?:第\s*)?\d{1,3}(?:[、．)]|\.(?!\d)|题|\s{1,})',line):
                hints.append(dict(loc=row['loc'],line=j,kind=kind,text=line))
    return dict(name=path.name,sha256=before,units=rows,boundary_hints=hints,review_required=True)

def norm(s):
    return re.sub(r'\s+','',s).replace('−','-')

def compare(left,right):
    result=[]
    for b in right:
        y=norm(b['question'])
        pairs=[(SequenceMatcher(None,norm(a['question']),y,autojunk=False).ratio(),a) for a in left]
        def rank(pair):
            score,item=pair
            return score,sum(item.get(k)==b.get(k) for k in ('kind','options','conditions','units','equations','images','subparts'))
        score,a=max(pairs,key=rank,default=(0,{}))
        x=norm(a.get('question',''))
        equal=(x and x==y and all(a.get(k)==b.get(k) for k in ('kind','options','conditions','units','equations','subparts','slot_count','objects'))
               and [f['sha256'] for f in a.get('images',[])]==[f['sha256'] for f in b.get('images',[])])
        category='原题' if equal else ('部分覆盖' if x and x!=y and (x in y or y in x) else ('变式' if score>=.54 else '缺失'))
        result.append(dict(id=b['id'],match=a.get('id'),candidate=category,score=round(score,3),
                           answer_changed=any(a.get(k)!=b.get(k) for k in ('letter','slots','expected','answer')),
                           ambiguous=[row.get('id') for v,row in pairs if v==score and v>0 and row is not a],
                           auto_merge=False))
    return result
