"""Course Review Builder 2.0. Run with -B. Publication is a separate user-scoped action."""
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

def candidates(b,mode):
    if mode!='sheet':yield 'outline',b.cfg,[]
    if mode=='outline':return
    small=len(b.q)<=18
    seen=[]
    for i,(line,after,penalty) in enumerate([(0,0,1),(16,2,.32),(-10,-3,1.5)]):
        c=dict(b.cfg)
        if small and i and 'body' not in b.locked:
            # Introduce a readable alternative for short sets with dense expressions.
            c['body']=max(c['body'],6.5 if i==1 else 7)
            if 'heading' not in b.locked:c['heading']=max(c['heading'],10)
        else:
            if 'line' not in b.locked:c['line']=max(180,min(340,c['line']+line))
            if 'after' not in b.locked:c['after']=max(0,min(60,c['after']+after))
        variant=(c,partition(b,c,penalty))
        if variant not in seen:
            seen.append(variant)
            yield f'sheet{i}',*variant

def build(root,dest,mode='pair',proxy=True,override=None,origins=()):
    b=Bank(root,override)
    if origins:
        missing=b.verify_sources(origins)
        require(not missing,'来源变更或未提供 '+str(missing))
    require(not dest.is_symlink() and not dest.exists(),'禁止覆盖已有目录')
    dest.mkdir()
    work=dest/'work';work.mkdir()
    docs=dest/'candidates';docs.mkdir()
    report=dict(version='2.0.0',course=b.course,counts=b.counts,revision=b.rev,mode=mode,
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
        report['attempts'][label]=dict(config=c,break_before=cuts,split_groups_at=split,penalty=cost,
            check=audit(b,path,label!='outline',c,cuts))
    for variant in candidates(b,mode):stage(*variant)
    if proxy:
        try:
            pairs=render([work/(k+'.docx') for k in report['attempts']],work/'preview')
            for p,pdf in pairs.items():
                report['attempts'][p.stem]['visual']=visual(p,pdf,p.stem!='outline')
            trials=[t for k,t in report['attempts'].items() if k.startswith('sheet')]
            if trials and all(t['visual']['pages']>1 for t in trials):
                correction=dict(b.cfg)
                for key,val in dict(after=0,line=182,gap=135,margin=360).items():
                    if key not in b.locked:correction[key]=min(val,correction[key])
                cuts=partition(b,correction,.1)
                if not any(t['config']==correction and t['break_before']==cuts for t in trials):
                    stage('sheet_fit',correction,cuts)
                    fp=work/'sheet_fit.docx'
                    pdf=render([fp],work/'retry')[fp]
                    report['attempts']['sheet_fit']['visual']=visual(fp,pdf,True)
                    report['retry']='单页超出，保留所有题目，缩段距、调整普通行距和分栏后重验。'
        except (RuntimeError,OSError,subprocess.SubprocessError,ImportError) as exc:
            report['environment_error']=str(exc)
    require(Bank(root,override).rev==b.rev,'源计划在处理时发生变化')
    if origins:require(not b.verify_sources(origins),'原件在处理时发生变化')
    for kind,title in [('outline','复习大纲'),('sheet','考前冲刺一页纸')]:
        options=[k for k in report['attempts'] if k.startswith(kind)]
        if not options:continue
        best=min(options,key=lambda k:score(report['attempts'][k].get('visual',{'error':True}),options.index(k),report['attempts'][k]['penalty']))
        trial=report['attempts'][best]
        ok='visual' in trial and not trial['visual']['errors']
        if not ok and kind=='sheet':title='紧凑复习稿（待核分页）'
        filename=b.course+title+'.docx'
        p=work/(best+'.docx')
        require(digest(p)==trial['check']['sha256'],'候选文件发生改变')
        create_candidate(docs/filename,p.read_bytes())
        report['selected'][kind]=dict(name=filename,trial=best,proxy_ok=ok,sha256=digest(docs/filename))
    save(dest/'receipt.json',report)
    return report['selected']

def verify(root,dest):
    rec=load(course_path(dest.resolve(),'receipt.json'))
    b=Bank(root,rec['layout_layers']['current'])
    require(rec['revision']==b.rev,'版本过期，禁止覆盖现稿')
    require(rec['layout_layers']==b.layers and rec['version']=='2.0.0','试排配置或工具版本发生变化')
    variants={k:(c,br) for k,c,br in candidates(b,rec['mode'])}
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
        if s['trial']=='sheet_fit':
            correction=dict(b.cfg)
            for key,val in dict(after=0,line=182,gap=135,margin=360).items():
                if key not in b.locked:correction[key]=min(val,correction[key])
            variants['sheet_fit']=(correction,partition(b,correction,.1))
        require(variants.get(s['trial'])==(trial['config'],trial['break_before']),'试排记录与实际配置不符')
        require(all(trial['config'][k]==b.cfg[k] for k in b.locked),'覆盖显式参数')
        require(audit(b,p,kind=='sheet',trial['config'],trial['break_before'])==trial['check'],'内容回读差异')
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
    p=sub.add_parser('route');p.add_argument('message');p.add_argument('--context',action='store_true');p.add_argument('--attachment',action='store_true')
    p=sub.add_parser('scan');p.add_argument('files',nargs='+',type=Path);p.add_argument('--ocr',action='store_true')
    p=sub.add_parser('intake');p.add_argument('message');p.add_argument('files',nargs='+',type=Path)
    p.add_argument('--draft',type=Path)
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
            p.add_argument('--tag',default='')
        if command=='build':
            p.add_argument('--no-render',action='store_true')
            p.add_argument('--layout',type=json.loads)
    a=parser.parse_args()
    if a.action=='scan':return [inventory(p,a.ocr) for p in a.files]
    if a.action=='versions':
        from crb_versions import version
        return [version(p,a.expected) for p in a.files]
    if a.action=='intake':
        from crb_intake import draft
        result=intake(a.message,a.files,a.context,a.ocr)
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
        return deliver(a.root,a.dest,a.review,a.output,a.origin,a.mode,a.tag)
    if a.action=='verify':return verify(a.root,a.dest)
    return build(a.root,a.dest,a.mode,not a.no_render,a.layout,a.origin)

if __name__=='__main__':
    try:print(json.dumps(main(),ensure_ascii=False,indent=2))
    except (InputProblem,ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as exc:sys.exit('检查停止 '+str(exc))
