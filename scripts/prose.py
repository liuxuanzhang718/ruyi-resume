"""Flag leaked contact details, placeholders and identical sentences. Style is reviewed in context."""
import re
RESIDUE = re.compile(r'\[(?:学校名称|公司全称|关键能力.|专业|年\.月.*?|填写.*?|待.*?|项目名称|学历|时间|荣誉奖项|补充信息|具体工作.*?)\]|待核实|待补充|请替换|示例词|XXX|X[%％]|TODO|\*\*|```|作为一个?AI|以下是.{0,8}简历|小标题[：:]|改写建议[：:]|证据等级[：:]|可迁移能力[：:]|建议写法[：:]|引导语[：:]')
PHONE = re.compile(r'(?<!\d)1[3-9](?:[ -]?\d){9}(?!\d)|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}')
def check(rows, add, public=False):
    seen = {}
    headings = {}
    for i, (style, parts) in enumerate(rows, 1):
        whole = ''.join(parts)
        if RESIDUE.search(whole):
            add('error', 'RESIDUE', i, '清除示例占位、Markdown 或编辑提示。')
        if public and PHONE.search(whole):
            add('error', 'PRIVACY', i, '公开版疑似含手机号或邮箱，请脱敏。')
        if style in ('Person', 'Contact') and re.search(r'\[(姓名|手机号码|常用邮箱)\]', whole):
            if not public:
                add('info', 'CONTACT', i, '保留了个人信息占位，正式投递前补齐。')

        if style in ('Block','Place'):
            headings.clear()
        if style=='Detail':
            title=re.sub(r'\s+','',parts[0].rstrip('：:'))
            if title in headings:
                add('review','SAME_TITLE',i,'同一经历的小标题与第 %d 段相同。判断能否合并或区分能力。'%headings[title])
            headings[title]=i
        if style in ('Detail','Text'):
            sentence = re.sub(r'\s+', '', parts[-1])
            if sentence in seen:
                add('review','DUPLICATE',i,'与第 %d 段正文相同，核对来源与用途。' % seen[sentence])
            seen[sentence]=i
