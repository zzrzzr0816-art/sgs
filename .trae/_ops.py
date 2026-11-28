import re
for f in ['jie_mechanisms','myth_mountain_mechanisms','myth_fire_mechanisms','myth_forest_mechanisms',
          'myriad_mechanisms','limited_mou_mechanisms','yi_mechanisms','obligation_mechanisms',
          'ji_zhaoyun','ji_talent_control','ji_draw_support','ji_turn_growth','ji_memory_support',
          'ji_martial_choices','ji_contest','active_mechanisms','resource_rhythm_mechanisms']:
    try:
        s = open('world_model/' + f + '.py', encoding='utf8').read()
    except FileNotFoundError:
        continue
    m = re.search(r'EFFECTS\s*=\s*\{(.*?)\n\}', s, re.S)
    e = re.search(r'EXPRESSIONS\s*=\s*\{(.*?)\n\}', s, re.S)
    keys = lambda t: re.findall(r"'([A-Z0-9_]+)'\s*:", t) if t else []
    print(f)
    print(' E:', keys(m.group(1)) if m else None)
    print(' X:', keys(e.group(1)) if e else None)
