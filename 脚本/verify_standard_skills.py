"""Run focused character tests and publish explicit skill-to-test evidence."""
import json
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'测试')]
PREFIXES=dict(zip(
    '苦肉 青囊 制衡 结姻 仁德 武圣 倾国 急救 龙胆 蛇矛 国色 奇袭 裸衣 天香 反馈 集智 枭姬 天妒 连营 克己 英姿 耀武 烈弓 马术 咆哮 奇才 谦逊 无双 红颜 妄尊 洛神 奸雄 鬼才 刚烈 铁骑 流离 同疾 遗计 反间 青龙 青釭'.split(),
    'kurou qingnang zhiheng jieyin rende wusheng qingguo jijiu longdan shemao guose qixi luoyi tianxiang fankui jizhi xiaoji tiandu lianying keji yingzi yaowu liegong mashu paoxiao qicai qianxun wushuang hongyan wangzun luoshen jianxiong guicai ganglie tieqi liuli tongji yiji fanjian qinglong qinggang'.split()))


class Evidence(unittest.TextTestResult):
    def __init__(self,*args): super().__init__(*args); self.passed=[]
    def addSuccess(self,test): self.passed.append(test.id()); super().addSuccess(test)


def main():
    suite=unittest.TestSuite()
    for module in ['test_standard_models','test_timing_usage','test_runtime_compiler','test_review_followup']:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(module))
    result=unittest.TextTestRunner(resultclass=Evidence).run(suite)
    index=json.loads((ROOT/'武将建模/运行角色索引.json').read_text(encoding='utf8'))
    characters=[]
    for row in index['characters']:
        model=json.loads((ROOT/'武将建模'/row['path']).read_text(encoding='utf8'))
        skills=[]
        for skill in model['skills']:
            prefix=PREFIXES[skill['name']]
            tests=[t for t in result.passed if t.rsplit('.',1)[-1].startswith('test_'+prefix+'_')]
            if not tests: raise RuntimeError('Missing successful minimal test: '+skill['name'])
            skills.append({'name':skill['name'],'skill_id':skill['skill_id'],'activation_type':skill['activation_type'],
                'timing':skill['timing'],'passed_minimal_tests':tests,'status':'PASS'})
        characters.append({'template_id':row['template_id'],'skills':skills})
    report={'tests_run':result.testsRun,'passed':result.wasSuccessful(),'characters':characters,
        'scope':'Explicit named minimal skill tests, not exhaustive rule certification or AI coverage',
        'general_count':len(characters),'skill_count':sum(len(c['skills']) for c in characters)}
    path=ROOT/'武将建模/世界/标包逐技能验收.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    if not result.wasSuccessful(): raise SystemExit(1)


if __name__=='__main__': main()
