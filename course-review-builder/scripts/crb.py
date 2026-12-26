"""Course Review Builder 3.0. Run with -B. Publication is a separate user-scoped action."""
import argparse, json, sys, shutil, subprocess
from pathlib import Path
from crb_bank import Bank, load, config
from crb_scan import route, inventory, compare, digest
from crb_intake import intake
from crb_layout import partition, make
from crb_render import audit, visual, render
from check_content import course_path, InputProblem
from one_page import require, create_candidate

def save(path,data):
    with path.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)

def score(m,i,penalty=0):
    if 'error' in m:return (3,0,0)
    if m.get('errors'):return (2,m['pages'],len(m['errors']))
    h=m['content_bottom_pt'][0]
    return (0,round((max(h)-min(h))/35)+penalty,i)

def candidates(b,mode,legacy=False):
    if mode!='sheet':yield 'outline',b.cfg,[]
    if mode=='outline':return
    small=len(b.q)<=18
    seen=[]
    for i,(line,after,penalty) in enumerate([(0,0,1),(16,2,.32),(-10,-3,1.5)]):
        c=dict(b.cfg)
        if not legacy and i and not (small and any(q['kind'] in ('计算','程序设计','作图','综合应用') for q in b.q.values())):
            pass  # the only variation is where whole questions start a new column
        elif small and i and 'body' not in b.locked:
            # Introduce a readable alternative for short sets with dense expressions.
            c['body']=max(c['body'],6.5 if i==1 else 7)
            if 'heading' not in b.locked:c['heading']=max(c['heading'],10)
        elif legacy:
            if 'line' not in b.locked:c['line']=max(180,min(340,c['line']+line))
            if 'after' not in b.locked:c['after']=max(0,min(60,c['after']+after))
        variant=(c,partition(b,c,penalty))
        if variant not in seen:
            seen.append(variant)
            yield f'sheet{i}',*variant

def build(root,dest,mode='pair',proxy=True,override=None,origins=(),cache=None):
    from crb_cache import environment,Cache
    from crb_find import blind,quality
    from crb_format import validate,require_defaults
    from crb_edit import ordinary
    ordinary(dest)
    require('output' not in dest.parts and not dest.exists(),'试排只进新工作目录')
    env=environment()
    db=Cache(cache,env) if cache else None
    def display(paths,d):
        return render(paths,d) if db is None else db.render(paths,d,render)
    b=Bank(root,override,cache=db) if db else Bank(root,override)
    retrieval=blind(b)
    if origins:
        missing=b.verify_sources(origins)
        require(not missing,'来源变更或未提供 '+str(missing))
    require(not dest.is_symlink() and not dest.exists(),'禁止覆盖已有目录')
    dest.mkdir()
    work=dest/'work';work.mkdir()
    docs=dest/'candidates';docs.mkdir()
    report=dict(version='3.1.0',environment=env,retrieval=retrieval,course=b.course,counts=b.counts,revision=b.rev,mode=mode,
                layout_layers=b.layers,declared=b.source.get('declared'),scope=b.source.get('scope'),
                sources_verified=bool(origins),trace=b.trace(),attempts={},selected={},release_allowed=False)
    def stage(label,c,cuts):
        path=work/(label+'.docx')
        create_candidate(path,make(b,label!='outline',c,cuts))
        order=b.order(True)
        split=[i for i in cuts if b.q[i]['kind']==b.q[order[order.index(i)-1]]['kind']]
        cost=len(split)*2 + int(c!=b.cfg)
        if len(order)<=18 and any(q['kind'] in ('作图','计算','程序设计') for q in b.q.values()):
            cost+=max(0,7-c['body'])*2
        measure=quality(b,c,cuts,retrieval) if label!='outline' else {}
        report['attempts'][label]=dict(config=c,quality=measure,
            format=validate(path,label!='outline',c,cuts),break_before=cuts,split_groups_at=split,penalty=cost,
            check=audit(b,path,label!='outline',c,cuts))
    for variant in candidates(b,mode):stage(*variant)
    if proxy:
        try:
            pairs=display([work/(k+'.docx') for k in report['attempts']],work/'preview')
            for p,pdf in pairs.items():
                report['attempts'][p.stem]['visual']=visual(p,pdf,p.stem!='outline')
            trials=[t for k,t in report['attempts'].items() if k.startswith('sheet')]
            if trials and all(t['visual']['pages']>1 for t in trials):
                correction=dict(b.cfg)
                cuts=partition(b,correction,0)
                stage('sheet_fit',correction,cuts)
                fp=work/'sheet_fit.docx'
                pdf=display([fp],work/'retry')[fp]
                report['attempts']['sheet_fit']['visual']=visual(fp,pdf,True)
                report['retry']='保持字号、行距与边距，以整题重新分栏复核。仍超页时保留全文，标明容量冲突。'
        except (RuntimeError,OSError,subprocess.SubprocessError,ImportError) as exc:
            report['environment_error']=str(exc)
    require(Bank(root,override).rev==b.rev,'源计划在处理时发生变化')
    if origins:require(not b.verify_sources(origins),'原件在处理时发生变化')
    for kind,title in [('outline','复习大纲'),('sheet','考前冲刺一页纸')]:
        options=[k for k in report['attempts'] if k.startswith(kind)]
        if not options:continue
        best=min(options,key=lambda k:score(report['attempts'][k].get('visual',{'error':True}),options.index(k),report['attempts'][k]['penalty']+report['attempts'][k]['quality'].get('risk',0)*.1))
        trial=report['attempts'][best]
        ok='visual' in trial and not trial['visual']['errors']
        small=len(b.q)<=18 and any(q['kind'] in ('计算','程序设计','作图','综合应用') for q in b.q.values())
        require_defaults(trial['config'],kind=='sheet',small=small,allowed={k:b.cfg[k] for k in b.locked})
        if not ok and kind=='sheet':title='紧凑复习稿（待核分页）'
        filename=b.course+title+'.docx'
        p=work/(best+'.docx')
        require(digest(p)==trial['check']['sha256'],'候选文件发生改变')
        create_candidate(docs/filename,p.read_bytes())
        report['selected'][kind]=dict(name=filename,trial=best,proxy_ok=ok,sha256=digest(docs/filename))
    require(environment()==env,'运行期间工具、字体或规则发生变化，请重新验证')
    report['reuse']=db.stats if db else []
    save(dest/'receipt.json',report)
    return report['selected']

def verify(root,dest):
    rec=load(course_path(dest.resolve(),'receipt.json'))
    b=Bank(root,rec['layout_layers']['current'])
    require(rec['revision']==b.rev,'版本过期，禁止覆盖现稿')
    legacy=rec['version']=='2.0.0'
    require(rec['layout_layers']==b.layers and rec['version'] in ('2.0.0','3.0.0','3.1.0'),'试排配置或工具版本发生变化')
    if not legacy:
        from crb_cache import environment
        from crb_format import validate,require_defaults
        from crb_find import blind,quality
        fresh=environment()
        if 'environment_error' in rec and not any(s['proxy_ok'] for s in rec['selected'].values()):
            require(rec['environment']['rules']==fresh['rules'],'候选策略已变化，需重做')
        else:require(rec.get('environment')==fresh,'环境已变，禁止复用旧审阅')
        require(rec.get('retrieval')==blind(b),'题眼检索证据已变化')
    else:require('environment' not in rec and 'retrieval' not in rec,'版本标签冲突')
    variants={k:(c,br) for k,c,br in candidates(b,rec['mode'],legacy)}
    require(rec['counts']==b.counts and rec['trace']==b.trace() and rec['course']==b.course,'题库或映射已改变')
    kinds={'pair':{'outline','sheet'},'sheet':{'sheet'},'outline':{'outline'}}[rec['mode']]
    require(set(rec['selected'])==kinds,'交付缺项或多项')
    docs=course_path(dest.resolve(),'candidates')
    require({p.name for p in docs.iterdir()}=={s['name'] for s in rec['selected'].values()},'额外或缺失的交付件')
    for kind,s in rec['selected'].items():
        require(s['trial'].startswith(kind) and Path(s['name']).name==s['name'] and s['name'].endswith('.docx'),'版本或文件名不符')
        p=course_path(dest.resolve(),'candidates/'+s['name'])
        require(digest(p)==s['sha256'],'用户手改或文件摘要变化，停止同步')
        trial=rec['attempts'][s['trial']]
        if s['trial']=='sheet_fit' and not legacy:
            variants['sheet_fit']=(b.cfg,partition(b,b.cfg,0))
        elif s['trial']=='sheet_fit':
            correction=dict(b.cfg)
            for key,val in dict(after=0,line=182,gap=135,margin=360).items():
                if key not in b.locked:correction[key]=min(val,correction[key])
            variants['sheet_fit']=(correction,partition(b,correction,.1))
        require(variants.get(s['trial'])==(trial['config'],trial['break_before']),'试排记录与实际配置不符')
        require(all(trial['config'][k]==b.cfg[k] for k in b.locked),'覆盖显式参数')
        require(audit(b,p,kind=='sheet',trial['config'],trial['break_before'])==trial['check'],'内容回读差异')
        if not legacy:
            sheet=kind=='sheet'
            small=len(b.q)<=18 and any(q['kind'] in ('计算','程序设计','作图','综合应用') for q in b.q.values())
            require_defaults(trial['config'],sheet,small=small,allowed={k:b.cfg[k] for k in b.locked})
            observed=validate(p,sheet,trial['config'],trial['break_before'])
            require(json.loads(json.dumps(observed))==trial['format'],'独立格式复核差异')
            require(trial['quality']==(quality(b,trial['config'],trial['break_before'],rec['retrieval']) if sheet else {}),'候选评估差异')
        if 'visual' in trial:
            loc='retry' if s['trial']=='sheet_fit' else 'preview'
            pdf=course_path(dest.resolve(),'work/'+loc+'/'+s['trial']+'.pdf')
            require(digest(pdf)==trial['visual']['pdf_sha256'],'页面证据过期')
            result=visual(p,pdf,kind=='sheet',False)
            require(json.loads(json.dumps(result))==trial['visual'],'重读 PDF 与报告不符')
            require(trial['visual']['source_sha256']==digest(p) and s['proxy_ok']==(not trial['visual']['errors']),'页面与成品不匹配')
        else:require(not s['proxy_ok'],'无页面实证')
    return {'verified':len(rec['selected']),'release_allowed':False}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    from crb_duplex_flow import register
    register(sub)
    p=sub.add_parser('route');p.add_argument('message');p.add_argument('--context',action='store_true');p.add_argument('--attachment',action='store_true')
    p=sub.add_parser('start');p.add_argument('work',type=Path);p.add_argument('message');p.add_argument('files',type=Path,nargs='*')
    p.add_argument('--context',action='store_true');p.add_argument('--ocr',action='store_true');p.add_argument('--previous',type=Path)
    p=sub.add_parser('advance');p.add_argument('work',type=Path);p.add_argument('--wps',action='store_true')
    p.add_argument('--output',type=Path);p.add_argument('--tag',default='');p.add_argument('--resume-delivery',action='store_true')
    p=sub.add_parser('preference');p.add_argument('log',type=Path);p.add_argument('message');p.add_argument('layout',type=json.loads);p.add_argument('--course');p.add_argument('--kind')
    p=sub.add_parser('intent');p.add_argument('message');p.add_argument('--context',action='store_true');p.add_argument('--attachment',action='store_true');p.add_argument('--previous',type=Path)
    p=sub.add_parser('pages');p.add_argument('file',type=Path);p.add_argument('work',type=Path);p.add_argument('--ocr',action='store_true')
    p=sub.add_parser('join');p.add_argument('intake',type=Path);p.add_argument('plan',type=Path)
    p=sub.add_parser('delta');p.add_argument('files',nargs=2,type=Path)
    p=sub.add_parser('scan');p.add_argument('files',nargs='+',type=Path);p.add_argument('--ocr',action='store_true')
    p=sub.add_parser('intake');p.add_argument('message');p.add_argument('files',nargs='+',type=Path)
    p.add_argument('--draft',type=Path);p.add_argument('--cache',type=Path);p.add_argument('--previous',type=Path)
    p.add_argument('--context',action='store_true');p.add_argument('--ocr',action='store_true')
    p=sub.add_parser('wps');p.add_argument('docx',type=Path);p.add_argument('work',type=Path)
    p=sub.add_parser('compare');p.add_argument('files',nargs=2,type=Path)
    p=sub.add_parser('versions');p.add_argument('files',nargs='+',type=Path);p.add_argument('--expected',type=int)
    for command in ['build','verify','check','review','deliver']:
        p=sub.add_parser(command)
        p.add_argument('root',type=Path)
        if command!='check':p.add_argument('dest',type=Path)
        if command in ('build','deliver'):
            p.add_argument('--mode',choices=['pair','sheet','outline'],default='pair',required=command=='deliver')
            p.add_argument('--origin',type=Path,action='append',default=[],required=command=='deliver')
        if command=='review':
            for field in ('sheet','outline','wps-work'):p.add_argument('--'+field,type=Path)
        if command=='deliver':
            p.add_argument('--review',type=Path,required=True)
            p.add_argument('--output',type=Path,required=True)
            p.add_argument('--tag',default='');p.add_argument('--resume',action='store_true')
        if command=='build':
            p.add_argument('--no-render',action='store_true')
            p.add_argument('--layout',type=json.loads);p.add_argument('--cache',type=Path)
    a=parser.parse_args()
    if a.action=='duplex':
        from crb_duplex_flow import run
        return run(a)
    if a.action in ('start','advance'):
        from crb_flow import start,resume
        if a.action=='start':return start(a.message,a.files,a.work,a.context,a.ocr,load(a.previous) if a.previous else None)
        return resume(a.work,a.wps,a.output,a.tag,a.resume_delivery)
    if a.action=='preference':
        from crb_preference import record
        return record(a.log,a.message,a.layout,a.course,a.kind)
    if a.action=='intent':
        from crb_intent import parse
        return parse(a.message,a.context,a.attachment,load(a.previous) if a.previous else None)
    if a.action=='pages':
        from crb_pages import pages
        return pages(a.file,a.work,a.ocr)
    if a.action=='join':
        from crb_segments import join
        return join(load(a.intake),load(a.plan))
    if a.action=='delta':
        from crb_delta import report
        return report(*a.files)
    if a.action=='scan':return [inventory(p,a.ocr) for p in a.files]
    if a.action=='versions':
        from crb_versions import version
        return [version(p,a.expected) for p in a.files]
    if a.action=='intake':
        from crb_intake import draft
        result=intake(a.message,a.files,a.context,a.ocr,a.cache,load(a.previous) if a.previous else None)
        return draft(result,a.draft) if a.draft else result
    if a.action=='wps':
        from crb_wps import capture
        return capture(a.docx,a.work)
    if a.action=='route':return route(a.message,a.context,a.attachment)
    if a.action=='compare':return compare(*(load(f)['items'] for f in a.files))
    require(a.root.is_dir() and not a.root.is_symlink(),'无效课程工作目录')
    if a.action=='check':return Bank(a.root).counts
    if a.action in ('review','deliver'):
        from crb_release import template,deliver
        if a.action=='review':
            return template(a.root,a.dest,{k:getattr(a,k) for k in ('sheet','outline') if getattr(a,k)},a.wps_work)
        return deliver(a.root,a.dest,a.review,a.output,a.origin,a.mode,a.tag,a.resume)
    if a.action=='verify':return verify(a.root,a.dest)
    return build(a.root,a.dest,a.mode,not a.no_render,a.layout,a.origin,a.cache)

if __name__=='__main__':
    try:print(json.dumps(main(),ensure_ascii=False,indent=2))
    except (InputProblem,ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as exc:sys.exit('检查停止 '+str(exc))
