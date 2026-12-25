"""Resume at an evidence boundary. The model resolves content and the rendered pages."""
import json,os,uuid
from pathlib import Path
from crb_intent import parse
from crb_edit import ordinary
from crb_bank import Bank,load,fingerprint
from crb_cache import environment
from crb_scan import digest
from crb_intake import intake,draft
from one_page import require,create_candidate

def put(p,data):
    create_candidate(p,json.dumps(data,ensure_ascii=False,indent=2).encode())

def start(message,files,work,context=False,ocr=False,previous=None):
    plan=parse(message,context,bool(files),previous)
    if plan['read_only'] or plan['route'] not in ('pair','outline','sheet'):
        return dict(intent=plan,created=[],next='只处理本次范围，不启动新制')
    require(files,'缺少已授权原件')
    work=ordinary(work)
    require('output' not in work.parts and not work.exists(),'工作区须为新目录')
    originals=[ordinary(f) for f in files]
    require(all(f.is_file() for f in originals),'原件不存在')
    facts=[dict(path=str(f),sha256=digest(f)) for f in originals]
    work.mkdir()
    put(work/'request.json',dict(intent=plan,message=message,files=facts,context=context,ocr=ocr,previous=previous))
    return resume(work)

def event(work,state,**data):
    import datetime as dt
    out=dict(state=state,**data)
    put(work/('event-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d%H%M%S%f')+'-'+uuid.uuid4().hex[:6]+'.json'),out)
    return out

def resume(work,wps=False,output=None,tag='',resume_delivery=False):
    from crb import build,verify
    from crb_release import template,deliver,wps_check
    from crb_wps import capture
    work=ordinary(work)
    require('output' not in work.parts,'需要工作区')
    req=load(ordinary(work/'request.json'))
    files=[ordinary(Path(f['path'])) for f in req['files']]
    plan=parse(req['message'],req['context'],bool(files),req['previous'])
    require(plan==req['intent'] and plan['route'] in ('pair','sheet','outline'),'制作范围不符')
    require(all(f.is_file() and digest(f)==o['sha256'] for f,o in zip(files,req['files'])),'原始资料已变，先做双向差异')
    mode=plan['route']; cache=work/'cache'
    bank=ordinary(work/'bank')
    if not bank.exists():
        data=intake(req['message'],files,req['context'],req['ocr'],cache,req['previous'])
        import tempfile
        with tempfile.TemporaryDirectory(dir=work) as directory:
            prepared=Path(directory)/'draft'
            result=draft(data,prepared)
            require(not bank.exists(),'工作区发生变化')
            prepared.rename(bank)
        result['draft']=str(bank)
        put(work/'original-intake.json',data)
        return event(work,'source_review',draft=result,next='Codex 清点原页、校订来源与答案卡，保留疑点与去留依据，然后再次 advance')
    source=load(ordinary(bank/'source.json'))
    if source.get('unresolved'):
        return dict(state='source_review',bank=str(bank),next='尚有未核对的来源，继续清点校订')
    b=Bank(bank)
    require(set(b.source['sources'].values())=={f['sha256'] for f in req['files']},'未覆盖全部来源或加入了未授权来源')
    series=ordinary(work/'trials'); series.mkdir(exist_ok=True)
    keys=ordinary(bank/'cue-keys.json')
    tagkey=fingerprint([mode,b.rev,digest(keys) if keys.exists() else None,environment(),req['files']])
    matches=sorted(series.glob(tagkey+'-*'))
    dest=None
    for loc in reversed(matches):
        ordinary(loc)
        if not (loc/'receipt.json').is_file():continue
        verify(bank,loc)
        d=load(loc/'receipt.json')
        if 'environment_error' not in d:dest=loc;break
    if dest is None:
        dest=series/(tagkey+'-'+uuid.uuid4().hex[:10])
        try:
            build(bank,dest,mode=mode,origins=files,cache=cache)
            verify(bank,dest)
        except Exception as exc:
            event(work,'check_failed',path=str(dest),error=str(exc),next='保留失败目录，修正校订卡或工具后重试')
            raise
    r=load(dest/'receipt.json'); selected=r['selected']
    context=dict(trial=str(dest),files=selected,review_cues=r['retrieval']['unresolved'])
    if not all(item['proxy_ok'] for item in selected.values()):
        return event(work,'repair',**context,reason=r.get('environment_error') or {k:a.get('visual',{}).get('errors') for k,a in r['attempts'].items()},
                     next='检查页图与容量，保留完整稿，修正内容组织或工具后复验')
    review=ordinary(dest/'review.json')
    if wps and not review.exists():
        evidence=ordinary(dest/'wps');evidence.mkdir(exist_ok=True)
        proofs={}
        for kind,item in selected.items():
            index=ordinary(evidence/(kind+'.json'))
            if index.exists():
                proof=ordinary(Path(load(index)['report']))
                require(proof.is_relative_to(evidence),'实显证据越界')
            else:
                info=capture(dest/'candidates'/item['name'],evidence)
                put(index,info)
                proof=Path(info['report'])
            wps_check(proof,item['sha256'],kind=='sheet')
            proofs[kind]=proof
        put(review,template(bank,dest,proofs))
    if output is None:
        return event(work,'visual_review' if review.exists() else 'proxy_only',**context,review=str(review) if review.exists() else None,
                     next='Codex 查看每一页和灰度图，逐项独立复核并填写审阅后再指定 output' if review.exists() else '兼容预览已核，仍需 WPS 取证和逐页观察')
    require(review.exists(),'缺少与本批次对应的 WPS 实显及审阅')
    out=ordinary(output)
    require(out.name=='output' and out.is_dir(),'目标应为已确认的课程 output')
    result=deliver(bank,dest,review,out,files,mode,tag,resume_delivery)
    return event(work,'delivered',evidence=str(review),destination=str(out),result=result)
