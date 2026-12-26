"""Line-linked review. Checks source support, not the truth of a claim."""
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
import json,re,unicodedata

UNITS=r'个百分点|百分点|%|万|亿|个月|季度|天|周|月|年|小时|分钟|场|次|人次|人|家|款|件|份|名|位|篇|条|双|元|个|门|家店|SKU'
NUM=re.compile(r'(?P<pre>超过|超出|突破|高于|不低于|至少|逾|超|约|近|前|少于|低于|不足)?(?P<num>\d+(?:\.\d+)?)(?P<q>[+余多]?)(?P<unit>'+UNITS+r')?(?P<tail>以上|以下|左右|[+余多])?',re.I)


def clean(s):
    s=re.sub(r'\s+','',unicodedata.normalize('NFKC',s)).replace('–','-').replace('—','-')
    s=re.sub(r'(?<=\d),(?=\d{3}(?!\d))','',s)
    s=re.sub(r'(?<=\d)[Ww](?=\+|以上|元|[。,.]|$)','万',s)
    s=re.sub('从?0(?:-|到|至)1(?![0-9])','从零',s)
    s=re.sub('第([一二三四])季度',lambda m:'Q'+str('一二三四'.index(m[1])+1),s)
    return s


def numbers(s):
    items=[]
    s=clean(s)
    # Normalize a classifier only if the named object explicitly supports it.
    s=re.sub(r'(\d[+余多]?)(?:名|位)?(?=学生|学员|家长|新客|客户|师生)',r'\1人',s)
    s=re.sub(r'(\d[+余多]?)(?:个)?(?=家庭)',r'\1个',s)
    s=re.sub(r'(\d[+余多]?)(?:篇|条)(?=[^,。]{0,5}笔记)',r'\1篇',s)
    s=re.sub(r'(\d[+余多]?)(?:条)?(?=生源线索)',r'\1条',s)
    s=re.sub(r'(\d[+余多]?)(?=校级[、,]院级.{0,3}活动)',r'\1场',s)
    for m in NUM.finditer(s):
        unit=m['unit'] or ''
        if unit=='百分点':unit='个百分点'
        if not unit and re.search(r'(?:人数|覆盖师生|参与人数|客户数)(?:为|达)?$',s[:m.start()]):
            unit='人'
        # Distinguish a percentage point delta, an end rate and a relative change.
        context=s[max(0,m.start()-14):m.start()]
        direction=''
        if unit in ('%','个百分点'):
            context=re.split('[。,.，；;]',context)[-1]
            if re.search('目标|基准',context):direction='对标'
            elif re.search('升至|降至|提高至|达到|提升至|增加至|提升到|下降至|达到|上升至',context):direction='终值'
            elif re.search('提升|提高|增长|增加|下降|降低|减少|同比|环比',context):direction='变化'
        if unit in ('%','个百分点'):
            if re.search('降至|减少至|下降|下降至|降低|下滑|下调|低于|低出',context+(m['pre'] or '')):
                direction+='下行'
            if '同比' in context:direction+='同比'
            if '环比' in context:direction+='环比'
        q=(m['pre'] or '')+m['q']+(m['tail'] or '')
        if q in ('+','余','多','以上','至少','不低于'):q='下限'
        if q in ('突破','超','超过','逾','突破+'):q='超过'
        if unit in ('位','名'):unit='人'
        items.append((m['num'],unit,q,direction))
    return Counter(items)


# Bind a percentage to its nearest explicit metric, within a clause.
# Gaps, shared rates and implicit labels require reading the two sentences.
RATE = re.compile(r'(?P<label>[一-龥A-Za-z]{1,16}率|满意度|ROI|CTR|CVR)(?P<gap>[^。，；！？、%0-9]{0,18})(?P<value>\d+(?:\.\d+)?)(?P<unit>%|个百分点)')
LABEL = re.compile(r'([一-龥A-Za-z]{1,4}率|满意度|ROI|CTR|CVR)$')
KNOWN = re.compile(r'(?:转化率|续约率|续报率|采纳率|留存率|复购率|完课率|到课率|毛利率|净利率|点击率|退款率|增长率|回访率|满意度|CVR|CTR|ROI)$',re.I)

def rate_pairs(text):
    pairs={}
    for m in RATE.finditer(clean(text)):
        label=m['label']
        term=KNOWN.search(label) or LABEL.search(label)
        if term is None:continue
        pairs.setdefault(term.group().upper(),[]).append(m['value']+m['unit'])
    return {k:sorted(v) for k,v in pairs.items()}

def inspect_metrics(src,dst,index,add):
    left,right=rate_pairs(src),rate_pairs(dst)
    for key in sorted(left.keys() & right.keys()):
        if left[key]!=right[key]:
            add('review','RATE_PAIR',index,key+' 对应数值变化，核对原始指标、对象和数值。')
    a,b=clean(src),clean(dst)
    patterns=(
        (r'服务|接待',r'家庭|客户|学员',r'(定制|制定|签约|成交|续费|付费|购买)',r'服务|接待'),
        (r'对接|联系|触达|邀约',r'学生|家长|用户|客户|受访者',r'回收|收到|反馈|完成访谈|有效问卷|到场',r'对接|联系|触达|邀约'),
    )
    for base,target,stage,anchor in patterns:
        if not (re.search(base,a) and re.search(target,a) and re.search(stage,b) and re.search(r'\d',b)):continue
        # Flag if the scope of the count appears to move, even for an unchanged number.
        def linked(text):
            return set(re.findall('(?:'+anchor+r')[^。；,，0-9]{0,10}(\d+)[多余+个名位]*(?:'+target+')',text))
        if (linked(a)-linked(b)) & set(re.findall(r'\d+',b)):
            add('review','COUNT_SCOPE',index,'人数所指动作可能改变，检查服务与定制、接触与有效反馈等区别。')
            break


def review_pair(source,dest,index,add):
    inspect_metrics(source,dest,index,add)
    old,new=numbers(source),numbers(dest)
    before=old-new
    after=new-old
    for value,unit,q,mode in after:
        same=[x for x in before if x[0]==value]
        if not same:
            add('error','NEW_NUMBER',index,'原条目没有这个数值，核对 '+value+unit+'。')
        elif any(x[1]==unit and x[3]==mode for x in same):
            add('review','QUALIFIER',index,'检查约数、上下限和排名限定词 '+value+unit+'。')
        else:
            add('error' if unit in ('%','个百分点') or any(x[1] in ('%','个百分点') for x in same) else 'review',
                'UNIT_OR_BASIS',index,'单位或比较基准不同，核对 '+value+unit+'。')
    for v,u,q,d in before:
        if not any(x[0]==v for x in after):
            add('review','MISSING_NUMBER',index,'原条目数字可能被移除或改写 '+v+u+'。')
    if '转介绍' in source and not re.search('签约|成交|付费|购买|获得.{0,8}客户(?!线索)',source) and re.search('签约|成交|付费|购买|获得.{0,8}客户(?!线索)|新增.{0,8}客户(?!线索)|招收|录取|转化为',dest):
        add('error','REFERRAL',index,'转介绍不能直接当作新增、成交或付费。')
    for oldlabel,newlabel in [('毛利率','净利率'),('营收','利润'),('成交额','回款'),('GMV','营收'),('人次','人数'),('目标','去年同期')]:
        if oldlabel in source and newlabel in dest and newlabel not in source:
            add('error','METRIC',index,'统计对象发生变化，请区分'+oldlabel+'与'+newlabel+'。')
    for low,high in [('询单|询价|线索|意向','签单|签约|成交额|回款'),('方案|建议|提交','已实施|正式上线|成功落地'),('报名','实际到场|实到'),('预计|预测','已实现|实际收益')]:
        if re.search(low,source) and not re.search(high,source) and re.search(high,dest):
            add('review','STAGE',index,'结果阶段可能被提前，请核实。')
    for word in ['同比','环比','带动','使得','直接促成','从而','带来增长']:
        if word in dest and word not in source:
            add('review','CAUSAL',index,'新增比较或归因「'+word+'」。')


def strip_title(rows):
    return [(k,[v[0].rstrip('：:')]+v[1:]) if k=='Detail' else (k,v) for k,v in rows]


def sections(rows):
    result={}
    current=''
    for n,(kind,v) in enumerate(rows,1):
        if kind in ('Block','Place'):
            current=clean(v[0]).split(',')[0].split('(')[0]
        result[n]=(kind,v,current)
    return result


def match(old,new,forced,omitted=()):
    links={}
    used=set()
    for n,orig in forced.items():
        n=int(n)
        if n not in new or not isinstance(orig,list) or not orig or any(k not in old or old[k][0]!=new[n][0] for k in orig):
            raise ValueError('pairs 只能关联存在且类型相同的原稿与定稿段落。')
        links[n]=orig
        used.update(orig)
    for n,(kind,vals,scope) in new.items():
        if n in links or kind in ('Person','Contact'):continue
        scores=[]
        for j,(k,v,group) in old.items():
            if j in used or j in omitted or k!=kind:continue
            ratio=SequenceMatcher(None,clean(''.join(vals)),clean(''.join(v)),autojunk=False).ratio()
            score=ratio+0.48*(vals[0]==v[0])+0.46*(scope==group)
            if kind=='Place' and len(vals)>1 and len(v)>1 and clean(vals[1])==clean(v[1]):score+=0.4
            scores.append((score,j))
        if scores and max(scores)[0]>=0.60:
            j=max(scores)[1]
            links[n]=[j]
            used.add(j)
    return links,used


def compare(rows,baseline,policy,jd,out,add,stats):
    from fill_resume import parse
    cfg=json.loads(policy.read_text(encoding='utf-8-sig')) if policy else {}
    if not isinstance(cfg,dict) or set(cfg)-{'pairs','protect','terms','reasons','omit'}:
        raise ValueError('核对配置字段有误。')
    if not baseline and (cfg.get('pairs') or cfg.get('protect') or cfg.get('omit')):
        raise ValueError('做事实核对时必须提供原稿。')
    if baseline and any(k=='Text' for k,v in rows):
        raise ValueError('段落对照需要两份同格式简历。')
    current=strip_title(rows)
    now=sections(current)
    stats['source_compared']=bool(baseline)
    stats['review_scope']='程序核对结构与可比较数据。贡献、选材、岗位贴合与阅读印象另行通读核对。'
    brief={'jd_text':jd.read_text(encoding='utf-8-sig') if jd else None,
           'draft':[{'paragraph':i,'type':k,'text':' '.join(v)} for i,(k,v,_) in now.items()
                    if k not in ('Person','Contact')],
           'legacy_notes':{k:cfg[k] for k in ('protect','terms') if cfg.get(k)}}
    (out/'reading.json').write_text(json.dumps(brief,ensure_ascii=False,indent=2),encoding='utf-8')
    if not baseline:
        add('info','NO_BASE',0,'未提供原稿，未做改写前后一致性对照。')
        return
    original=strip_title(parse(baseline.read_text(encoding='utf-8-sig')))
    old=sections(original)
    omit=cfg.get('omit',{})
    if not isinstance(omit,dict) or any(not k.isdecimal() or str(int(k))!=k or int(k) not in old
        or old[int(k)][0] not in ('Place','Detail') or not isinstance(v,str) or not v.strip() for k,v in omit.items()):
        raise ValueError('omit 必须逐项指定原稿经历或要点的段号和取舍理由。')
    omitted={int(k):v.strip() for k,v in omit.items()}
    links,used=match(old,now,cfg.get('pairs',{}),omitted)
    if set(omitted)&used:raise ValueError('同一段不得同时标记保留和舍弃。')
    stats['planned_omissions']=sorted(omitted)
    changes=[]
    for n,(kind,v,scope) in now.items():
        if kind in ('Person','Contact'):
            if v!=old[n][1]:add('review','HEADER',n,'姓名或联系栏已改变，复核是否为预期脱敏。')
            continue
        js=links.get(n,[])
        dest=' '.join(v)
        src=' '.join(' '.join(old[j][1]) for j in js)
        if not js:
            add('review','NO_MATCH',n,'原稿缺少可对照条目，请确认来源。')
        else:
            if kind=='Detail' and any(old[j][2]!=scope for j in js):
                add('review','SCOPE',n,'核对这项成果所属的单位或项目。')
            if kind=='Place':
                ov=old[js[0]][1]
                if list(map(clean,v[1:]))!=list(map(clean,ov[1:])):
                    add('error','DATE',n,'起止日期与原稿不符。')
                if clean(ov[0])!=clean(v[0]):add('review','ROLE',n,'核实单位、岗位或学历名称的改写。')
            review_pair(src,dest,n,add)
        if src!=dest or js!=[n]:
            changes.append({'paragraph':n,'from':js,'before':src,'after':dest,'reason':cfg.get('reasons',{}).get(str(n),'')})
    for j,(kind,v,scope) in old.items():
        if j not in used and kind in ('Place','Detail'):
            if j not in omitted:
                add('review','DROPPED',0,f'原稿第 {j} 段未匹配，核实删减。')
            changes.append({'paragraph':None,'from':[j],'before':' '.join(v),'after':'',
                            'reason':omitted.get(j,''),'planned':j in omitted})
    (out/'changes.json').write_text(json.dumps(changes,ensure_ascii=False,indent=2),encoding='utf-8')
