"use strict";

/* 主筛选只作用于下一次搜索；本地过滤和选择始终绑定当前结果及其站点。 */
const advancedKeys=["f-days","f-reviews-max","f-fulfillment","f-traffic","f-size-tier","exclude-asins","exclude-brands"];
const selection=new Set();
const dataKey=p=>basketKey(p.site,p.asin);
let dataIndex=new Map(), visibleRows=[], viewMode="table", started=false;
let sortedCache=null, statsKey=null;
let localRules=[];
/* Product exclusions are a local view. Never pass them to a paid query, quote or cache key. */
const barrierView=(()=>{
  const {rules,byId,common,config,termsFrom,analyze,decide}=ProductBarriers;
  const key="barrierFilters.v1";
  let choice=config(), evidence=new WeakMap(), decisions=new WeakMap(), reportRows=[];
  const kept=new Set();
  let reportDirty=true;
  const labels={excluded:"已排除",review:"待核实",kept:"本批保留",unmatched:"未命中",off:"未启用"};
  const active=()=>choice.ids.length+choice.terms.length>0;
  const current=()=>config(choice);
  const buttons=()=>$("barrier-panel").querySelectorAll("input[data-barrier]");
  const describe=p=>[...p.ids.map(id=>byId.get(id).label),...p.terms.map(t=>"词 · "+t)];
  function result(p){
    if(!active())return {state:"off",reasons:[],hide:false};
    let item=decisions.get(p);
    if(item)return item;
    const k=dataKey(p);
    let facts=evidence.get(p);
    if(!facts){facts=analyze(p,detailCache[k]?.detail,choice.ids);evidence.set(p,facts);}
    item=decide(facts,choice);
    if(kept.has(k)&&item.state!=="unmatched")item.state="kept";
    item.hide=item.state==="excluded"||(choice.strict&&item.state==="review");
    decisions.set(p,item);return item;
  }
  const passes=p=>!active()||!result(p).hide;
  function clearCache(){
    sortedCache=null;statsKey=null;decisions=new WeakMap();reportDirty=true;
    reportRows=[];
  }
  function batch(){
    evidence=new WeakMap();kept.clear();clearCache();
    $("barrier-summary").classList.add("hidden");
  }
  function detailsChanged(p){
    if(!active()){evidence=new WeakMap();return;}
    const before=result(p),k=dataKey(p);
    evidence=new WeakMap();kept.delete(k);clearCache();
    const after=result(p);
    if(before.state===after.state&&before.reasons.join()===after.reasons.join()){summary();return;}
    const previous=pageNo;
    refresh();
    if(previous>1){pageNo=previous;renderResults();}
    if(!after.hide){
      const row=[...document.querySelectorAll("#search-results tr[data-key]")].find(tr=>tr.dataset.key===k);
      if(row)toggleMore(row,row.querySelector("[data-more]"),p);
    }
  }
  function summary(){
    const open=active()&&searchProducts.length;
    $("barrier-summary").classList.toggle("hidden",!open);
    if(!open||!reportDirty)return;
    reportDirty=false;
    const counts={excluded:0,review:0,kept:0,unmatched:0};
    reportRows=[];
    for(const p of searchProducts){
      const item=result(p);
      counts[item.state]++;
      if(item.state!=="unmatched")reportRows.push({p,...item});
    }
    const n=searchProducts.length, hidden=counts.excluded+(choice.strict?counts.review:0);
    $("barrier-stats").innerHTML=`${icon("shield")}<b>门槛初筛</b><span>共 ${num(n)} 件</span><span>排除 <b>${num(counts.excluded)}</b></span>
      <span>待核实 <b>${num(counts.review)}</b>${choice.strict?"（已隐藏）":"（保留）"}</span>
      ${counts.kept?`<span>本批保留 <b>${num(counts.kept)}</b></span>`:""}
      <span>门槛筛后 <b>${num(n-hidden)}</b> 件</span>`;
    $("barrier-report").disabled=!reportRows.length;
    $("barrier-report").title=reportRows.length?"查看命中依据，可在本批次手动保留":"本批次没有命中所选类别或待核实的商品";
  }
  function refresh(){
    if(!searchProducts.length){renderCompare();return;}
    const previous=selection.size;
    for(const k of selection){
      const p=dataIndex.get(k);
      if(!p||!passes(p))selection.delete(k);
    }
    pageNo=1;renderResults();renderCompare();
    if(previous>selection.size)toast(`已取消勾选 ${previous-selection.size} 件被隐藏的商品`);
  }
  function setExpanded(yes){
    $("barrier-extra").classList.toggle("hidden",!yes);
    $("barrier-more").setAttribute("aria-expanded",String(yes));
    renderChosen();
  }
  function renderChosen(){
    const expanded=!$("barrier-extra").classList.contains("hidden");
    const rest=choice.ids.filter(id=>!common.includes(id));
    const other=rest.length+choice.terms.length;
    $("barrier-other-count").textContent=other?` (${other})`:"";
    const chips=[...(expanded?[]:rest.map(id=>[byId.get(id).label,"category",id])),
      ...choice.terms.map((term,i)=>[term,"word",i])];
    if(!expanded&&choice.strict&&active())chips.push(["同时隐藏待核实","strict",""]);
    $("barrier-chosen").classList.toggle("hidden",!chips.length);
    $("barrier-chosen").innerHTML=chips.map(([label,kind,value])=>`<button type="button" class="barrier-chip" data-unset="${kind}" data-value="${esc(value)}" title="取消排除 · ${esc(label)}">${esc(label)} ${icon("close")}</button>`).join("");
    $("barrier-fold-count").textContent=active()?` (${choice.ids.length+choice.terms.length})`:"";
  }
  function sync(){
    for(const el of buttons())el.checked=choice.ids.includes(el.dataset.barrier);
    $("barrier-strict").checked=choice.strict;
    $("barrier-clear").disabled=!active()&&!choice.strict&&!$("barrier-word-input").value;
    $("barrier-usual").disabled=common.every(id=>choice.ids.includes(id));
    $("barrier-all").disabled=choice.ids.length===rules.length;
    renderChosen();
  }
  function change(next){
    const normalized=config(next);
    if(JSON.stringify(normalized)===JSON.stringify(choice)){sync();return;}
    if(normalized.ids.join()!==choice.ids.join())evidence=new WeakMap();
    choice=normalized;
    preference.set(key,JSON.stringify(choice));
    kept.clear();clearCache();sync();refresh();
  }
  function reset(){
    $("barrier-word-input").value="";
    change({});setExpanded(false);
  }
  function addWords(){
    const input=$("barrier-word-input"),words=termsFrom(input.value);
    if(!words.length)return toast("请填写有效的排除词");
    const terms=[...new Set([...choice.terms,...words])];
    if(terms.length>50||terms.some(t=>t.length>80))return toast("最多 50 个排除词，每个词不超过 80 字符");
    input.value="";change({...choice,terms});input.focus();
  }
  function validate(input){
    if(!input||typeof input!=="object"||Array.isArray(input))throw new Error("门槛排除应为包含 ids 和 terms 的对象。");
    const {ids=[],terms=[],strict=false}=input;
    if(!Array.isArray(ids)||ids.some(id=>!byId.has(id))||typeof strict!=="boolean")throw new Error("门槛排除类别或待核实设置无效。");
    if(!Array.isArray(terms)||terms.length>50||terms.some(t=>typeof t!=="string"||t.length>80||!termsFrom(t).length))throw new Error("请检查自定义排除词。");
    return config(input);
  }
  function init(){
    try{choice=validate(JSON.parse(preference.get(key)||"{}"));}catch(_){choice=config();}
    const box=r=>`<label class="barrier-check" title="${esc(r.help)}"><input id="barrier-${r.id}" type="checkbox" data-barrier="${r.id}"><span>${esc(r.label)}</span></label>`;
    $("barrier-primary").innerHTML=rules.filter(r=>common.includes(r.id)).map(box).join("");
    $("barrier-options").innerHTML=rules.filter(r=>!common.includes(r.id)).map(box).join("");
    $("barrier-panel").onchange=e=>{
      if(e.target.hasAttribute("data-barrier"))change({...choice,ids:[...buttons()].filter(b=>b.checked).map(b=>b.dataset.barrier)});
      if(e.target.id==="barrier-strict")change({...choice,strict:e.target.checked});
    };
    $("barrier-chosen").onclick=e=>{
      const b=e.target.closest("[data-unset]");if(!b)return;
      const {unset,value}=b.dataset;
      if(unset==="word")change({...choice,terms:choice.terms.filter((_,i)=>i!==Number(value))});
      if(unset==="category")change({...choice,ids:choice.ids.filter(id=>id!==value)});
      if(unset==="strict")change({...choice,strict:false});
    };
    $("barrier-word-input").onkeydown=e=>{
      if(e.key==="Enter"){e.stopPropagation();e.preventDefault();if(!e.isComposing)addWords();}
    };
    $("barrier-word-input").oninput=()=>{$("barrier-clear").disabled=false;};
    $("barrier-word-add").onclick=addWords;
    $("barrier-clear").onclick=reset;
    $("barrier-usual").onclick=()=>change({...choice,ids:[...choice.ids,...common]});
    $("barrier-all").onclick=()=>change({...choice,ids:rules.map(r=>r.id)});
    $("barrier-more").onclick=()=>setExpanded($("barrier-extra").classList.contains("hidden"));
    $("barrier-unfold").onclick=()=>{setFilterFold(false);$("barrier-toy").focus();};
    $("barrier-report").onclick=()=>showReport();
    $("barrier-guide").onclick=showGuide;
    sync();
  }
  function showGuide(){
    showDialog("如何判断商品门槛",`<div class="barrier-guide">
      <p>按你勾选的类别和排除词匹配。明确命中任意一项即从列表、图表和常规导出中隐藏，同一商品只计一次。</p>
      <p>空瓶、收纳配件、用途不明确或缺标题的商品可能标为“待核实”。未命中只代表没有找到相应线索。工具主要识别中英文，不能替代合规审核。</p>
      <p>自定义词按字面匹配。英文按完整单词或短语匹配，中文按连续文本匹配。命中自定义词会直接排除。</p>
      <p>排除在数据返回后执行，不自动补足数量。切换条件不会发起外部查询。已有候选和原始历史不会删除。</p>
      <details><summary>查看 10 类识别范围</summary>${rules.map(r=>`<p><b>${esc(r.label)}</b>　${esc(r.help)}</p>`).join("")}</details>
      <p class="hint">美国站核对入口</p><div class="toolbar">
        <a href="https://www.cpsc.gov/Business--Manufacturing/Testing-Certification/Childrens-Product-Certificate" target="_blank" rel="noopener noreferrer">CPSC 儿童产品证书</a>
        <a href="https://sell.amazon.com/blog/amazon-hazmat-dangerous-goods" target="_blank" rel="noopener noreferrer">Amazon 危险品说明</a>
      </div></div>`);
  }
  function showReport(query=""){
    let page=1;
    const dialog=$("work-dialog");
    dialog.classList.add("barrier-dialog");
    dialog.addEventListener("close",()=>dialog.classList.remove("barrier-dialog"),{once:true});
    showDialog("门槛排除明细",`<div class="barrier-report-body">
      <p class="hint">列出本批返回的全部命中项，不受二次筛选影响。点“本批保留”可恢复商品，切换排除条件或更换数据后恢复默认。</p>
      <div class="toolbar barrier-report-actions">
        <select aria-label="筛选排除状态" id="barrier-state"><option value="">全部状态</option><option value="excluded">已排除</option>
          <option value="review">待核实</option><option value="kept">本批保留</option></select>
        <input type="text" id="barrier-find" aria-label="搜索排除明细" placeholder="搜索 ASIN、商品或原因">
        <button id="barrier-export" class="small">${icon("download")}导出明细</button>
      </div>
      <div id="barrier-records"></div><div id="barrier-pages" class="pager"></div>
    </div>`);
    $("barrier-find").value=query;
    const matches=()=>{
      const q=$("barrier-find").value.trim().toLowerCase(),s=$("barrier-state").value;
      return reportRows.filter(r=>(!s||s===r.state)&&(!q||[r.p.asin,r.p.title,...r.reasons].join(" ").toLowerCase().includes(q)));
    };
    function draw(){
      const list=matches(),size=15;
      page=Math.max(1,Math.min(page,Math.ceil(list.length/size)));
      $("barrier-export").disabled=!list.length;
      const records=$("barrier-records");
      records.innerHTML=list.length?list.slice((page-1)*size,page*size).map(({p,state,hide,reasons})=>`
        <div class="barrier-record">
          <div class="gate-row-info"><span class="tag ${state==="kept"?"real":"warn"}">${labels[state]}${state==="review"&&hide?" · 隐藏":""}</span>
          ${asinLink(p.asin,p.site)}<span class="hint">${esc(p.site)}${p.isDemo?" · 示例":""}</span>
          <b>${esc(p.title||p.category||"标题缺失")}</b>
          <span class="hint">${reasons.map(esc).join(" ｜ ")}</span></div>
          <button type="button" class="small" data-barrier-keep="${esc(dataKey(p))}">${state==="kept"?"撤销保留":"本批保留"}</button>
        </div>`).join(""):'<p class="empty">没有匹配的明细。</p>';
      records.scrollTop=0;
      pagerView($("barrier-pages"),page,list.length,size,n=>{page=n;draw();});
    }
    $("barrier-state").onchange=$("barrier-find").oninput=()=>{page=1;draw();};
    $("barrier-records").onclick=e=>{
      const b=e.target.closest("[data-barrier-keep]");if(!b)return;
      const k=b.dataset.barrierKeep;
      if(kept.has(k))kept.delete(k);else kept.add(k);
      clearCache();refresh();draw();
    };
    $("barrier-export").onclick=()=>{
      const rows=matches().map(({p,state,hide,reasons})=>({site:p.site,asin:p.asin,title:p.title,category:p.category,
        data_source:p.isDemo?"示例数据":p.source||"西柚",status:labels[state],hidden:hide?"是":"否",reason:reasons.join(" | ")}));
      if(rows.length)downloadRows(`门槛排除明细-${rows.length}.csv`,[["来源","data_source"],["站点","site"],["ASIN","asin"],["标题","title"],["类目","category"],["状态","status"],["因门槛隐藏","hidden"],["依据","reason"]],rows);
    };
    draw();
  }
  function badge(p){
    if(!active())return "";
    const item=result(p);
    return ["review","kept"].includes(item.state)?`<button class="barrier-badge ${item.state}" data-gate-note title="${esc(item.reasons.join(" | "))}">${labels[item.state]}</button>`:"";
  }
  function annotated(p){
    const item=result(p);
    return {screen_state:labels[item.state],screen_reason:item.reasons.join(" | ")};
  }
  return {init,active,current,batch,summary,change,reset,validate,describe,passes,detailsChanged,badge,annotated,showReport};
})();



const localColumns=[["price","售价"],["monthly_sales","月销量"],["monthly_revenue","月销售额"],
  ["reviews","评价数"],["rating","星级",5],["organic_ratio","自然流量 %",100],["listing_days","上架天数"],["score","热销分",100]];
function showLocalRules(){
  const chips=$("local-chips");
  chips.classList.toggle("hidden",!localRules.length);
  $("local-range").classList.toggle("on",!!localRules.length);
  chips.innerHTML=localRules.map((r,i)=>{
    const range=r.min===null?"≤ "+num(r.max):r.max===null?"≥ "+num(r.min):num(r.min)+" – "+num(r.max);
    return `<button class="small" data-remove-rule="${i}">${esc(r.label)} ${range} ${icon("close")}</button>`;
  }).join("")+(localRules.length?'<button id="clear-rules" class="text-btn small">全部清除</button>':"");
}
$("local-chips").onclick=e=>{
  const el=e.target.closest("button"); if(!el)return;
  if(el.id==="clear-rules")localRules=[];
  else localRules.splice(Number(el.dataset.removeRule),1);
  showLocalRules();filterLocal();
};
$("local-range").onclick=()=>{
  showDialog("筛选已有结果",`<p class="hint">所有条件同时满足才会保留商品。已设置范围的指标如无数据，将跳过该商品。仅在本机计算。</p>
    <form id="local-form">
      ${localColumns.map(([key,label,max])=>{
        const rule=localRules.find(r=>r.key===key);
        return `<div class="local-line"><label for="low-${key}">${label}</label>${["min","max"].map((side,i)=>
          `<input id="${i?"high":"low"}-${key}" type="number" step="any" min="0" ${max?`max="${max}"`:""} aria-label="${label}${i?"上限":"下限"}" placeholder="${i?"最高":"最低"}" value="${rule?.[side]??""}">`).join("")}</div>`;
      }).join("")}
      <div class="actions"><button type="button" id="reset-local" class="ghost">清空范围</button><button type="submit" class="primary">应用筛选</button></div>
    </form>`);
  $("reset-local").onclick=()=>$("local-form").querySelectorAll("input").forEach(el=>{el.value="";el.setCustomValidity("");});
  $("local-form").oninput=e=>e.currentTarget.querySelectorAll("input").forEach(el=>el.setCustomValidity(""));
  $("local-form").onsubmit=e=>{
    e.preventDefault();
    const next=[];
    for(const [key,label] of localColumns){
      const lo=$("low-"+key),hi=$("high-"+key);
      const min=lo.value===""?null:Number(lo.value),max=hi.value===""?null:Number(hi.value);
      if(min!==null&&max!==null&&min>max){hi.setCustomValidity("上限不能低于下限");hi.reportValidity();return;}
      if(min!==null||max!==null)next.push({key,label,min,max});
    }
    localRules=next;showLocalRules();filterLocal();$("work-dialog").close();
  };
};
function matchesLocal(p){
  return localRules.every(({key,min,max})=>validNumber(p[key])&&(min===null||p[key]>=min)&&(max===null||p[key]<=max));
}

function reflectDataMode(){
  const preview=searchMeta.mode==="demo"&&MODE==="real"&&searchProducts.length>0;
  $("page-search").classList.toggle("previewing",preview);
  $("page-title").classList.toggle("with-preview",preview);
  document.querySelector(".results").classList.toggle("sample-results",preview);
  $("btn-batch-analyze").classList.toggle("hidden",preview);
  $("btn-batch-candidates").classList.toggle("hidden",preview);
}
const advanced=$("f-advanced");
function revealMobileFilters(){
  $("filter-body").classList.remove("filter-body-compact");
}
$("filter-body").classList.add("filter-body-compact");
mobileNav.addEventListener("change",revealMobileFilters);
const onError=err=>{if(!isAbort(err))toast(err.message);};

function updateFiltersUI(){
  trafficHint();
  const site=$("f-site").value;
  $("price-label").querySelector("em").textContent=currency(site);
  $("market-icon").innerHTML=site==="US"?`<svg viewBox="0 0 24 16" aria-hidden="true">
    <rect width="24" height="16" fill="#fff"/><path stroke="#ce3347" stroke-width="1.23" d="M0 .6h24M0 3h24M0 5.5h24M0 8h24M0 10.5h24M0 13h24M0 15.4h24"/>
    <path fill="#264585" d="M0 0h11v8.6H0z"/><path stroke="#fff" stroke-dasharray="1 1" d="M1 1.4h9M2 3.3h8M1 5.2h9M2 7.1h8"/></svg>`:icon("globe");
  const n=advancedKeys.filter(id=>$(id)?.value.trim()).length+Number(!!chosenCategory?.id)+Number(!!$("f-pushdown-exclude")?.checked);
  $("extra-count").textContent=n?String(n):"";
  $("more-filters").setAttribute("aria-expanded",String(advanced.open));
  $("cost-text").textContent=MODE==="demo"?"本地演示 · 不扣费":
    (($("f-source")?.value==="sorftime"||($("f-source")?.value==="auto"&&SORFTIME_ONLY_SITES.has(site)))?"Sorftime Points · 付费前确认":
    ($("f-force").checked?"跳过缓存 · 付费前确认":"优先使用缓存 · 付费前确认"));
}
function resetFilters(){
  document.querySelectorAll("#filter-body input,#filter-body select").forEach(el=>{
    if(el.closest("#barrier-panel"))return;
    if(el.type==="checkbox") el.checked=false;
    else if(el.tagName==="SELECT") el.selectedIndex=0;
    else el.value=el.defaultValue;
  });
  chosenCategory=null; advanced.open=false;revealMobileFilters();
  $("cat-options").replaceChildren(); $("preset-select").value="";
  $("f-size-tier").dispatchEvent(new Event("change"));
  renderChosenCategory(); setFilterFold(false);
}
function setFilterFold(fold){
  $("filter-body").classList.toggle("hidden",fold);
  $("barrier-unfold").classList.toggle("hidden",!fold);
  const b=$("fold-filters"); b.title=fold?"展开筛选条件":"收起筛选条件";
  b.setAttribute("aria-label",b.title); b.setAttribute("aria-expanded",String(!fold));
}
$("fold-filters").onclick=()=>setFilterFold(!$("filter-body").classList.contains("hidden"));
$("reset-filters").onclick=()=>{resetFilters();barrierView.reset(); $("f-kw").focus();};
$("more-filters").onclick=()=>{
  revealMobileFilters();advanced.open=!advanced.open;updateFiltersUI();
};
advanced.ontoggle=updateFiltersUI;
$("filter-body").addEventListener("change",updateFiltersUI);
$("f-site").onchange=()=>{chosenCategory=null;$("cat-options").replaceChildren();renderChosenCategory();};
$("t-site").onchange=()=>{trendCategory=null;$("trend-cat-options").replaceChildren();renderTrendChosen();};
$("filter-body").addEventListener("keydown",e=>{
  if(e.key==="Enter"&&!e.isComposing&&e.target.tagName==="INPUT"&&e.target.type!=="checkbox"){
    e.preventDefault(); $(e.target.id==="f-cat-q"?"btn-cat-search":"btn-search").click();
  }
});
function filtersValid(){
  for(const el of document.querySelectorAll("#filter-body input[type=number]")){
    if(el.closest(".hidden"))continue;
    if(!el.checkValidity()){
      if(advanced.contains(el))advanced.open=true;
      el.reportValidity();return false;
    }
  }
  for(const [min,max,label] of [["f-pmin","f-pmax","售价"],["f-smin","f-smax","月销量"]]){
    if($(min).value&&$(max).value&&Number($(min).value)>Number($(max).value)){
      $(max).focus();toast(label+"的上限不能低于下限");return false;
    }
  }
  if($("f-size-tier").value==="custom"&&!$("f-size-cm").value){
    advanced.open=true; $("f-size-cm").focus();toast("请填写最长边上限");return false;
  }
  if($("exclude-asins").value.split(/[,，\s]+/).some(s=>s&&!/^[a-z0-9]{10}$/i.test(s))){
    advanced.open=true;$("exclude-asins").focus();toast("排除的 ASIN 应为 10 位字母或数字");return false;
  }
  return true;
}

let presets=[];
async function updatePresetMenu(){
  const data=await api("/api/skills",{signal:abortable("presets")});
  presets=(data.skills||[]).filter(s=>s.kind==="盲选预设");
  $("preset-select").innerHTML='<option value="">筛选预设</option>'+presets.map((s,i)=>
    `<option value="${i}">${esc(s.name.replace(/^盲选预设\s*·\s*/,""))}</option>`).join("")+
    '<option value="manage">管理预设…</option>';
}
$("preset-select").onchange=e=>{
  const i=e.target.value;
  e.target.value="";
  if(i==="manage")return gotoPage("skills");
  if(i==="")return;
  try{applyPreset(validateBlind(presets[i].content));}catch(err){return toast(err.message);}
  toast("已应用预设，点击搜索后更新结果");
};
$("save-preset").onclick=()=>{
  setFilterFold(false);
  if(!filtersValid())return;
  const data={...readFilters(),barriers:barrierView.current()}; delete data.force_refresh;
  showDialog("保存筛选预设",`<form id="preset-form">
    <label>预设名称<input id="preset-name" placeholder="如 美国站 · 新品初筛" maxlength="60" required autofocus></label>
    <p class="hint">保存到 Skill 工作台，含门槛排除和自定义词。不保存强制刷新和本批保留记录。</p>
    <div class="actions"><button type="submit" class="primary">保存预设</button></div></form>`);
  $("preset-form").onsubmit=async e=>{
    e.preventDefault();
    const name=$("preset-name").value.trim(); if(!name)return;
    const same=presets.find(s=>s.name===name);
    if(same){$("preset-name").setCustomValidity("此名称已存在，请换一个名称");$("preset-name").reportValidity();return;}
    const b=e.target.querySelector("button"); b.disabled=true;
    try{
      await post("/api/skills",{kind:"盲选预设",name,content:JSON.stringify(data,null,2)});
      $("work-dialog").close(); await updatePresetMenu();toast("预设已保存");
    }catch(err){b.disabled=false;$("preset-name").setCustomValidity(err.message);$("preset-name").reportValidity();}
  };
  $("preset-name").oninput=e=>e.target.setCustomValidity("");
};
$("btn-search").onclick=e=>busy(e.currentTarget,async()=>{
  if(!filtersValid())return;
  const filters=readFilters(); started=true;
  metricRoundStart=Date.now(); metricRoundClicks=1;
  const data=await paidCall("/api/search",{...filters,include_filtered:true});
  if(!data)return;
  trackMetric({event_type:"page",page:"search",site:filters.site||"US",clicks:1});
  showSearchResults({...data,filters});
  if(JSON.stringify(readFilters())!==JSON.stringify(filters))toast("已显示提交时的结果，新条件尚未查询");
  if(innerWidth<=760)$("search-stats").scrollIntoView({block:"start"});
}).catch(()=>{});

function showSearchResults(data){
  barrierView.batch();
  started=true; searchMeta=data;
  prepareFiltered(data);
  const site=data.filters?.site||data.site||data.products?.[0]?.site||"US";
  const demo=data.mode==="demo";
  searchProducts=(data.products||[]).map(p=>({...p,site:data.filters?.site||p.site||site,
    isDemo:demo||synthetic(p.asin), organic_ratio:validNumber(p.organic_ratio)?
      Number(p.organic_ratio)*(data.saved_at&&!data.organic_unit&&Number(p.organic_ratio)<=1?100:1):null}));
  dataIndex=new Map(searchProducts.map(p=>[dataKey(p),p]));
  for(const k of compareBasket.keys())if(dataIndex.has(k))compareBasket.set(k,dataIndex.get(k));
  $("result-alerts").innerHTML=warningsHtml(data);
  const segments=$("import-segments"),hasMore=has(data.next_offset);
  segments.replaceChildren();
  segments.classList.toggle("hidden",!(data.mode==="import"&&(data.offset||hasMore)));
  if(!segments.classList.contains("hidden")){
    const info=document.createElement("span");info.className="hint";
    info.textContent=`第 ${num(data.offset+1)}–${num(data.offset+searchProducts.length)} 件 · 本地筛选、统计和导出仅限当前分段`;
    segments.append(info);
    for(const [label,offset] of [["上一段",data.offset>0?Math.max(0,data.offset-5000):null],["下一段",data.next_offset]]){
      const b=document.createElement("button");
      b.textContent=label;b.className="small";b.disabled=!has(offset);
      b.onclick=()=>busy(b,()=>loadImportPage(data.batch_id,offset)).catch(()=>{});
      segments.append(b);
    }
  }
  localRules=[];showLocalRules();sortedCache=null;statsKey=null;reflectDataMode();
  pageNo=1; selection.clear(); $("batch-msg").textContent="";
  $("in-results").value=""; $("focus-filter").value="";
  const tag=$("search-mode-tag");
  tag.className="tag "+(demo?"warn":data.mode==="real"?"real":"");
  tag.textContent=demo?"示例数据":data.mode==="import"?"本地批次 #"+data.batch_id:data.saved_at?"历史快照":data.cached?"缓存结果":data.mode==="real"?(data.provider==="sorftime"?"Sorftime 数据":"西柚数据"):"本地记录";
  const parts=[site+" 站"];
  if(data.mode==="import")parts.push("同 ASIN 取首行");
  if(data.example&&MODE==="real")parts.push("仅供预览");
  if(data.saved_at) parts.push(data.saved_at.slice(0,16));
  if(data.cached)parts.push("0 费用缓存");
  else if(data.mode==="real")parts.push(costHonestText(data));
  if(data.filtered_out&&!data.filtered_items)parts.push("已过滤 "+data.filtered_out);
  $("search-meta").textContent=parts.join(" · ");
  $("hide-example").classList.toggle("hidden",!data.example);
  $("result-actions").classList.toggle("hidden",!searchProducts.length);
  document.querySelector(".result-tools").classList.remove("hidden");
  renderResults();renderCompare();
}
function showStart(){
  prepareFiltered({});
  barrierView.batch();
  localRules=[];showLocalRules();searchProducts=[];dataIndex.clear();selection.clear();visibleRows=[];sortedCache=null;statsKey=null;reflectDataMode();syncSelection();
  searchMeta={};viewMode="table";
  document.querySelectorAll("[data-view]").forEach(b=>{
    const active=b.dataset.view===viewMode;
    b.classList.toggle("active",active);b.setAttribute("aria-pressed",String(active));
  });
  $("search-results").classList.remove("hidden");
  $("import-segments").classList.add("hidden");
  for(const id of ["result-alerts","import-segments","search-meta","search-stats","result-count","search-pager","batch-msg","search-plot"])$(id).replaceChildren();
  for(const id of ["hide-example","search-mode-tag","result-actions","compare-box","search-plot"])$(id).classList.add("hidden");
  document.querySelector(".result-tools").classList.add("hidden");
  if(compareBasket.size){$("compare-box").classList.remove("hidden");renderCompare();}
  document.querySelector(".results-bottom").classList.add("hidden");
  $("search-results").innerHTML=`<div class="empty start-empty">${icon("box")}<h3>开始筛选商品</h3>
    <p>选择站点和经营条件，或从筛选预设开始。</p>
    <div class="toolbar"><button id="show-example" class="small">查看示例</button>
    <button id="import-local" class="small">导入本地数据</button></div></div>`;
  $("show-example").onclick=()=>{preference.set("hideSample","0");loadExample().catch(onError);};
  $("import-local").onclick=()=>gotoPage("import");
}
async function loadExample(){
  const sample=await api("/api/search/example"); if(!started)showSearchResults(sample);
}
$("hide-example").onclick=()=>{preference.set("hideSample","1"); started=false;showStart();};
function sortedProducts(){
  const q=$("in-results").value.trim().toLowerCase(), f=$("focus-filter").value;
  const cacheKey=JSON.stringify([q,f,sortKey,sortDesc,localRules]);
  if(sortedCache?.key===cacheKey)return sortedCache.rows;
  const tests={
    new:p=>validNumber(p.listing_days)&&p.listing_days<=180,
    reviews:p=>validNumber(p.reviews)&&p.reviews<=200,
    organic:p=>validNumber(p.organic_ratio)&&p.organic_ratio>=60,
    growing:p=>validNumber(p.sales_mom)&&p.sales_mom>0
  };
  const rows=searchProducts.filter(p=>barrierView.passes(p)&&matchesLocal(p)&&(!tests[f]||tests[f](p))&&(!q||[p.asin,p.title,p.brand,p.category].join(" ").toLowerCase().includes(q)))
    .sort((a,b)=>{
      const x=a[sortKey],y=b[sortKey];
      if(!validNumber(x)||!validNumber(y))return Number(validNumber(y))-Number(validNumber(x));
      return (x-y)*(sortDesc?-1:1);
    });
  sortedCache={key:cacheKey,rows};return rows;
}
function sortResults(key,desc){
  sortKey=key; sortDesc=desc; pageNo=1; $("sort-key").value=key;
  $("sort-dir").classList.toggle("asc",!desc);
  $("sort-dir").title=desc?"当前降序，点击升序":"当前升序，点击降序";renderResults();
}
$("sort-key").onchange=e=>sortResults(e.target.value,sortDesc);
$("sort-dir").onclick=()=>sortResults(sortKey,!sortDesc);
$("page-size").onchange=()=>{pageNo=1;renderResults();};
function filterLocal(){pageNo=1;selection.clear();renderResults();}
$("in-results").oninput=debounce(filterLocal,100);
$("focus-filter").onchange=filterLocal;
function drawStats(rows){
  const key=JSON.stringify([$("in-results").value,$("focus-filter").value,sortKey,sortDesc,localRules]);
  if(statsKey===key)return;
  statsKey=key;
  const amount=v=>money(v,rows[0]?.site);
  const fields=[["price","平均售价","price",amount],["monthly_sales","平均月销量","bag",v=>num(Math.round(v))],
    ["monthly_revenue","平均月销售额","revenue",amount],["rating","平均星级","star",v=>v.toFixed(2)]];
  // Aggregate by product, never interpret this chart as a time series.
  const sequence=rows;
  $("search-stats").innerHTML=fields.map(([key,label,glyph,format])=>{
    const values=sequence.map(p=>p[key]).filter(validNumber).map(Number);
    const average=values.reduce((sum,x)=>sum+x,0)/values.length;
    const buckets=[], step=Math.ceil(values.length/14)||1;
    for(let i=0;i<values.length;i+=step){
      const sample=values.slice(i,i+step);buckets.push(sample.reduce((sum,x)=>sum+x,0)/sample.length);
    }
    const max=Math.max(...buckets,0.1), min=key==="rating"?Math.max(0,Math.min(...buckets)-.12):0;
    const desc=values.length?`${values.length} 个有效值，范围 ${format(Math.min(...values))} – ${format(Math.max(...values))}。柱形按当前排序分组，非时间趋势。点击按${label.slice(2)}排序。`:"暂无有效值";
    return `<button class="stat" data-stat="${key}" title="${esc(desc)}" aria-label="${label}，${esc(desc)}">
      <span class="stat-left"><small>${icon(glyph)}${label}</small><strong>${values.length?format(average):"—"}</strong></span>
      <span class="minibars" aria-hidden="true">${buckets.map(v=>`<i style="height:${Math.max(6,Math.round((v-min)/(max-min)*100))}%;opacity:${.42+.58*(v-min)/(max-min)}"></i>`).join("")}</span></button>`;
  }).join("");
}
$("search-stats").onclick=e=>{const b=e.target.closest("[data-stat]");if(b)sortResults(b.dataset.stat,b.dataset.stat===sortKey?!sortDesc:true);};
function changeView(mode){
  viewMode=mode;
  document.querySelectorAll("[data-view]").forEach(b=>{
    const active=b.dataset.view===mode;
    b.classList.toggle("active",active);b.setAttribute("aria-pressed",String(active));
  });
  renderResults();
}
$("view-mode").onclick=e=>{const b=e.target.closest("[data-view]");if(b)changeView(b.dataset.view);};
function drawPlot(rows){
  const plot=$("search-plot");
  const all=rows.filter(p=>validNumber(p.price)&&validNumber(p.monthly_sales));
  const step=Math.max(1,all.length/500);
  const pts=step>1?Array.from({length:500},(_,i)=>all[Math.floor(i*step)]):all;
  if(!pts.length){plot.innerHTML='<p class="empty">暂无同时包含售价和月销量的商品。</p>';return;}
  const ceiling=key=>{
    const v=Math.max(1,...pts.map(p=>p[key])),unit=10**Math.floor(Math.log10(v/4))/4;
    return Math.ceil(v/4/unit)*unit*4;
  };
  const xmax=ceiling("price"),ymax=ceiling("monthly_sales");
  plot.innerHTML=`<div class="plot-meta"><b>月销量</b><span>${step>1?"已等距抽样 500 / "+num(all.length)+" 件 · ":""}圆越大，评论越多 · 选择圆点查看商品</span></div>
    <div class="plot">${[0,1,2,3,4].map(n=>`<div class="y-tick" style="bottom:${n*25}%"><span>${num(ymax*n/4)}</span></div><div class="x-tick" style="left:${n*25}%"><span>${currencySymbol(pts[0].site)}${num(xmax*n/4)}</span></div>`).join("")}
    ${pts.map((p,i)=>`<button class="bubble" style="left:${100*p.price/xmax}%;bottom:${100*p.monthly_sales/ymax}%;--diameter:${13+Math.min(26,Math.sqrt(Math.max(0,p.reviews||0))*.45)}px" data-dot="${i}" title="${esc(p.asin)} · ${money(p.price,p.site)} · 月销 ${num(p.monthly_sales)}" aria-label="查看 ${esc(p.asin)}"></button>`).join("")}
    </div><div class="x-label">售价（${currency(pts[0].site)}）</div><div id="point-product"></div>`;
  function select(i){
    const p=pts[i];
    plot.querySelector(".bubble.chosen")?.classList.remove("chosen");
    plot.querySelector(`[data-dot="${i}"]`).classList.add("chosen");
    $("point-product").innerHTML=`<div>${productCell(p)}</div><div><span>售价</span><b>${money(p.price,p.site)}</b></div><div><span>月销量</span><b>${num(p.monthly_sales)}</b></div>
      <div><span>评论数</span><b>${num(p.reviews)}</b></div><button id="goto-row" class="small">查看详情 ${icon("next")}</button>`;
    $("goto-row").onclick=()=>{
      pageNo=Math.floor(rows.indexOf(p)/Number($("page-size").value))+1; changeView("table");
      const row=[...document.querySelectorAll("tr[data-row-asin]")].find(r=>r.dataset.key===dataKey(p));
      if(row){row.querySelector("[data-more]").click();row.scrollIntoView({block:"center"});}
    };
  }
  plot.onclick=e=>{if(e.target.closest("[data-gate-note]"))barrierView.showReport($("point-product").querySelector(".asin")?.textContent||"");};
  plot.querySelectorAll(".bubble").forEach(b=>{b.onclick=b.onmouseenter=b.onfocus=()=>select(Number(b.dataset.dot));});
  select(0);
}

const addedKeys=new Set();
function productCell(p){
  const title=(p.title||p.asin).replace(/^\[示例\]\s*/,"");
  const src=safeImage(p.image);
  const image=src?`<img class="thumb" referrerpolicy="no-referrer" src="${esc(src)}" alt="" width="54" height="54" loading="lazy" decoding="async">`:
    synthetic(p.asin)?illustration(Number(p.asin.slice(-4))):icon("box");
  const label=p.isDemo?`<span class="prod-title" title="${esc(title)}">${esc(title)}</span>`:
    `<a class="prod-title" title="${esc(title)}" href="${amazonUrl(p.asin,p.site)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a>`;
  return `<div class="product-line"><div class="image-well">${image}</div><div class="product-text">
    ${label}${p.released?'<span class="tag real">已手动释放</span>':""}<div class="subline">${asinLink(p.asin,p.site)}<span>${esc(p.brand||p.category||"")}</span></div>${barrierView.badge(p)}
    </div></div>`;
}
document.addEventListener("error",e=>{
  if(e.target.matches?.(".image-well img"))e.target.parentElement.innerHTML=icon("box");
  if(e.target.matches?.(".header-thumb"))e.target.outerHTML='<span class="header-thumb thumb-empty">无图</span>';
},true);
function tableRow(p){
  const asin=esc(p.asin), key=dataKey(p), compared=compareBasket.has(key), added=addedKeys.has(key);
  const days=has(p.listing_days)?num(p.listing_days)+" 天":fmt(p.listing_date);
  return `<tr data-row-asin="${asin}" data-row-site="${esc(p.site)}" data-key="${esc(key)}" class="${selection.has(key)?"selected":""}">
    <td class="check"><input type="checkbox" class="row-check" aria-label="选择 ${asin}" value="${esc(key)}" ${selection.has(key)?"checked":""}></td>
    <td class="product-col">${productCell(p)}</td>
    <td class="num" data-label="热销分">${scoreBadge(p.score)}</td>
    <td class="num price-col" data-label="售价">${money(p.price,p.site)}</td>
    <td class="num" data-label="月销量">${num(p.monthly_sales)}
      ${validNumber(p.sales_mom)?`<small class="mom ${p.sales_mom<0?"negative":""}" title="月销量环比">${p.sales_mom>0?"+":""}${pctRatio(p.sales_mom)}</small>`:""}</td>
    <td class="num revenue-col" data-label="月销售额">${money(p.monthly_revenue,p.site)}</td>
    <td class="num stars-col" data-label="星级 / 评论">${has(p.rating)?`<span class="rating">${icon("star")}${Number(p.rating).toFixed(1)}</span>`:"—"}<small>${num(p.reviews)} 评价</small></td>
    <td class="num listed-col" data-label="上架">${esc(days)}</td>
    <td class="action-col"><div class="ops">
      <button class="text-btn analyze" data-analyze="${asin}" title="${p.isDemo&&MODE==="real"?"试算利润":"深度分析"} ${asin}">${p.isDemo&&MODE==="real"?"试算利润":"深度分析"}</button>
      <button class="icon-btn ${added?"on":""}" data-add="${asin}" aria-label="加入候选池 ${asin}" title="${added?"已加入候选池":"加入候选池"}">${icon(added?"check":"add")}</button>
      <button class="icon-btn ${compared?"on":""}" data-compare="${asin}" data-site="${esc(p.site)}" aria-pressed="${compared}" title="切换对比" aria-label="切换对比 ${asin}">${icon("compare")}</button>
      <button class="icon-btn" data-more="${asin}" aria-expanded="false" title="更多数据与利润试算" aria-label="更多数据 ${asin}">${icon("down")}</button>
    </div></td></tr>`;
}
function renderResults(){
  reflectDataMode();
  const box=$("search-results"),pager=$("search-pager"),size=Number($("page-size").value);
  visibleRows=sortedProducts(); kbIndex=-1;
  const n=visibleRows.length;
  $("result-count").textContent=n===searchProducts.length?num(n):n+" / "+searchProducts.length;
  drawStats(visibleRows);barrierView.summary();
  $("search-plot").classList.toggle("hidden",viewMode!=="plot"||!n);
  box.classList.toggle("hidden",viewMode==="plot"&&n>0);
  document.querySelector(".results-bottom").classList.toggle("hidden",viewMode==="plot"||!n);
  if(!n){
    box.innerHTML=searchProducts.length?'<div class="empty">当前结果中没有匹配商品。<button class="text-btn" id="clear-local">清除本地筛选</button></div>':
      '<div class="empty">没有符合条件的商品。<button class="text-btn" id="relax-filters">调整搜索条件</button></div>';
    if(!searchProducts.length&&filterBatch.items.length){
      box.innerHTML='<div class="empty"><button id="empty-filtered" class="primary">已过滤 '+filterBatch.total+' 件商品 · 查看原因并释放</button></div>';
      $("empty-filtered").onclick=openFiltered;
    }
    if(searchProducts.length&&barrierView.active()&&!searchProducts.some(barrierView.passes)){
      box.innerHTML='<div class="empty">当前商品均被门槛条件隐藏。<button class="text-btn" id="inspect-blocked">查看排除明细</button> <button class="text-btn" id="remove-barriers">清空排除</button></div>';
      $("inspect-blocked").onclick=()=>barrierView.showReport();
      $("remove-barriers").onclick=barrierView.reset;
    }
    if($("clear-local"))$("clear-local").onclick=()=>{localRules=[];showLocalRules();$("in-results").value="";$("focus-filter").value="";filterLocal();};
    if($("relax-filters"))$("relax-filters").onclick=()=>{setFilterFold(false);$("f-kw").focus();};
    syncSelection();return;
  }
  if(viewMode==="plot"){box.replaceChildren();drawPlot(visibleRows);syncSelection();return;}
  pageNo=Math.max(1,Math.min(pageNo,Math.ceil(n/size)));
  const rows=visibleRows.slice((pageNo-1)*size,pageNo*size);
  const titles=[["score","热销分"],["price","售价"],["monthly_sales","月销量"],["monthly_revenue","月销售额"],["rating","星级 / 评论"],["listing_days","上架"]];
  box.innerHTML=`<div class="table-wrap result-scroll"><table class="product-table"><thead><tr>
    <th class="check"><input type="checkbox" id="check-all" aria-label="全选本页" title="全选本页"></th><th>商品信息</th>
    ${titles.map(([key,title])=>`<th class="num" aria-sort="${key===sortKey?(sortDesc?"descending":"ascending"):"none"}"><button data-sort="${key}">${title}<span class="sort-indicator"></span></button></th>`).join("")}
    <th class="action-col">操作</th></tr></thead><tbody>${rows.map(tableRow).join("")}</tbody></table></div>`;
  pagerView(pager,pageNo,n,size,no=>{pageNo=no;renderResults();document.querySelector(".results").scrollIntoView({block:"start"});});
  syncSelection();
}
function syncSelection(){
  const boxes=[...document.querySelectorAll(".row-check")];
  let active=0;
  boxes.forEach(c=>{
    c.checked=selection.has(c.value);if(c.checked)active++;
    c.closest("tr").classList.toggle("selected",c.checked);
  });
  if($("check-all")){
    $("check-all").checked=active===boxes.length;
    $("check-all").indeterminate=active>0&&active<boxes.length;
  }
  $("bulk-tools").classList.toggle("hidden",!selection.size);
  $("selected-count").textContent=`已选 ${selection.size} 件`;
  $("btn-copy-asins").title=$("export-results").title=selection.size?"仅已勾选商品":"当前筛选的全部商品";
}
$("search-results").onchange=e=>{
  if(e.target.id!=="check-all"&&!e.target.matches(".row-check"))return;
  const list=e.target.id==="check-all"?document.querySelectorAll(".row-check"):[e.target];
  for(const c of list)selection[e.target.checked?"add":"delete"](c.value);
  syncSelection();
};
$("clear-selection").onclick=()=>{selection.clear();syncSelection();};
const selectedRows=()=>visibleRows.filter(p=>selection.has(dataKey(p)));
const exportRows=()=>selection.size?selectedRows():visibleRows;
$("btn-copy-asins").onclick=async()=>{
  const rows=exportRows();if(!rows.length)return toast("暂无可复制的商品");
  const ok=await copyText(rows.map(p=>p.asin).join("\n"));toast(ok?`已复制 ${rows.length} 个 ASIN`:"复制失败，请检查剪贴板权限");
};
$("export-results").onclick=()=>{
  const rows=exportRows();if(!rows.length)return toast("暂无可导出的商品");
  const demo=rows.every(p=>p.isDemo);
  downloadRows(`${demo?"示例-":""}选品-${rows[0].site}-${rows.length}.csv`,
    [["来源","data_label"],["站点","site"],["币种","currency"],["ASIN","asin"],["标题","title"],["品牌","brand"],["类目","category"],["热销分","score"],
     ["售价","price"],["月销量","monthly_sales"],["月销售额","monthly_revenue"],["星级","rating"],["评论数","reviews"],
     ["上架天数","listing_days"],["自然流量占比 (%)","organic_ratio"],["月销量环比 (%)","mom_pct"],
     ...(barrierView.active()?[["门槛筛选","screen_state"],["核实依据","screen_reason"]]:[])],
    rows.map(p=>({...p,...barrierView.annotated(p),currency:currency(p.site),data_label:p.isDemo?"示例数据":searchMeta.mode==="import"?"本地导入":searchMeta.saved_at?"本地快照":(p.provider==="sorftime"||searchMeta.provider==="sorftime")?"Sorftime":"西柚",mom_pct:validNumber(p.sales_mom)?Number((p.sales_mom*100).toFixed(2)):""})));
};
async function addRows(rows){
  if(!rows.length)return toast("请先选择商品");
  if(MODE==="real"&&rows.some(p=>p.isDemo))return toast("示例仅供预览，请先搜索真实商品");
  const products=rows.map(p=>({...p,source:p.isDemo?"演示数据":p.source||"盲选发现"}));
  const single=products.length===1;
  const data=single?await post("/api/candidates",products[0]):await post("/api/candidates/batch",{products});
  products.forEach(p=>addedKeys.add(dataKey(p)));
  document.querySelectorAll(".product-table [data-add]").forEach(btn=>{
    if(addedKeys.has(btn.closest("tr").dataset.key)){btn.innerHTML=icon("check");btn.classList.add("on");btn.title="已加入候选池";}
  });
  trackMetric({event_type:"round",page:"search",site:products[0]?.site||"US",credits_cost:0,points_cost:0,clicks:Math.max(1,metricRoundClicks),elapsed_ms:metricRoundStart?Math.max(0,Date.now()-metricRoundStart):0,candidate_count:single?(data.duplicate?0:1):(data.added||0)});
  toast(single?(data.duplicate?"已更新候选数据":"已加入候选池"):`新增 ${data.added} 个候选，更新 ${data.updated} 个`);
  refreshCandCount();
}
$("btn-batch-candidates").onclick=e=>busy(e.currentTarget,()=>addRows(selectedRows())).catch(()=>{});
function applyBatchBackfill(data){
  const results=data?.results||[];
  let updated=0;
  for(const r of results){
    const key=basketKey(r.site||"US",r.asin);
    const target=dataIndex.get(key);
    const prod=r.product||{};
    if(target){
      for(const k of ["title","brand","price","monthly_sales","monthly_revenue","rating","reviews","organic_ratio","parent_asin","fba_fee","commission_pct","image"]){
        if(has(prod[k])) target[k]=prod[k];
      }
      if(has(r.evidence_id)) target.evidence_id=r.evidence_id;
      if(data.provider) target.provider=data.provider;
      updated++;
    }
    const cand=candidates.find(c=>c.asin===r.asin&&(c.site||"US")===(r.site||"US"));
    if(cand){
      for(const k of ["title","brand","price","monthly_sales","rating","reviews"]){
        if(has(prod[k])) cand[k]=prod[k];
      }
    }
  }
  if(updated&&searchProducts.length){ sortedCache=null; statsKey=null; renderResults(); }
  if(currentPage==="candidates"&&candidates.length) renderCandidates();
  const ok=results.filter(r=>r.ok).length;
  const links=results.map(r=>`<span class="batch-chip ${r.ok?"ok":"fail"}"><code>${esc(r.asin)}</code> ${r.ok?(r.cached?"缓存":"完成"):"部分/失败"}${r.evidence_id?` <button type="button" class="text-btn small" data-batch-report="${esc(r.evidence_id)}" data-batch-asin="${esc(r.asin)}" data-batch-site="${esc(r.site||"US")}">查看报告</button>`:""}</span>`).join("");
  $("batch-msg").innerHTML=`<div class="batch-summary"><span>批量分析完成 ${ok} / ${results.length} · 用量 ${esc(costHonestText(data))}${updated?" · 已回填 "+updated+" 行":""}</span><div class="batch-chips">${links}</div></div>`;
}
$("batch-msg").addEventListener("click",async e=>{
  const b=e.target.closest("[data-batch-report]"); if(!b) return;
  await busy(b,async()=>{
    const ev=await api("/api/evidence?id="+encodeURIComponent(b.dataset.batchReport));
    const payload=ev.payload||ev;
    $("a-asin").value=b.dataset.batchAsin; $("a-site").value=b.dataset.batchSite||"US";
    gotoPage("asin",{hashPath:"#/asin/"+(b.dataset.batchSite||"US")+"/"+b.dataset.batchAsin});
    renderAsin({...payload,asin:payload.asin||b.dataset.batchAsin,site:payload.site||b.dataset.batchSite||"US",evidence_id:ev.id||Number(b.dataset.batchReport),saved_at:ev.created_at,actual_cost:0});
    toast("已打开综合报告（未重新扣费）");
  }).catch(()=>{});
});
$("btn-batch-analyze").onclick=e=>busy(e.currentTarget,async()=>{
  const rows=selectedRows();
  if(!rows.length||rows.length>100)return toast("每批可分析 1–100 个商品，请调整勾选范围");
  if(MODE==="real"&&rows.some(p=>p.isDemo))return toast("示例商品不会发起付费分析");
  if(MODE==="demo"&&rows.some(p=>!p.isDemo))return toast("请先配置西柚或 Sorftime，再批量分析真实商品");
  const site=rows[0].site||"US";
  const body={asins:rows.map(p=>p.asin),site};
  const parents=rows.filter(p=>p.parent_asin&&/^[A-Z0-9]{10}$/i.test(p.parent_asin)).map(p=>({asin:p.asin,site,parent_asin:String(p.parent_asin).toUpperCase()}));
  if(parents.length) body.parents=parents;
  const src=$("f-source")?.value;
  if(src&&src!=="auto") body.source=src;
  else if(searchMeta.provider==="sorftime") body.source="sorftime";
  const data=await paidCall("/api/asin/batch",body);
  if(!data)return;
  applyBatchBackfill(data);
}).catch(()=>{});
$("compare-selection").onclick=()=>{
  const rows=selectedRows();
  if(compareBasket.size+rows.filter(p=>!compareBasket.has(dataKey(p))).length>50)return toast("每次最多对比 50 件，请减少勾选或清理对比篮");
  for(const p of rows)compareBasket.set(dataKey(p),p);
  $("compare-box").classList.remove("hidden");renderCompare();
};
function toggleMore(tr,btn,p){
  const open=btn.getAttribute("aria-expanded")==="true";
  btn.setAttribute("aria-expanded",String(!open));
  if(open){tr.nextElementSibling?.remove();return;}
  tr.insertAdjacentHTML("afterend",`<tr class="detail-row" data-key="${esc(dataKey(p))}"><td colspan="9">${moreDataHtml(p)}</td></tr>`);
}
$("search-results").addEventListener("click",async e=>{
  const btn=e.target.closest("button"); if(!btn)return;
  const d=btn.dataset;
  if(d.sort)return sortResults(d.sort,d.sort===sortKey?!sortDesc:true);
  const tr=btn.closest("tr[data-key]");if(!tr)return;
  const key=tr.dataset.key, p=dataIndex.get(key);if(!p)return;
  if(d.gateNote!==undefined)return barrierView.showReport(p.asin);
  if(d.more)return toggleMore(tr,btn,p);
  if(d.add)return busy(btn,()=>addRows([p])).catch(()=>{});
  if(d.compare){
    if(compareBasket.has(key))compareBasket.delete(key);
    else if(compareBasket.size>=50)return toast("对比篮已满，请先移除部分商品（上限 50 件）");
    else compareBasket.set(key,p);
    renderCompare();return;
  }
  if(d.quickProfit)return quickProfit(p);
  if(d.analyze){
    if(MODE==="demo"&&!p.isDemo)return toast("请先配置西柚，再对真实商品发起分析");
    if(p.isDemo&&MODE==="real"){
      return quickProfit(p);
    }
    $("a-asin").value=p.asin;$("a-site").value=p.site;$("a-force").checked=false;
    gotoPage("asin",{hashPath:"#/asin/"+p.site+"/"+p.asin});await runAsin();return;
  }
  if(d.detail)await busy(btn,async()=>{
    const body={asin:p.asin,site:p.site,force_refresh:!!detailCache[key]};
    const src=$("f-source")?.value;
    if(src&&src!=="auto")body.source=src;
    else if(searchMeta.provider==="sorftime")body.source="sorftime";
    const data=await paidCall("/api/detail",body);
    if(!data)return;
    if(data.mode==="demo"&&!p.isDemo)return toast("已阻止用示例补全本地商品，请先配置真实数据源");
    detailCache[key]=data;
    barrierView.detailsChanged(p);
    if(tr.isConnected&&tr.classList.contains("detail-row"))tr.querySelector("td").innerHTML=moreDataHtml(p);
    toast(barrierView.passes(p)?(data.cached?"已读取缓存":"已更新补充数据"):"补充数据命中门槛，可在明细中查看");
  }).catch(()=>{});
});

function quickProfit(p){
  const detail=detailCache[dataKey(p)]?.detail||p;
  const inputs=[["price","售价",p.price],["purchase","采购与包装"],["freight","头程与税费"],
    ["fba","FBA 与仓储",detail.fba_fee],["commission_pct","佣金率 %",detail.commission_pct],["returns","每件退货损失"],
    ["ads","每件广告费"],["cvr_pct","假设转化率 %"]];
  showDialog("单件利润试算",`<p class="hint">${p.isDemo?"示例商品 · ":""}${esc(p.asin)} · ${currency(p.site)} · 本地计算，不扣费</p>
    <form id="quick-profit"><div class="profit-inputs">${inputs.map(([id,label,value])=>`<label>${label}<input name="${id}" type="number" step="any" min="${id==="price"?0.01:0}" ${id.endsWith("pct")?'max="100"':""} value="${esc(value??"")}" required placeholder="请输入"></label>`).join("")}</div>
    <p class="hint">按每件摊销费用，已确认无费用的项目填 0。保本 CPC 基于广告前贡献和假设转化率。</p>
    <div id="quick-output" aria-live="polite"></div><div class="actions"><button class="primary" type="submit">计算贡献利润</button></div></form>`);
  const form=$("quick-profit"), output=$("quick-output");
  let revision=0;
  form.oninput=()=>{revision++; output.replaceChildren();};
  form.onsubmit=async e=>{
    e.preventDefault();const seq=++revision;
    try{
      const data=await post("/api/profit",Object.fromEntries(new FormData(form)));
      if(seq!==revision)return;
      output.innerHTML=kvHtml([["广告后单件贡献",money(data.contribution,p.site)],["贡献率",pct(data.margin_pct)],
        ["保本 ACoS",data.contribution_before_ads>0?pct(data.break_even_acos_pct):"广告前已无利润"],
        ["保本 CPC",data.contribution_before_ads>0?money(data.break_even_cpc,p.site):"—"]]);
    }catch(err){output.textContent=err.message;}
  };
}

$("open-voc").onclick=()=>{
  const a=lastAsinData?.asin||"",s=lastAsinData?.site||"US";
  $("voc-asins").value=a;$("voc-site").value=s;
  if($("vf-asin"))$("vf-asin").value=a;
  if($("vf-site"))$("vf-site").value=s;
  vocRevision++;$("voc-result").replaceChildren();gotoPage("voc");
};
setupShell();
barrierView.init();
if(!applyHashRoute())gotoPage("search",{hash:false});
updateFiltersUI();
let filterBatch={items:[],released:new Set(),total:0};
const ready=loadStatus().catch(e=>{toast(e.message);$("mode-pill").textContent="连接失败";});
if(currentPage!=="candidates")refreshCandCount();
pollJobs();
if(preference.get("hideSample")==="1")showStart();
else Promise.all([ready,api("/api/search/example")]).then(([,d])=>{if(!started)showSearchResults(d);}).catch(e=>{if(!started)showStart();onError(e);});


// One scenario for comparable products. The price and FBA cost stay per item.
function compareCaps(){
  const rows=eligibleComparison();
  if(!rows.length)return;
  if(new Set(rows.map(p=>currency(p.site))).size!==1)return toast("请仅保留同币种商品，再试算采购上限");
  const common=[["target","目标贡献率 %"],["referral","佣金率 %"],["logistics","包装与头程"],["ads","单件广告费"],["returns","退货损失"]];
  const dialog=$("work-dialog");dialog.classList.add("cap-dialog");
  dialog.addEventListener("close",()=>dialog.classList.remove("cap-dialog"),{once:true});
  showDialog("对比采购价上限",`
    <p class="hint">${rows.some(p=>p.isDemo)?"含示例商品，仅供演示。":""}按单件、统一使用 ${currency(rows[0].site)} 估算。目标贡献率已扣广告费和退货损失，已确认无费用时填 0。</p>
    <form id="cap-form">
    <div class="cap-assumptions">${common.map(([name,label])=>`<label>${label}<input type="number" name="${name}" min="0" ${name==="target"||name==="referral"?'max="100"':""} step="any" placeholder="必填" required></label>`).join("")}</div>
    <div class="table-wrap"><table class="cap-table"><thead><tr><th>商品</th><th>售价</th><th>FBA 与仓储</th><th class="num">采购上限</th></tr></thead><tbody>
    ${rows.map((p,i)=>`<tr><td><b>${esc(p.asin)}</b> · ${esc(p.site)}<div class="hint">${esc((p.title||p.brand||"").slice(0,48))}</div></td>
      <td><input aria-label="${esc(p.asin)} 售价" type="number" name="price${i}" min="0.01" step="any" value="${esc(p.price??"")}" required></td>
      <td><input aria-label="${esc(p.asin)} FBA" type="number" name="fba${i}" min="0" step="any" value="${esc(detailCache[dataKey(p)]?.detail?.fba_fee??p.fba_fee??"")}" placeholder="必填" required></td>
      <td class="cap-value num">—</td></tr>`).join("")}
    </tbody></table></div>
    <p class="hint" id="cap-note">采购上限 = 售价 × (1 − 佣金率 − 目标贡献率) − 包装与头程 − FBA 与仓储 − 广告费 − 退货损失。</p>
    <div class="actions"><button type="submit" class="primary">${icon("download")}导出试算 CSV</button></div>
    </form>`);
  const form=$("cap-form"),cells=form.querySelectorAll(".cap-value");
  let revision=0;
  async function calculate(seq,exportCsv=false){
    if(seq!==revision||!form.isConnected||!form.checkValidity())return;
    const values=Object.fromEntries(new FormData(form));
    const items=rows.map((p,i)=>({price:values["price"+i],fba:values["fba"+i],
      target_margin_pct:values.target,commission_pct:values.referral,freight:values.logistics,
      ads:values.ads,returns:values.returns,include_extras:true}));
    try{
      const {results}=await post("/api/profit",{items});
      if(seq!==revision||!form.isConnected)return;
      const records=rows.map((p,i)=>{
        const r=results[i],cap=r.purchase_cap,cell=cells[i];
        cell.textContent=r.feasible?cap.toFixed(2):"无法达标";
        cell.classList.toggle("error",!r.feasible);
        return {asin:p.asin,site:p.site,currency:currency(p.site),source:p.isDemo?"示例数据":p.source||"西柚",
          price:Number(items[i].price),fba:Number(items[i].fba),cap,feasible:r.feasible?"是":"否",
          ...Object.fromEntries(common.map(([key])=>[key,Number(values[key])]))};
      });
      if(exportCsv)downloadRows("选品-采购上限试算.csv",[["来源","source"],["站点","site"],["币种","currency"],
        ["ASIN","asin"],["售价","price"],...common.map(([key,label])=>[label,key]),
        ["FBA 与仓储","fba"],["采购上限","cap"],["可达标","feasible"]],records);
    }catch(err){if(seq===revision)toast(err.message);}
  }
  const refresh=debounce(seq=>calculate(seq),180);
  form.oninput=()=>{
    cells.forEach(c=>{c.textContent="—";c.classList.remove("error");});
    refresh(++revision);
  };
  form.onsubmit=e=>{e.preventDefault();calculate(++revision,true);};
}

function trafficHint(){
  const src=$("f-source").value,auto=src==="auto"&&(SORFTIME_ONLY_SITES.has($("f-site").value)||STATUS_DATA?.provider_mode==="sorftime");
  $("traffic-warning").hidden=!$("f-traffic").value||!(src==="sorftime"||auto);
}
for(const k of ["f-source","f-traffic"])$(k).addEventListener("change",trafficHint);
function prepareFiltered(data){
  const items=(data.filtered_items||[]).slice(0,500);
  filterBatch={items,released:new Set(),total:Math.max(data.filtered_total||0,items.length)};
  updateFiltered();
}
function updateFiltered(){
  const b=$("view-filtered"),n=filterBatch.released.size;
  b.hidden=!filterBatch.total;
  b.textContent=`查看已过滤 (${filterBatch.total-n})${n?" · 可撤销 "+n+" 件":""}`;
  b.onclick=openFiltered;
}
function openFiltered(){
  const {items,total,released}=filterBatch;
  const labels=new Map();
  for(const r of items)for(const x of r.reasons)labels.set(x.code,x.label);
  showDialog("查看已过滤商品",`<p>本地释放与撤销均为 0 费用。深度分析、监控仍须单独确认。门槛排除规则仍生效。</p>
    ${total>items.length?`<p class="redline">仅可操作前 ${items.length} 条，另 ${total-items.length} 条未载入，无法释放。</p>`:""}
    <div class="actions"><select id="reason-choice" aria-label="过滤原因"><option value="">全部原因</option>${[...labels].map(([code,label])=>`<option value="${esc(code)}">${esc(label)}</option>`).join("")}</select>
    <button class="primary" id="release-matching">一键释放当前筛选</button><button id="release-all">${total>items.length?"释放已载入商品":"全部释放"}</button>
    <button id="undo-all">撤销全部释放</button></div><p id="release-info" role="status"></p><div id="filtered-rows"></div>`);
  const matched=()=>items.filter(r=>!$("reason-choice").value||r.reasons.some(x=>x.code===$("reason-choice").value));
  function draw(){
    $("release-info").textContent=`已手动释放 ${released.size} 件 · 仍有 ${total-released.size} 件被过滤`;
    $("undo-all").disabled=!released.size;
    $("release-matching").disabled=!matched().some(x=>!released.has(x));
    $("release-all").disabled=released.size===items.length;
    $("filtered-rows").innerHTML=matched().map(r=>{
      const p=r.product,img=safeImage(p.image);
      return `<article class="filtered-line">${img?`<img src="${esc(img)}" loading="lazy" alt="">`:"<span>无图</span>"}
       <div><b>${esc(p.title||p.asin)}</b><p>${esc(p.asin)} · ${money(p.price,p.site||searchMeta.site)} · 月销 ${num(p.monthly_sales)} · 评分 ${esc(fmt(p.rating))}</p>
       ${r.reasons.map(x=>`<span class="term-chip bad">${esc(x.label)}</span>`).join("")}</div>
       <button data-release="${items.indexOf(r)}">${released.has(r)?"撤销释放":"释放到列表"}</button></article>`;
    }).join("");
  }
  function change(rows,on){
    for(const row of rows){
      const p=row.product;
      if(on&&!released.has(row)){
        const item={...p,site:p.site||searchMeta.site||searchMeta.filters?.site||"US",released:true,isDemo:searchMeta.mode==="demo"||synthetic(p.asin)};
        if(dataIndex.has(dataKey(item)))continue;
        released.add(row);searchProducts.push(item);dataIndex.set(dataKey(item),item);
      }else if(!on&&released.delete(row)){
        searchProducts=searchProducts.filter(x=>{
          if(x.released&&x.asin===p.asin){dataIndex.delete(dataKey(x));return false;}
          return true;
        });
      }
    }
    statsKey=null;sortedCache=null;selection.clear();pageNo=1;
    $("result-actions").classList.toggle("hidden",!searchProducts.length);
    updateFiltered();renderResults();renderCompare();draw();
  }
  $("reason-choice").onchange=draw;
  $("release-all").onclick=()=>change(items,true);
  $("release-matching").onclick=()=>change(matched(),true);
  $("undo-all").onclick=()=>change(items,false);
  $("filtered-rows").onclick=e=>{
    const b=e.target.closest("[data-release]");if(!b)return;
    const row=items[Number(b.dataset.release)];change([row],!released.has(row));
  };
  draw();
}

for(const p of ["f","t"]){
  const site=$(p+"-site"),field=$(p+"-cat-q"),box=$(p+"-tree"),search=$(p==="f"?"btn-cat-search":"btn-trend-cat-search");
  let revision=0;
  function close(){revision++;box.hidden=true;}
  async function show(parent="",reset=false){
    const seq=++revision,code=site.value;
    const q=parent||reset?"":field.value;
    const r=await api("/api/categories/tree?"+new URLSearchParams({site:code,q,parent_id:parent}));
    if(seq!==revision||code!==site.value)return;
    box.hidden=false;
    box.innerHTML=`<div class="actions"><button type="button" data-sync>同步本站点完整类目树（Sorftime）</button><button type="button" data-close>收起</button></div>
      <p class="hint">本地选择免费 · 西柚需匹配同名缓存。${esc(r.warning)}</p>
      ${parent?'<button type="button" data-back>返回顶级类目</button>':""}<div class="dept-options">${r.options.map((item,i)=>
        `<div><button type="button" data-pick="${i}">${esc(item.zh||item.name)}<small>${esc(item.path)}${item.confirmed?"":" · 待映射"}</small></button>
        ${item.has_children?`<button type="button" data-child="${i}">下一级</button>`:""}</div>`).join("")||"未找到，试试在线搜类目"}</div>`;
    box.onclick=e=>{
      const b=e.target.closest("button");if(!b)return;
      if(b.hasAttribute("data-sync"))return busy(b,async()=>{
        const response=await paidCall("/api/categories/tree/sync",{site:code,source:"sorftime"});
        if(response&&code===site.value){toast(response.message);await show();}
      }).catch(()=>{});
      if(b.hasAttribute("data-close"))return close();
      if(b.hasAttribute("data-back"))return show("",true);
      if(b.dataset.child)return show(r.options[b.dataset.child].id);
      if(!b.dataset.pick)return;
      const choice={...r.options[b.dataset.pick],origin:"tree"};
      field.value=choice.name;
      if(p==="f"){chosenCategory=choice;renderChosenCategory();}
      else{trendCategory=choice;renderTrendChosen();}
      if(!choice.confirmed)toast("仅选择了搜索标签，请同步或在线搜类目");
      close();
    };
  }
  site.addEventListener("change",()=>{field.value="";close();});
  field.addEventListener("input",()=>{
    if(p==="f"){chosenCategory=null;renderChosenCategory();}else{trendCategory=null;renderTrendChosen();}
    show().catch(onError);
  });
  field.addEventListener("focus",()=>show().catch(onError));
  field.addEventListener("click",()=>show().catch(onError));
  search.addEventListener("click",close);
}
