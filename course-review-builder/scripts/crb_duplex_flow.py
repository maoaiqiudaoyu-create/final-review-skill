"""Isolated print derivative. Ordinary sheet and pair receipts remain single-sided."""
import math
from pathlib import Path

from crb_bank import load, fingerprint
from crb_cache import environment
from crb_duplex import Sheet, CUT_TOP
from crb_edit import ordinary, read, unlocked
from crb_flow import put
from crb_release import validate_notes
from crb_render import render
from crb_scan import digest
from crb_transaction import publish
from one_page import create_candidate, require

CHECKS = ('paired_topics','whole_questions_and_images','original_line_breaks',
          'last_lines_and_symbols','gray_and_color','long_edge_clearance')


def register(sub):
    actions = sub.add_parser('duplex',help='从核定一页纸派生三栏双面裁切稿').add_subparsers(
        dest='step',required=True)
    for step in ('inspect','build','verify','review','deliver'):
        cmd = actions.add_parser(step)
        cmd.add_argument('source',type=Path)
        if step=='inspect':
            continue
        cmd.add_argument('work',type=Path)
        if step=='build':
            cmd.add_argument('--plan',type=Path,help='经核实的三组配对 JSON')
            cmd.add_argument('--height',type=float,help='指定裁切高度，单位 mm，不会缩放正文')
        if step=='review':
            cmd.add_argument('--reference',type=Path,required=True,help='原单页 wps.json')
            cmd.add_argument('--proof',type=Path,required=True,help='裁切稿 wps.json')
        if step=='deliver':
            cmd.add_argument('--output',type=Path,required=True)
            cmd.add_argument('--name',required=True)
            cmd.add_argument('--resume',action='store_true')


def snapshot(source):
    source = ordinary(source)
    require(unlocked(source),'原件正在编辑，不能以过期副本制稿')
    return Sheet(read(source,'.docx'))


def build(source,work,plan=None,height=None):
    source,work = ordinary(source),ordinary(work)
    require('output' not in work.parts and not work.exists(),'仅在新工作目录试排')
    s = snapshot(source)
    if plan is None:
        plan = s.propose()
    order = s.order(plan)
    env = environment()
    work.mkdir(mode=0o700)
    put(work/'plan.json',plan)
    put(work/'groups.json',s.inspect()['units'])
    base,probe,card = (work/n for n in ('source.docx','probe.docx','duplex.docx'))
    create_candidate(base,s.raw)
    create_candidate(probe,s.build(plan,None))
    # First measure actual ink in the six slots without cropping anything.
    from crb_duplex_pages import measure
    from pypdfium2 import PdfDocument
    files = render([base,probe],work/'sizing',legacy_heiti=True)
    with PdfDocument(files[base]) as book:
        require(len(book)==1,'兼容渲染原稿非单页，核对字体与版本，禁止截断')
    measured = measure(s,files[probe])
    if height is None:
        deepest = max(f['bottom_mm'] for f in measured)
        height = max(20,10*math.ceil((deepest-CUT_TOP+3.25)/10))
    create_candidate(card,s.build(plan,height))
    stats = s.verify(card.read_bytes(),plan,height)
    require(stats['page_order']==order,'面序变化')
    pdf = render([card],work/'preview',legacy_heiti=True)[card]
    faces = measure(s,pdf,height,work/'preview')
    require(digest(source)==s.sha and unlocked(source) and environment()==env,'来源或环境变化')
    receipt = dict(schema='duplex-1',source=str(source),source_sha256=s.sha,plan_sha256=digest(work/'plan.json'),
                   docx=digest(card),pdf=digest(pdf),environment=env,height_mm=height,width_mm=round(s.pitch,3),
                   flip='long_edge',scale=100,structure=stats,proxy_faces=faces,physical_print=False)
    put(work/'receipt.json',receipt)
    return dict(candidate=str(card),size_mm=[receipt['width_mm'],height],faces=order,
                release_allowed=False,next='看兼容页图，核对分组，采集原稿和裁切稿 WPS 证据')


def verify(source,work):
    from crb_duplex_pages import measure
    source,work = ordinary(source),ordinary(work)
    rec = load(ordinary(work/'receipt.json'))
    require(rec['schema']=='duplex-1' and rec['source']==str(source),'错用批次')
    s = snapshot(source)
    require(s.sha==rec['source_sha256']==digest(ordinary(work/'source.docx')), '原稿或快照已改变')
    require(rec['environment']==environment(),'环境或规则已变化，须重做试排')
    plan,card,pdf = (ordinary(work/n) for n in ('plan.json','duplex.docx','preview/duplex.pdf'))
    require(digest(plan)==rec['plan_sha256'] and digest(card)==rec['docx'] and
            digest(pdf)==rec['pdf'] and unlocked(card),'计划、候选或兼容页图来源有变，或文件占用')
    require(rec['structure']==s.verify(card.read_bytes(),load(plan),rec['height_mm']), '回读不一致')
    require(rec['proxy_faces']==measure(s,pdf,rec['height_mm']),'兼容测量变化')
    require(rec['flip']=='long_edge' and rec['scale']==100 and not rec['physical_print'], '打印配置错误')
    return s,rec


def review(source,work,reference,proof,save=False):
    work = ordinary(work)
    require('output' not in work.parts,'不能在交付区审阅')
    s,rec = verify(source,work)
    from crb_duplex_pages import evidence
    folder = ordinary(work/'review-pages')
    evidence_record = evidence(s,rec['height_mm'],work/'duplex.docx',ordinary(reference),ordinary(proof),
                               rec['environment']['tools']['wps_version'],folder if save else None)
    evidence_record['images'] = {n:digest(ordinary(folder/n)) for n in
                                 ('color-1.png','color-2.png','gray-1.png','gray-2.png')}
    form = dict(receipt=digest(work/'receipt.json'),evidence=evidence_record,
                pages_seen=[],review={k:'' for k in CHECKS},physical_print=False)
    if save:
        put(work/'review.json',form)
    return form


def deliver(source,work,output,name,resume=False):
    source,work,output = map(ordinary,(source,work,output))
    require(output.name=='output' and output.is_dir() and 'output' not in work.parts,
            '只能交到工作区之外的课程 output')
    require(isinstance(name,str) and Path(name).name==name and name.endswith('.docx')
            and '双面' in name and '裁切' in name and not name.startswith(('.','~'))
            and not any(c in name for c in ('/','\\',':','\n','\r')), '须指定独立的双面裁切 Word 文件名')
    form_path = ordinary(work/'review.json')
    form = load(form_path)
    require(form['pages_seen']==[1,2], '两面均须逐页核对')
    validate_notes(form['review'],CHECKS)
    reference,proof = [ordinary(Path(item['path'])) for item in form['evidence']['wps']]
    fresh = review(source,work,reference,proof)
    fresh.update(pages_seen=[1,2],review=form['review'])
    require(fresh==form, 'WPS 证据或批次过期，禁止沿用审阅')
    rec = load(work/'receipt.json')
    watched = [source,work/'source.docx',work/'receipt.json',work/'plan.json',form_path,
               work/'preview/duplex.pdf',reference,proof]
    watched += [work/'review-pages'/n for n in form['evidence']['images']]
    for report in [reference,proof]:
        watched.extend(report.parent/(report.parent.name+ext) for ext in ('.docx','.pdf'))
    binds = {p:digest(ordinary(p)) for p in watched}
    require(binds[source]==rec['source_sha256'] and binds[work/'receipt.json']==form['receipt']
            and load(form_path)==form,'本次核验期间来源或审阅发生变化')
    def guard():
        require(unlocked(source) and all(digest(ordinary(p))==h for p,h in binds.items())
                and environment()==rec['environment'],'原件、证据或运行环境已变')
    return publish([(work/'duplex.docx',output/name,rec['docx'])],work,
                   fingerprint(form),guard,resume)


def run(args):
    if args.step=='inspect':
        return Sheet(read(args.source,'.docx')).inspect()
    if args.step=='build':
        return build(args.source,args.work,load(ordinary(args.plan)) if args.plan else None,args.height)
    if args.step=='verify':
        _,rec = verify(args.source,args.work)
        return dict(verified=rec['structure'],faces=rec['proxy_faces'],release_allowed=False)
    if args.step=='review':
        return review(args.source,args.work,args.reference,args.proof,True)
    return deliver(args.source,args.work,args.output,args.name,args.resume)
