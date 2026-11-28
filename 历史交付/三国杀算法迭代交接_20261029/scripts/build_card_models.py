"""Compile the user supplied pool into shared card contracts and audit sources."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import hashlib
from world_model.card_models import ROOT, build_models

def main():
    path=ROOT/'cards/golden_2v2.json'
    catalog=json.loads(path.read_text(encoding='utf-8'))
    data=build_models(catalog)
    folder=ROOT/'模型/卡牌';folder.mkdir(parents=True,exist_ok=True)
    def save(name,obj):
        (folder/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    save('运行时卡牌模型.json',data)
    save('卡牌.source.json',{'schema_version':'card-authoring/2.0','source_file':str(path.relative_to(ROOT)),
        'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'catalog_source':catalog.get('source'),
        'definitions':catalog['cards'],'copies':catalog['copies'],
        'precedence':'用户确认规则 > 当前引擎执行规则 > 牌库摘要；原始冲突和星号未核验状态保留'})
    rows=['# 160张实体牌与43种虚拟牌建模','',
          '实体副本共160张，43个牌名。每种牌共享一个规则模板及一个虚拟模板；虚拟模板不授予发动权限。',
          '花色、点数、颜色为实例属性；有效属性由角色和场景修正。拼点使用实体手牌的有效点数，虚拟未定点数不得视为0。',
          '转换牌默认无花色、点数未定；颜色由转换声明，同色材料保留颜色，红黑混合无色。无材料默认无色，具体技能可声明例外。',
          '规则模板通过rule_ref与实体关联，通过virtual_template_id与虚拟关联。引擎沿用统一事件执行器；装备效果节点及延时判定节点单独列出。',
          '虚拟装备已建模板，但当前执行器不支持持续装备载体；延时虚拟锦囊要求一张实体载体。未开放的路径不会伪装成合法动作。',
          '牌库来源存在的待截图核验及规则摘要冲突保留在source档案，建模不等于小游戏实机核验。','',
          '|牌名|数量|类别|虚拟执行支持|','|---|---:|---|---|']
    for c,v in zip(catalog['cards'],data['virtual_templates']):rows.append(f"|{c['display_name']}|{c['quantity']}|{c['card_type']}|{v['execution_support']}|")
    (folder/'建模说明.md').write_text('\n'.join(rows)+'\n',encoding='utf-8')
    print(json.dumps({'physical':len(data['physical_instances']),'rules':len(data['rules']),'virtual':len(data['virtual_templates'])}))

if __name__=='__main__':main()
