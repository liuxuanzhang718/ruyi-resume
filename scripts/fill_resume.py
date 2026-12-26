"""Fill the bundled Word template from UTF-8 text, using only Python 3.8+."""
import argparse
from io import BytesIO
from pathlib import Path
import re
from xml.dom import minidom
from zipfile import ZipFile, BadZipFile

TEMPLATE = Path(__file__).resolve().parent.parent / 'assets' / 'resume.docx'
DOC = 'word/document.xml'


def parse(source):
    header = {'姓名': '[姓名]', '联系': '[手机号码]　　　[常用邮箱]'}
    seen = set()
    rows = []
    section = None
    for number, raw in enumerate(source.splitlines(), 1):
        if not raw.strip():
            continue
        fields = [s.strip() for s in raw.split('｜')]
        key, values = fields[0], fields[1:]
        sizes = {'姓名': (1,), '联系': (1,), '栏目': (1,), '经历': (1, 2), '要点': (2,)}
        if key not in sizes or len(values) not in sizes[key] or not all(values):
            raise ValueError(f'第 {number} 行字段有误。用全角竖线分隔，未知日期请省略整个日期字段。')
        if re.search(r'[\x00-\x1f\ufffe\uffff]', raw):
            raise ValueError(f'第 {number} 行含控制字符，请用空格代替。')
        if key in header:
            if key in seen or section:
                raise ValueError(f'第 {number} 行重复或错放了姓名或联系栏。')
            seen.add(key)
            header[key] = values[0]
            continue
        if key == '栏目':
            if rows and rows[-1][0] == 'Block':
                raise ValueError(f'第 {number} 行前有空栏目。')
            section = values[0]
        elif not section:
            raise ValueError(f'第 {number} 行缺少所属栏目。')
        rows.append(({'栏目': 'Block', '经历': 'Place', '要点': 'Detail'}[key], values))
    if not rows or rows[-1][0] == 'Block':
        raise ValueError('缺少正文或最后一个栏目为空。')
    return [('Person', [header['姓名']]), ('Contact', [header['联系']])] + rows


def fill(xml, rows):
    dom = minidom.parseString(xml)
    body = dom.getElementsByTagName('w:body')[0]
    section = body.getElementsByTagName('w:sectPr')[0]
    models = {}
    for p in list(body.getElementsByTagName('w:p')):
        style = p.getElementsByTagName('w:pStyle')[0].getAttribute('w:val')
        models.setdefault(style, p)
        body.removeChild(p)
    expected = []
    for style, values in rows:
        p = models[style].cloneNode(True)
        data = list(values)
        if style == 'Place' and len(data) == 1:
            for run in list(p.getElementsByTagName('w:r'))[1:]:
                p.removeChild(run)
        if style == 'Detail':
            data[0] = data[0].rstrip('：:') + '：'
        slots = p.getElementsByTagName('w:t')
        if len(slots) != len(data):
            raise ValueError('模板段落结构已改变，请改用原始模板。')
        for t, value in zip(slots, data):
            t.firstChild.data = value
            expected.append(value)
        body.insertBefore(p, section)
    result = dom.toxml(encoding='UTF-8')
    check = minidom.parseString(result)
    if [n.firstChild.data for n in check.getElementsByTagName('w:t')] != expected:
        raise ValueError('正文回读不一致，已停止写入。')
    return result


def build(source, output, photo=None, density="balanced"):
    if output.suffix.lower() != '.docx':
        raise ValueError('输出文件名应以 .docx 结尾。')
    rows = parse(source.read_text(encoding='utf-8-sig'))
    buf = BytesIO()
    with ZipFile(TEMPLATE) as old, ZipFile(buf, 'w') as new:
        from portrait import spacing, embed
        files={name:old.read(name) for name in old.namelist()}
        files[DOC]=fill(files[DOC],rows)
        spacing(files,density)
        if photo:
            embed(files,photo)
        for name,payload in files.items():
            new.writestr(name,payload,compress_type=8)
    with ZipFile(buf) as check:
        if check.testzip() is not None:
            raise ValueError('文件完整性校验失败。')
    with output.open('xb') as dst:
        dst.write(buf.getvalue())


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description='将茹伊简历导入文本套入原 Word 模板，另存为新文件。')
    cli.add_argument('source', type=Path)
    cli.add_argument('output', type=Path)
    from audit import audit, options
    options(cli)
    cli.add_argument('--photo',type=Path,help='用户确认的 JPEG 或 PNG 证件照')
    cli.add_argument('--require-photo',action='store_true',help='私用带照版本缺照片时停止，避免交付无照稿')
    cli.add_argument('--density',choices=['auto','balanced','open','compact'],default='auto')
    args = cli.parse_args()
    if args.pages < 1:
        cli.error('页数至少为 1。')
    try:
        if args.require_photo and not args.photo:
            cli.error('本次要求带照。请提供已确认的原始证件照路径。')
        if args.photo and args.public:
            cli.error('公开版不嵌入照片。')
        if args.output.exists():
            raise FileExistsError()
        from finish_doc import generate
        raise SystemExit(generate(args,build,audit))
    except FileExistsError:
        cli.error('目标文件已存在，请换一个新文件名。')
    except (ValueError, OSError, BadZipFile) as exc:
        cli.error(str(exc))
