"""Scope hints from the user turn only. No file/GUI access and no authority to mutate."""
import re

OUTPUTS = {
    'outline': r'大纲|详解版|完整讲义',
    'sheet': r'一页纸|单页(?:版|稿)?|打印版|缩小版|三栏版|速查版|冲刺稿',
    'duplex': r'(?:双面|正反两?面|正背面)(?:打印)?(?:的)?(?:三栏)?(?:裁切|剪裁|裁剪|剪切|(?:复习|速查|知识|小)?卡|试印版|试样|样张)|裁切(?:双面|正反面)',
    'custom': r'背诵版|练习版|无答案版|专项(?:版|训练)|(?:导出|交付|另存|附上|生成|给我|要|输出)(?:一份)?PDF',
}
BOTH = ('outline','sheet')
NEGATIVE = r'(?:先别|先不|暂不|请勿|禁止|别|不要|无需|不用|不必|不需要|不能|不允许|不许|不想|不打算|暂缓|不再|不做|不交|不生成|不改|不动|不写|不出|不留|不同步|不替换|不调整|不覆盖|不删除|不整理|不换|不加|免做)'
MAKE = r'整理|制作|生成|做成|帮我做|做一|只做|按以前|按之前|按原来|按习惯|考试用|照旧|出一份|做个|转成|压缩成|做整套|做两份|给我做'
EDIT = r'更新|修正|修订|更正|只改|仅改|只替换|只调整|修改|替换|调整|改成|改一下|改为|补充|新增|补入|补齐|补上|删除|删掉|加进|换样张|重排|只换|换成|换一张|改第|只动|改下|补进|加上|换掉|改掉'
EXPLAIN = r'为什么|讲解|讲题|怎么做|怎么写|不会|算一下|解释(?:一下|原因|这道|第)|什么意思|帮我讲|说一下原因|讲一下|如何(?:做|解|求)|怎么(?:算|解|求|推)|请讲|^解释'
CHECK = r'查漏|核[查对]|检查|查重|有没有|是不是|找错|对比|比对|哪些问题|有问题吗|对吗|能否|可不可以|可以吗|能不能|看一看|看看|帮我看|怎么样|合适吗|是否|对不对|有错吗|哪.*错'
PROTECT = r'原件|原稿|源文件|原文件|原文档|原资料|原文|原格式|原图|原样|原版|原有|其他|其余|其它|已有|版式|题号|字号|配色|行距|内容|插图|图片|格式'
ID = r'(?:第\s*)?([0-9一二三四五六七八九十百零两]+)(?:道)?题'
SPLIT = r'[,，。！!；;\n]|(?:但是|但|不过|然后|同时|并且|而是|只需|改为只(?=[做要]))'

def outputs(text):
    return {kind for kind,pattern in OUTPUTS.items() if re.search(pattern,text,re.I)}

def duplex_targets(text, wants):
    """A source sheet or a reference sample is not an additional deliverable."""
    if 'duplex' not in wants:return
    card='(?:'+OUTPUTS['duplex']+')'
    if (re.search(r'(?:参考|参照|照着|按照|以).*?'+card,text) and
        re.search(r'(?:做|要|生成|给|交付|制作)(?:一份)?(?:(?:普通|单面)(?:一页纸|单页)|复习大纲|大纲)$',text)):
        wants.discard('duplex')
        return
    extra=r'(?:另(?:外)?(?:再)?(?:加|附|做|给|出|要|生成)|额外|再加|附加|再给|再做|也要)'
    if re.search(extra,text) and re.search(r'整套|全套|按以前的要求整理|按之前的要求整理',text):
        wants.update(BOTH)
        return
    # Only a named second output authorizes an ordinary sheet alongside cards.
    sheet=r'(?:一页纸|单页版?|打印版|速查版)'
    together=r'(?:和|、|及|与|以及|加上?|\+)(?:一份)?(?:普通|单面|三栏)?'
    if not (re.search(sheet+together+card+'|'+card+r'(?:试印)?(?:版)?'+together+sheet,text)
            or re.search(r'(?:做|要|制作|生成|输出|交|给我).{0,6}'+sheet+r'，?.{0,6}'+extra,text)
            or re.search(card+r'.*?'+extra+r'.{0,6}'+sheet,text)):
        wants.discard('sheet')

def parse(message, context=False, attachment=False, previous=None):
    """A clause may forbid one artifact while explicitly requesting another."""
    s=re.sub(r'[ \t\u3000]+','',message).strip()
    prev=previous or {}
    if 'intent' in prev:prev=prev['intent']
    # The previous turn must belong to this same production context.
    if not context:prev={}
    s=re.sub(r'、(?=(?:一页纸|单页|复习大纲|大纲|双面裁切版|双面卡)(?:不要|不用|别|不做|不生成))','，',s)
    s=re.sub(r'(?:只需|只用)(?=要|做|生成|整理|给)','只',s)
    s=re.sub(r'(?:另外|还有|以及)?(?:也)?(?=只(?:要|生成|给我|做))','，',s).strip('，')
    s=re.sub('^(?:改为|改成|变成)，?只','只',s)
    s=re.sub('(?<=不要)(?:再)?([^，。；；]+?)(?=只(?:做|需|给|要))',r'\1，',s)
    if re.search(r'只要|只给|只做|只出|只生成',s):prev={**prev,'targets':[]}

    # Restrict what may be inherited. An old write permission cannot become a new one.
    keep=list(prev.get('preserve',[]))
    excluded=set(prev.get('exclude',())) if not s or re.search('继续|接着做',s) else set()
    blocked=[]
    positive=[]
    partial=[]
    clause_targets=set()
    for clause in filter(None,re.split(SPLIT,s)):
        if re.search(r'保留|沿用|不变|照原|维持',clause):
            keep.append(clause)
        if re.search(OUTPUTS['duplex'],clause) and re.search('不要$|不用$|不要了$|不用了$',clause):
            blocked.append(clause)
            excluded.add('duplex')
            continue
        # Treat an object before the negative verb as protected only within that phrase.
        reverse=re.match(r'(.+?)(不要做|不要生成|不用生成|不要动|不要改|不可改|不变|不能动|不用做|先不做|不要了|不用了|不要修改|别动|别改|不做)$',clause)
        if reverse and (outputs(reverse[1]) or re.search(PROTECT,reverse[1])):
            blocked.append(clause)
            if re.search('做|生成|不要了|不用了',reverse[2]):excluded.update(outputs(reverse[1]))
            else:keep.append(clause)
            continue
        m=re.search(NEGATIVE,clause)
        if m:
            no=clause[m.start():]
            before=clause[:m.start()]
            blocked.append(no)
            if re.search('同步|回退|撤销|覆盖|编辑|改|替换|重排|调整|删除|动',no) or re.search(PROTECT,no):
                keep.append(no)
            elif re.search(r'不(?:要|用|需要)?(?:再)?(?:给我)?(?:做|生成|出|交|给|要|提供|制作|留)|请勿|别|无需|不必|暂不|禁止',no):
                excluded.update(outputs(no))
            clause=before
        if not clause:continue
        # Input descriptions and copy constraints do not count as requested outputs.
        if re.fullmatch(r'(?:请)?(?:要)?(?:保留|沿用|保持|维持).+',clause):
            partial.append(clause)
            continue
        target=clause
        if re.fullmatch(r'(?:仅|只)?(?:参考|参照|根据).{0,12}大纲',target) and re.search(OUTPUTS['duplex'],s):
            target=''
        target=re.sub(r'(?:根据|参考|从|用|把|基于|拿|按|已有).*?大纲.*?(?=做|整理|转成|压缩|生成|制成|输出|给我|提炼)','',target)
        target=re.sub(r'(?:本来|现有|已有|我有|这份|这套|提供的).{0,6}?(?:题库|课件|试卷)(?:无答案|没有答案)?','',target)
        positive.append(clause)
        clause_targets.update(outputs(target))
    text='，'.join(positive)
    wants=set(clause_targets)
    duplex_targets(text,wants)
    if re.search(r'(无答案|没有答案)(?:的)?(?:练习|试题|题库|题集|卷子)',text) and not re.search(r'给出答案|提供答案|加答案|补.*答案|附答案|带解析',text):
        if re.search(r'(?:生成|做成|一份|输出|只要).{0,3}无答案',text):wants.add('custom')
    if re.search(r'不要.{0,4}答案',s) and re.search(MAKE,text):wants.add('custom')
    ids=list(dict.fromkeys(re.findall(ID,text)))
    fields=[k for k,v in {'answer':'答案|结果','question':'题干|题目','cue':'题眼','image':'图片|插图|换图','steps':'步骤|过程|解析','layout':'行距|字号|栏距|版式|样张|格式'}.items() if re.search(v,text)]
    if prev and re.search('刚才那题|还是这题|这一题|同一题',text) and not ids:ids=prev.get('questions',[])

    scope='once'
    if re.search(r'以后|今后|长期生效|每次都|加入偏好|写进规则|永久',s) and not re.search(r'这次|本次|临时|不.*(?:以后|长期|永久|写进|保存)',s):
        # A negative reference to other courses cannot grant global scope.
        global_terms=r'所有课|全部课|每门课|跨课|其他课|其它课'
        limited=bool(re.search(r'(?:不|别|勿|仅限|禁止)[^，。；]{0,10}(?:'+global_terms+r')|(?:'+global_terms+r')[^，。；]{0,5}(?:不|别|禁止)',s))
        local=bool(re.search('这门|本课|该课|本学科',s))
        scope='personal' if not limited and re.search(global_terms,text) else 'course' if local else 'confirm'
    obj=dict(preserve=list(dict.fromkeys(keep)),prohibited=blocked,exclude=sorted(excluded),
             questions=ids,fields=fields,preference_scope=scope,
             operation='undo' if re.search('撤销|回退|恢复版本|撤回',text) else 'replace_sample' if re.search('换样张|改用.*样张',text) else None,targets=[],requested=sorted(wants),
             read_only=True,needs_scope=False,attachment=attachment)
    def result(task,reason,targets=()):
        obj['operation']=obj['operation'] or task
        obj.update(route=task,reason=reason,targets=sorted(targets),
                   read_only=task in ('clarify','explain','inspect'),needs_scope=task=='clarify' or obj['needs_scope'])
        return obj
    if re.search(EXPLAIN,text) and not re.search(r'只查|只核|只看|不讲|无需讲',s):
        return result('explain','先解释题目，保持原件')
    if 'duplex' in wants and re.search(r'只讨论|先规划|先不制作|只给方案|先给.*方案|方案[。！]?$|不生成文件|没(?:有)?让|怎么|如何|[吗？?]',s):
        return result('inspect','裁切方案或打印咨询，不制稿')
    stop=re.search('先别做|先不生成',s) and not ('duplex' in excluded and wants)
    if stop or re.search('只读|只查|只检查|仅检查|仅核|不动文件|不改文件|不可写|禁止写|只看|仅查|只核|先看看|先检查(?!.*(?:再生成|后制作|再做))|只分析|不写文件|先不动|只给建议',s):
        return result('inspect','只读或先核查')
    if prev.get('read_only') and (not text or re.fullmatch('继续|接着做',text)):
        return result('clarify','上轮为只读，不能从附件继承制稿授权')

    if re.search(CHECK,text) and not (re.search(MAKE,text) and re.search('再做|后生成|并生成|检查后|然后生成|检查完|确认后制作',s)):
        return result('inspect','问题核查不授权批量生成')
    if re.search('同步',text) and re.search('撤销|恢复|回退',text):
        return result('clarify','同步和撤销并列，需核顺序及版本')
    if re.search(r'撤销|回退|同步|恢复版本|恢复上|恢复到|撤回',text):
        return result('sync','明确同步或恢复，确认具体字段和版本',wants-excluded)
    # Converting an entire sheet creates a derivative. A targeted edit never does.
    edit_text=text
    if 'duplex' in wants and not ids:
        edit_text=re.sub(r'(?:改成|改为|换成|加上|重排成)(?=[^，]*?(?:'+OUTPUTS['duplex']+'))','',text)
    if re.search(EDIT,edit_text):
        if not wants and re.search('刚才|同一|继续|这份',text):wants.update(prev.get('targets',[]))
        if re.search('只改|仅改|只替换|只动|仅替换',text) and len(ids)>1:obj['needs_scope']=True
        if re.search('同步',s) and any('同步' in b for b in blocked):obj['sync']=False
        return result('edit','以当前文件为基线，仅修改指定处',wants-excluded)
    if not (context or attachment):return result('clarify','缺少可定位对象')
    if not text and blocked:return result('inspect','只有限制，没有新建要求')
    if wants & excluded:return result('clarify','同一版本同时被请求和排除')
    if re.search(r'不(?:要|用|需|必)?(?:再)?(?:生成|制作|做|整理|写入|写文件|出稿)$|别(?:生成|做|整理)$',s.rstrip('。！')) and not excluded:
        return result('inspect','限制了制作')
    if 'duplex' in wants:
        action=r'(?:制作|生成|做|整理|给我|另存|输出|改成|改为|转成|换成|只要|我要|都要|来一份|加一份|加上|出一份|制成|排成)(?!了|过|得|好|完|的)'
        how = re.search(r'^(?:那就|请)?(?:用|照|按|采用).{0,16}(?:那种|那份|那样的|一样的|那版|的)三栏',text)
        if not (re.search(action,text) or (how and context)) or ids and re.search(r'只做|仅做|只生成',text):
            return result('clarify','样张引用、派生授权或局部范围待核')
    if prev.get('route')=='duplex' and not prev.get('read_only') and (not text and attachment or re.fullmatch('继续|接着做',text)):
        if partial or 'duplex' in excluded:return result('clarify','需核对本轮裁切范围')
        obj['requested']=['duplex']
        return result('duplex','继续既定裁切任务',['duplex'])
    if not text or re.fullmatch(r'(?:这是|这有|給你|给你|发你|这是我).{0,18}(?:复习题|题集|题库|资料|课件|答案|[pP][dD][fF])',text):
        if not (context and attachment) or partial:return result('clarify','附件或用途待定位')
        wants.update(x for x in prev.get('targets',BOTH) if x in BOTH)
        if not wants:wants.update(BOTH)
    elif not wants and re.search(MAKE,text):wants.update(BOTH)
    elif not wants and context and re.search('复习资料|照旧|按习惯',text):wants.update(BOTH)
    elif not wants and context and re.search('继续|接着做',text):wants.update(x for x in prev.get('targets',[]) if x in BOTH)
    wants-=excluded
    if 'duplex' in wants:
        if len(wants)>1:return result('custom','分别核准裁切及附加交付项',wants)
        return result('duplex','从核定三栏稿派生双面裁切副本',wants)
    if 'custom' in wants:return result('custom','特殊版本单独核范围',wants)
    if not wants:return result('clarify','制作对象或目标版本未明确')
    if not context and not re.search(r'做|整理|制作|生成|考试用|照旧|压缩|输出|提取|写一|帮我|转成|只要|只给|生成|最终打印版|按以前|按之前',text):
        return result('clarify','单独资料名不代表制作授权')
    return result('pair' if len(wants)==2 else next(iter(wants)), '已明确制作范围',wants)

def route(message,context=False,attachment=False):
    return parse(message,context,attachment)['route']
