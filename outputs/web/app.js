// ============================================================
//  经营透视智能体 v4 — SPA + 数据导入
// ============================================================

function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function fmt(n){var v=Number(n||0);return v.toLocaleString('zh-CN',{maximumFractionDigits:0});}
function fm(n,d){return Number(n||(d!=null?0:0)).toFixed(d!=null?d:0);}
function lvlClass(l){return'rc-'+({red:'red',orange:'orange',yellow:'yellow',green:'green',gray:'gray'}[l]||'gray');}
function lvlIcon(l){return({red:'🔴',orange:'🟠',yellow:'🟡',green:'🟢',gray:'⚪'}[l]||'⚪');}
function ge(id){return document.getElementById(id);}

// === State ===
var S={currentStep:1,facts:null,steps:{},consultation:{questions:[],answers:{},notes:{},currentQ:0,insights:[]},chat:{history:[],loading:false},pollingTimer:null,runLLM:true,panels:{}};
var STEP_CONFIG={1:{label:'企业建档',icon:'📋',canExport:'html'},2:{label:'数据扫描',icon:'📊',canExport:'html'},3:{label:'初诊信号',icon:'🔍',canExport:'docx'},4:{label:'深度会诊',icon:'🩺',canExport:null},5:{label:'经营分析报告',icon:'📈',canExport:'docx'},6:{label:'经营改善计划',icon:'🔧',canExport:'docx'},7:{label:'机会扫描',icon:'🎯',canExport:'docx'},8:{label:'关键战役',icon:'⚔️',canExport:'docx'}};
var REPORT_MODULES=[
  {id:'S1',label:'S1 产品结构'},{id:'S2',label:'S2 客户结构'},{id:'S3',label:'S3 投放结构'},
  {id:'S4',label:'S4 成本结构'},{id:'S5',label:'S5 利润结构'},{id:'S6',label:'S6 现金流'},
  {id:'S7',label:'S7 组织能力'},{id:'S8',label:'S8 竞争格局'},{id:'S9',label:'S9 趋势判断'},
  {id:'S10',label:'S10 投资组合'},{id:'master_report',label:'总报告'}
];

// ═══════════════════════════════════════
//  Boot
// ═══════════════════════════════════════
function boot(){
  // Initialize step states (will be overwritten by API)
  S.steps[1]={status:'active',label:'企业建档',msg:''};
  for(var i=2;i<=8;i++){S.steps[i]={status:'locked',label:STEP_CONFIG[i].label,msg:''};}
  buildSidebar();

  // Fetch facts + pipeline status from API (single source of truth)
  var p1=fetch('/api/pipeline/status').then(function(r){return r.json();});
  var p2=fetch('/api/facts').then(function(r){if(r.ok)return r.json();return null;});

  Promise.all([p1,p2]).then(function(results){
    var s=results[0], facts=results[1];

    // Set facts from API
    if(facts&&facts.bu){S.facts=facts;S.narrations=S.narrations||{};}

    // Sync step states from API
    var steps=s.steps||{};
    for(var k in steps){S.steps[k]={status:steps[k].status,label:steps[k].label,msg:steps[k].msg||''};}

    // Determine current step
    var hash=window.location.hash;
    if(hash&&hash.indexOf('step')===1){
      var sn=parseInt(hash.replace('step',''),10);
      if(sn>=1&&sn<=8){var st=S.steps[sn];if(st&&st.status!=='locked'){S.currentStep=sn;}}
    }
    if(!S.currentStep||(S.steps[S.currentStep]||{}).status==='locked'){
      S.currentStep=1;
      for(var i=1;i<=8;i++){if(S.steps[i]&&S.steps[i].status!=='locked'){S.currentStep=i;}}
    }

    if(S.facts&&S.facts.generated_at){
      var el=ge('dataTimestamp');if(el)el.textContent='数据：'+S.facts.generated_at;
    }
    if(s.running)startPolling();
    buildSidebar();render();
  }).catch(function(e){
    buildSidebar();render();
  });
}

// ═══════════════════════════════════════
//  Sidebar
// ═══════════════════════════════════════
function buildSidebar(){
  var nav=ge('nav');if(!nav)return;
  var h='';
  for(var i=1;i<=8;i++){
    var cfg=STEP_CONFIG[i],st=S.steps[i]||{status:'locked'};
    var cls='',icon='',extra='',onclick='';
    if(st.status==='locked'){
      cls='step-locked';icon='<span class="step-lock">🔒</span>';onclick=' onclick="toast(\'步骤 '+i+' 尚未解锁\')"';
    } else if(st.status==='error'){
      cls='';icon=' <span style="color:var(--red);font-size:11px;" title="'+esc(st.msg||'')+'">⚠</span>';onclick=' onclick="go('+i+')"';
    } else if(st.status==='loading'){
      cls='step-loading';
      var lmsg=esc(st.msg||'');
      icon=' <span class="step-spinner"></span>'+(lmsg?' <span style="font-size:10px;color:var(--muted)">'+lmsg+'</span>':'');
      onclick='';
    } else if(st.status==='done'){
      cls='step-done';icon=' <span class="step-check">✓</span>';onclick=' onclick="go('+i+')"';
    } else {
      // idle or active — clickable
      onclick=' onclick="go('+i+')"';
    }
    if(S.currentStep===i){cls+=' active';}
    h+='<button data-s="'+i+'" class="'+cls+'"'+onclick+'><span class="step-num">'+i+'</span>'+cfg.label+icon+'</button>';
  }
  h+='<button class="side-import-btn" onclick="reimport()">📂 重新导入数据</button>';
  nav.innerHTML=h;
}

// ═══════════════════════════════════════
//  Main Render
// ═══════════════════════════════════════
function render(){
  var cfg=STEP_CONFIG[S.currentStep];
  if(!cfg){ge('content').innerHTML='<div class="err">未知步骤。</div>';return;}
  ge('stepTitle').textContent=cfg.label;
  var f=S.facts;
  var h='<div class="content-inner">';
  // Show error for current step if any
  var curSt=S.steps[S.currentStep];
  if(curSt&&curSt.status==='error'){h+='<div class="err">'+esc(curSt.msg||'步骤执行出错')+'</div>';}
  if(S.currentStep<=3&&f)h+=sb(f.hits||[]);
  var renderers={1:renderStep1,2:r2,3:r3,4:renderStep4,5:r5,6:r6,7:r7,8:r8};
  var fn=renderers[S.currentStep];
  if(fn)h+=fn(f||{});
  h+='</div>';
  ge('content').innerHTML=h;
  ge('content').scrollTop=0;
  if(S.currentStep===2&&f)setTimeout(function(){charts(f);},200);
  if(S.currentStep===5&&f)setTimeout(function(){chartMatrix(f);},300);
}

// ═══════════════════════════════════════
//  Step 1 — 企业建档 (Import/Upload)
// ═══════════════════════════════════════
function renderStep1(f){
  // If facts loaded and step 1 is done, show enterprise profile
  if(f&&f.bu&&f.bu.ym){
    return r1(f);
  }
  // Check step status — if step 1 is done, show profile even if f.bu.ym is missing
  var s1=S.steps[1];
  if(s1&&s1.status==='done'&&f&&f.bu){
    return r1(f);
  }
  // Otherwise show upload form
  var h='<div class="card"><h3>数据上传</h3>'+
    '<p class="import-sub" style="margin-bottom:16px">上传经营数据文件，开始自动分析</p>';
  h+=_upZone('pnl','经营数据','例如：四部202406月-2606月经营数据.xlsx');
  h+=_upZone('repurchase','复购数据','例如：后端各阶复购率.xlsx');
  h+=_upZone('incubate','孵化数据','例如：孵化项目汇总表.xlsx');
  h+=_upZone('cross','横向流转数据','例如：第四横向2406-2606.xlsx');
  h+='<div class="import-actions">'+
    '<label style="display:flex;align-items:center;gap:6px;color:var(--text2);font-size:13px;cursor:pointer;margin-right:10px">'+
      '<input type="checkbox" id="chkLLM" checked onchange="S.runLLM=this.checked"> AI深度分析（DeepSeek）'+
    '</label>'+
    '<button class="btn btn-ghost" onclick="resetAll()">重置</button>'+
    '<button class="btn btn-primary" id="btnStartPipe" onclick="startPipeline()">开始分析</button>'+
  '</div>'+
  '<div id="progressArea"></div>'+
  '</div>';
  S.runLLM=true;
  S.importFiles={};
  // Check existing status
  fetch('/api/pipeline/status').then(function(r){return r.json();}).then(function(s){
    if(s.data_loaded){window.location.reload();}
    if(s.has_uploads&&!s.data_loaded){
      var pa=ge('progressArea');
      if(pa)pa.innerHTML='<div class="progress-wrap"><p style="color:var(--text2);font-size:13px">检测到已上传的文件。点击「开始分析」运行流水线。</p></div>';
    }
  });
  return h;
}

function _upZone(field,label,hint){
  return '<div class="upload-zone" id="uz_'+field+'">'+
    '<div class="uz-label">'+label+' <span style="color:var(--red)">*</span></div>'+
    '<div class="uz-name" id="un_'+field+'" style="color:var(--muted)">点击上传或拖拽 Excel 文件</div>'+
    '<div class="uz-hint">'+hint+'</div>'+
    '<input type="file" accept=".xlsx,.xls" id="file_'+field+'" onchange="onFilePick(\''+field+'\',this)">'+
  '</div>';
}

function onFilePick(field,input){
  var f=input.files[0];
  if(!f)return;
  S.importFiles[field]=f;
  var el=ge('un_'+field);if(el)el.textContent=f.name+' ('+(f.size/1024/1024).toFixed(1)+' MB)';
  var uz=ge('uz_'+field);if(uz)uz.classList.add('has-file');
}

function startPipeline(){
  var files=S.importFiles||{};
  var hasPnl=!!files.pnl;
  if(!hasPnl){
    toast('请至少上传「经营数据」文件');
    return;
  }

  var fd=new FormData();
  for(var k in files){if(files[k])fd.append(k,files[k]);}

  var pa=ge('progressArea');
  if(pa)pa.innerHTML='<div class="progress-wrap"><p style="color:var(--text2);font-size:13px">上传文件中...</p><div class="progress-bar-outer"><div class="progress-bar-inner" style="width:10%"></div></div></div>';

  var btn=ge('btnStartPipe');
  if(btn){btn.disabled=true;btn.textContent='上传中...';}

  fetch('/api/upload',{method:'POST',body:fd}).then(function(r){return r.json();}).then(function(d){
    if(d.error){
      if(pa)pa.innerHTML='<div class="progress-wrap"><p class="progress-error">'+d.error+'</p></div>';
      if(btn){btn.disabled=false;btn.textContent='开始分析';}
      return;
    }

    if(pa)pa.innerHTML='<div class="progress-wrap">'+
      '<div class="progress-bar-outer"><div class="progress-bar-inner" id="pbBar" style="width:0%"></div></div>'+
      '<div class="progress-phase" id="pbPhase">准备启动...</div>'+
      '<div class="progress-msg" id="pbMsg"></div>'+
      '<div class="progress-error" id="pbErr"></div>'+
    '</div>';

    fetch('/api/pipeline/start',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({run_llm:S.runLLM})
    }).then(function(r){return r.json();}).then(function(d2){
      if(d2.error){var errEl=ge('pbErr');if(errEl)errEl.textContent=d2.error;return;}
      // Update step states
      S.steps[2]={status:'loading'};
      buildSidebar();
      startPolling();
    }).catch(function(e){
      var errEl=ge('pbErr');if(errEl)errEl.textContent='启动失败: '+e.message;
      if(btn){btn.disabled=false;btn.textContent='开始分析';}
    });
  }).catch(function(e){
    if(pa)pa.innerHTML='<div class="progress-wrap"><p class="progress-error">上传失败: '+e.message+'</p></div>';
    if(btn){btn.disabled=false;btn.textContent='开始分析';}
  });
}

function resetAll(){
  if(!confirm('确认重置？将清空所有上传数据和生成结果。'))return;
  fetch('/api/pipeline/reset',{method:'POST'}).then(function(r){return r.json();}).then(function(d){
    S.importFiles={};S.facts=null;
    for(var i=1;i<=8;i++)S.steps[i]={status:i===1?'active':'locked',msg:''};
    S.currentStep=1;buildSidebar();render();
  });
}
function reimport(){
  if(!confirm('重新导入将清空当前数据，确定继续？'))return;
  resetAll();
}

// ═══════════════════════════════════════
//  Step 1 Data Overview (r1)
// ═══════════════════════════════════════
function r1(f){
  var bu=f.bu||{},wt=f.water_tower||{};
  var h='<div style="display:flex;justify-content:flex-end;margin-bottom:8px"><button class="btn btn-ghost btn-sm" onclick="reimport()">📂 重新导入数据</button></div>'+
    '<div class="card"><h3>BU 身份卡</h3><div class="info-row">'+
    '<div class="info-item"><strong>事业部</strong>'+esc(f.bu_name||'待导入')+'</div>'+
    '<div class="info-item"><strong>数据截止</strong>'+esc(bu.ym||'-')+'（'+(f.trend||[]).length+'月）</div>'+
    '<div class="info-item"><strong>品类数</strong>'+(f.cats||[]).length+' 个</div>'+
    '<div class="info-item"><strong>目标净利率</strong>25%</div></div>'+
    '<p style="color:var(--muted);font-size:11px">生成时间：'+esc(f.generated_at||'-')+'</p></div>';
  h+='<div class="card"><h3>KPI 概览</h3><div class="kpi-grid">'+
    '<div class="kpi"><div class="kpi-label">获客型品类</div><div class="kpi-value">'+(f.acq_cats||[]).length+'</div></div>'+
    '<div class="kpi"><div class="kpi-label">深耕型品类</div><div class="kpi-value">'+(f.deep_cats||[]).length+'</div></div>'+
    '<div class="kpi"><div class="kpi-label">H1 核心盘</div><div class="kpi-value">'+(f.H1||[]).length+'</div></div>'+
    '<div class="kpi"><div class="kpi-label">H2 增长盘</div><div class="kpi-value">'+(f.H2||[]).length+'</div></div></div>'+
    '<div class="kpi-grid">'+
    '<div class="kpi"><div class="kpi-label">供水塔</div><div class="kpi-value" style="font-size:18px">'+esc(wt.n||'未识别')+'</div><div class="kpi-sub">近5月累计净利 '+fmt(wt.cum_np5)+' 万</div></div>'+
    '<div class="kpi"><div class="kpi-label">横复记录</div><div class="kpi-value" style="font-size:18px">'+fmt((f.cross||{}).total||0)+'</div></div>'+
    '<div class="kpi"><div class="kpi-label">利润集中度</div><div class="kpi-value" style="font-size:18px;color:var(--red)">'+fm(f.top3_profit_share)+'%</div></div>'+
    '<div class="kpi"><div class="kpi-label">孵化项目</div><div class="kpi-value" style="font-size:18px">'+(f.incubate||[]).length+'</div></div></div>'+
  _expBtn(1,'导出 HTML')+'</div>';
  var cats=f.cats||[];
  if(cats.length){
    h+='<div class="card"><h3>品类概览 <span style="font-weight:400;color:var(--muted);font-size:12px">共 '+cats.length+' 个品类</span></h3><div class="table-wrap"><table><thead><tr>'+
      '<th>品类名</th><th>类型</th><th class="num">收入(万)</th><th class="num">净利(万)</th><th class="num">净利率</th><th class="num">获客边际</th><th>状态</th></tr></thead><tbody>';
    cats.forEach(function(c){
      var st=c.status||'normal',sc='';if(st==='warning')sc='tag-orange';else if(st==='danger')sc='tag-red';else sc='tag-green';
      h+='<tr><td>'+esc(c.n)+'</td><td>'+esc(c.tk||'-')+'</td><td class="num">'+fmt(c.rev)+'</td><td class="num">'+fmt(c.np)+'</td><td class="num">'+fm(c.rate,1)+'%</td><td class="num">'+fmt(c.acq_margin)+'</td><td><span class="tag '+sc+'">'+esc(st)+'</span></td></tr>';
    });
    h+='</tbody></table></div></div>';
  }
  return h;
}

// ═══════════════════════════════════════
//  Step 2 — 数据扫描
// ═══════════════════════════════════════
function r2(f){
  var bu=f.bu||{};
  var h='<div class="kpi-grid">'+
    '<div class="kpi"><div class="kpi-label">收入 (万)</div><div class="kpi-value">'+fm(bu.rev)+'</div><div class="kpi-sub">事业部总收入</div></div>'+
    '<div class="kpi"><div class="kpi-label">净利 (万)</div><div class="kpi-value">'+fm(bu.npf)+'</div><div class="kpi-sub">事业部总净利</div></div>'+
    '<div class="kpi"><div class="kpi-label">净利率</div><div class="kpi-value">'+fm(bu.rate,1)+'%</div><div class="kpi-sub">整体利润率</div></div>'+
    '<div class="kpi"><div class="kpi-label">外获客率</div><div class="kpi-value">'+fm(bu.ext_r,1)+'%</div><div class="kpi-sub">外部流量占比</div></div></div>'+
    _expBtn(2,'导出 HTML')+
    '<div class="card"><h3>营收与利润趋势 <span style="font-weight:400;color:var(--muted);font-size:12px">近12月</span></h3><div id="c1" class="chart-box"></div></div>'+
    '<div class="card"><h3>品类利润 Top10</h3><div id="c2" class="chart-box"></div></div>'+
    '<div class="card"><h3>品类利润矩阵 <span style="font-weight:400;color:var(--muted);font-size:12px">X=营收(万) Y=净利率(%) 气泡=净利规模</span></h3><div id="c3" class="chart-box"></div></div>';
  return h;
}

function charts(f){
  if(!window.echarts)return;
  try{
    var t=f.trend||[],cats=f.cats||[];
    if(t.length&&ge('c1')){
      var mo=t.slice(-12).map(function(x){return x.ym;}),rv=t.slice(-12).map(function(x){return x.rev;}),np=t.slice(-12).map(function(x){return x.npf;});
      var o1={tooltip:{trigger:'axis',backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{color:'#e2e8f0',fontSize:12}},legend:{data:['营收','净利'],bottom:5,textStyle:{color:'#94a3b8',fontSize:11}},grid:{left:70,right:70,top:35,bottom:60},xAxis:{type:'category',data:mo,axisLabel:{rotate:45,fontSize:10,color:'#64748b'},axisLine:{lineStyle:{color:'#334155'}}},yAxis:[{type:'value',name:'营收(万)',nameTextStyle:{color:'#64748b',fontSize:10},splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},{type:'value',name:'净利(万)',nameTextStyle:{color:'#64748b',fontSize:10},splitLine:{show:false},axisLabel:{color:'#64748b',fontSize:10}}],series:[{name:'营收',type:'bar',data:rv,itemStyle:{color:'#3b82f6',borderRadius:[4,4,0,0]},barWidth:'50%'},{name:'净利',type:'line',yAxisIndex:1,data:np,itemStyle:{color:'#22c55e'},symbol:'circle',symbolSize:7,lineStyle:{width:2}}]};
      echarts.init(ge('c1')).setOption(o1);
    }
    if(cats.length&&ge('c2')){
      var tc=cats.slice(0,10);
      var o2={tooltip:{trigger:'axis',axisPointer:{type:'shadow'},backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{color:'#e2e8f0',fontSize:12}},grid:{left:140,right:80,top:25,bottom:30},xAxis:{type:'value',splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},yAxis:{type:'category',data:tc.map(function(c){return c.n;}).reverse(),axisLabel:{fontSize:11,color:'#94a3b8'}},series:[{type:'bar',data:tc.map(function(c){return c.np;}).reverse(),itemStyle:{color:function(p){return p.value>=0?'#22c55e':'#ef4444';},borderRadius:[0,4,4,0]},label:{show:true,position:'right',fontSize:10,color:'#94a3b8',formatter:function(p){return p.value.toFixed(0)+'万';}}}]};
      echarts.init(ge('c2')).setOption(o2);
    }
    if(cats.length&&ge('c3')){
      var sc=cats.slice(0,20).filter(function(c){return c.rev>10;}),d=sc.map(function(c){return{name:c.n,value:[c.rev,c.rate,c.np]};});
      var o3={tooltip:{formatter:function(p){return p.data.name+'<br>营收:'+p.data.value[0].toFixed(0)+'万<br>净利率:'+p.data.value[1].toFixed(1)+'%<br>净利:'+p.data.value[2].toFixed(0)+'万';},backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{color:'#e2e8f0',fontSize:12}},grid:{left:85,right:60,top:50,bottom:65},xAxis:{name:'营收(万)',nameLocation:'center',nameGap:35,nameTextStyle:{color:'#64748b',fontSize:11},type:'value',splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},yAxis:{name:'净利率(%)',nameLocation:'center',nameGap:45,nameTextStyle:{color:'#64748b',fontSize:11},type:'value',splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},series:[{type:'scatter',data:d,symbolSize:function(d){return Math.max(10,Math.min(55,Math.abs(d[2]/25)));},itemStyle:{color:function(p){return p.data.value[2]>=0?'#22c55e':'#ef4444';},opacity:0.85},label:{show:true,formatter:function(p){return p.data.name;},fontSize:9,color:'#94a3b8',position:'top'},markLine:{silent:true,data:[{yAxis:0,lineStyle:{color:'#475569',type:'dashed'}}]}}]};
      echarts.init(ge('c3')).setOption(o3);
    }
  }catch(e){console.error('Chart error:',e);}
}

// ═══════════════════════════════════════
//  Step 3 — 初诊信号
// ═══════════════════════════════════════
function r3(f){
  var hits=f.hits||[],mods={};hits.forEach(function(h){var m=h.module;if(!mods[m])mods[m]=[];mods[m].push(h);});
  var h=_expBtn(3,'导出文档'),ord=['S1','S2','S3','S4','S5','S6','S7','S8','S9','S10','咬合验证'];
  ord.forEach(function(m){
    var hs=mods[m];if(!hs||!hs.length)return;
    var reds=hs.filter(function(x){return x.level==='red';}).length;
    var pid='p_'+m,open=S.panels[pid]!==false;
    h+='<div class="card"><div class="panel-h"><button class="panel-trigger'+(open?' open':'')+'" onclick="tg(\''+pid+'\')">'+
      '<span>'+esc(m)+' <span style="font-size:12px;color:var(--muted);font-weight:400">'+hs.length+'条'+(reds?' <span class="tag tag-red">'+reds+' 红</span>':'')+'</span></span>'+
      '<span class="arr">▼</span></button></div><div class="panel-body'+(open?' show':'')+'">';
    hs.forEach(function(r){h+='<div class="rc '+lvlClass(r.level)+'"><div class="rc-id">'+esc(r.icon||'')+' '+esc(r.id||'')+'</div><div class="rc-title">'+esc(r.title||'')+'</div><div class="rc-evi">'+esc(r.evidence||'')+'</div><div class="rc-act">▶ '+esc(r.action||'')+'</div></div>';});
    h+='</div></div>';
  });
  ord.forEach(function(m){if(mods[m])return;h+='<div class="card"><div class="panel-h"><span style="color:var(--text2);font-size:14px;font-weight:600">'+esc(m)+'</span></div><p class="empty-state">该模块暂无明显异常信号 ✓</p></div>';});
  return h;
}

// ═══════════════════════════════════════
//  Step 4 — 深度会诊
// ═══════════════════════════════════════
function renderStep4(f){
  // Check if insights are available (after analysis complete)
  if(S.consultation.insights&&S.consultation.insights.length){
    var h='<div class="card card-gradient" style="text-align:center;border-color:rgba(34,197,94,0.3)">'+
      '<p style="color:var(--green);font-size:16px;font-weight:600">✅ 会诊分析完成</p>'+
      '<p style="color:var(--text2);font-size:12px;margin-top:4px">AI已分析你的回答并生成深度洞察</p></div>';
    S.consultation.insights.forEach(function(ins){
      h+='<div class="card"><p style="color:#4ade80;font-weight:600">💡 '+esc(typeof ins==='string'?ins:(ins.title||ins.content||''))+'</p></div>';
    });
    h+='<div class="card card-gradient" style="text-align:center;border-color:rgba(139,92,246,0.3)">'+
      '<p style="color:var(--text2);font-size:13px;margin-bottom:12px">基于会诊结果，生成完整经营分析报告</p>'+
      '<button class="btn btn-primary btn-lg" onclick="generateReports()">📊 生成报告</button>'+
      '<div id="reportGenStatus" style="margin-top:12px"></div></div>';
    return h;
  }

  // Use API-loaded questions, NOT embedded data.js questions
  var cq=S.consultation.questions;
  // If no questions loaded yet, auto-generate
  if(!cq||!cq.length){
    generateConsultation();
    return '<div class="card" style="text-align:center;padding:40px">'+
      '<p style="color:var(--text2);font-size:15px;margin-bottom:16px">AI 正在分析数据，动态生成诊断问题...</p>'+
      '<div class="loading"><div class="loading-spinner"></div></div>'+
      '<div id="conGenStatus" style="margin-top:12px"></div></div>';
  }

  // If all questions answered, show completion
  if(S.consultation.currentQ>=cq.length){return renderConComplete(cq);}

  var q=cq[S.consultation.currentQ];
  var answered=Object.keys(S.consultation.answers).length;
  var progress=(answered>=cq.length)?100:Math.round(((S.consultation.currentQ)/cq.length)*100);
  var layerName=q.layer_name||'';
  var layerColors={1:'#ef4444',2:'#f59e0b',3:'#3b82f6',4:'#22c55e',5:'#a855f7'};
  var layerColor=layerColors[q.layer]||'#64748b';
  var h='<div class="card"><h3>深度会诊 <span style="font-weight:400;color:var(--text2);font-size:12px">第 '+(S.consultation.currentQ+1)+'/'+cq.length+' 题 · 已回答 '+answered+' 题</span></h3>'+
    '<div class="con-progress"><div class="con-progress-bar"><div class="con-progress-fill" style="width:'+progress+'%"></div></div></div>'+
    '<div class="con-layer" style="color:'+layerColor+'">'+esc(layerName)+'</div></div>'+
    '<div class="card"><div class="qbox">'+
    '<div class="q-num">Q'+(S.consultation.currentQ+1)+' · '+esc(layerName)+(q.is_core?' · <span style="color:#f59e0b">核心诊断题</span>':'')+'</div>'+
    '<div class="q-text">'+esc(q.question)+'</div>'+
    '<div class="opt-list">';
  (q.options||[]).forEach(function(o,i){
    var sel=S.consultation.answers[q.id]===o;
    h+='<button class="btn btn-ghost'+(sel?' pick':'')+'" onclick="ans(\''+q.id+'\',\''+esc(o).replace(/'/g,'&apos;')+'\')">'+(i+1)+'. '+esc(o)+'</button>';
  });
  h+='</div><textarea class="con-note" placeholder="补充说明（可选）" onchange="note(\''+q.id+'\',this.value)">'+esc(S.consultation.notes[q.id]||'')+'</textarea></div></div>';
  h+='<div class="con-jump">';
  cq.forEach(function(_,i){
    var cls=i===S.consultation.currentQ?'cur':'';
    h+='<button class="'+cls+'" onclick="jumpQ('+i+')" title="Q'+(i+1)+'">'+(i+1)+'</button>';
  });
  h+='</div>';
  h+='<div style="display:flex;gap:8px;margin-top:10px"><button class="btn btn-ghost" onclick="pq()" '+(S.consultation.currentQ===0?'disabled':'')+'>← 上一题</button><button class="btn btn-primary" onclick="nq()">下一题 →</button></div>';
  if(answered>=cq.length)h+=renderConComplete(cq);
  return h;
}

function getQuestions(){
  var cq=(window.__JT_CONSULTATION_QUESTIONS__||{}).questions||[];
  if(cq.length)return cq;
  return [
    {id:'q1',layer:1,layer_name:'止血层',question:'整体净利率偏低，是主营业务盈利能力薄，还是被投放和孵化吃掉了？',options:['主营业务盈利能力偏薄','被前端投放和新品孵化吃掉','两者都有','需要进一步分析'],affects:['S5','S6','S10']},
    {id:'q2',layer:1,layer_name:'止血层',question:'你更倾向先收缩止血，还是维持投入做厚LTV？',options:['先收缩止血','维持投入，做厚LTV','两者兼顾，分品类区别对待'],affects:['S5','S10']},
    {id:'q3',layer:2,layer_name:'诊断层',question:'复购断崖是真实的，还是第四阶用户基数小数字失真？',options:['断崖真实，是结构性问题','第四阶用户基数小，数字失真','部分品类是真实的，部分不是'],affects:['S2']},
    {id:'q4',layer:2,layer_name:'诊断层',question:'外部投放首单ROI偏低，是引流设计还是该砍的亏损项？',options:['首单让利、后端回收的引流设计','真正该砍的亏损项','部分渠道是引流设计，部分确实亏损'],affects:['S3','S5','S6']},
    {id:'q5',layer:3,layer_name:'决策层',question:'你更倾向于预算从外部收回投向内部，还是保住外部优化素材？',options:['预算从外部收回投向内部','保住外部量，优化素材提升ROI','两者并行，逐步过渡'],affects:['S3','S5']},
    {id:'q6',layer:3,layer_name:'决策层',question:'交付命脉集中在少数老师身上，是个人影响力还是课程体系？',options:['完全是非他不可的个人影响力','部分是个人IP，部分是课程体系','课程和体系才是核心竞争力'],affects:['S7','S1']},
    {id:'q7',layer:4,layer_name:'战略层',question:'对头部老师，你倾向深度绑定IP还是去个人化？',options:['深度绑定打造IP','推进去个人化（方法论文档化）','双轨并行：头部绑定IP+腰部去个人化'],affects:['S7','S1']},
    {id:'q8',layer:5,layer_name:'验证层',question:'回顾以上问题，你认为最核心的3个问题是什么？',options:['已明确3个核心问题','需要更多讨论才能确定','问题太多，难以聚焦'],affects:['S5','S10']},
  ];
}

function generateConsultation(){
  var el=ge('conGenStatus');
  if(el)el.innerHTML='<div class="loading"><div class="loading-spinner"></div><p>AI 正在分析经营数据，生成针对性诊断问题...</p></div>';
  fetch('/api/consultation/generate',{method:'POST'})
    .then(function(r){return r.json();})
    .then(function(d){
      if(d.questions&&d.questions.length){
        S.consultation.questions=d.questions||[];
        S.consultation.answers={};  // Reset answers
        S.consultation.notes={};
        S.consultation.currentQ=0;
        render();
      }else{
        toast('问题生成失败，请重试');
      }
    }).catch(function(e){
      toast('请求失败: '+e.message);
    });
}

function analyzeConsultation(){
  var el=ge('conGenStatus');
  if(el)el.innerHTML='<div class="loading"><div class="loading-spinner"></div><p>正在分析会诊结果...</p></div>';
  fetch('/api/consultation/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({answers:S.consultation.answers,notes:S.consultation.notes})})
    .then(function(r){return r.json();})
    .then(function(d){
      S.consultation.insights=d.insights||[];
      S.steps[4]={status:'done'};
      // Auto-generate reports after consultation (will unlock 5-8 when done)
      generateReports();
      render();
      render();
    }).catch(function(e){
      toast('分析请求失败，请稍后重试');
    });
}

function generateReports(){
  var el=ge('reportGenStatus');
  if(el)el.innerHTML='<div class="loading"><div class="loading-spinner"></div><p>正在生成报告...</p></div>';
  // Show loading on steps 5-8 immediately
  for(var i=5;i<=8;i++){S.steps[i]={status:'loading',msg:'生成中...'};}
  buildSidebar();
  fetch('/api/pipeline/generate_reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({run_llm:S.runLLM})})
    .then(function(r){return r.json();})
    .then(function(d){
      if(d.error){toast('报告生成失败: '+d.error);return;}
      startPolling();
    }).catch(function(e){
      toast('生成请求失败，请稍后重试');
    });
}

function r4(){
  return renderStep4(S.facts||{});
}

function renderConComplete(cq){
  var answered=Object.keys(S.consultation.answers).length;
  return '<div class="card card-gradient" style="text-align:center;margin-top:12px;border-color:rgba(34,197,94,0.3)">'+
    '<p style="color:var(--green);font-size:16px;font-weight:600">✅ 会诊完成！全部'+cq.length+'题已答完（已答 '+answered+' 题）</p>'+
    '<p style="color:var(--text2);font-size:12px;margin-top:4px">你的答案已保存，将影响后续经营建议的优先级</p>'+
    '<button class="btn btn-primary btn-lg" style="margin-top:12px" onclick="analyzeConsultation()">🔬 分析会诊结果</button></div>';
}

function ans(id,val){S.consultation.answers[id]=val;render();}
function note(id,val){S.consultation.notes[id]=val;}
function saveCon(){}  // No localStorage in v4
function nq(){var cq=S.consultation.questions;var q=cq[S.consultation.currentQ];if(q&&!S.consultation.answers[q.id]){S.consultation.answers[q.id]=(q.options||[])[0];}if(S.consultation.currentQ<cq.length-1){S.consultation.currentQ++;render();}}
function pq(){if(S.consultation.currentQ>0){S.consultation.currentQ--;render();}}
function jumpQ(i){S.consultation.currentQ=i;render();}

// ═══════════════════════════════════════
//  Step 5 — 经营分析报告
// ═══════════════════════════════════════
var _curReport='S1';
function r5(f){
  var h='<div class="card"><h3>经营分析报告</h3>'+
    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px">';
  REPORT_MODULES.forEach(function(r){h+='<button class="btn btn-report btn-sm" onclick="sr(\''+r.id+'.html\',\''+r.id+'\')">'+r.label+'</button>';});
  h+='</div>'+
    '<div class="report-toolbar">'+
      '<span style="font-size:12px;color:var(--muted)">选中：<strong id="curReportLabel" style="color:var(--text)">S1 产品结构</strong></span>'+
      '<div style="display:flex;gap:8px">'+
        '<button class="btn btn-sm btn-export-html" onclick="exportCurReport()">导出当前报告 HTML</button>'+
        '<button class="btn btn-sm btn-export" onclick="exportStep(5)">导出总报告 DOCX</button>'+
      '</div>'+
    '</div>'+
    '<div class="iframe-wrap"><iframe id="rf" src="reports/S1.html"></iframe></div></div>';
  var cats=(f.cats||[]).filter(function(c){return c.rev>10;});
  if(cats.length)h+='<div class="card"><h3>品类利润矩阵</h3><div id="c4" class="chart-box"></div></div>';
  return h;
}

function sr(name,id){
  var el=ge('rf');if(el)el.src='reports/'+name;
  _curReport=id||name.replace('.html','');
  var lbl=ge('curReportLabel');
  if(lbl){var m=REPORT_MODULES.find(function(r){return r.id===_curReport;});lbl.textContent=m?m.label:_curReport;}
}

function exportCurReport(){window.open('/api/export/report/'+_curReport,'_blank');}

function chartMatrix(f){
  if(!window.echarts)return;
  var cats=(f.cats||[]).filter(function(c){return c.rev>10;}).slice(0,15);
  if(!cats.length||!ge('c4'))return;
  try{
    var d=cats.map(function(c){return{name:c.n,value:[c.rev,c.rate,c.np]};});
    var o={tooltip:{formatter:function(p){return p.data.name+'<br>营收:'+p.data.value[0].toFixed(0)+'万<br>净利率:'+p.data.value[1].toFixed(1)+'%<br>净利:'+p.data.value[2].toFixed(0)+'万';},backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{color:'#e2e8f0',fontSize:12}},
      grid:{left:85,right:60,top:50,bottom:65},xAxis:{name:'营收(万)',nameLocation:'center',nameGap:35,nameTextStyle:{color:'#64748b',fontSize:11},type:'value',splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},
      yAxis:{name:'净利率(%)',nameLocation:'center',nameGap:45,nameTextStyle:{color:'#64748b',fontSize:11},type:'value',splitLine:{lineStyle:{color:'#1e293b',type:'dashed'}},axisLabel:{color:'#64748b',fontSize:10}},
      series:[{type:'scatter',data:d,symbolSize:function(d){return Math.max(10,Math.min(55,Math.abs(d[2]/25)));},itemStyle:{color:function(p){return p.data.value[2]>=0?'#22c55e':'#ef4444';},opacity:0.85},label:{show:true,formatter:function(p){return p.data.name;},fontSize:9,color:'#94a3b8',position:'top'},markLine:{silent:true,data:[{yAxis:0,lineStyle:{color:'#475569',type:'dashed'}}]}}]};
    echarts.init(ge('c4')).setOption(o);
  }catch(e){}
}

// ═══════════════════════════════════════
//  Step 6 — 经营改善计划
// ═══════════════════════════════════════
function r6(f){
  var h=_expBtn(6,'导出文档')+'<div class="card"><h3>经营改善计划 · 加减乘除框架</h3><p style="color:var(--text2);font-size:12px">基于经营数据的四象限动作建议</p></div><div class="g2">';
  var plus=[{n:'内部高ROI流量加码',a:'把内部流量/横复作为下月增量主战场',r:'降低外部信息流单点依赖'},{n:'后端复购修复',a:'一阶→二阶→三阶→四阶断点单拆，后端从普通链路→利润漏斗',r:'后端LTV明确提升抓手'}];
  h+=_ob('＋ 加大投入','tag-green','#22c55e',plus);
  var minus=[];
  var badCats=(f.cats||[]).filter(function(c){return(c.acq_margin||0)<-5&&(c.ext||0)>50;}).slice(0,3);
  badCats.forEach(function(c){minus.push({n:'外投收缩·'+c.n,a:'获客边际<0停扩量/降预算',r:'避免越投越亏'});});
  var badInc=(f.incubate||[]).filter(function(i){return(i.cum||0)<-200;});
  badInc.forEach(function(i){minus.push({n:'孵化止血·'+i.n,a:'累计亏损'+fmt(i.cum)+'万，按产品委员会规则复核关停',r:'止住失血'});});
  if(!minus.length)minus.push({n:'暂无需要紧急收缩的项目',a:'持续监控',r:'持续监控'});
  h+=_ob('－ 收缩停止','tag-red','#ef4444',minus);
  var multi=[];
  var goodCats=(f.cats||[]).filter(function(c){return(c.np||0)>50&&(c.rate||0)>15;}).slice(0,2);
  if(goodCats.length)multi.push({n:'盈利品类打法复制',a:'提炼 '+goodCats.map(function(c){return c.n;}).join('、')+' 的共性打法',r:'新品不再靠感觉孵化'});
  var wt=f.water_tower||{};if(wt.n)multi.push({n:'供水塔能力外溢·'+wt.n,a:'获客/转化/班主任动作模块化',r:'横复从自然发生→可运营系统'});
  if(!multi.length)multi.push({n:'寻找可复制模式',a:'需先验证一个可复制的最小成功单元',r:'为后续规模化打基础'});
  h+=_ob('× 复制放大','tag-yellow','#eab308',multi);
  var div_=[{n:'拆除协同障碍',a:'内部计价+横复共享KPI',r:'品类时代→平台时代'},{n:'预算错配矫正',a:'按获客边际利润排序投放预算',r:'同样花费更高利润'},{n:'去老师单点依赖',a:'方法论文档化+副老师培养',r:'老师不再是单一风险点'}];
  h+=_ob('÷ 去除结构障碍','tag-orange','#f59e0b',div_);
  h+='</div><div class="iframe-wrap" style="height:50vh;margin-top:10px"><iframe src="reports/improve_plan.html"></iframe></div>';
  return h;
}

function _ob(t,c,color,is){
  var h='<div class="card"><h3 style="color:'+color+'">'+t+'</h3>';
  if(!is||!is.length)return h+'<p style="color:var(--muted)">暂无</p></div>';
  is.forEach(function(i){h+='<div class="rc rc-green"><div class="rc-title">'+esc(i.n)+'</div><div class="rc-evi">'+esc(i.a)+'</div><div style="color:var(--green);font-size:12px">🎯 '+esc(i.r)+'</div></div>';});
  return h+'</div>';
}

// ═══════════════════════════════════════
//  Step 7 — 机会扫描
// ═══════════════════════════════════════
function r7(f){
  var opps=f.opps||[];
  var h=_expBtn(7,'导出文档')+'<div class="card"><h3>机会池 <span style="font-weight:400;color:var(--muted);font-size:12px">'+opps.length+' 条机会</span></h3>';
  if(!opps.length)return h+'<p class="empty-state">暂无机会数据</p></div>';
  opps.forEach(function(o){
    var pc=o.priority||'P2',tagCls='tag-'+({P0:'red',P1:'orange',P2:'yellow'}[pc]||'gray');
    h+='<div class="opp"><h4><span class="tag '+tagCls+'">'+esc(pc)+'</span> '+esc(o.title||'未命名机会')+'</h4>'+
      '<div class="opp-row"><span class="lbl">未来价值</span><span class="val">'+esc(o.future||'-')+'</span></div>'+
      '<div class="opp-row"><span class="lbl">为什么是现在</span><span class="val">'+esc(o.why_now||'-')+'</span></div>'+
      '<div class="opp-row"><span class="lbl">凭什么是我们</span><span class="val">'+esc(o.why_us||'-')+'</span></div>'+
      '<div class="opp-row"><span class="lbl">下一步</span><span class="val next">'+esc(o.next||'-')+'</span></div></div>';
  });
  h+='</div><div class="iframe-wrap" style="height:40vh"><iframe src="reports/opportunities.html"></iframe></div>';
  return h;
}

// ═══════════════════════════════════════
//  Step 8 — 关键战役
// ═══════════════════════════════════════
function r8(f){
  var cs=f.campaigns||[];
  var h=_expBtn(8,'导出文档')+'<div class="card"><h3>关键战役 · 道法术器框架</h3>';
  if(!cs.length)return h+'<p class="empty-state">暂无战役数据</p></div>';
  cs.forEach(function(c){
    h+='<div class="camp"><h4>⚔️ '+esc(c.name||'未命名战役')+'</h4>';
    if(c.opp_ref)h+='<div class="camp-opp-ref">关联机会：'+esc(c.opp_ref)+'</div>';
    h+='<div class="camp-row"><span class="lbl">道</span><span class="val">'+esc(c.dao||'-')+'</span></div>'+
      '<div class="camp-row"><span class="lbl">法</span><span class="val">'+esc(c.fa||'-')+'</span></div>'+
      '<div class="camp-row"><span class="lbl">术</span><span class="val">'+esc(c.shu||'-')+'</span></div>'+
      '<div class="camp-row"><span class="lbl">器</span><span class="val">'+esc(c.qi||'-')+'</span></div></div>';
  });
  var answered=Object.keys(S.consultation.answers).length;
  if(answered>0){
    h+='<p style="color:var(--muted);font-size:11px;margin-top:10px">会诊答案摘要：已答 '+answered+' 题 ';
    var keys=Object.keys(S.consultation.answers).slice(0,5);
    keys.forEach(function(k){h+=esc(k)+'='+esc(S.consultation.answers[k].substring(0,15))+'... ';});
    h+='</p>';
  }
  h+='</div>';
  return h;
}

// ═══════════════════════════════════════
//  Chat
// ═══════════════════════════════════════
function buildFactsSummary(){
  var f=S.facts||{};if(!f.bu)return{};
  var cats=(f.cats||[]).slice(0,8).map(function(c){return{n:c.n,tk:c.tk,rev:c.rev,np:c.np,rate:c.rate,gp_r:c.gp_r,ext_r:c.ext_r,acq_margin:c.acq_margin};});
  var reds=(f.hits||[]).filter(function(h){return h.level==='red';}).slice(0,8).map(function(h){return{title:h.title,evidence:(h.evidence||'').substring(0,60),action:h.action};});
  return{bu_name:f.bu_name||'待导入',bu:f.bu||{},water_tower:extractWT(f),cats:cats,hits:reds,opps:(f.opps||[]).slice(0,3),consultation_answers:S.consultation.answers||{}};
}
function extractWT(f){var wt=f.water_tower||{};if(!wt.n)return{};return{n:wt.n,rev:wt.rev,np:wt.np,rev_mom:wt.rev_mom,cum_np5:wt.cum_np5};}

function sc(){
  var inp=ge('chatInput'),q=inp.value.trim();if(!q||S.chat.loading)return;inp.value='';S.chat.loading=true;appendChat('user',q);showTyping();
  fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,facts_summary:buildFactsSummary()})})
    .then(function(r){if(!r.ok)throw new Error('API error');return r.json();})
    .then(function(d){hideTyping();appendChat('assistant',d.reply||'空响应');S.chat.loading=false;})
    .catch(function(e){hideTyping();appendChat('assistant',localChat(q));S.chat.loading=false;});
}

function showTyping(){
  var container=ge('chatResponse');container.style.display='block';
  var div=document.createElement('div');div.className='chat-msg chat-msg-asst typing';div.id='typingIndicator';
  div.innerHTML='<span class="typing-dot">●</span><span class="typing-dot">●</span><span class="typing-dot">●</span>';
  container.appendChild(div);container.scrollTop=container.scrollHeight;
}
function hideTyping(){var el=ge('typingIndicator');if(el)el.remove();}

function localChat(q){
  var f=S.facts||{},wt=f.water_tower||{};
  if(q.indexOf('供水塔')>=0)return'供水塔：'+esc(wt.n||'未识别')+'（近5月累计净利'+fm(wt.cum_np5)+'万）。';
  if(q.indexOf('风险')>=0||q.indexOf('问题')>=0){var rs=(f.hits||[]).filter(function(h){return h.level==='red';}).slice(0,5);return rs.length?'当前最严重风险：<br>'+rs.map(function(h){return'• '+h.title+'：'+h.evidence;}).join('<br>'):'暂无红色信号。';}
  if(q.indexOf('建议')>=0||q.indexOf('动作')>=0)return'核心方向：<br>1. 验证供水塔异常<br>2. 横复产品化<br>3. 负边际品类止损<br>4. 内部计价+共享KPI<br>5. 盈利品类打法复制';
  return'我是经营分析助手（当前数据：'+(f.hits||[]).length+'条信号，'+(f.cats||[]).length+'个品类）。您可以问：<br>• 当前最大的风险是什么？<br>• 供水塔情况如何？<br>• 建议怎么行动？';
}

function appendChat(role,content){
  var container=ge('chatResponse');container.style.display='block';
  var div=document.createElement('div');div.className='chat-msg chat-msg-'+(role==='user'?'user':'asst');
  div.innerHTML=content.replace(/\n/g,'<br>');container.appendChild(div);container.scrollTop=container.scrollHeight;
}

// ═══════════════════════════════════════
//  Export
// ═══════════════════════════════════════
function exportStep(step){
  if(step===1||step===2){window.open('/api/export/html/'+step,'_blank');}
  else{window.open('/api/export/docx/'+step,'_blank');}
}
function _expBtn(step,label){
  return'<div style="margin-top:20px;text-align:right"><button class="btn btn-export" onclick="exportStep('+step+')">'+label+'</button></div>';
}

// ═══════════════════════════════════════
//  Helpers
// ═══════════════════════════════════════
function toast(msg){
  var el=document.createElement('div');el.className='toast';el.textContent=msg;
  document.body.appendChild(el);
  setTimeout(function(){el.remove();},2500);
}

function go(n){
  var st=S.steps[n]||{status:'locked'};
  if(st.status==='locked'){toast('步骤 '+n+' 尚未解锁，请先完成前置步骤');return;}
  S.currentStep=n;
  updateNav();
  render();
  window.location.hash='step'+n;
}

function updateNav(){
  var btns=document.querySelectorAll('.side-nav button[data-s]');
  btns.forEach(function(b){b.classList.toggle('active',+b.dataset.s===S.currentStep);});
  var ind=ge('stepInd');if(ind)ind.textContent=S.currentStep+'/8';
}

function tg(id){S.panels[id]=!S.panels[id];render();}

function toggleSide(){var sd=ge('sidebar');sd.classList.toggle('open');ge('sideBackdrop').classList.toggle('show');}

function sb(hits){
  if(!hits||!hits.length)return'';
  var r=0,o=0,y=0,g=0,gr=0;hits.forEach(function(h){var l=h.level;if(l==='red')r++;else if(l==='orange')o++;else if(l==='yellow')y++;else if(l==='green')g++;else gr++;});
  var p='<div class="signal-bar">';
  if(r)p+='<span class="sig sig-red">🔴 '+r+' 红色</span>';
  if(o)p+='<span class="sig sig-orange">🟠 '+o+' 橙色</span>';
  if(y)p+='<span class="sig sig-yellow">🟡 '+y+' 黄色</span>';
  if(g)p+='<span class="sig sig-green">🟢 '+g+' 绿色</span>';
  if(gr)p+='<span class="sig sig-gray">⚪ '+gr+' 灰色</span>';
  p+='<span class="sig sig-gray">📋 '+hits.length+' 条信号</span></div>';
  return p;
}

// ═══════════════════════════════════════
//  Polling
// ═══════════════════════════════════════
function startPolling(){
  if(S.pollingTimer)clearInterval(S.pollingTimer);
  S.pollingTimer=setInterval(pollStatus,1000);
  pollStatus();
}

function pollStatus(){
  fetch('/api/pipeline/status').then(function(r){return r.json();}).then(function(s){
    // Sync step states FROM SERVER API (per-step format)
    var serverSteps=s.steps||{};
    for(var k in serverSteps){
      S.steps[k]={status:serverSteps[k].status,label:serverSteps[k].label,msg:serverSteps[k].msg||''};
    }

    var s2=S.steps[2]||{},s3=S.steps[3]||{},s4=S.steps[4]||{};

    // Re-fetch facts if data is ready but S.facts is stale (pipeline ran after boot)
    if((s2.status==='done'||s3.status==='done')&&(!S.facts||!S.facts.bu)){
      fetch('/api/facts').then(function(r){if(r.ok)return r.json();return null;}).then(function(f){
        if(f&&f.bu){S.facts=f;render();buildSidebar();}
      });
    }

    // Update progress bar on step 1
    var pbBar=ge('pbBar'),pbPhase=ge('pbPhase'),pbMsg=ge('pbMsg');
    if(pbBar&&pbPhase){
      if(s2.status==='loading'){pbBar.style.width='20%';pbPhase.textContent='加载数据中...';if(pbMsg)pbMsg.textContent=s2.msg||'';}
      else if(s2.status==='done'&&(s3.status==='loading'||s3.status==='locked')){pbBar.style.width='60%';pbPhase.textContent='扫描信号中...';if(pbMsg)pbMsg.textContent=(s3.msg||'等待中...');}
      else if(s2.status==='done'&&s3.status==='done'){pbBar.style.width='100%';pbPhase.textContent='已完成，进入深度会诊';if(pbMsg)pbMsg.textContent='';
        // Add manual button as fallback if user is still on step 1
        if(S.currentStep===1&&!ge('btnGoStep4')){
          var pa=ge('progressArea');if(pa){
            var div=document.createElement('div');div.style.textAlign='center';div.style.marginTop='12px';
            div.innerHTML='<button class="btn btn-primary btn-lg" id="btnGoStep4" onclick="go(4)">进入深度会诊 →</button>';
            pa.appendChild(div);
          }
        }
      }
    }

    // Auto-navigation: step by step (else-if prevents chain jumps in one poll)
    if(S.currentStep===1&&s2.status==='done'){go(2);}
    else if(S.currentStep===2&&s3.status==='done'){go(3);}
    else if(S.currentStep===3&&(s4.status==='active'||s4.status==='loading')){go(4);}

    // Stop polling when idle
    if(!s.running&&S.pollingTimer){
      var active=false;
      for(var i=1;i<=8;i++){if((S.steps[i]||{}).status==='loading'){active=true;break;}}
      if(!active){clearInterval(S.pollingTimer);S.pollingTimer=null;}
    }

    buildSidebar();
  }).catch(function(e){
    // polling error, ignore silently
  });
}

// ═══════════════════════════════════════
//  Keyboard Shortcuts
// ═══════════════════════════════════════
document.addEventListener('keydown',function(e){
  if(e.target.tagName==='INPUT'||e.target.tagName==='TEXTAREA')return;
  var k=e.key;if(k>='1'&&k<='8'){go(parseInt(k,10));return;}
  if(k==='Escape'){ge('chatResponse').style.display='none';ge('chatResponse').innerHTML='';}
});

if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',boot);}else{boot();}

