"""Refresh only Lu Xun's donor-controlled discard selection from its rule bank."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from 脚本.ji_zhi_rule_specs import RULES
from 世界模型.runtime_compiler import digest
from 世界模型.structured_ir import compile_rule_character

def main():
    root=ROOT/'武将建模';path=root/'规则IR/索引.json';index=json.loads(path.read_text(encoding='utf8'))
    row=next(r for r in index['characters'] if r['template_id']=='极/智/极陆逊')
    source=root/row['source_path'];obj=json.loads(source.read_text(encoding='utf8'))
    skill=next(s for s in obj['skills'] if s['name']=='帷幄')
    skill['rule_ir']['branches']=RULES['极陆逊']['帷幄']['branches']
    skill['rule_ir_sha256']=digest(skill['rule_ir'])
    compiled=compile_rule_character(obj)
    source.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (root/row['compiled_path']).write_text(json.dumps(compiled,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    row['source_sha256']=digest(obj)
    row['compiled_sha256']=digest(compiled)
    path.write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()
