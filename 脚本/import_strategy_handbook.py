"""Import strategic annotations separately from executable rules."""
import hashlib
import json
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'三国杀351武将_2v2配合与AI决策手册.md'
def normalize(text):return re.sub(r'\s+','',text)
def build(source=SOURCE):
    raw=source.read_text(encoding='utf-8-sig')
    sections=list(re.finditer(r'^### (\d{3}) (.+)$',raw,re.M))
    manifest=json.loads((ROOT/'文档资料/general-catalog.json').read_text(encoding='utf-8'))
    catalog=[json.loads((ROOT/e['file']).read_text(encoding='utf-8')) for e in manifest['entries']]
    entries={};issues=[]
    for i,m in enumerate(sections):
        end=sections[i+1].start() if i+1<len(sections) else raw.find('\n## 覆盖核对',m.end())
        block=raw[m.end():end if end>=0 else len(raw)]
        skills=re.findall(r'^- 【([^】]+)】\s*(.+)$',block,re.M)
        matches=[e for e in catalog if e['display_name']==m[2] and
                 [(s['display_name'],normalize(s['rule_text'])) for s in e['skills']]==[(n,normalize(t)) for n,t in skills]]
        if len(matches)!=1:
            issues.append({'name':m[2],'reason':'skill_text_or_identity_mismatch','matches':len(matches)});continue
        e=matches[0];gid=e['general_id']
        if gid in entries:raise ValueError('duplicate_handbook_identity:'+gid)
        tags=[{'tag':a.strip(),'skill_evidence':b.strip(),'conditions':c.strip()}
              for a,b,c in re.findall(r'^\| ([^|]+) \| ([^|]+) \| ([^|]+) \|$',block,re.M)
              if a.strip() not in {'标签','---'}]
        fields={}
        for heading,key in [('核心玩法与 2v2 定位','role_notes'),('适合搭档类型','synergy_notes'),
                            ('主要克制与风险','risk_notes'),('AI 决策读取要点','decision_notes')]:
            found=re.search(r'\*\*'+re.escape(heading)+r'（推断）\*\*\s*\n(.*?)(?=\n\*\*|\n<a |\Z)',block,re.S)
            fields[key]=found[1].strip() if found else ''
        entries[gid]={'general_id':gid,'source_sha256':e['source']['sha256'],
                      'evidence_status':'user_supplied_strategy_inference','source_line':raw[:m.start()].count('\n')+1,
                      'tags':tags,**fields}
    return {'schema_version':'strategy-handbook/0.1','source_file':SOURCE.name,
            'handbook_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'entry_count':len(entries),'issues':issues,'entries':entries}
if __name__=='__main__':
    result=build()
    (ROOT/'文档资料/strategy-handbook.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'matched':result['entry_count'],'issues':result['issues']},ensure_ascii=True))
