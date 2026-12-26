"""Render a locally generated Ruyi document and check the resulting page coordinates."""
from pathlib import Path
import os, re, sys, shutil, tempfile, subprocess, unicodedata
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape


def tool(name):
    native = Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/native'
    candidates = [shutil.which(name)]
    if name=='soffice':
        candidates += [shutil.which('libreoffice'), '/Applications/LibreOffice.app/Contents/MacOS/soffice',
                       native/'libreoffice-headless/libreoffice/LibreOfficeDev.app/Contents/MacOS/soffice',
                       Path(os.getenv('ProgramFiles','C:/Program Files'))/'LibreOffice/program/soffice.exe']
    else:
        candidates += [native/'poppler/poppler/bin'/name, native/'poppler/bin'/name, Path('/opt/homebrew/bin')/name]
    return next((str(p) for p in candidates if p and Path(p).is_file()), None)


def run(cmd,env=None):
    return subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=90,env=env).stdout


def normalize(s):
    return re.sub(r'[\s•●\uf0b7\u200b\u00ad]', '',unicodedata.normalize('NFKC',s))


def physical_lines(page):
    words = []
    for word in page.findall('.//{*}word'):
        txt = normalize(word.text or '')
        if txt:
            a,b,c,d = [float(word.attrib[k]) for k in ('xMin','yMin','xMax','yMax')]
            words.append(((b+d)/2, a, c, txt, b, d))
    groups = []
    for word in sorted(words):
        if not groups or word[0]-groups[-1][0][0]>4:
            groups.append([])
        groups[-1].append(word)
    for group in groups:
        g = sorted(group,key=lambda t:t[1])
        yield (''.join(t[3] for t in g), min(t[1] for t in g), max(t[2] for t in g),
               min(t[4] for t in g), max(t[5] for t in g))


def geometry(root, rows, add, stats, target):
    pages = root.findall('.//{*}page')
    stats['pages'] = len(pages)
    if not pages:
        raise ValueError('没有可读取的 PDF 页面。')
    if len(pages)>target:
        add('error','PAGES',0,f'实测 {len(pages)} 页，目标最多 {target} 页。先删重复和低相关内容。')
    stream = ''
    lines = []
    for pno,page in enumerate(pages,1):
        w,h = (float(page.attrib[k]) for k in ('width','height'))
        physical = list(physical_lines(page))
        if physical:
            stats.setdefault('bottom_gap_pt', []).append(round(h-max(l[4] for l in physical),1))
            if pno==1 and stats.get('has_photo') and any(t<79 and r>478 for s,x,r,t,b in physical):
                add('review','PORTRAIT',0,'页首文字可能与证件照重叠，请看预览。')
        if not physical:
            add('error','BLANK',0,f'第 {pno} 页无可读取文字，检查空页或字体。')
        for s,x,r,t,b in physical:
            if x<0 or r>w+1 or t<0 or b>h+1:
                add('error','CLIP',0,f'第 {pno} 页文字越过纸边。')
            elif x<34 or r>w-34 or t<23 or b>h-23:
                add('review','MARGIN',0,f'第 {pno} 页文字过于靠近纸边，检查溢出。')
            lines.append((len(stream),len(stream)+len(s),pno,x,r,w))
            stream+=s
    if re.search(r'[\ufffd\u25a1]',stream):
        add('error','GLYPH',0,'页面含方框或替代字符，检查字体与原文。')
    cursor=0
    prev=None
    mapped=0
    for i,(style,values) in enumerate(rows,1):
        text=normalize(''.join(values))
        at=stream.find(text,cursor)
        if at<0 or not text:
            add('review','UNMAPPED',i,'无法精确匹配 PDF 文字，请对照预览核查是否缺字或断行。')
            prev=None
            continue
        cursor=at+len(text)
        seg=[l for l in lines if l[1]>at and l[0]<cursor]
        stats.setdefault('paragraph_lines',{})[str(i)]=len(seg)
        mapped+=1
        first,last=seg[0],seg[-1]
        if prev and prev[0] in ('Block','Place') and prev[1]!=first[2]:
            add('error','ORPHAN',i-1,'标题与下段分在两页，调整分页。')
        prev=(style,last[2])
        if first[2]!=last[2]:
            add('review','SPLIT',i,'同一段跨页，优先压缩该条。')
        if style in ('Contact','Person','Block','Place') and len(seg)>1:
            add('review','WRAP',i,'首行或标题折行，检查公司名、岗位和日期。')
        if style=='Place' and len(values)>1:
            if cursor-len(normalize(values[1]))>=first[1]:
                add('error','DATE_WRAP',i,'日期已挤到下一行，缩短首行或调整排版。')
            if abs(last[5]-last[4]-42.8)>5:
                add('review','DATE_ALIGN',i,'日期右端偏离模板制表位，检查右对齐。')
        if style in ('Person','Contact') and abs(first[3]+first[4]-first[5])>10:
            add('review','CENTER',i,'姓名或联系栏偏离页心。')
        if style=='Detail' and len(seg)>1:
            if cursor-last[0]<=5:
                add('review','SHORT_END',i,'末行只有几个字，尝试精简到上一行。')
            if len(seg)>2:
                add('review','LONG',i,f'该要点占 {len(seg)} 行，检查是否可以精简。')
    stats['mapped_paragraphs']=mapped
    if mapped!=len(rows) or stream!=''.join(normalize(''.join(v)) for _,v in rows):
        add('review','TEXT_DIFF',0,'渲染文字与原文未完全对齐，页面定位结果仅供参考。')
    stats['coordinate_check']=True


def read_bars(data,dpi=144):
    """Detect full-width lines on a private grayscale Poppler render."""
    head=re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\r?\n',data)
    if not head:raise ValueError('灰度图格式不符')
    w,h=map(int,head.groups())
    pix=data[head.end():]
    if len(pix)!=w*h:raise ValueError('灰度图尺寸不符')
    groups=[]
    table=bytes([1 if i<100 else 0 for i in range(256)])
    for y in range(h):
        line=pix[w*y:w*(y+1)].translate(table)
        if line.count(1)<0.78*w:continue
        if not groups or y>groups[-1][1]+1:
            groups.append([y,y,line.find(b'\x01'),line.rfind(b'\x01')+1])
        else:
            groups[-1][1]=y
    scale=72.0/dpi
    return [[left*scale,(a+b+1)*scale/2,(right-left)*scale,(b-a+1)*scale] for a,b,left,right in groups]


def double_rules(bars,count):
    if len(bars)!=2*count:return False
    for a,b in zip(bars[::2],bars[1::2]):
        if a[0]!=b[0]:return False
        for _,x,y,width,thickness in (a,b):
            if abs(x-42.55)>2 or abs(width-510.2)>3 or not .5<=thickness<=1.0:return False
        gap=b[2]-a[2]-(a[4]+b[4])/2
        if not .25<=gap<=1.25 or abs(a[1]-b[1])>1 or abs(a[3]-b[3])>1:return False
    return True


def audit_bars(exe,pdf,rows,add,stats):
    bars=[]
    for i in range(1,stats.get('pages',1)+1):
        raw=run([exe,'-gray','-r','288','-f',str(i),'-l',str(i),'-singlefile',str(pdf)])
        for bar in read_bars(raw,288):bars.append([i]+bar)
    stats['rules_page_x_y_width_height_pt']=bars
    stats['double_rules_ok']=double_rules(bars,sum(k=='Block' for k,v in rows))
    if not stats['double_rules_ok']:
        add('review','RULE_RENDER',0,'检查每个栏目是否有两条平行细线，中间必须有白隙。')
    if bars and 'photo_box_pt' in stats:
        x,y,w,h=stats['photo_box_pt']
        if y+h>bars[0][2]-bars[0][4]/2+0.5:
            add('review','PHOTO_RULE',1,'照片下沿可能遮盖第一道横线。')


def render(doc, out, rows, add, stats, target):
    office=tool('soffice')
    if not office:
        add('missing','RENDER',0,'缺少 LibreOffice，请用 Word 导出并逐页检查。')
        return
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp).resolve()
        env=os.environ.copy()
        if sys.platform=='darwin' and 'FONTCONFIG_FILE' not in env:
            cfg=temp/'fonts.conf'
            cfg.write_text('<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir><dir>/Applications/Microsoft Word.app/Contents/Resources/DFonts</dir><alias><family>SimSun</family><accept><family>Songti SC</family></accept></alias><dir>~/Library/Fonts</dir><cachedir>'+escape(str(temp/'cache'))+'</cachedir></fontconfig>',encoding='utf-8')
            env['FONTCONFIG_FILE']=str(cfg)
        shutil.copyfile(doc,temp/'preview.docx')
        run([office,'-env:UserInstallation='+(temp/'profile').as_uri(),'--headless','--convert-to','pdf','--outdir',str(temp),str(temp/'preview.docx')],env)
        pdf=out/'preview.pdf'
        shutil.copyfile(temp/'preview.pdf',pdf)
    stats['renderer']='LibreOffice'
    if stats.get('has_photo'):
        inspector=tool('pdftohtml')
        if inspector:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    # Keep any extracted media in temporary storage.
                    target_xml=Path(tmp)/'position.xml'
                    run([inspector,'-xml','-zoom','1','-f','1','-l','1',str(pdf),str(target_xml)])
                    boxes=ET.parse(target_xml).findall('.//image')
                    if len(boxes)!=1:
                        add('review','PHOTO_BOX',1,'未在首页找到唯一的证件照，需查看预览。')
                    else:
                        x,y,w,h=(float(boxes[0].attrib[a]) for a in ('left','top','width','height'))
                        stats['photo_box_pt']=[x,y,w,h]
                        if x<471 or x+w>568 or y<0 or y+h>81 or min(w,h)<24:
                            add('review','PHOTO_BOX',1,'请核对照片与页边及第一道横线的距离。')
            except (OSError,ValueError,ET.ParseError,KeyError,subprocess.SubprocessError):
                add('info','PHOTO_MANUAL',1,'无法读取图片位置，请查看首页原图。')
        else:
            add('info','PHOTO_MANUAL',1,'请查看预览中的证件照。')
    for name in ('pdftotext','pdffonts','pdftoppm'):
        exe=tool(name)
        if not exe:
            add('missing',name,0,'缺少 '+name+'，对应检查未执行。')
            continue
        try:
            if name=='pdftotext':
                root=ET.fromstring(run([exe,'-bbox-layout','-enc','UTF-8',str(pdf),'-']))
                geometry(root,rows,add,stats,target)
            elif name=='pdffonts':
                fonts=run([exe,str(pdf)]).decode('utf-8','replace')
                if any(re.search(r'[一-鿿]',''.join(v)) for _,v in rows) and not re.search(
                    r'song|sung|ming|hei|pingfang|yahei|dengxian|cjk|fang|simkai|kai[tus]|wqy|sourcehan|simsun|hiragino|notosanssc|notoserifsc|msung|heisei|wenquanyi|droidsansfallback|sarasa|arialunicodems',fonts,re.I):
                    add('review','FONT',0,'没有识别到常见中文字体，打开预览检查空白、方框或替代字。')
            else:
                run([exe,'-png','-scale-to','1560',str(pdf),str(out/'page')])
                stats['images']=len(list(out.glob('page-*.png')))
                if not stats['images'] or stats['images']!=stats.get('pages',stats['images']):
                    add('missing','IMAGES',0,'预览数量异常，核对每页 PDF。')
                audit_bars(exe,pdf,rows,add,stats)
        except (OSError,ValueError,ET.ParseError,subprocess.SubprocessError) as err:
            add('missing',name,0,name+' 失败，需另行核对。'+type(err).__name__)
