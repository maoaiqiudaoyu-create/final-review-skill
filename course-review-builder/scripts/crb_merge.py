"""Versioned CRB DOCX blocks. Retain the current XML and import only named changes."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import re

from docx.oxml.ns import qn
from lxml import etree as ET
from PIL import Image
from crb_bank import KINDS
from crb_wps import precheck
from one_page import require
from patch_docx import MAIN, OFFICE, RELS, TYPES, relationship_target, sha

LINKS = 'word/_rels/document.xml.rels'
TYPES_FILE = '[Content_Types].xml'
BOOKMARK = re.compile('q_[a-f0-9]{32}')
EMBED = qn('r:embed')


def xml_bytes(node):
    return ET.tostring(node, encoding='UTF-8', xml_declaration=True, standalone=True)


def canonical(node):
    return ET.tostring(node, method='c14n', exclusive=True)


def dims(raw, formats=('PNG',)):
    with Image.open(BytesIO(raw)) as im:
        require(im.format in formats and im.n_frames == 1 and im.width * im.height <= 40000000,
                '仅支持单帧静态图，替换图须为正常尺寸 PNG')
        im.verify()
        return im.size


def only(nodes):
    nodes = list(nodes)
    require(len(nodes) == 1, '未能唯一定位对象')
    return nodes[0]


class Package:
    def __init__(self, raw):
        precheck(raw)  # includes all relationships, even with WPS empty ZIP directories
        self.raw = raw
        with ZipFile(BytesIO(raw)) as z:
            self.parts = {k: z.read(k) for k in z.namelist()}
        self.root = ET.fromstring(self.parts[MAIN])
        self.body = only(self.root.findall(qn('w:body')))
        self.paras = self.body.findall(qn('w:p'))
        self.links = ET.fromstring(self.parts[LINKS]) if LINKS in self.parts else None
        self.types = ET.fromstring(self.parts[TYPES_FILE])
        self.title = ''
        if 'docProps/core.xml' in self.parts:
            self.title = ET.fromstring(self.parts['docProps/core.xml']).findtext('{*}title') or ''
        self.original_embeds = {n.get(EMBED) for n in self.root.iter(qn('a:blip'))}
        self.book = {}
        self.offsets = {}
        key = None
        for i, p in enumerate(self.paras, 1):
            marks = [m.get(qn('w:name'), '') for m in p.findall(qn('w:bookmarkStart'))
                     if m.get(qn('w:name'), '').startswith('q_')]
            if marks:
                key = only(marks)
                require(key not in self.book, '题目书签重复')
                self.book[key] = []
            elif (p.find('w:pPr/w:outlineLvl', NS) is not None or
                  p.find('.//w:br[@w:type="column"]', NS) is not None):
                key = None
            if key:
                self.offsets[i] = (key, len(self.book[key]))
                self.book[key].append(p)

    def blob(self, node):
        link = only(el for el in self.links if el.get('Id') == node.get(EMBED))
        require(link.get('Type') == OFFICE + '/image', '图像关系无效')
        return self.parts[relationship_target(MAIN, link.get('Target'), MAIN)]

    def attach(self, node, raw):
        """Allocate a new image relationship. Other uses of a shared picture stay intact."""
        dims(raw)
        require(self.links is not None, '正文缺少关系部件')
        declarations = [n.get('ContentType') for n in self.types if n.get('Extension', '').lower() == 'png']
        if not declarations:
            self.types.insert(0, ET.Element('{%s}Default' % TYPES, Extension='png', ContentType='image/png'))
            self.parts[TYPES_FILE] = xml_bytes(self.types)
        else:
            require(declarations == ['image/png'], 'PNG 声明不唯一')
        idx = 1
        used = {n.get('Id') for n in self.links}
        while 'rId' + str(idx) in used or f'word/media/crb-{idx}.png' in self.parts:
            idx += 1
        ref = f'rId{idx}'
        name = f'media/crb-{idx}.png'
        ET.SubElement(self.links, '{%s}Relationship' % RELS, Id=ref, Type=OFFICE+'/image', Target=name)
        self.parts['word/' + name] = raw
        node.set(EMBED, ref)
        self.parts[LINKS] = xml_bytes(self.links)

    def prune_images(self):
        """Retire detached media only after checking shared body, header and other uses."""
        remaining = {value for n in self.root.iter() for value in n.attrib.values()}
        retired = self.original_embeds - remaining
        if not retired:
            return
        targets = set()
        for ref in retired:
            el = only(n for n in self.links if n.get('Id') == ref)
            require(el.get('Type') == OFFICE + '/image', '失效图片引用')
            targets.add(relationship_target(MAIN, el.get('Target'), MAIN))
            self.links.remove(el)
        self.parts[LINKS] = xml_bytes(self.links)
        for name, data in self.parts.items():
            if name.endswith('.rels'):
                source = '' if name == '_rels/.rels' else name[:-5].replace('/_rels/', '/')
                for el in ET.fromstring(data).findall('{%s}Relationship' % RELS):
                    targets.discard(relationship_target(source, el.get('Target'), name))
        for target in targets:
            require(target.startswith('word/media/'), '异常媒体路径')
            del self.parts[target]
            for el in list(self.types):
                if el.get('PartName') == '/' + target:
                    self.types.remove(el)
                    self.parts[TYPES_FILE] = xml_bytes(self.types)

    def readback(self):
        self.prune_images()
        data = BytesIO()
        with ZipFile(data, 'w', ZIP_DEFLATED) as z:
            for name, raw in self.parts.items():
                z.writestr(ZipInfo(name), xml_bytes(self.root) if name == MAIN else raw,
                           compress_type=ZIP_DEFLATED)
        check = Package(data.getvalue())
        require(canonical(check.root) == canonical(self.root) and
                all(self.parts[k] == content for k, content in check.parts.items() if k != MAIN)
                and self.parts.keys() == check.parts.keys(), '候选回读不一致')
        return check


NS = {k: qn(k+':x')[1:-2] for k in ('w', 'a', 'wp')}


def plain(p):
    return ''.join(x.text or '' for x in p.iter(qn('w:t')))


def describe(block, pkg):
    """Keep all text, math, format, shape size, location and image data in the comparison."""
    result = []
    for paragraph in block:
        p = deepcopy(paragraph)
        for b in p.iter(qn('a:blip')):
            b.set(EMBED, sha(pkg.blob(b)))
        for tag in ('w:bookmarkStart','w:bookmarkEnd','wp:docPr'):
            for n in p.iter(qn(tag)):
                n.set('id' if tag == 'wp:docPr' else qn('w:id'), '0')
        result.append(sha(canonical(p)))
    return result


def shape(block,pkg):
    """Structural sync imports content only. Styles and images are separate authorizations."""
    masked=deepcopy(block)
    for p in masked:
        for t in p.iter(qn('w:t'),qn('m:t')):t.text='.'
    return describe(masked,pkg)


def heading(kind, count, index):
    suffix = '' if kind in ('名词解释', '综合应用') else '题'
    return f'{"一二三四五六七八九"[index]}、{kind}{suffix}（{count} 题）'


def number(kind, n, sheet):
    if not sheet or kind == '判断':
        return f'{n:02}  '
    return f'{n}. ' if kind in ('计算','作图','程序设计','综合应用') else ''


class Frame:
    """Strict v2 structural shape. Legacy paragraphs can still use explicit field patches."""
    def __init__(self, pkg):
        self.pkg = pkg
        self.prefix = []
        self.heads = {}
        self.breaks = {}
        self.ids = {}
        self.labels = {}
        self.sheet = pkg.title.endswith(' · 考前速查')
        require(pkg.title.endswith(' · 复习大纲') or self.sheet, '结构同步限同课程 2.0 已审稿')
        require(pkg.book and len(pkg.body) == len(pkg.paras)+1 and
                pkg.body[-1].tag == qn('w:sectPr') and len(list(pkg.body.iter(qn('w:sectPr')))) == 1,
                '多节、表格或非 2.0 题块需另核')
        kind = split = None
        seen = set()
        for i, p in enumerate(pkg.paras, 1):
            if not self.sheet and i <= 2:
                self.prefix.append(p)
                continue
            if p.find('.//w:br[@w:type="column"]', NS) is not None:
                require(split is None and not plain(p), '分栏点不唯一')
                split = p
            elif p.find('w:pPr/w:outlineLvl', NS) is not None:
                kind = only(k for k in KINDS if re.match(r'^[一二三四五六七八九]、'+k+'题?（', plain(p)))
                require(kind not in self.heads, '重复分组')
                self.heads[kind] = p
                self.ids[kind] = []
            else:
                require(i in pkg.offsets and kind, '存在无法定位的正文')
                key, offset = pkg.offsets[i]
                if offset:
                    continue
                require(BOOKMARK.fullmatch(key), '书签格式不明')
                start = only(p.findall('w:bookmarkStart', NS))
                end = only(p.findall('w:bookmarkEnd', NS))
                ident = start.get(qn('w:id'))
                require(ident.isdecimal() and ident == end.get(qn('w:id')) and int(ident) not in seen,
                        '书签序号冲突')
                seen.add(int(ident))
                if split is not None:
                    self.breaks[key] = split
                    split = None
                items = self.ids[kind]
                items.append(key)
                numeral = number(kind, len(items), self.sheet)
                require(plain(p).startswith(numeral), '显示题号与组内位置冲突')
                self.labels[key] = (kind, numeral)
        require(split is None and list(pkg.book) == list(self.labels), '游离分栏或题块')
        # WPS adds a zero-width navigation bookmark in the first heading on save.
        # Retain it verbatim. Any other non-question marker remains out of scope.
        marks = list(pkg.root.iter(qn('w:bookmarkStart')))
        self.nav = None
        if len(marks) == len(seen)+1:
            nav = only(n for n in marks if n.get(qn('w:name')) == '_GoBack')
            end = nav.getnext()
            ident = nav.get(qn('w:id'))
            require(ident.isdecimal() and int(ident) not in seen and end is not None and
                    end.tag == qn('w:bookmarkEnd') and end.get(qn('w:id')) == ident and
                    nav.getparent() is pkg.paras[0] and nav.getparent() in self.prefix + list(self.heads.values()),
                    '导航书签跨段或位于目标题块')
            seen.add(int(ident))
            self.nav = ident
        require(len(marks) == len(seen) == len(list(pkg.root.iter(qn('w:bookmarkEnd')))),
                '存在其它书签，不能自动调序')
        for i, (k, keys) in enumerate(self.ids.items()):
            require(keys and plain(self.heads[k]) == heading(k, len(keys), i), '题型标题与实际总数不符')
        if not self.sheet:
            summary = '　'.join([f'共 {len(self.labels)} 题']+[f'{k} {len(v)}' for k,v in self.ids.items()])
            require(plain(self.prefix[1]) == summary and plain(self.prefix[0]) == pkg.title.split(' · ')[0]+'复习大纲',
                    '大纲总数或标题与版本不符')


def merge(base, user, donor, allowed):
    """Structural merge. The proposed DOCX is an independently reviewed projection."""
    b, u, d = map(Frame, (base, user, donor))
    require(base.title == user.title == donor.title and b.ids == u.ids and list(base.book) == list(user.book),
            '共同基线、当前稿的题序或版本不一致')
    requested = {}
    for name in allowed:
        key, op = name.split('/')
        require(BOOKMARK.fullmatch(key) and op in ('add','delete','sync','move') and key not in requested,
                '结构同步须逐题授权')
        requested[key] = op
    common = user.book.keys() & donor.book.keys()
    moved={k for k,op in requested.items() if op=='move'}
    stable=common-moved
    require(moved<=common and [k for k in u.ids if k in d.ids]==[k for k in d.ids if k in u.ids] and
            [k for k in user.book if k in stable] == [k for k in donor.book if k in stable] and
            all(u.labels[k][0] == d.labels[k][0] for k in common), '不得移动未授权题目或变更其分组')
    if moved:
        require(set(requested.values())=={'move'} and user.book.keys()==donor.book.keys(),
                '调序须单独执行，禁止隐含增加或删除')
        old_sequence=list(user.book);new_sequence=list(donor.book)
        require(all(old_sequence.index(k)!=new_sequence.index(k) for k in moved),'调序目标未移动')
    require({k for k, op in requested.items() if op == 'add'} == donor.book.keys()-common and
            {k for k, op in requested.items() if op == 'delete'} == user.book.keys()-common,
            '提案存在越界增删')
    for key, op in requested.items():
        if op not in ('add','move'):
            require(key in user.book and describe(user.book[key], user) == describe(base.book[key], base),
                    '目标题块已有人工修改，保留现稿 '+key)
        if op == 'sync':
            require(key in common and shape(user.book[key],user)==shape(donor.book[key],donor),
                    '同步存在图片或格式变化，须逐项授权 '+key)
            require(describe(user.book[key],user) != describe(donor.book[key],donor),
                    '题块内容相同，无需重写 '+key)
    # If the user deletes the first question of a column, keep the break with
    # the next retained question, provided no column is emptied.
    cuts = {}
    sequence = list(user.book)
    for old, paragraph in u.breaks.items():
        # During a move retain the physical column slots rather than donor cuts.
        moved = (list(donor.book)[sequence.index(old)] if 'move' in requested.values() else
                 next((k for k in sequence[sequence.index(old):] if k in common), None))
        require(moved and moved not in cuts and moved != next(iter(donor.book)),
                '整栏被删空，须重新确定分栏')
        cuts[moved] = paragraph
    next_mark = max(int(n.get(qn('w:id'))) for n in user.root.iter(qn('w:bookmarkStart')))
    next_shape = max([0]+[int(n.get('id')) for n in user.root.iter(qn('wp:docPr'))])
    expected = {}
    output = []

    def title(existing, proposed):
        if existing is None:
            return deepcopy(proposed)
        node = deepcopy(existing)
        if plain(node) != plain(proposed):
            only(node.findall('w:r/w:t', NS)).text = plain(proposed)
        return node

    if not u.sheet:
        output += [deepcopy(u.prefix[0]), title(u.prefix[1], d.prefix[1])]
    for kind, keys in d.ids.items():
        for i, key in enumerate(keys):
            if key in cuts:
                output.append(deepcopy(cuts[key]))
            if i == 0:
                output.append(title(u.heads.get(kind), d.heads[kind]))
            numeral = d.labels[key][1]
            if requested.get(key) in ('sync','add'):
                group = deepcopy(donor.book[key])
                next_mark += 1
                for p in group:
                    for n in p.iter(qn('w:bookmarkStart'), qn('w:bookmarkEnd')):
                        n.set(qn('w:id'), str(next_mark))
                    for n in p.iter(qn('wp:docPr')):
                        next_shape += 1
                        n.set('id', str(next_shape))
                    for n in p.iter(qn('a:blip')):
                        user.attach(n, donor.blob(n))
                    for n in p.iter():
                        require(not any(a.startswith('{'+OFFICE+'}') and a != EMBED for a in n.attrib),
                                '新题含未授权外部依赖')
                expected[key] = describe(donor.book[key], donor)
            else:
                group = deepcopy(user.book[key])
                prev = u.labels[key][1]
                if prev != numeral:
                    first = group[0].find('w:r/w:t', NS)
                    require(first is not None and first.text.startswith(prev) and prev, '不能安全重编号')
                    first.text = numeral + first.text[len(prev):]
                expected[key] = describe(group, user)
            output += group
    user.body[:-1] = output
    check = user.readback()
    result = Frame(check)
    require(result.ids == d.ids and result.breaks.keys() == cuts.keys() and result.nav == u.nav and
            all(describe(check.book[k], check) == tokens for k, tokens in expected.items()),
            '读回发现非授权变化')
    return check, {'protected': len(common-requested.keys()), 'actions': requested,
                   'moved_cuts': {a:b for a,b in zip(u.breaks, cuts) if a != b},
                   'renumbered': [k for k in user.book if k in common and u.labels[k] != d.labels[k]],
                   'before': len(u.labels), 'after': len(result.labels)}
