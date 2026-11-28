// Native input is exclusively through the supplied Computer Use sky API.
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {mkdir,appendFile,stat,writeFile} from 'node:fs/promises';
import path from 'node:path';

function rpc(child,hasReady=false){
  let next=0;const waiting=new Map();let readyResolve;
  const ready=new Promise(resolve=>{readyResolve=resolve});
  child.stderr.setEncoding('utf8');let errors='';
  child.stderr.on('data',text=>{errors=(errors+text).slice(-2000)});
  const lines=createInterface({input:child.stdout});
  lines.on('line',line=>{
    let data;try{data=JSON.parse(line)}catch{return}
    if(data.ready){readyResolve(data);return}
    const pending=waiting.get(data.id);if(pending){waiting.delete(data.id);pending.resolve(data)}
  });
  child.on('exit',code=>{for(const pending of waiting.values())pending.reject(new Error(`worker_exit_${code}: ${errors}`));waiting.clear()});
  return {ready:hasReady?ready:Promise.resolve(),child,ask(payload){
    const id=++next;
    return new Promise((resolve,reject)=>{waiting.set(id,{resolve,reject});child.stdin.write(JSON.stringify({...payload,id})+'\n')})
  },stop(){child.stdin.write(JSON.stringify({operation:'stop'})+'\n')}};
}

export class WindowsPilotController{
  constructor(sky,root='D:/sgs'){
    this.sky=sky;this.root=root;this.startedGames=0;this.maxGames=1;this.clicks=0;this.records=[];
    this.output=path.join(root,'模拟日志','实机离线接入_20261015','pilot-'+new Date().toISOString().replace(/[:.]/g,'-'));
  }
  async init(){
    await mkdir(this.output,{recursive:true});
    const windows=(await this.sky.list_windows()).filter(w=>w.title==='三国杀');
    if(windows.length!==1)throw new Error('expected_unique_sgs_window');
    this.window=await this.sky.get_window({id:windows[0].id,app:windows[0].app});
    await this.sky.activate_window({window:this.window});
    this.capture=rpc(spawn('powershell',['-NoProfile','-ExecutionPolicy','Bypass','-File',
      path.join(this.root,'scripts/capture_worker.ps1'),'-OutputDirectory',path.join(this.output,'frames')],
      {cwd:this.root,windowsHide:true,stdio:['pipe','pipe','pipe']}));
    this.vision=rpc(spawn('C:/Python314/python.exe',['-X','utf8','-m','screen_bridge.worker',this.output],
      {cwd:this.root,windowsHide:true,stdio:['pipe','pipe','pipe']}),true);
    await this.vision.ready;
    return {output:this.output};
  }
  async inspect(){
    const shot=await this.capture.ask({operation:'capture'});
    if(!shot.ok)throw new Error(shot.error);
    const observation=await this.vision.ask({path:shot.path});
    this.current=observation;
    if(observation.ok&&observation.stage==='HUMAN_ROOM'&&this.startedGames<this.maxGames){
      const start=observation.controls.find(c=>c.id==='human_start');
      if(start)observation.plan={kind:'CLICK',point:start.center,reason_zh:'仅启动已识别的三个简单电脑好友房',navigation:'START_HUMAN_MATCH'};
    }
    return observation;
  }
  async act(){
    const observation=this.current;this.current=null;
    if(!observation?.ok||observation.plan?.kind!=='CLICK')return {input_sent:false};
    const age=Date.now()-(await stat(observation.source)).mtimeMs;
    if(age<0||age>5000)return {input_sent:false,reason:'stale_capture'};
    const [x,y]=observation.plan.point;
    if(!(x>8&&x<423&&y>44&&y<781))throw new Error('point_outside_game_canvas');
    const windows=(await this.sky.list_windows()).filter(w=>w.title==='三国杀');
    if(windows.length!==1||windows[0].id!==this.window.id)throw new Error('target_window_changed');
    await this.sky.click({window:this.window,x,y});
    this.clicks++;
    if(observation.plan.navigation==='START_HUMAN_MATCH')this.startedGames++;
    const record={time:new Date().toISOString(),input_sent:true,source:observation.source,plan:observation.plan,
      model_api_calls:0,verified_gameplay_effect:false};
    this.records.push(record);await appendFile(path.join(this.output,'inputs.jsonl'),JSON.stringify(record)+'\n');
    // Always obtain the next screenshot immediately. The next action must come
    // from a new analysis, never a queued coordinate script.
    const shot=await this.capture.ask({operation:'capture'});
    if(!shot.ok)throw new Error('input_outcome_unknown_capture_failed');
    this.afterPath=shot.path;
    return {input_sent:true,after:shot.path};
  }
  async run(seconds=30,maxClicks=100){
    const started=Date.now();let last;let unknown=0;let reason='TIME_SLICE';
    while(Date.now()-started<seconds*1000&&this.clicks<maxClicks){
      last=await this.inspect();
      if(!last.ok){reason=last.error||'ANALYSIS_FAILED';break}
      if(last.stage==='MATCH_RESULT'){reason='MATCH_RESULT';break}
      if(last.plan.kind==='CLICK'){
        const result=await this.act();if(!result.input_sent){reason=result.reason||'INPUT_NOT_SENT';break}
        unknown=0;
      }else{
        if(last.stage==='UNKNOWN'&&!(last.hand?.length))unknown++;
        else unknown=0;
        if(unknown>=600){reason='UNKNOWN_SCREEN';break}
        await new Promise(resolve=>setTimeout(resolve,250));
      }
    }
    const summary={reason,clicks:this.clicks,started_games:this.startedGames,
      confirmed_material_uses:last?.confirmed_material_uses||0,last,output:this.output,model_api_calls:0};
    await writeFile(path.join(this.output,'controller_summary.json'),JSON.stringify(summary,null,2));
    return summary;
  }
  async stop(){this.capture?.stop();this.vision?.stop()}
}
