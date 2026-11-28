"""Source-checked capability matching; ranks evidence fit, not win probability."""
import re

# Capability records are deliberately explicit about actor/recipient direction.
# They are validated against named skills in all 351 source entries on every build.
CAPABILITIES = [
 ('极王异','佐卿',{'slash','slash_draw','basic'},'从牌堆给队友一张杀，并令其接下来前X张使用或打出的杀摸两张','失去1体力或弃装备；X为已损失体力且至少1，须选择使用／打出分支'),
 ('极鲁肃','虑远／合纵',{'slash','dodge','slash_action','basic'},'虑远在符合条件的摸牌阶段外获得牌后供杀或闪；合纵让队友使用真实杀，无距离和次数限制且不计次数，失牌后可补一张','虑远有首次获得与手牌条件；合纵不支持虚拟／转化杀，不能机械重铸队友全部闪'),
 ('谋祝融','巨象',{'aoe','trick'},'结束阶段若本回合未使用南蛮，从游戏外给队友一张南蛮；自身免疫南蛮并可回收其他角色使用后的南蛮','游戏外南蛮共2张，必须单独维护库存；本回合使用过南蛮就不能发动结束供给'),
 ('李遗','教化',{'trick','basic','equipment'},'从牌堆随机给队友一张指定且尚未记录的类型牌，记录三类后清除','出牌阶段限两次；指定锦囊类型不保证普通／范围锦囊，指定基本不保证杀'),
 ('SP徐庶','荐言',{'trick','basic','color'},'按类型或颜色亮出随机符合条件的牌，交给男性角色','每阶段一次；队友性别必须有来源确认，不能保证具体牌名'),
 ('志张角','众信',{'trick','basic','color'},'使用非装备牌结算后可让队友获得实际用过的牌，再按本回合未选选项处理','每种牌名限一次；须支付或承受众信所选分支，勿给队友施加受到伤害＋1'),
 ('极刘备','恒毅',{'trick','basic','color'},'失去手中点数最大的牌后，可令队友获得这张确定牌','每回合一次且必须是最大点数手牌；核对使用后实体牌位置'),
 ('极赵云','龙翊',{'draw','basic','trick'},'使用或打出牌时，符合展示牌花色均不同条件可令队友获得展示牌','数量为存活人数一半向上取整；未知顶牌有失败风险，不保证牌型'),
 ('极太史慈','赍志',{'slash_count','draw'},'杀或决斗实际造成伤害后，可让队友下个摸牌阶段摸牌数和出牌阶段杀次数＋2','每轮每名角色一次；必须先造成伤害，收益在队友下个相应阶段'),
 ('志伏皇后','危鸾',{'range','slash_count','draw'},'每轮把摸牌、上限、杀次数与攻击范围的加值分配给自己和队友','总加值不等双方各失去1体力；删除强化项目及状态需逐轮记录'),
 ('极荀彧','王佐／先识',{'phase','top'},'跳过自身一个阶段让队友获得同类阶段；先识在其摸牌开始看顶三张并以手牌替换','阶段是每回合一次；额外阶段不是额外回合，不擅自重置限回合次数；替换不是免费造牌'),
 ('界刘禅','放权',{'turn'},'跳过自身出牌阶段，回合结束弃一手牌给队友额外回合','放弃辅助出牌和一张牌；限定技不会因额外回合恢复'),
 ('刘禅','放权',{'turn'},'跳过自身出牌阶段，回合结束弃一手牌给队友额外回合','先比较辅助本来能完成的行动；额外回合不恢复每局资源'),
 ('陈宫','明策',{'slash_action','draw','equipment'},'交杀或装备给队友，再令其虚拟杀指定另一角色或摸一张','每阶段一次；虚拟杀仍检查队友攻击范围与目标合法性，不能默认无距离'),
 ('吕凯','图南',{'slash_action','top_use'},'让队友观看顶牌并选择无距离使用原牌或将其当普通杀使用','每阶段一次；无距离文字属于原牌使用分支，转杀分支不能凭空获得同样效果'),
 ('极貂蝉','箫韶',{'slash_action','equipment_lose'},'平面弃角色一张牌后令其虚拟杀，无距离／次数限制且不计次数','平仄面需核验；仄面摸一后使下一牌无效，不能当作无代价增益；弃装备损失要计入'),
 ('SP孙尚香','良助',{'recover_draw'},'角色在其出牌阶段回复体力后，可令其摸两张','觉醒返乡后失去良助；只在受益者出牌阶段回复才触发，满血无回复不能触发'),
 ('甘夫人','淑慎',{'heal','draw','heal_chain'},'自己每回复1体力后，可令队友回复1或与其各摸一张','自己要有真实回复空间和回复事件；不能由防止伤害冒充回血'),
 ('华佗','青囊／急救',{'heal','rescue'},'青囊弃手牌为已受伤队友回复；回合外红牌可急救当桃','青囊每阶段一次且不能替代回合外响应；急救有回合外及红牌条件'),
 ('徐庶','举荐',{'heal','draw'},'结束阶段弃非基本牌让角色选摸两张或回复1','每次要非基本牌；回合末供给不等于核心本回合启动前供给'),
 ('糜竺','资援',{'heal','color','basic','trick'},'把点数和13的手牌交队友，并令其回复1','每阶段一次；需要可凑13的实际手牌，回复不保证脱离所有濒死情况'),
 ('界伊籍','机捷／急援',{'draw','rescue'},'机捷查看底牌交队友并可急援额外摸一；进入濒死时也可急援摸一','底牌不保证种类；濒死摸一不能直接算已经救活，仍要合法救援牌'),
 ('曹昂','慷忾',{'dodge','equipment','react_draw'},'距离1内角色成为杀目标后，摸一再交一张，可交实际闪或让其使用装备','距离1限制；杀前响应窗口内交牌，随机摸牌不保证闪'),
 ('曹冲','仁心',{'lethal','damage_trigger'},'每轮一次可弃一牌将其他角色致命伤害转给自己','只有致命伤害窗口；计算转移后自己是否存活，转移不当作原目标受伤'),
 ('蔡贞姬','舍裔',{'lethal','draw'},'受伤队友体力不大于自己时，交等于自身体力数量的牌并防止伤害','每轮一次且要足够支付；防止伤害会取消该次受伤触发收益'),
 ('陆绩','遗礼／怀橘',{'lethal','draw'},'交橘给队友，持橘防止伤害并消耗橘，摸牌阶段多摸一','付自己1体力或1橘；防止伤害与卖血触发冲突，不能算双重收益'),
 ('庞德公','评才',{'equipment_move','equipment_lose','chain','heal','draw'},'水镜移动场上一张装备；凤雏让至多3角色连环；玄剑摸一并回复1','一次只执行所选项；结束阶段追加项须本局未执行过；核对装备栏与属性传导'),
 ('界孙尚香','结姻',{'equipment','heal'},'弃一手牌或把一装备置入男性角色装备区，体力较高者摸一、较低者回复1','每阶段一次且队友男性身份须确认；直接置入不等于使用装备，等体力时不擅自补效果'),
 ('步骘','定叛',{'equipment_lose','draw','damage_trigger'},'对有装备的角色摸一后，可弃其一装备或收回装备并造成1伤害','每阶段限2；失装备收益与防具消失风险并算，伤害分支先核验安全血线'),
 ('谋孙尚香','良助',{'equipment_move','equipment_lose','draw'},'良助获得别人手牌后，令本阶段结姻目标移动一张装备或摸两张','使命仍需良助有效与男性结姻目标；先确定本阶段目标，不能任选受益者'),
 ('小乔','天香',{'damage_trigger','draw'},'实际受伤时弃红桃手牌，将伤害转给其他角色后令其摸已损失体力数量的牌','伤害转移并非免费补牌；目标能否存活、实际受伤技能及摸牌时点需结算'),
 ('极小乔','同心',{'damage_trigger','color'},'仄面交一手牌，若受牌角色手牌数不少于自己，对其造成1伤害','必须先从平面转韵；回合阶段次数与受牌后手牌数条件要核验'),
 ('张昌蒲','严教',{'damage_trigger','color'},'将某花色全部手牌交队友后造成1伤害，自己下回合开始摸交出数量的牌','每阶段一次；受伤队友要有可兑现技能且可存活，辅助摸牌是延迟收益'),
 ('界张角','鬼道',{'judge'},'在实际判定生效前用黑牌替换','只能黑牌，逐次检查花色点数与成本；原判定牌归属按项目补充规则'),
 ('张角','鬼道',{'judge'},'在实际判定生效前用黑牌替换','黑牌限制；不能把不同版本雷击混同'),
 ('司马懿','鬼才',{'judge'},'实际判定生效前打一张手牌替换','限定手牌，保留所需点数花色；原判定牌去向不可从鬼道规则套用'),
 ('界诸葛亮','观星',{'top','judge_top'},'准备阶段看顶五张，存活少于4改三张，按顺序置顶底','座次与中间摸牌／判定消费会改变顶牌；全置底才有结束再观星条件'),
 ('虞翻','纵玄',{'top','judge_top'},'弃牌进入弃牌堆后，可把其中任意牌置顶','要实际弃牌；顶牌被中间角色消耗时不能视为仍可控制队友判定'),
 ('庞统','连环',{'chain'},'梅花手牌转铁索或重铸，可为属性输出准备敌方连环','重铸不建立连环；别把己方连环风险计为收益，原文另有按连环数摸牌'),
 ('陈武董袭','奋命',{'chain'},'令体力不大于自己的角色连环，已有连环则获得其一牌','体力条件；对已连环目标不会再建立连环，选择敌方须比较下牌收益'),
 ('界法正','眩惑',{'slash_action','draw'},'摸牌阶段改令队友摸两张，再让其对范围内另一角色使用杀，否则取其两牌','替代自己正常摸牌；队友真有杀且攻击范围够，未杀可能回收供给'),
 ('界关羽','义绝',{'disrupt'},'弃一牌让敌方展示手牌，黑色时本回合非锁定失效且不能使用／打出手牌','黑色分支只持续本回合；跨到队友下一正常回合不保留，需同回合配合窗口'),
 ('甘宁','奇袭',{'disrupt','equipment_lose'},'黑色牌转过河拆桥，清理敌方响应／装备或队友负面判定；必要时拆队友装备触发失装','清理哪个区域需实际合法；付一黑牌，敌方失牌收益和队友失防具成本都算'),
 ('刘备','仁德',{'generic_transfer'},'按实际手牌递给队友','自身失去这些牌；不保证需要的牌型，牌在谁回合生效要核验'),
 ('界刘备','仁德',{'generic_transfer'},'把实际手牌给本阶段未获得仁德牌的其他角色','每名接收者阶段限制；给第二张的虚拟基本牌是刘备自己使用'),
 ('张松','献图',{'generic_transfer'},'在队友出牌阶段开始摸两张并交两张，可从已有手牌挑选','本阶段核心未杀死角色则失去1血，不保证摸到杀或锦囊'),
 ('界郭嘉','遗计',{'generic_transfer'},'实际受伤后摸两张，可交至多两张手牌','受伤与生存成本；未发生伤害没有无条件供给'),
]


def needs(entry, tags):
    text = entry['facts']
    found = {}
    def add(key, evidence): found[key] = evidence
    if entry['name']=='界魏延' or '多刀' in tags or ('【杀】' in text and any(t in tags for t in ['强中','爆发','转化'])):
        for key in ['slash','slash_draw','slash_count','slash_action','basic','range']:
            add(key, '本将杀／多刀／转化方向；核验杀资源、可用次数、距离与实际命中')
    if any(s in text for s in ['你使用一张普通锦囊','你使用普通锦囊','你使用锦囊牌','你使用的锦囊','你于出牌阶段内使用的锦囊']):
        add('trick','本将自身锦囊发动；核验普通与延时锦囊及指定目标要求')
    if entry['name'] == '谋刘赪':
        add('aoe','莺舞每指定一名普通锦囊目标加椎，多目标锦囊可更快达到两个椎')
        add('trick','莺舞使用普通锦囊指定目标积椎，结算结束兑现')
        add('slash_action','掠影自身使用杀指定目标积椎，结算结束兑现')
    if entry['name'] in {'张角','界张角'}:
        add('dodge','自己的闪实际触发雷击；队友供闪须赶上可响应窗口')
        add('color','鬼道需要实际黑牌；雷击黑桃控判与闪电点数条件须分开核验')
    if any(w in text for w in ['失去装备区','失去装备区里','失去装备区内']):
        add('equipment_lose','本将实际失去装备区牌后的技能收益')
        add('equipment_move','补装／移装可建立重复失装备窗口')
    if re.search(r'当.{0,12}使用装备|你.{0,12}使用.{0,6}装备牌',text):
        add('equipment','本将使用装备相关技能；置入装备不必然等于使用装备')
    if re.search(r'当你受到.{0,12}伤害后|你受到伤害后|当你受到1点伤害后',text):
        add('damage_trigger','本将受到实际伤害后有技能；主动触发必须比较存活与救援成本')
        add('heal','回复可维持受伤触发循环，不能用失去体力替代受到伤害')
    if '自损' in tags or re.search(r'你可(?:以)?失去\d点体力',text):
        add('heal','自损技能需要恢复安全血线，核验回复目标与时点')
        add('lethal','高风险耗血后的防减员路径；伤害防止可能阻止受伤技能')
    # Count only a receiver's own explicit recovery, not arbitrary healing mentions.
    if re.search(r'你回复\d点体力|你.{0,18}回复\d点体力|你回复体力|你.{0,18}回复体力',text):
        add('recover_draw','本将有自身回复路径；若在自己出牌阶段发生可接良助')
    if '判定' in tags and re.search(r'判定|判定牌',text):
        add('judge','本将技能确实产生判定时可改判；只操作判定区则不成立')
        add('judge_top','本将实际判定与顶牌顺序；先核验回合间牌堆消费')
    if re.search(r'你.{0,35}(?:造成\d点(?:火焰|雷电)伤害|当火【杀】|均视为雷【杀】|均视为火【杀】)',text):
        add('chain','本将属性输出方向，可将一次实际伤害向敌方传导')
    if re.search(r'你.{0,35}(?:亮出|展示|观看)牌堆顶',text):
        add('top','本将依赖顶牌结果，队友控顶须先确认座次与消费顺序')
    if '拼点' in tags:
        add('color','本将拼点需高点数牌；颜色供给只能筛牌不能保证高点')
    if entry['name'] in {'界魏延','孙权'} or any(t in tags for t in ['多刀','强中','爆发']):
        add('phase','重复阶段可再次转化资源；次数按技能的阶段／回合／轮区别记录')
        add('turn','额外回合可重新执行摸牌和出牌，限定资源不会恢复')
    if '多刀' in tags or '强中' in tags:
        add('disrupt','核心输出前解除响应、装备或技能障碍；增益持续到什么时候必须核对')
    return found


def recommendations(index, entries, tags, all_tags):
    receiver = entries[index - 1]
    profiles = []
    for n, skills, caps, supply, cost in CAPABILITIES:
        for j, e in enumerate(entries,1):
            if e['name'] != n: continue
            for skill in skills.split('／'):
                assert f'【{skill}】' in e['facts'], (n,skill)
            profiles.append((j,e,skills,caps,supply,cost))
    demand = needs(receiver,tags)
    labels = {'slash':'杀供给','slash_draw':'用杀补牌','basic':'基本牌材料','dodge':'闪供给','slash_action':'队友额外出杀','slash_count':'杀次数','range':'攻击范围','trick':'锦囊供给','aoe':'多目标锦囊','equipment':'装备资源','equipment_lose':'失装备触发','equipment_move':'移动装备','damage_trigger':'受伤触发','heal':'回复','rescue':'救援','lethal':'防减员','recover_draw':'回血联动摸牌','judge':'改判','judge_top':'控顶判定','top':'顶牌规划','phase':'额外阶段','turn':'额外回合','disrupt':'下牌／禁响应','color':'花色材料'}
    explicit = {
        '谋刘赪':['谋祝融','志张角','李遗','极鲁肃'],
        '界魏延':['极王异','极鲁肃','SP孙尚香','志伏皇后','张松'],
        '谋黄月英':['谋祝融','李遗','志张角','界刘禅'],
        '黄月英':['谋祝融','李遗','极荀彧'],
        '孙尚香':['庞德公','步骘','谋孙尚香'],
        '界孙尚香':['庞德公','步骘','谋孙尚香'],
        '凌统':['庞德公','步骘','甘宁'],
        'SP关羽':['李遗','极王异','极鲁肃'],
        '界赵云':['极鲁肃','曹昂','极王异'],
        '极赵云':['极王异','李遗','極荀彧'],
        '神刘备':['SP孙尚香','庞统','志伏皇后'],
        '黄盖':['华佗','甘夫人','徐庶'],
        '界黄盖':['SP孙尚香','华佗','甘夫人'],
        '曹冲':['小乔','极小乔','华佗'],
        '荀彧':['小乔','张昌蒲','华佗'],
        '界荀彧':['小乔','张昌蒲','华佗'],
        '郭嘉':['小乔','张昌蒲','华佗'],
        '界郭嘉':['小乔','张昌蒲','华佗'],
        '谋郭嘉':['小乔','张昌蒲','SP孙尚香'],
        '甄姬':['司马懿','界张角','虞翻'],
        '界甄姬':['界张角','司马懿','虞翻'],
        '张角':['司马懿','曹昂','极鲁肃'],
        '界张角':['司马懿','曹昂','极鲁肃'],
        '神陆逊':['庞德公','庞统','陈武董袭'],
        '杜预':['曹昂','界孙尚香','庞德公'],
    }
    # Correct traditional spelling in the hand-reviewed list before matching source names.
    explicit['极赵云'] = ['极王异','李遗','极荀彧']
    selected = []
    names_seen = set()
    def append(p, matched, level):
        j,e,skills,caps,supply,cost = p
        if j == index or e['name']==receiver['name'] or e['name'] in names_seen: return
        names_seen.add(e['name'])
        evidence = '；'.join(dict.fromkeys(demand[k] for k in matched))
        path = f'【{skills}】：{supply}。与本将的连接点：{evidence}。'
        if e['name']=='SP孙尚香' and receiver['name']=='界魏延':
            path = '【狂骨】在出牌阶段对距离1内角色造成实际伤害后，魏延回复1并摸1；若真实回复体力，【良助】可再令魏延摸2，使一次合格伤害同时带来持续杀资源。'
        if e['name']=='谋祝融' and receiver['name']=='谋刘赪':
            path = '【巨象】提供确定牌名南蛮入侵→刘赪【莺舞】指定多个合法目标积椎→结算结束移除2椎、摸1并可虚拟杀→杀接【掠影】继续积椎。祝融免疫南蛮，且可回收其他角色使用后的实体南蛮。'
        if e['name']=='极王异' and receiver['name']=='界魏延':
            path = '【佐卿】直接取得杀并选择使用杀摸2分支→魏延【奇谋】扩大杀次数和减距离→实际命中距离1内角色后【狂骨】回血摸1；前X杀可额外摸2，降低连续出杀时的断牌风险。'
        if receiver['name']=='杜预' and e['name'] in {'界孙尚香','庞德公'}:
            path += ' 置入／移动装备本身不是使用装备，不能直接给杜预加武库；只可规划后续合法使用装备的路径，属于有条件资源互补。'
        if any(w in receiver['facts'] for w in ['觉醒','使命','获得技能','获得技能[','获得技能"']):
            cost += '；若连接点属于核心后续获得的技能，必须先满足觉醒／使命或获得条件，不能按开局已有能力推荐'
        selected.append((j,level+'；'+ '／'.join(labels.get(k,k) for k in matched),path,cost))
    for n in explicit.get(receiver['name'],[]):
        candidates = [p for p in profiles if p[1]['name']==n]
        assert candidates, (receiver['name'],n)
        p=candidates[0]
        matched=[k for k in demand if k in p[3]]
        if not matched and 'generic_transfer' in p[3] and any(k in demand for k in ['slash','trick','basic','color']):
            matched=[k for k in demand if k in {'slash','trick','basic','color'}]
        if matched: append(p,matched,'重点机制联动' if 'generic_transfer' not in p[3] else '启动时点互补／通用递牌')
    # Reverse match a supplier to receivers whose own skills realize its capability.
    own = [p for p in profiles if p[0]==index]
    reverse_priority = {
        'aoe':['谋刘赪','谋黄月英','黄月英'],
        'slash_draw':['界魏延','界赵云','SP关羽'],
        'recover_draw':['界魏延','界黄盖','甘夫人'],
        'equipment_lose':['孙尚香','界孙尚香','凌统'],
        'damage_trigger':['曹冲','界郭嘉','界荀彧'],
        'judge':['界甄姬','张角','界张角'],
        'turn':['谋黄月英','界魏延','神刘备'],
        'phase':['谋黄月英','界魏延','极赵云'],
        'chain':['神陆逊','界张角','神刘备'],
        'generic_transfer':['界魏延','谋刘赪','界赵云'],
        'heal':['界魏延','黄盖','界郭嘉'],
        'draw':['界魏延','界赵云','谋刘赪'],
        'rescue':['界魏延','黄盖','界郭嘉'],
        'dodge':['界张角','界赵云'],
        'slash_action':['谋刘赪','界魏延','马云騄'],
        'color':['谋刘赪','界赵云','界魏延'],
    }
    if own and len(selected)<3:
        p=own[0]
        wanted=[]
        for cap in sorted(p[3]): wanted += reverse_priority.get(cap,[])
        for n in dict.fromkeys(wanted):
            if len(selected)>=3: break
            if n==receiver['name'] or n in names_seen: continue
            for j,e in enumerate(entries,1):
                if e['name']!=n: continue
                core_needs=needs(e,all_tags[j])
                overlap=[k for k in core_needs if k in p[3]]
                if 'generic_transfer' in p[3]:
                    overlap=[k for k in core_needs if k in {'slash','trick','basic','color'}]
                if not overlap: continue
                # Receiver-specific text is read in full; these explicit core targets
                # have verified trigger directions above rather than keyword-only tags.
                names_seen.add(n)
                selected.append((j,'辅助→核心；'+p[2], f'本将【{p[2]}】：{p[4]}。队友连接点：'+ '；'.join(dict.fromkeys(core_needs[k] for k in overlap))+'。',p[5]+'；队友未满足核心技能条件时不计收益'))
                break
    scores=[]
    for p in profiles:
        if p[0]==index or p[1]['name'] in names_seen: continue
        overlap=[k for k in demand if k in p[3]]
        if not overlap: continue
        # This is an evidence-specificity sorting key, never a gameplay reward.
        narrow={'aoe','slash_draw','recover_draw','equipment_lose','equipment_move','judge','damage_trigger'}
        scores.append((len(set(overlap)&narrow),len(overlap),p[0],p,overlap))
    scores.sort(key=lambda x:(-x[0],-x[1],x[2]))
    limit=5 if receiver['name']=='界魏延' else 4
    for _,_,_,p,overlap in scores:
        if len(selected)>=limit: break
        # Equivalent extra-action functions are alternatives, not three separate
        # recommendations that crowd out a complementary resource mechanism.
        if set(overlap)<= {'phase','turn'} and any('额外阶段' in row[1] or '额外回合' in row[1] for row in selected):
            continue
        append(p,overlap,'通用行动资源（备选）' if set(overlap)<= {'phase','turn'} else '标签机制互补（条件性）')
    # No fake bespoke recommendation for an unrecognized skill system.
    if not selected:
        return [], '本轮机制匹配未识别到证据充分的专属增益联动，不代表没有合适搭档。本条不填写固定搭档；须继续逐技能分析触发与收益方向。通用递牌可作备选，但不据此声称最佳组合。'
    return selected, '全将池逐条匹配供给方向；优先专属机制，再考虑资源互补。排序表示文本匹配程度，未声称最高胜率；未列武将仍可能更适合当前座次与局面。'
