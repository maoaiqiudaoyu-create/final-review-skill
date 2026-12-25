"""Bounded local edits. Dry run by default. Only --apply --out creates a new candidate."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import BadZipFile

from docx.oxml.ns import qn
from lxml import etree as ET
from check_content import InputProblem
from crb_merge import BOOKMARK, NS, Frame, Package, canonical, dims, merge, only, plain
from crb_scan import digest
from crb_text import SUB, SUP
from one_page import create_candidate, require, unique_fields
from patch_docx import MAX_PACKAGE, RUN_PROPS, TARGET_RUN_FLAGS, sha


def unlocked(path):
    """WPS/Word owner files can use the full name or strip the first two characters."""
    name = path.name
    markers = {'.~lock.' + name + '#', '.~lock.' + name}
    markers.update(head + suffix for head in ('.~', '~$') for suffix in (name, name[2:]))
    return not any(path.with_name(m).exists() or path.with_name(m).is_symlink() for m in markers)


def ordinary(path):
    path = path.absolute()
    require('..' not in path.parts and not any(p.is_symlink() for p in (path, *path.parents)),
            '路径包含上跳或符号链接')
    return path


def read(path, ext, expected=None):
    path = ordinary(path)
    require(path.suffix.lower() == ext and path.is_file() and path.stat().st_size <= MAX_PACKAGE,
            '需要普通文件 '+path.name)
    if ext == '.docx' and expected:
        require(unlocked(path), '文档占用，请先保留当前编辑 '+path.name)
    data = path.read_bytes()
    if expected is not None:
        require(sha(data) == expected, '现稿、基线或提案摘要变化 '+path.name)
    return data


def legacy_key(i, p):
    return 'p%d-%s' % (i, sha(canonical(p))[:16])


def inspect(pkg):
    result = []
    for i, p in enumerate(pkg.paras, 1):
        fallback = legacy_key(i,p)
        key, offset = pkg.offsets.get(i, (fallback, 0))
        if not BOOKMARK.fullmatch(key):
            key, offset = fallback, 0
        spacing = p.find('w:pPr/w:spacing', NS)
        result.append(dict(p=i, anchor=key, offset=offset, paragraph_anchor=fallback,
                           line=spacing.get(qn('w:line')) if spacing is not None else None,
                           runs=[{'text': plain(r), 'color': r.find('w:rPr/w:color', NS).get(qn('w:val'))
                                  if r.find('w:rPr/w:color', NS) is not None else None}
                                 for r in p.findall('w:r', NS)],
                           images=[sha(pkg.blob(n)) for n in p.iter(qn('a:blip'))]))
    return {'sha256': sha(pkg.raw), 'title': pkg.title, 'bookmark_count': len(pkg.book), 'paragraphs': result,
            'sections': [dict(cols=n.get(qn('w:num')), gap=n.get(qn('w:space')),
                              widths=[c.get(qn('w:w')) for c in n.findall('w:col', NS)])
                         for n in pkg.body.iter(qn('w:cols'))]}


def answer(pkg, key):
    """An unambiguous, single ordinary answer run, excluding cue and trailing note."""
    block = pkg.book[key]
    if pkg.title.endswith(' · 复习大纲'):
        p = only(x for x in block if plain(x).startswith('参考答案　'))
        runs = p.findall('w:r', NS)
        require(len(runs) == 2 and plain(runs[0]) == '参考答案　', '复杂答案须逐段核对')
        return runs[1]
    require(pkg.title.endswith(' · 考前速查'), '旧版请用完整段落指纹定位')
    runs = block[0].findall('w:r', NS)
    pos = only(i for i, r in enumerate(runs) if plain(r).endswith(('→','：')))
    require(len(runs) == pos+2 or (len(runs)>pos+2 and plain(runs[pos+2]).startswith('　')),
            '多段答案须逐段核对')
    return runs[pos+1]


def guard_answer(pkg, key, new):
    """Catch missing choice letters/text and a missing judgment mark in the answer shortcut."""
    heading = ''
    for p in pkg.paras:
        if p is pkg.book[key][0]:
            break
        if p.find('w:pPr/w:outlineLvl', NS) is not None:
            heading = plain(p)
    require(isinstance(new, str) and not re.search(r'待补|待确认|此处插入|答案省略|TODO',new),
            '不允许用占位内容替换答案')
    if '选择题' in heading:
        sheet = pkg.title.endswith(' · 考前速查')
        match = re.fullmatch(r'(.+)（([A-Z]+)）' if sheet else r'([A-Z]+)　(.+)',new)
        require(match and match[1 if sheet else 2].strip(),'选择答案须保留文字及大写字母')
    elif '判断题' in heading:
        require(new.startswith(('√','×')), '判断答案须保留判断标志')


def extra_answer_checks(pkg,key,new):
    """For a simple outline choice, validate the actual option-letter pairing."""
    if not pkg.title.endswith(' · 复习大纲'):return
    hit=re.fullmatch(r'([A-Z])　(.+)',new)
    if not hit:return
    lines=[]
    for p in pkg.book[key][1:]:
        line=plain(p)
        if line.startswith('参考答案　'):break
        lines.append(line)
    items=re.split(r'(?:^|[　\s]+)([A-Z])[.、．)）]\s*','　'.join(lines))
    values=dict(zip(items[1::2],items[2::2]))
    if values:
        from crb_scan import norm
        require(hit[1] in values and norm(values[hit[1]]).rstrip('。；')==norm(hit[2]).rstrip('。；'),
                '选项字母与该稿选项文字不对应')


def locate(pkg, target):
    items = target.split('/')
    if len(items) == 2 and items[1] == 'answer' and BOOKMARK.fullmatch(items[0]):
        return answer(pkg, items[0]), 'text'
    key, pos, idx, field = items
    require(re.fullmatch('0|[1-9][0-9]*', pos) and re.fullmatch('0|[1-9][0-9]*', idx), '定位数值非法')
    pos, idx = int(pos), int(idx)
    if key == 'section':
        require(pos and not idx and field in ('gap','widths'), '栏设置须点名节号和属性')
        return list(pkg.body.iter(qn('w:sectPr')))[pos-1], field
    if BOOKMARK.fullmatch(key):
        p = pkg.book[key][pos]
    else:
        match = re.fullmatch(r'p([1-9][0-9]*)-[0-9a-f]{16}', key)
        require(not pos and match, '旧稿须钉住段落及指纹')
        i = int(match[1])
        p = pkg.paras[i-1]
        require(legacy_key(i,p) == key, '目标段落已移位或内容变化')
    if field == 'line':
        require(not idx, '行距定位到段')
        return only(p.findall('w:pPr/w:spacing', NS)), field
    require(idx > 0, '文字或图片序号从 1 开始')
    if field == 'image':
        return list(p.iter(qn('a:blip')))[idx-1], field
    require(field in ('text','color'), '不支持的属性')
    return p.findall('w:r', NS)[idx-1], field


def columns(section):
    cols = only(section.findall('w:cols', NS))
    pg = only(section.findall('w:pgSz', NS))
    margins = only(section.findall('w:pgMar', NS))
    gap = int(cols.get(qn('w:space')))
    total = int(pg.get(qn('w:w'))) - sum(int(margins.get(qn('w:'+k),0)) for k in ('left','right','gutter'))
    require(cols.get(qn('w:num')) == '3' and total > 2*gap, '仅支持明确三栏')
    if cols.get(qn('w:equalWidth'), '1') in ('1','true','on'):
        require(not len(cols), '等宽栏包含其它设置')
        return cols, gap, total, 'equal'
    require(len(cols) == 3 and all(n.tag == qn('w:col') for n in cols) and
            all(int(n.get(qn('w:space'), gap)) == gap for n in cols[:2]), '非统一栏距')
    return cols, gap, total, [int(n.get(qn('w:w'))) for n in cols]


def get(pkg, node, field):
    if field == 'image':
        return sha(pkg.blob(node))
    if field in ('gap', 'widths'):
        _, gap, _, widths = columns(node)
        return gap if field == 'gap' else widths
    if field == 'line':
        require(node.get(qn('w:lineRule')) == 'auto', '自动行距未明确，保留原值')
        return int(node.get(qn('w:line')))
    require(all(n.tag in (qn('w:t'),qn('w:rPr')) for n in node)
            and len(node.findall('w:t', NS)) == 1 and len(node.findall('w:rPr', NS)) <= 1,
            '目标须为单个普通文字片段')
    props = node.find('w:rPr', NS)
    if props is not None:
        require(not any(props.find(qn('w:'+flag)) is not None for flag in TARGET_RUN_FLAGS), '隐藏或复杂文字')
    if field == 'text':
        return plain(node)
    colors = node.findall('w:rPr/w:color', NS)
    if not colors:
        return None
    color = only(colors)
    require(set(color.attrib) == {qn('w:val')}, '主题色需核对有效值')
    return color.get(qn('w:val'))


def change(pkg, node, field, new, images):
    if field == 'image':
        before, after = dims(pkg.blob(node), ('PNG','JPEG')), dims(images[new])
        require(before[0]*after[1] == before[1]*after[0], '替换图纵横比不同，不能直接换图')
        pkg.attach(node, images[new])
    elif field in ('gap','widths'):
        cols, gap, total, widths = columns(node)
        if field == 'gap':
            require(widths == 'equal' and type(new) is int and 80 <= new <= 450 and total-2*new >= 3600,
                    '仅支持三等宽栏合理栏距')
            cols.set(qn('w:space'), str(new))
        else:
            require(new == 'equal' or isinstance(new, list) and len(new) == 3 and
                    all(type(n) is int and n >= 1200 for n in new) and sum(new) == total-2*gap,
                    '三栏宽度与版心不符')
            cols[:] = []
            cols.set(qn('w:equalWidth'), '1' if new == 'equal' else '0')
            if new != 'equal':
                for i, value in enumerate(new):
                    c = ET.SubElement(cols, qn('w:col'))
                    c.set(qn('w:w'), str(value))
                    if i < 2:
                        c.set(qn('w:space'), str(gap))
    elif field == 'line':
        p = node.getparent().getparent()
        minimum = 240 if p.find('.//m:oMath', {'m':qn('m:x')[1:-2]}) is not None or p.find('.//w:drawing', NS) is not None else 180
        require(type(new) is int and minimum <= new <= 480, '行距过小或单位不符')
        node.set(qn('w:line'), str(new))
    elif field == 'text':
        leaf = only(node.findall('w:t', NS))
        require(isinstance(new,str) and new.strip() and not re.search(r'[\x00-\x1f�]', new)
                and not any(c in SUB or c in SUP for c in new), '新值须为纯文字，上下标请另定位')
        require(new == new.strip() or leaf.get('{http://www.w3.org/XML/1998/namespace}space') == 'preserve',
                '首尾空格语义会发生变化')
        leaf.text = new
    elif field == 'color':
        require(re.fullmatch('[0-9A-F]{6}', new), '需六位大写 RGB')
        rgb = [int(new[i:i+2],16)/255 for i in (0,2,4)]
        luma = sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                   for v,w in zip(rgb,(.2126,.7152,.0722)))
        require(1.05/(.05+luma) >= 3, '色彩与纸面反差不足')
        props = node.find('w:rPr', NS)
        if props is None:
            props = ET.Element(qn('w:rPr'))
            node.insert(0, props)
        color = props.find('w:color', NS)
        if color is None:
            color = ET.Element(qn('w:color'))
            later = {qn('w:'+p) for p in RUN_PROPS[RUN_PROPS.index('color')+1:]}
            props.insert(next((j for j,n in enumerate(props) if n.tag in later), len(props)), color)
        color.set(qn('w:val'), new)


def check_positions(base, other, target):
    key, *parts = target.split('/')
    if BOOKMARK.fullmatch(key) and len(parts) == 3:
        offset, _, field = parts
        a, b = base.book[key], other.book[key]
        require(len(a) == len(b), '题内段落结构已变，重新核对目标')
        p, q = a[int(offset)], b[int(offset)]
        if field in ('color','text'):
            require(len(p.findall('w:r',NS)) == len(q.findall('w:r',NS)),
                    '文字片段位置已变')
        if field in ('line','color'):
            require(plain(p) == plain(q), '段落文字已有改动，重新冻结定位')


def answer_bridge(base, user, donor, allowed):
    """Only explicit cross-form plain answers. Never replace a full solution by a short one."""
    b, u, d = map(Frame,(base,user,donor))
    require(b.sheet == u.sheet != d.sheet and base.title.rsplit(' · ',1)[0] == donor.title.rsplit(' · ',1)[0],
            '需要同课程的两种成品')
    result = []
    for name in allowed:
        key, kind = name.split('/')
        require(kind == 'bridge' and BOOKMARK.fullmatch(key), '跨稿逐题授权')
        require(b.labels[key][0] == u.labels[key][0] == d.labels[key][0] == '填空',
                '只允许直接同步普通填空答案，其他题按各稿审核后的对应内容同步')
        old = get(base, answer(base,key), 'text')
        new = get(donor, answer(donor,key), 'text')
        require(old and new and len(new) <= 120, '跨稿答案不适合整体复制')
        result.append(dict(target=key+'/answer',old=old,new=new))
    check, report = field_edits(base,user,result,[r['target'] for r in result],{})
    report.update(bridge=allowed, direction='outline_to_sheet' if u.sheet else 'sheet_to_outline')
    return check, report


def field_edits(base, user, plan, allowed, images, donor=None):
    if donor:
        require(base.title == user.title == donor.title and user.title, '跨版式须分别使用审核后的对应投影')
        plan = []
        for name in allowed:
            b, field = locate(base, name)
            check_positions(base,donor,name)
            d, _ = locate(donor, name)
            if field == 'image':
                images[get(donor,d,field)] = donor.blob(d)
            plan.append(dict(target=name, old=get(base,b,field), new=get(donor,d,field)))
    require(isinstance(plan,list) and len(plan) == len(allowed)
            and all(set(op) == {'target','old','new'} for op in plan)
            and {op['target'] for op in plan} == set(allowed), '计划与独立白名单不符')
    changes = []
    original = canonical(user.root)
    undo = {}
    touched = set()
    for op in plan:
        name, old, new = op['target'], op['old'], op['new']
        b, field = locate(base, name)
        check_positions(base,user,name)
        u, _ = locate(user, name)
        key=name.split('/')[0]
        if field=='text' and BOOKMARK.fullmatch(key):
            try:is_answer=u is answer(user,key)
            except ValueError:is_answer=False
            if name.endswith('/answer') or is_answer:
                guard_answer(user,key,new)
                extra_answer_checks(user,key,new)
            elif user.title.endswith(' · 考前速查') and plain(u).endswith(('→','：')):
                require(isinstance(new,str) and new.endswith(plain(u)[-1]),'题眼须保留题答分隔符')
        require((u,field) not in touched, '重复定位同一属性')
        touched.add((u,field))
        require(old == get(base,b,field), '共同基线旧值未命中 '+name)
        current = get(user,u,field)
        require(current in (old, new), '手改冲突 '+name)
        if current == new:
            continue
        root = only(u.findall('w:cols', NS)) if field in ('widths','gap') else u
        # Remember the smallest target subtree so round-trip verification can undo it.
        path = user.root.getroottree().getelementpath(root)
        undo.setdefault(path, deepcopy(root))
        changes.append((name,u,field,new,path))
    require(changes, '目标字段已是请求值，无需新建副本')
    require(set(images) == {op['new'] for op in plan if op['target'].endswith('/image')},
            '替换图片须逐一明确并匹配摘要')
    for _, node, field, value, _ in changes:
        change(user,node,field,value,images)
    check = user.readback()
    restored = deepcopy(check.root)
    for name, node, field, value, path in changes:
        selected = check.root.find(path)
        value_node = selected.getparent() if field in ('gap','widths') else selected
        require(get(check,value_node,field) == value, '局改回读与计划不符')
        if field == 'color' and BOOKMARK.fullmatch(name.split('/')[0]):
            p = value_node.getparent()
            if any(plain(r).endswith(('→','：')) for r in p.findall('w:r',NS)):
                palette = {r.get(qn('w:val')) for r in p.findall('w:r/w:rPr/w:color',NS)}
                require(len(palette) > 1, '题答撞色')
    for path, original_node in undo.items():
        selected = restored.find(path)
        selected.getparent().replace(selected, original_node)
    require(canonical(restored) == original, '局改触及非授权文字或属性')
    names=[name for name,*rest in changes]
    return check, {'changes':names, 'undo_verified': True,
                   'operations':[op for op in plan if op['target'] in names]}


def undo_changes(base,user,donor,allowed,receipt):
    """Revert only fields from the preceding applied operation, keeping subsequent manual edits."""
    require(receipt.get('candidate') and receipt.get('before_sha256')==sha(donor.raw)
            and receipt.get('candidate_sha256')==sha(base.raw) and donor.title==base.title==user.title,
            '撤销须绑定上次实际应用的回执与前后两份原稿')
    require(receipt['target'] in ('patch','sync','undo'),'不允许用局部撤销代替整稿回退')
    structural=receipt.get('actions',{})
    names=({key+'/'+op for key,op in structural.items()} if structural else set(receipt.get('changes',[])))
    wanted=set(allowed)
    require(wanted and wanted<=names,'撤销越过上次变更范围')
    if sha(user.raw)==sha(base.raw) and wanted==names:
        # No intervening work and the user named the complete change set.
        # Replay the original change before admitting a byte-exact shortcut.
        if structural:
            replay,_=merge(Package(donor.raw),Package(donor.raw),base,allowed)
        else:
            images={}
            for key in names:
                if key.endswith('/image'):
                    n,_=locate(donor,key)
                    path=donor.root.getroottree().getelementpath(n)
                    image=base.blob(base.root.find(path))
                    images[sha(image)]=image
            replay,_=field_edits(Package(donor.raw),Package(donor.raw),receipt['operations'],allowed,images)
        require(replay.parts==base.parts,
                '回执与上次变动不符，拒绝撤销')
        return donor,dict(undone=allowed,undo_verified=True)
    if structural:
        reverse={'move':'move','add':'delete','delete':'add','sync':'sync'}
        targets=[k+'/'+reverse[op] for k,op in structural.items() if k+'/'+op in wanted]
        require(not receipt.get('moved_cuts'),'上次曾移动分栏，须单独重新定位')
        check,report=merge(base,user,donor,targets)
    else:
        ops={op['target']:op for op in receipt['operations']}
        plan=[];images={}
        for key in allowed:
            prior=ops[key]
            node,field=locate(donor,key)
            require(get(donor,node,field)==prior['old'],'撤销时原稿旧值未匹配')
            target=key
            if re.fullmatch(r'p[0-9]+-[0-9a-f]{16}',key.split('/')[0]):
                i=int(key.split('-')[0][1:])
                target=legacy_key(i,base.paras[i-1])+'/'+key.split('/',1)[1]
            after,_=locate(base,target)
            require(get(base,after,field)==prior['new'],'撤销时上次新值未匹配')
            if field=='image':images[prior['old']]=donor.blob(node)
            plan.append(dict(target=target,old=prior['new'],new=prior['old']))
        check,report=field_edits(base,user,plan,[op['target'] for op in plan],images)
    report.update(undone=allowed,undo_verified=True)
    return check,report


def compare_pages(user, candidate, directory):
    from crb_render import render, visual
    directory.mkdir()
    cols = user.body.find('w:sectPr/w:cols', NS)
    sheet = cols is not None and cols.get(qn('w:num')) == '3'
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        before, after = (Path(tmp)/(name+'.docx') for name in ('before','after'))
        create_candidate(before,user.raw)
        create_candidate(after,candidate.raw)
        pdf = render([before, after],directory/'pages')
        a, b = (visual(p,pdf[p],sheet) for p in (before,after))
    require(a['source_sha256'] == sha(user.raw) and b['source_sha256'] == sha(candidate.raw),
            '预览与对应版本不一致')
    evidence = dict(before=a,after=b,changes=[key for key in sorted(a['locations'].keys()|b['locations'].keys())
                    if a['locations'].get(key) != b['locations'].get(key)])
    path = directory/'pages.json'
    create_candidate(path,json.dumps(evidence,ensure_ascii=False,indent=2).encode())
    return dict(evidence=str(path),previous=a['pages'],pages=b['pages'],warnings=b['warnings'],
                errors=b['errors'],location_changes=len(evidence['changes']))


def run(args):
    if args.action == 'inspect':
        return inspect(Package(read(args.current,'.docx')))
    require(bool(args.out) == args.apply, '写入须同时传 --apply 和 --out')
    if args.proof:
        path = ordinary(args.proof)
        require(args.apply and not path.exists() and path.parent.is_dir() and 'output' not in path.parts,
                '仅可对已授权候选在全新工作目录复验')
    if args.out:
        ordinary(args.out)
        require(args.out.suffix.lower() == '.docx' and not args.out.exists() and unlocked(args.out)
                and args.out.parent.is_dir() and 'output' not in args.out.absolute().parts,
                '候选须在独立工作区新建，禁止覆盖或直接发布')
    inputs = {}
    def freeze(path, ext, expected=None):
        raw = read(path,ext,expected)
        inputs[path] = sha(raw)
        return raw
    def verify():
        for path, expected in inputs.items():
            require(digest(ordinary(path)) == expected and
                    (path.suffix.lower() != '.docx' or unlocked(path)), '执行期间文件被占用或改变')
    user = Package(freeze(args.current, '.docx', args.sha256))
    original = user.parts.copy()
    report = {}
    if args.action == 'restore':
        require(args.allow == ['restore'], '仅显式授权 restore 可恢复')
        check = Package(freeze(args.donor, '.docx', args.donor_sha256))
        require(check.title == user.title or not check.title or not user.title, '课程或版本不符')
        report['restored'] = args.donor_sha256
    else:
        require(len(set(args.allow)) == len(args.allow) and all(x.strip() for x in args.allow), '白名单重复或为空')
        base = Package(freeze(args.base, '.docx', args.base_sha256))
        require(base.title == user.title, '共同基线与当前稿版本不同')
        if args.action=='undo':
            donor=Package(freeze(args.donor,'.docx',args.donor_sha256))
            receipt=json.loads(freeze(args.receipt,'.json').decode('utf8'),object_pairs_hook=unique_fields)
            check,report=undo_changes(base,user,donor,args.allow,receipt)
        elif args.action == 'patch':
            plan = json.loads(freeze(args.plan,'.json').decode('utf8'), object_pairs_hook=unique_fields)
            require(set(plan) == {'base_sha256','current_sha256','operations'}
                    and plan['base_sha256'] == args.base_sha256 and plan['current_sha256'] == args.sha256,
                    '计划所绑定的现稿或基线已过期')
            images = {sha(raw):raw for raw in (freeze(p,'.png') for p in args.image)}
            check, report = field_edits(base, user, plan['operations'], args.allow, images)
        else:
            donor = Package(freeze(args.donor, '.docx', args.donor_sha256))
            if any(n.endswith(('/add','/delete','/sync','/move')) for n in args.allow):
                check, report = merge(base, user, donor, args.allow)
            elif any(n.endswith('/bridge') for n in args.allow):
                check, report = answer_bridge(base,user,donor,args.allow)
            else:
                check, report = field_edits(base, user, [], args.allow, {}, donor)
    verify()
    require(sha(check.raw) != args.sha256, '无需生成相同副本')
    from crb_delta import word_changes
    before=Package(user.raw)
    if args.action!='restore':
        report['manual']=word_changes(base,before)
        report['base_sha256']=args.base_sha256
    report['delta']=word_changes(before,check)
    report.update(before_sha256=args.sha256,authorized=args.allow,inputs={str(p):v for p,v in inputs.items()}, candidate_sha256=sha(check.raw),
                  changed_parts=sorted(k for k in original.keys()|check.parts.keys() if original.get(k)!=check.parts.get(k)),
                  target=args.action, candidate=None, release_allowed=False, visual_review='required')
    if args.apply:
        require(unlocked(args.out), '候选被占用')
        create_candidate(ordinary(args.out), check.raw)
        require(digest(args.out) == sha(check.raw), '写盘回读异常')
        verify()
        report['candidate'] = str(args.out)
        if args.proof:
            report['proxy'] = compare_pages(user,check,ordinary(args.proof))
            verify()
            require(digest(args.out) == sha(check.raw),'复验期间候选变化')
    return report


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action',required=True)
    for action in ('inspect','patch','sync','undo','restore'):
        cli = sub.add_parser(action)
        cli.add_argument('current',type=Path)
        if action == 'inspect':
            continue
        cli.add_argument('--sha256',required=True)
        cli.add_argument('--allow',action='append',required=True)
        cli.add_argument('--apply',action='store_true')
        cli.add_argument('--out',type=Path)
        cli.add_argument('--proof',type=Path,help='fresh directory for before/after compatibility previews')
        if action in ('patch','sync','undo'):
            cli.add_argument('--base',type=Path,required=True)
            cli.add_argument('--base-sha256',required=True)
        if action=='undo':
            cli.add_argument('--receipt',type=Path,required=True)
        if action == 'patch':
            cli.add_argument('--plan',type=Path,required=True)
            cli.add_argument('--image',type=Path,action='append',default=[])
        else:
            cli.add_argument('--donor',type=Path,required=True)
            cli.add_argument('--donor-sha256',required=True)
    return p.parse_args(argv)


if __name__ == '__main__':
    try:
        print(json.dumps(run(parse()), ensure_ascii=False, indent=2))
    except (InputProblem, ValueError, KeyError, IndexError, TypeError, OSError, subprocess.SubprocessError,
            RuntimeError, BadZipFile, ET.XMLSyntaxError) as exc:
        sys.exit('停止局改 '+str(exc))
