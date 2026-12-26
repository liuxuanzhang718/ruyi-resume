"""Select spacing using actual page count, never rewrite facts to satisfy geometry."""
import json, tempfile, zipfile
from pathlib import Path


def generate(args,build,audit):
    if args.output.suffix.lower()!='.docx':
        raise ValueError('输出文件名应以 .docx 结尾。')
    variants=['balanced'] if args.density=='auto' else [args.density]
    trials=[]
    for mode in variants:
        temp=Path(tempfile.mkdtemp(prefix='layout-',dir=args.output.parent))
        file=temp/'candidate.docx'
        build(args.source,file,args.photo,mode)
        if args.photo:
            with zipfile.ZipFile(file) as z:
                media = [n for n in z.namelist() if n.startswith('word/media/portrait.')]
                if len(media)!=1 or z.read(media[0])!=args.photo.read_bytes():
                    raise ValueError('导出照片与输入不一致，已停止。')
        rc=audit(file,args.public,args.pages,args.baseline,args.policy,args.jd)
        report=next(temp.glob('review-*/report.json'))
        result=json.loads(report.read_text(encoding='utf-8'))
        st=result['stats']
        pages=st.get('pages')
        bottom=st.get('bottom_gap_pt',[0])[-1]
        layout=sum(item['code'] in {'ORPHAN','CLIP','WRAP','SPLIT','MARGIN','SHORT_END','DATE_WRAP','DATE_ALIGN','PORTRAIT','PHOTO_BOX','PHOTO_RULE','RULE_RENDER','RULE'} for item in result['issues'])
        rank=(not pages,max(0,(pages or 0)-args.pages),layout,abs(bottom-55) if pages==1 else 0)
        trials.append((rank,file,report,rc,mode))
        if args.density=='auto' and mode=='balanced' and pages:
            if pages>args.pages or (pages==1 and bottom<42):variants.append('compact')
            # Keep the standard line spacing even when the last section is short.
            # Only an explicit request for open spacing should expand a page.
    _,chosen,report,rc,mode=min(trials,key=lambda item:item[0])
    with args.output.open('xb') as dst:dst.write(chosen.read_bytes())
    print('选用',mode,'｜最终核查目录',report.parent)
    return rc
