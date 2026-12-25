"""Explicit, provenance-bound preference events. No global configuration or implicit persistence."""
from pathlib import Path
import json,re
from crb_intent import parse
from crb_bank import config,fingerprint,load,KINDS
from crb_edit import ordinary
from one_page import require,create_candidate

# A numeral or a colour alone cannot authorize a different property.
FIELDS={
    'body':r'(?<!大纲)(?:单页|一页纸)?正文(?:字号|大小)?',
    'outline_body':r'大纲正文(?:字号|大小)?',
    'heading':r'(?<!大纲)(?:题型)?标题(?:字号|大小)?',
    'line':r'行距','after':r'段后(?:距|间距)?','gap':r'栏距|栏间距',
    'margin':r'左右边距','top':r'上边距','bottom':r'下边距',
    'font':r'中文字体','title_color':r'标题(?:颜色|色)',
    'choice_cue':r'选择题?题眼(?:颜色|色)?','cue_color':r'(?:其他|非选择)题眼(?:颜色|色)?',
    'choice_color':r'选择题?答案(?:颜色|色)?','fill_color':r'填空题?答案(?:颜色|色)?',
    'judge_color':r'判断题?答案(?:颜色|色)?',
    'essay_color':r'简答与名词解释答案(?:颜色|色)?',
    'steps_color':r'计算与设计答案(?:颜色|色)?'}
def authorize(turn,layout,course,kind):
    plan=parse(turn,True,False)
    scope=plan['preference_scope']
    require(scope in ('personal','course') and not re.search('只查|只读|只讲|只看|不写|别写|不要记录|不保存|先不改|不生效|仅限这次|[？?]|能不能|可不可以|建议吗',turn),'未明确长期生效和作用范围')
    require(bool(course)==(scope=='course'),'课程范围与当前明示要求不符')
    require(kind is None or kind in KINDS and kind in turn,'未指明对应题型')
    require(layout and isinstance(layout,dict),'缺少偏好值')
    config(layout)
    bykind={'选择':['choice_cue','choice_color'],'简答':['essay_color'],'填空':['fill_color'],'判断':['judge_color'],'名词解释':['essay_color'],'计算':['steps_color'],'综合应用':['steps_color'],'作图':['steps_color'],'程序设计':['steps_color']}
    if kind:require(kind in ('选择','判断','填空') and set(layout)<=set(bykind[kind]),'不能将局部偏好扩大到整份文档')
    clauses=re.split(r'[，,。；;\n、]',turn)
    for k,x in layout.items():
        value=re.escape(str(x))
        pattern=r'(?:'+FIELDS[k]+'|(?<![a-z_])'+k+r')\s*(?:统一|以后)?\s*(?:用|设为|设置为|改为|换成|改成|调整为|固定为|为|是|=|：|:)?\s*#?'+value+r'(?![\d.a-zA-Z])'
        matches=[c for c in clauses if re.search(pattern,c,re.I)]
        require(len(matches)==1 and not re.search('不要|不改|不用|不可|不许|不再|不设|禁止|先别|别用|勿|仅这次|不保存|不变|别改|不想|不应|不希望|不允许|别把|别设|不得',matches[0]),
                '反馈未明确绑定字段和值 '+k)
    return scope

def record(path,turn,layout,course=None,kind=None):
    scope=authorize(turn,layout,course,kind)
    item={'scope':scope,'course':course,'kind':kind,'turn':turn,'layout':layout}
    item['regression']={'scope':scope,'expected':layout,'other_courses_unchanged':bool(course)}
    path=ordinary(path)
    require(path.name=='preference-events.json' and 'output' not in path.parts,'须在工作区追加偏好版本')
    previous=load(path) if path.exists() else []
    item['parent']=fingerprint(previous)
    # New file only. Caller promotes the reviewed new log explicitly.
    new=path if not previous else path.with_name('preference-events-'+fingerprint(item)[:12]+'.json')
    create_candidate(new,json.dumps([*previous,item],ensure_ascii=False,indent=2).encode())
    return dict(path=str(new),event=item)

def layers(log,course):
    items=load(ordinary(log));found={}
    for n,item in enumerate(items):
        require(item['parent']==fingerprint(items[:n]),'偏好事件链过期')
        scope=item['scope'];kind=item['kind']
        require(authorize(item['turn'],item['layout'],item['course'],kind)==scope,'长期偏好范围冲突')
        require(item['regression']['expected']==item['layout'],'偏好缺独立回归值')
        if scope=='course' and course!=item['course']:continue
        require((scope=='personal')==(not item['course']),'偏好课程缺失')
        require(not kind or kind in KINDS and kind in item['turn'],'题型越界')
        dest=scope+('/'+kind if kind else '')
        found.setdefault(dest,{}).update(item['layout'])
    return found
