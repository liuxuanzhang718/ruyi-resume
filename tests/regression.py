"""Run locally with Python 3.8+. Synthetic examples only."""
import sys,tempfile,unittest,json,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from compare import review_pair,compare
from fill_resume import parse,build
from audit import read_doc
from prose import check


class Guard(unittest.TestCase):
    def setUp(self):
        self.codes=[]
        self.log=lambda l,c,n,msg:self.codes.append(c)
        self.src='栏目｜校内项目\n经历｜校报，编辑｜2024.09–2025.01\n要点｜读者调研｜访谈 6 名学生，调整选题。\n要点｜排版｜核对校报样张。'

    def diff(self,a,b):
        review_pair(a,b,1,self.log)
        return self.codes

    def test_pp(self):
        self.assertIn('UNIT_OR_BASIS',self.diff('比目标高7个百分点','增长7%'))

    def test_base(self):
        self.assertIn('UNIT_OR_BASIS',self.diff('续费率提升至15%','续费率提升15%'))

    def test_sign(self):
        self.assertIn('UNIT_OR_BASIS',self.diff('增长8%','下降8%'))

    def test_referral(self):
        self.assertIn('REFERRAL',self.diff('收到转介绍','通过转介绍获得新客户'))

    def test_metric(self):
        self.assertIn('METRIC',self.diff('GMV 9万','营收9万'))

    def test_qualifier(self):
        self.assertIn('QUALIFIER',self.diff('约65%','65%'))

    def test_missing_photo(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'source.txt'
            f.write_text(self.src,encoding='utf-8')
            dest=f.with_suffix('.docx')
            cli=Path(__file__).resolve().parents[1]/'scripts/fill_resume.py'
            for args in (['--require-photo'],['--photo',str(f),'--public']):
                result=subprocess.run([sys.executable,'-B',str(cli),str(f),str(dest),*args],capture_output=True)
                self.assertEqual(result.returncode,2)
                self.assertIn('照',result.stderr.decode('utf-8'))
                self.assertFalse(dest.exists())

    def test_number(self):
        self.assertIn('NEW_NUMBER',self.diff('8名读者','18名读者'))

    def test_preserve(self):
        self.assertEqual(self.diff('高出目标近6个百分点，管理1,200件','高出目标近 6 个百分点，管理1200件'),[])

    def test_style(self):
        check([('Detail',['门店选品','根据退货记录调整选品，核对仓库库存。'])],self.log)
        self.assertFalse(self.codes)
        check([('Detail',['项目赋能','深度赋能销售团队。'])],self.log)
        self.assertFalse(self.codes)
        check([('Detail',['校对','核对样张。']),('Detail',['编辑','核对样张。'])],self.log)
        self.assertIn('DUPLICATE',self.codes)

    def test_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'a').write_text(self.src,encoding='utf-8')
            (d/'jd').write_text('参与读者调研，要求Excel。',encoding='utf-8')
            (d/'p').write_text(json.dumps({'protect':{'5':['选题']},'terms':['读者调研']}),encoding='utf-8')
            stats={}
            compare(parse(self.src.splitlines()[0]+'\n经历｜校报，编辑｜2024.08–2025.01\n要点｜读者调研｜访谈 6 名学生。'),d/'a',d/'p',d/'jd',d,self.log,stats)
            for c in ('DATE','DROPPED'):self.assertIn(c,self.codes)
            brief=json.loads((d/'reading.json').read_text(encoding='utf-8'))
            self.assertEqual(brief['jd_text'],'参与读者调研，要求Excel。')
            self.assertNotIn('jd_literals',stats)
            self.assertIn('选题',brief['legacy_notes']['protect']['5'])
            changes=json.loads((d/'changes.json').read_text(encoding='utf-8'))
            self.assertTrue(any('调整选题' in c['before'] and '调整选题' not in c['after'] for c in changes))

    def test_value_swapped(self):
        a='方案采纳率90%，续报率70%'
        self.assertIn('RATE_PAIR',self.diff(a,'方案采纳率70%，续报率90%'))

    def test_reordered_metrics(self):
        self.assertEqual([],self.diff('满意度95%，复购率37%','复购率37%，满意度95%'))

    def test_clients(self):
        self.assertIn('COUNT_SCOPE',self.diff('累计服务46个家庭','为46个家庭定制学习方案'))

    def test_contact(self):
        self.assertIn('COUNT_SCOPE',self.diff('对接58位学生','收到58名学生的有效反馈'))

    def test_keep_scope(self):
        self.assertEqual([],self.diff('对接58位学生及家长，收集反馈','收集反馈，共对接58名学生及家长'))

    def test_rule_measurement(self):
        from layout import read_bars
        white=b'\xff'*100
        line=b'\xff'*8+b'\x00'*84+b'\xff'*8
        self.assertEqual(read_bars(b'P5\n100 7\n255\n'+white+line*5+white),[[4,1.75,42,2.5]])

    def test_auto_density_short_content(self):
        from finish_doc import generate
        from types import SimpleNamespace
        import io,contextlib
        seen=[]
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            a=SimpleNamespace(output=d/'final.docx',source=None,photo=None,public=False,
                              density='auto',baseline=None,policy=None,jd=None,pages=1)
            def builder(src,file,photo,mode):
                seen.append(mode)
                file.write_text(mode)
            def audit(file,*args):
                path=file.parent/'review-stub'
                path.mkdir()
                (path/'report.json').write_text(json.dumps(dict(stats=dict(pages=1,bottom_gap_pt=[180]),issues=[])))
                return 0
            with contextlib.redirect_stdout(io.StringIO()):
                generate(a,builder,audit)
            self.assertEqual(seen,['balanced'])
            self.assertEqual(a.output.read_text(),'balanced')
            a.output=d/'explicit.docx'
            a.density='open'
            with contextlib.redirect_stdout(io.StringIO()):
                generate(a,builder,audit)
            self.assertEqual(a.output.read_text(),'open')

    def test_default_template(self):
        import zipfile,xml.etree.ElementTree as ET
        from fill_resume import TEMPLATE
        from audit import W
        with zipfile.ZipFile(TEMPLATE) as z:
            styles={n.get(W+'styleId'):n for n in ET.fromstring(z.read('word/styles.xml')).findall(W+'style')}
            self.assertFalse(any(n.startswith('word/media/') for n in z.namelist()))
            border=styles['Block'].find('.//'+W+'bottom')
            self.assertEqual((border.get(W+'val'),border.get(W+'sz')),('double','6'))
            for key in ('Detail','Place'):
                self.assertEqual(styles[key].find('.//'+W+'sz').get(W+'val'),'21')
                spacing=styles[key].find('.//'+W+'spacing')
                self.assertEqual(spacing.get(W+'line'),'300')
                self.assertEqual(spacing.get(W+'before','0'),'0')
                self.assertEqual(spacing.get(W+'after','0'),'0')
            self.assertEqual(styles['Block'].find('.//'+W+'spacing').get(W+'after','0'),'0')

    def test_double_lines(self):
        from layout import double_rules
        pair=[[1,42.5,79.625,510.25,.75],[1,42.5,81.125,510.25,.75]]
        self.assertTrue(double_rules(pair,1))
        self.assertFalse(double_rules(pair,2))
        self.assertFalse(double_rules([[1,42.5,80.5,510.25,2.5]],1))
        self.assertFalse(double_rules([pair[0],[1,42.5,80.375,510.25,.75]],1))
        self.assertFalse(double_rules([pair[0],[2,42.5,81.125,510.25,.75]],1))

    def test_title_review(self):
        entries=[('Detail',['活动执行','发放手册。']),('Detail',['活动执行','安排座位。'])]
        check(entries,self.log)
        self.assertIn('SAME_TITLE',self.codes)
        self.codes.clear()
        check(entries[:1]+[('Place',['另一项目'])]+entries[1:],self.log)
        self.assertEqual([],self.codes)

    def test_intentional_omission(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'a').write_text(self.src,encoding='utf-8')
            (d/'p').write_text(json.dumps({'omit':{'6':'与本次访谈岗位关联弱'}}),encoding='utf-8')
            compare(parse(self.src.rsplit('\n',1)[0]),d/'a',d/'p',None,d,self.log,{})
            self.assertNotIn('DROPPED',self.codes)
            change=json.loads((d/'changes.json').read_text(encoding='utf-8'))[-1]
            self.assertTrue(change['planned'])
            self.assertIn('访谈',change['reason'])

    def test_invalid_omission(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'a').write_text(self.src,encoding='utf-8')
            for policy in [{'omit':{'6':''}},{'omit':{'6':'无关'},'pairs':{'6':[6]}},{'omit':{'1':'不相关'}}]:
                (d/'p').write_text(json.dumps(policy),encoding='utf-8')
                with self.assertRaises(ValueError):
                    compare(parse(self.src),d/'a',d/'p',None,d,self.log,{})

    def test_blind_read(self):
        from audit import audit
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'a.txt').write_text(self.src,encoding='utf-8')
            with redirect_stdout(io.StringIO()):
                audit(d/'a.txt')
            raw=next(d.glob('review-*/headings.json')).read_text(encoding='utf-8')
            self.assertNotIn('访谈',raw)
            self.assertNotIn('姓名',raw)
            self.assertIn('读者调研',raw)

    def test_no_photo(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'source.txt'
            dest=f.with_suffix('.docx')
            f.write_text(self.src,encoding='utf-8')
            build(f,dest)
            rows=read_doc(dest.read_bytes(),self.log)
            self.assertEqual(rows[-1][1][0],'排版：')
            self.assertNotIn(b'portrait.',dest.read_bytes())
            with self.assertRaises(FileExistsError):build(f,dest)

if __name__=='__main__':unittest.main()
