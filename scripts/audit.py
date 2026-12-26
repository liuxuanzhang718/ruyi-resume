"""Audit a generated document in a fresh local directory, keeping edits under user control."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from layout import render
from prose import check

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def read_doc(data,add):
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if any(i.filename.endswith('vbaProject.bin') or i.filename.startswith('word/embeddings/') for i in z.infolist()):
            raise ValueError('只处理本助手生成的普通 Word 文档。')
        for file in z.namelist():
            if file.endswith('.rels') and any(e.get('TargetMode')=='External' for e in ET.fromstring(z.read(file))):
                raise ValueError('文件含外部引用，请使用本助手生成的本地副本。')
        root=ET.fromstring(z.read('word/document.xml'))
        styles=ET.fromstring(z.read('word/styles.xml'))
    definitions={s.get(W+'styleId'):s for s in styles.findall(W+'style')}
    body=root.find(W+'body')
    if body is None or body.find(W+'tbl') is not None:
        raise ValueError('此工具只核对随包单栏模板。')
    rows=[]
    for i,p in enumerate(body.findall(W+'p'),1):
        st=p.find(W+'pPr/'+W+'pStyle')
        key=st.get(W+'val') if st is not None else ''
        if key not in ('Person','Contact','Place','Block','Detail') or key not in definitions:
            raise ValueError('未识别到原版样式，请按实际模板检查。')
        runs=p.findall(W+'r')
        text=''.join('\t' if e.tag==W+'tab' else e.text or '' for e in p.iter() if e.tag in (W+'t',W+'tab'))
        vals=[text.strip()]
        if key=='Detail':
            if p.find('.//'+W+'numPr') is None:
                add('review','BULLET',i,'缺少分点格式。')
            b=runs[0].find('.//'+W+'b') if runs else None
            if b is None or b.get(W+'val') in ('0','false','off'):
                add('review','BOLD',i,'小标题缺少加粗。')
            if runs and ''.join(t.text or '' for t in runs[0].iter(W+'t')).endswith('：'):
                head=''.join(t.text or '' for t in runs[0].iter(W+'t'))
                vals=[head,text[len(head):].strip()]
            elif '　' in text:
                vals=[s.strip() for s in text.split('　',1)]
            else:
                add('review','SUBTITLE',i,'未找到小标题与正文的分隔。')
        if key=='Place':
            vals=[s.strip() for s in text.split('\t',1)]
            if len(vals)==2 and not any(t.get(W+'val')=='right' for t in definitions[key].iter(W+'tab')):
                add('error','TAB',i,'经历样式缺少日期右对齐制表位。')
        if key=='Block':
            rule=definitions[key].find('.//'+W+'bottom')
            if rule is None or rule.get(W+'val')!='double' or rule.get(W+'sz')!='6':
                add('review','RULE',i,'栏目标题下应为 两条 0.75 磅细线，中间留白。')
        if key in ('Person','Block','Place'):
            bold=definitions[key].find(W+'rPr/'+W+'b')
            if bold is None or bold.get(W+'val') in ('0','false','off'):
                add('review','BOLD',i,'核对姓名、栏目和经历首行加粗。')
        if not all(vals):
            raise ValueError(f'第 {i} 段有空字段。')
        rows.append((key,vals))
    if [k for k,_ in rows[:2]]!=['Person','Contact'] or len(rows)<4:
        raise ValueError('简历结构不完整。')
    return rows


def audit(path,public=False,pages=1,baseline=None,policy=None,jd=None):
    path=Path(path).resolve()
    data=path.read_bytes()
    issues=[]
    def add(level,code,index,why):
        issues.append(dict(level=level,code=code,paragraph=index,message=why))
    stats={'sha256':hashlib.sha256(data).hexdigest(),'target_pages':pages}
    doc=path.suffix.lower()=='.docx'
    if doc:
        rows=read_doc(data,add)
    elif path.suffix.lower()=='.txt':
        source=data.decode('utf-8-sig')
        if re.search(r'^(?:姓名|联系|栏目|经历|要点)｜',source,re.M):
            from fill_resume import parse
            rows=parse(source)
        else:
            rows=[('Text',[s.strip()]) for s in source.splitlines() if s.strip()]
        if not rows:
            raise ValueError('文本为空。')
    else:
        raise ValueError('请提供本模板生成的 DOCX 或 UTF-8 TXT。')
    stats['paragraphs']=len(rows)
    clean=[(k,[v[0].rstrip('：')]+v[1:]) if k=='Detail' else (k,v) for k,v in rows]
    check(clean,add,public)
    stats['has_photo']=doc and b'word/media/portrait.' in data
    out=Path(tempfile.mkdtemp(prefix='review-',dir=path.parent))
    from compare import compare
    if public and stats['has_photo']:
        add('error','PHOTO',0,'公开版含照片，需要另行确认或移除。')
    compare(rows,baseline,policy,jd,out,add,stats)
    if doc:
        try:
            render(path,out,rows,add,stats,pages)
        except (OSError,ValueError,subprocess.SubprocessError,ET.ParseError) as err:
            add('missing','RENDER',0,'渲染未完成，改用其他工具检查。'+type(err).__name__)
        if path.read_bytes()!=data:
            add('error','CHANGED',0,'文件在检查期间变化，请重新检查。')
    else:
        stats['scope']='仅检查文本'
    if any(k=='Detail' for k,_ in rows):
        outline=[]
        cost=stats.get('paragraph_lines',{})
        for i,(k,v) in enumerate(clean,1):
            if k in ('Block','Place','Detail'):
                outline.append({'paragraph':i,'kind':k,'title':v[0],'lines':cost.get(str(i))})
        (out/'headings.json').write_text(json.dumps(outline,ensure_ascii=False,indent=2),encoding='utf-8')
    levels={x['level'] for x in issues}
    status=1 if 'error' in levels else 2 if 'missing' in levels else 3 if 'review' in levels else 0
    message=['程序检查未报异常，仍需审稿','存在明确问题','有检查未完成','有项目需要复核'][status]
    report={'status':status,'summary':message,'stats':stats,'issues':issues}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(message,'—',out)
    print('页数',stats.get('pages','未检验'),'｜预览',stats.get('images',0),'｜记录',len(issues))
    for issue in issues[:12]:
        print(issue['code'],issue['paragraph'] or '全文',issue['message'])
    print('请核对原始事实与自然表达，文件需逐页查看。')
    return status


def options(cli):
    cli.add_argument('--baseline',type=Path,help='原始简历，同格式 UTF-8 文本')
    cli.add_argument('--jd',type=Path,help='用户提供的岗位描述 UTF-8 文本')
    cli.add_argument('--policy',type=Path,help='事实映射与重点内容 JSON')
    cli.add_argument('--public',action='store_true',help='额外检查公开版中的手机号和邮箱')
    cli.add_argument('--pages',type=int,default=1,help='用户要求的最大页数，默认 1')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('path',type=Path)
    options(cli)
    args=cli.parse_args()
    if args.pages<1:
        cli.error('页数至少为 1。')
    try:
        raise SystemExit(audit(args.path,args.public,args.pages,args.baseline,args.policy,args.jd))
    except (ValueError,OSError,zipfile.BadZipFile,ET.ParseError,KeyError) as exc:
        cli.error(str(exc))
