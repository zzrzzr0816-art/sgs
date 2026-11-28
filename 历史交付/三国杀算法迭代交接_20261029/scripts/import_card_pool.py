"""Read this project's XLSX source using standard-library OOXML, without changing it."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
NS = {'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
SUITS = {'♠':'spade','♥':'heart','♣':'club','♦':'diamond'}
RANKS = {'A':1,'J':11,'Q':12,'K':13,**{str(i):i for i in range(2,11)}}
CONFLICTS = {
 '桃':['摘要称出牌阶段可对其他受伤角色使用，与当前开发文档及引擎仅自身普通治疗的执行范围不同，目标平台待核验。','救援每张回复1点，负体力不能保证一张脱离濒死。'],
 '闪':['摘要混用使用/打出并称通常仅回合外；依当前窗口区分语义，不能按回合禁止合法响应。'],
 '杀':['摘要称目标打出闪及每回合一杀；当前文档要求通常使用闪、杀额度按出牌阶段及来源计数。'],
 '铁索连环':['传导伤害须逐角色结算其修改器、濒死及死亡，不直接复制最终伤害值。'],
 '朱雀羽扇':['视为杀的转换适用范围需目标平台核验。'],
 '青龙偃月刀':['追杀的使用许可、次数计入及无距离限制须目标平台核验。']}

def read_sheets(path):
    with zipfile.ZipFile(path) as z:
        strings=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            strings=[''.join(n.itertext()) for n in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si',NS)]
        workbook=ET.fromstring(z.read('xl/workbook.xml'))
        relationships=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
        targets={r.attrib['Id']:r.attrib['Target'] for r in relationships}
        result={}
        for sheet in workbook.find('m:sheets',NS):
            rid=sheet.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']
            target=targets[rid]
            filename=target.lstrip('/') if target.startswith('/') else 'xl/'+target
            rows=[]
            for row in ET.fromstring(z.read(filename)).findall('m:sheetData/m:row',NS):
                values={}
                for cell in row.findall('m:c',NS):
                    value=cell.find('m:v',NS)
                    typ=cell.get('t')
                    if cell.find('m:f',NS) is not None:
                        continue # Totals are independently computed from underlying rows.
                    if typ=='inlineStr':
                        inline=cell.find('m:is',NS)
                        val=''.join(inline.itertext()) if inline is not None else None
                    elif value is None:
                        val=None
                    elif typ=='s':
                        val=strings[int(value.text)]
                    elif typ in {'str','e'}:
                        val=value.text
                    else:
                        val=float(value.text)
                        if val.is_integer(): val=int(val)
                    values[re.sub(r'\d','',cell.attrib['r'])]=val
                rows.append((int(row.attrib['r']),values))
            result[sheet.attrib['name']]=rows
        return result

def build_catalog(path):
    sheets=read_sheets(path)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    cards=[]; instances=[]
    for row,v in sheets['牌库清单']:
        if type(v.get('A')) is not int:
            continue
        name=v['B']; raw=v['J']; tokens=raw.split('、')
        counts=Counter()
        card_id=f'golden.card_{v["A"]:02d}'
        for index,token in enumerate(tokens,1):
            match=re.fullmatch(r'([♠♥♣♦])(A|[2-9]|10|J|Q|K)(\*)?',token.strip())
            if not match: raise ValueError(f'无法解析 J{row}: {token}')
            symbol,rank,star=match.groups(); suit=SUITS[symbol];counts[suit]+=1
            instances.append({'catalog_copy_id':f'{card_id}.copy_{index:02d}', 'card_id':card_id,
                'printed_name':name,'printed_suit':suit,'printed_rank':RANKS[rank],
                'color':'red' if suit in {'heart','diamond'} else 'black',
                'source_token':token,'verification_status':'pending_screenshot' if star else 'user_supplied',
                'source_cell':f'牌库清单!J{row}'})
        declared={suit:v.get(col) or 0 for col,suit in zip('FGHI',SUITS.values())}
        if len(tokens)!=v['E'] or any(counts[suit]!=declared[suit] for suit in SUITS.values()):
            raise ValueError(f'数量或花色不一致: {name}')
        cards.append({'card_id':card_id,'display_name':name,'card_type':v['D'],'quantity':v['E'],
            'suit_counts':declared,'rule_text':v['C'],'execution_status':'not_implemented_by_catalog',
            'rule_verification_status':'pending','rule_conflicts':CONFLICTS.get(name,[]),
            'source':{'sheet':'牌库清单','row':row,'description_cell':f'C{row}','details_cell':f'J{row}',
                      'raw_details':raw,'notes':v.get('K')}})
    comparison=[]
    by_name={c['display_name']:c for c in cards}
    for row,v in sheets['数字顺序对照']:
        if type(v.get('A')) is int:
            main=by_name[v['C']]['quantity']
            if main!=v['B']:
                comparison.append({'card_name':v['C'],'main_quantity':main,'comparison_quantity':v['B'],
                                   'source_cell':f'数字顺序对照!B{row}','note':v.get('E'),'resolution':'use_main_sheet'})
    suits=Counter(i['printed_suit'] for i in instances)
    if len(instances)!=160 or any(suits[s]!=40 for s in SUITS.values()):
        raise ValueError('与源文件160张、各花色40张不一致')
    return {'schema_version':'card-pool/0.1','card_pool_version':'wechat_2v2.golden.user_supplied_20261005',
        'product_id':'wechat_miniprogram_target','mode_id':'2v2','source_status':'user_supplied',
        'source':{'file':path.name,'sha256':digest,'sheet_titles':list(sheets),
                  'title':sheets['牌库清单'][0][1]['A'],'notes':sheets['牌库清单'][-1][1]['A']},
        'total_cards':len(instances),'card_kind_count':len(cards),'suit_counts':dict(suits),
        'category_counts':dict(Counter({t:sum(c['quantity'] for c in cards if c['card_type']==t) for t in {c['card_type'] for c in cards}})),
        'comparison_discrepancies':comparison,'cards':cards,'copies':instances}

def main():
    catalog=build_catalog(ROOT/'三国杀2v2黄金牌库.xlsx')
    out=ROOT/'cards';out.mkdir(exist_ok=True)
    (out/'golden_2v2.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report=['# 黄金牌库接入','',f"来源：{catalog['source']['file']}。已导入{catalog['card_kind_count']}种、{catalog['total_cards']}张；四种花色各40张。",'',
            '重复花色点数及同名同花色同点数保留为独立副本，catalog_copy_id是目录副本编号，不是游戏实体UID或实际牌堆顺序。',
            '仅提供牌池组成和原文；牌库导入不自动启用锦囊/装备执行器，不改变当前合法动作规则。','',
            '## 资料差异','', '火杀主清单为5张，对照页为6张；对照页备注明确为描述错误，采用主清单5张。',
            '梅花8普通杀第二张带星号，单独标为pending_screenshot；未将其视为独立实机核验完成。','',
            '## 规则冲突与待核验','']
    for c in catalog['cards']:
        for issue in c['rule_conflicts']: report.append(f"- {c['display_name']}：{issue}")
    report+=['','## 数量清单','','|牌名|数量|类型|','|---|---|---|']
    for c in catalog['cards']:report.append(f"|{c['display_name']}|{c['quantity']}|{c['card_type']}|")
    report+=['','重建：`python scripts/import_card_pool.py`。原始Excel保持不变。',
             '加载：`CardPool.load(path)`；按名称查询类型，按名称/花色/点数查询可能副本。不依据牌池生成敌方确定手牌。']
    (ROOT/'docs/黄金牌库.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
    print(f"Imported {len(catalog['cards'])} kinds / {catalog['total_cards']} copies")

if __name__=='__main__': main()
