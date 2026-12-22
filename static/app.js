"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const has = v => v !== null && v !== undefined && v !== "";
const fmt = v => has(v) ? v : "—";
const integerFmt=new Intl.NumberFormat("en-US"), dollarFmt=new Intl.NumberFormat("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const validNumber=v=>has(v)&&Number.isFinite(Number(v));
const num=v=>validNumber(v)?integerFmt.format(v):"—";
const currencies={US:"USD",UK:"GBP",CA:"CAD",AU:"AUD",JP:"JPY",MX:"MXN",DE:"EUR",FR:"EUR",ES:"EUR",IT:"EUR",IN:"INR",AE:"AED",BR:"BRL",SA:"SAR"};
const CURRENCY_SYMBOLS={USD:"$",GBP:"£",EUR:"€",JPY:"JP¥",MXN:"MX$",CAD:"CA$",AUD:"A$",INR:"₹",AED:"AED ",BRL:"R$",SAR:"SAR "};
const currency=site=>Object.hasOwn(currencies,site)?currencies[site]:"USD";
const currencySymbol=site=>CURRENCY_SYMBOLS[currency(site)]||"$";
const moneyCurrency=(v,cur="USD")=>validNumber(v)?(CURRENCY_SYMBOLS[cur]||"$")+dollarFmt.format(v):"—";
const money=(v,site="US")=>validNumber(v)?currencySymbol(typeof site==="object"?site?.site:site)+dollarFmt.format(v):"—";
const SORFTIME_ONLY_SITES=new Set(["JP","AU","IN","AE","SA"]);
const billingUnit=d=>(d?.billing_unit==="points"||d?.provider==="sorftime")?"Points":"Credits";
const providerLabel=d=>d?.mode==="demo"?"演示数据":(d?.provider==="sorftime"?"Sorftime 数据":"西柚数据");
function costHonestText(d){
  if(!d)return "—";
  if(d.cached||d.replayed)return "0（缓存/回放免扣）";
  const unit=billingUnit(d);
  if(!has(d.actual_cost))return "扣费未知，请核对账单";
  const isSf=unit==="Points";
  if(isSf){
    const basis=d.cost_source==="receipt"?"实耗回执":"预估";
    const parts=[`${d.actual_cost} Points（${basis}）`];
    if(has(d.audit_balance_delta))parts.push(`余额变动 ${d.audit_balance_delta} Points`);
    if(has(d.reconciled_balance))parts.push(`异步对账余额 ${d.reconciled_balance} Points`);
    return parts.join(" · ");
  }
  return `${d.actual_cost} Credits`+(has(d.reconciled_balance)?` · 异步对账余额 ${d.reconciled_balance} Credits`:"");
}
const billingText=d=>[d?.storage_warning,d?.billing_note,((d?.mode==="real"&&!has(d?.actual_cost)&&!d?.saved_at)?"费用未回报，请核对账单":"")].filter(Boolean).join(" · ");
const unavailableToolsHtml=d=>{
  const u=d?.unavailable_tools;
  if(!u||typeof u!=="object"||!Object.keys(u).length)return "";
  return `<div class="redline">部分接口当前站点不可用（未计费）：${Object.entries(u).map(([k,v])=>`${esc(SECTION_NAMES[k]||k)}（${esc(v)}）`).join("；")}</div>`;
};
const warningsHtml=d=>[...(d.warnings||[]),billingText(d)].filter(Boolean)
  .map(t=>`<p class="redline">${esc(t)}</p>`).join("");
const synthetic=asin=>/^B0DEMO[0-9]{4}$/.test(asin);
/* pct 必须标明口径：ratio=0.05→5.0%，percent=62→62.0%。auto 仅用于口径未知的后端新字段（恰为 1 时按 ratio）。 */
const pct = (v, unit="percent") => { if(!has(v)||!isFinite(Number(v))) return "—";
  const n=Number(v), r = unit==="ratio" || (unit==="auto" && Math.abs(n)<=1);
  return (r ? n*100 : n).toFixed(1) + "%"; };
const pctRatio = v => pct(v,"ratio"), pctPercent = v => pct(v,"percent");
const safeUrl=u=>{try{const url=new URL(String(u||""));
  return ["https:","http:"].includes(url.protocol)&&!url.username&&!url.password?url.href:"";}catch{return "";}};
const safeImage=u=>{const url=safeUrl(u);if(!url.startsWith("https://"))return "";
  const host=new URL(url).hostname;return /(^|\.)(media-amazon\.com|ssl-images-amazon\.com|images-amazon\.com|amazon\.com)$/.test(host)?url:"";};
const AMAZON_DOMAINS={US:"com",UK:"co.uk",GB:"co.uk",DE:"de",CA:"ca",JP:"co.jp",FR:"fr",IT:"it",ES:"es",AU:"com.au",MX:"com.mx",IN:"in",AE:"ae",BR:"com.br",SA:"sa"};
const amazonUrl = (asin, site) => "https://www.amazon." + (AMAZON_DOMAINS[String(site||"US").toUpperCase()] || "com") + "/dp/" + encodeURIComponent(asin);
const asinLink = (asin, site) => synthetic(asin)?`<span class="asin">${esc(asin)}</span>`:`<a class="asin" href="${amazonUrl(asin, site)}" target="_blank" rel="noopener">${esc(asin)}</a>`;

let toastTimer;
function toast(msg){ const t=$("toast"); t.textContent=msg; t.classList.add("show");
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>t.classList.remove("show"),2600); }
async function api(path, opts={}){
  const headers = {"Content-Type":"application/json", ...opts.headers};
  if(opts.method && opts.method!=="GET") headers["X-CSRF-Token"]=document.querySelector('meta[name="csrf-token"]').content;
  const r = await fetch(path, {...opts,headers});
  const text = await r.text(); let data={};
  try{ data = text ? JSON.parse(text) : {}; }catch(e){ throw new Error("返回内容无法读取，请刷新页面后核对查询历史"); }
  if(!r.ok){const err=new Error([data.error||data.message||("请求失败（"+r.status+"）"),data.billing_note].filter(Boolean).join(" · "));err.status=r.status;err.data=data;throw err;}
  return data;
}
const post = (path, body) => api(path,{method:"POST",body:JSON.stringify(body)});
const put  = (path, body) => api(path,{method:"PUT", body:JSON.stringify(body)});
const del  = path => api(path,{method:"DELETE"});
const busy = async (btn, fn) => {
  if(btn?.disabled) return;
  if(btn){btn.disabled=true;btn.setAttribute("aria-busy","true");}
  try{ return await fn(); }catch(e){ toast(e.message); throw e; }
  finally{ if(btn){btn.disabled=false;btn.removeAttribute("aria-busy");} } };
const copyText = async text => { try{ await navigator.clipboard.writeText(text); return true; }
  catch(e){ const ta=document.createElement("textarea"); ta.value=text; document.body.appendChild(ta);
    ta.select(); let ok=false;try{ok=document.execCommand("copy");}catch(_){} ta.remove(); return ok; } };

const debounce=(fn,ms=200)=>{ let t; return (...a)=>{ clearTimeout(t); t=setTimeout(()=>fn(...a),ms); }; };
const aborters={};
function abortable(key){ if(aborters[key]) aborters[key].abort();
  const c=new AbortController(); aborters[key]=c; return c.signal; }
const isAbort=e=>e&&e.name==="AbortError";
/* CSV 公式注入转义：= + - @ 开头（及 tab/CR）的文本列加单引号前缀 */
const csvCell=v=>{ let t=String(v??"");
  if(typeof v==="string" && /^(?:[\t\r\n]|[\s\u200b-\u200f\x00-\x1f]*[=+\-@|%＝＋－＠])/.test(t)) t="'"+t;
  return '"'+t.replace(/"/g,'""')+'"'; };

/* 自定义确认弹窗（替代原生弹窗）：返回 Promise<boolean>，Esc/点遮罩=取消 */
function confirmDialog({title="确认",message="",okText="确认",cancelText="取消",danger=false,details="",requireCheck=""}={}){
  return new Promise(resolve=>{
    const root=$("modal-root"),previous=document.activeElement;
    if(root.childElementCount){resolve(false);return;}
    document.querySelector(".layout").inert=true;
    $("job-drawer").inert=true;
    const ackHtml=requireCheck?`<label class="checkline redline bad" style="margin-top:10px"><input type="checkbox" id="modal-high-ack"><span>${esc(requireCheck)}</span></label>`:"";
    root.innerHTML=`<div class="modal-mask"><div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="modal-title">
      <h3 id="modal-title">${esc(title)}</h3>${message?`<p class="hint">${esc(message)}</p>`:""}${details}${ackHtml}
      <div class="actions"><button id="modal-cancel">${esc(cancelText)}</button>
      <button class="${danger?"danger":"primary"}" id="modal-ok" ${requireCheck?"disabled":""}>${esc(okText)}</button></div></div></div>`;
    const done=v=>{root.replaceChildren();document.removeEventListener("keydown",onKey,true);
      document.querySelector(".layout").inert=false;$("job-drawer").inert=false;previous?.focus();resolve(v);};
    const onKey=e=>{if(e.key==="Escape"){e.stopPropagation();done(false);}
      if(e.key==="Tab"){e.preventDefault();const okBtn=$("modal-ok");if(!okBtn.disabled)$(document.activeElement.id==="modal-ok"?"modal-cancel":"modal-ok").focus();}};
    document.addEventListener("keydown",onKey,true);
    if(requireCheck){
      $("modal-high-ack").onchange=e=>{$("modal-ok").disabled=!e.target.checked;};
    }
    $("modal-cancel").onclick=()=>done(false);
    $("modal-ok").onclick=()=>done(true);
    root.querySelector(".modal-mask").onclick=e=>{if(e.target.classList.contains("modal-mask"))done(false);};
    $("modal-cancel").focus();
  });
}

function confirmCost(estimated,data={}){
    const isPoints=data.billing_unit==="points"||data.provider==="sorftime";
    const unitLabel=isPoints?"Points":"Credits";
    const sourceName=isPoints?"Sorftime":"西柚";
    const lines=data.breakdown||data.items||data.quote_lines||data.lines||[];
    const lineRows=Array.isArray(lines)&&lines.length ? lines.map(l=>{
      const name=SECTION_NAMES[l.label]||l.label||l.name||l.tool||l.description||"查询项";
      const unit=has(l.unit_cost)?l.unit_cost:(has(l.unit_price)?l.unit_price:"—");
      const qty=has(l.quantity)?l.quantity:(has(l.count)?l.count:1);
      const sub=has(l.subtotal)?l.subtotal:(has(l.cost)?l.cost:(has(l.amount)?l.amount:"—"));
      return `<tr><td>${esc(name)}${l.cached?' <span class="tag real">缓存免扣</span>':""}</td>
        <td class="num">${esc(unit)}</td><td class="num">× ${esc(qty)}</td><td class="num">${esc(sub)}</td></tr>`;
    }).join("") : `<tr><td>本次查询（后端未提供分项）</td><td class="num">—</td>
        <td class="num">× 1</td><td class="num">${esc(estimated)}</td></tr>`;
    const balance=data.balance??data.remaining??data.remaining_credits??data.quota_remaining;
    const token=data.token_label||data.active_token_label;
    const reused=data.reused_segments||data.cached_items||[];
    const meta=[has(balance)?"当前可用余额："+balance+" "+unitLabel:null,
      token?"执行凭据："+token:null,
      data.price_version?"价目表版本："+data.price_version:null,
      Array.isArray(reused)&&reused.length?"缓存免扣："+reused.length+" 段已查数据复用":null,
      "按预估限制派发，实际费用以"+sourceName+"账单为准（单位："+unitLabel+"）。报价 5 分钟内有效。"
    ].filter(Boolean);
    const requireCheck=data._highCostPatent?`我再次确认发起本次高价专利查询（${estimated}），知晓结果仅作未过门禁草稿、不自动放行已立项`:"";
    return confirmDialog({title:"确认付费查询",okText:"确认查询",danger:!!data._highCostPatent,requireCheck,
      message:data.summary||data.asin||("核对 "+sourceName+" 查询项目与预计用量（"+unitLabel+"）"),
      details:`<div class="bill"><table><thead><tr><th>项目</th><th class="num">单价 (${unitLabel})</th><th class="num">数量</th><th class="num">小计</th></tr></thead>
        <tbody>${lineRows}<tr class="bill-total"><td colspan="3">预计用量</td><td class="num">${esc(estimated)}</td></tr></tbody></table></div>
        <p class="hint">${meta.map(esc).join("<br>")}</p>`});
}
const newRequestId = () => (crypto.randomUUID ? crypto.randomUUID()
  : "req-"+Date.now()+"-"+Math.random().toString(16).slice(2));
const PENDING_PAID_KEY="awb_pending_paid_v33";
let metricRoundStart=0, metricRoundClicks=0, metricQueue=Promise.resolve();
function trackMetric(payload){
  try{
    metricQueue=metricQueue.then(()=>post("/api/metrics/event",payload)).catch(()=>{});
  }catch(_){}
}
function savePendingPaid(rec){
  try{sessionStorage.setItem(PENDING_PAID_KEY,JSON.stringify(rec));}catch(_){}
}
function loadPendingPaid(){
  try{const raw=sessionStorage.getItem(PENDING_PAID_KEY);return raw?JSON.parse(raw):null;}catch(_){return null;}
}
function clearPendingPaid(){
  try{sessionStorage.removeItem(PENDING_PAID_KEY);}catch(_){}
  if($("replay-banner"))$("replay-banner").classList.add("hidden");
}
function showReplayBanner(rec=loadPendingPaid()){
  const b=$("replay-banner");if(!b)return;
  if(!rec||!rec.request_id||!rec.path){b.classList.add("hidden");return;}
  $("replay-text").textContent=`上次已确认请求「${rec.summary||jobKindTitle(rec.path)}」因中断未完整返回，可点击 0 费用回放恢复原结果（不会重复扣费）。`;
  b.classList.remove("hidden");
}
/* 先发未确认请求；服务端要求确认时弹窗，确认后带 confirm_token + 新 request_id + 扣费上限重发。取消返回 null。 */
async function paidCall(path,body){
  let data = await post(path, body);
  if(!data.needs_confirmation) return data;
  const isPoints=data.billing_unit==="points"||data.provider==="sorftime";
  const unitLabel=isPoints?"Points":"Credits";
  const est = data.estimated_cost || (has(data.estimated_cost_num) ? data.estimated_cost_num+" "+unitLabel : "未知");
  if(path==="/api/search"&&barrierView.active()){
    data.summary=(data.summary||"商品搜索")+"。门槛排除在返回后执行，可能少于请求件数，费用按上游查询计算。";
  }
  if(path==="/api/compliance/patent-search"&&(body.mode==="detail"||body.mode==="image")){
    data._highCostPatent=true;
  }
  if(!await confirmCost(est,data)) return null;
  const reqId=newRequestId();
  const confirmed = {...body, confirm:true, confirm_token:data.confirm_token, request_id:reqId};
  if(!validNumber(data.estimated_cost_num)||Number(data.estimated_cost_num)<=0)throw new Error("报价不完整，请重新查询");
  confirmed.max_credits=data.estimated_cost_num;
  if(isPoints) confirmed.max_points=data.estimated_cost_num;
  const pendingRec={path,request_id:reqId,summary:data.summary||jobKindTitle(path),site:body.site||"US",savedAt:Date.now()};
  savePendingPaid(pendingRec);
  const pulse=setTimeout(()=>pollJobs(),400);
  try{
    data=await post(path,confirmed);
    clearPendingPaid();
  }catch(error){
    if(error instanceof TypeError||!error.status||error.status>=500){
      showReplayBanner(pendingRec);
      if(error instanceof TypeError)throw new Error("网络响应中断，可点顶部「恢复上次结果（0 费用回放）」或查看任务中心，不要重复提交");
    }else{
      clearPendingPaid();
    }
    throw error;
  }finally{clearTimeout(pulse);pollJobs();}
  if(data.needs_confirmation) throw new Error("确认已失效，请重新发起查询。");
  if(data.storage_warning) toast(data.storage_warning);
  const costVal=validNumber(data.actual_cost)?Number(data.actual_cost):0;
  metricRoundClicks++;
  trackMetric({
    event_type:"round",page:currentPage,site:body.site||"US",
    credits_cost:isPoints?0:costVal,points_cost:isPoints?costVal:0,
    clicks:Math.max(1,metricRoundClicks),elapsed_ms:metricRoundStart?Math.max(0,Date.now()-metricRoundStart):0,
    candidate_count:0,unknown:!has(data.actual_cost)||data.job_status==="unknown",
    estimated:isPoints&&data.cost_source==="estimated"
  });
  return data;
}

/* ---------- 导航 / 状态 ---------- */
const PAGES={search:["盲选发现","按经营条件筛选亚马逊商品，留下值得验证的候选。"],
  candidates:["候选池","管理候选、标签与监控，批量刷新最新数据。"],
  asin:["深度分析","单个 ASIN 的综合报告、利润与立项核验。"],
  research:["证据研究","本地版生成简报 + AI 提示词，不重复扣费。"],
  sourcing:["1688 货源","记录供应商询价、MOQ 与打样状态。"],
  trend:["类目趋势","品牌集中度、价格带与新品占比。"],
  skills:["Skill 工作台","用预设初筛，复核利润和立项条件。"],
  history:["查询历史","每次查询的实际扣费，可恢复搜索结果。"],
  import:["四源导入","卖家精灵 / Sorftime / ABA / 商机探测器本地导入，不扣 Credits。"],
  keywords:["词海供需","对比供需比、前三点击份额与隐含 CPA。"],
  voc:["VOC 痛点","差评痛点矩阵与改款清单。"],
  compliance:["合规门禁","专利、认证与文案红线核查。"],
  settings:["设置","双源凭据（西柚 / Sorftime）、本地 AI CLI 教程与备份导出。"]};
let currentPage="search", hashRouting=false;
function gotoPage(page, opts={}){
  if(!Object.hasOwn(PAGES,page)) page="search";
  currentPage=page;
  closeNav();
  document.querySelectorAll(".nav").forEach(b=>{
    if(b.dataset.page===page) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".nav").forEach(b=>b.classList.toggle("active",b.dataset.page===page));
  document.querySelectorAll(".page").forEach(s=>s.classList.toggle("hidden",s.id!=="page-"+page));
  $("page-title").textContent=PAGES[page][0]; $("page-sub").textContent=PAGES[page][1];
  const guard=p=>p.catch(e=>{ if(!isAbort(e)) toast(e.message); });
  if(page==="candidates") guard(loadCandidates());
  if(page==="search"&&typeof window.updatePresetMenu==="function") guard(updatePresetMenu());
  if(page==="sourcing") guard(loadSourcing());
  if(page==="skills") guard(loadSkills());
  if(page==="history") guard(loadHistory());
  if(page==="settings"){ loadStatus().catch(()=>{}); loadAiCliStatus().catch(()=>{}); }
  if(page==="research"){updateAiEngineHints();loadModels("ai");}
  if(page==="asin")loadModels("ask-ai");
  if(opts.hash!==false && !hashRouting){
    const target=opts.hashPath||("#/"+page);
    if(location.hash!==target) history.pushState(null,"",target);
  }
  window.scrollTo({top:0});
}
function applyHashRoute(){
  const m=location.hash.match(/^#\/([a-z]+)(?:\/([A-Za-z]{2})\/([A-Za-z0-9]{10}))?/);
  if(!m||!Object.hasOwn(PAGES,m[1])) return false;
  hashRouting=true;
  try{
    gotoPage(m[1],{hash:false});
    if(m[1]==="asin"&&m[3]&&Object.hasOwn(currencies,m[2].toUpperCase())){ $("a-site").value=m[2].toUpperCase(); $("a-asin").value=m[3].toUpperCase(); syncAnalysisContext(); }
  }finally{ hashRouting=false; }
  return true;
}
window.addEventListener("hashchange",()=>{if(!applyHashRoute())gotoPage("search",{hash:false});});
$("main-nav").addEventListener("click",e=>{ const b=e.target.closest(".nav"); if(b) gotoPage(b.dataset.page); });

let MODE="demo", STATUS_DATA={}, tokenSignature="", statusRevision=0;
async function loadStatus(){
  const revision=++statusRevision, s=await api("/api/status?extended=1");
  if(revision!==statusRevision)return s;
  STATUS_DATA=s;
  setupUpdates(s);
  const sf=s.providers?.sorftime||{};
  const signature=JSON.stringify([(s.tokens||[]).map(t=>[t.label,t.masked]),sf.configured,sf.label]);
  if(MODE!==s.mode||signature!==tokenSignature){
    tokenSignature=signature;
    Object.keys(detailCache).forEach(k=>delete detailCache[k]);
    $("quota-result").replaceChildren();$("tools-list").replaceChildren();
    if($("sf-quota-result"))$("sf-quota-result").replaceChildren();
  }
  MODE=s.mode||"demo";
  const xydcCap=s.server_caps?.xydc??s.server_cap;
  $("token-security").className=s.token_encrypted?"hint":"redline";
  $("token-security").textContent=(s.token_encrypted?"凭据受当前 Windows 用户保护。":"当前存储仅作可逆混淆，不是加密。请勿在共享设备保存真实 Token。")+" 单次派发上限："+xydcCap+" Credits。";
  const pill=$("mode-pill"), pm=s.provider_mode||(MODE==="real"?"xydc":"demo");
  const modeText={both:"双源 · 真实模式",sorftime:"Sorftime · 真实模式",xydc:"西柚 · 真实模式",demo:"演示模式"}[pm]||(MODE==="real"?"真实模式":"演示模式");
  pill.textContent = modeText;
  pill.className = "pill " + (MODE==="real" ? "green" : "amber");
  $("demo-banner").classList.toggle("hidden", MODE==="real");
  const tp=$("token-pill");
  const activeLbl=s.active_token_label||(sf.configured?sf.label:null);
  if(activeLbl){ tp.textContent=activeLbl;tp.title="当前凭据 · "+activeLbl; tp.classList.remove("hidden"); }
  else tp.classList.add("hidden");
  const cp=$("credits-pill"), cr=s.credits||{};
  const spent=s.credits_spent_today??cr.spent_today, remain=s.credits_remaining??cr.remaining,
        reserved=s.credits_reserved??cr.reserved;
  if(has(spent)||has(remain)||has(reserved)){
    cp.textContent="Credits 今日已花 "+(has(spent)?spent:"—")+" / 剩余 "+(has(remain)?remain:"—")+
      (has(reserved)?" / 预留 "+reserved:"");
    cp.classList.remove("hidden");
  } else cp.classList.add("hidden");
  renderTokens(s.tokens||[]);
  renderSorftimeStatus(s);
  updateAiEngineHints();
  updateFiltersUI();
  if(searchProducts.length)renderResults();
  return s;
}
function renderTokens(tokens){
  const box=$("token-list"); if(!box) return;
  box.innerHTML = tokens.length ? `<div class="table-wrap"><table><thead><tr>
    <th>标签</th><th>Token</th><th>状态</th><th>操作</th></tr></thead><tbody>
    ${tokens.map(t=>`<tr><td>${esc(t.label||"—")}</td><td class="num">••••${esc(String(t.masked||t.last4||"").replace(/•/g,""))}</td>
      <td>${t.active?'<span class="tag real">使用中</span>':(t.exhausted?'<span class="tag warn">额度不足</span>':"待用")}</td>
      <td><button class="small danger" data-del-token="${esc(t.label||"")}">删除</button></td></tr>`).join("")}
    </tbody></table></div>` : '<p class="empty">还没有 Token，添加后切换为真实模式。</p>';
}
/* 事件委托：Token 删除（容器只绑一次） */
$("token-list").addEventListener("click",async e=>{
  const b=e.target.closest("[data-del-token]"); if(!b) return;
  if(!await confirmDialog({title:"删除这个 Token？",okText:"删除",danger:true})) return;
  await busy(b,async()=>{ await post("/api/settings",{action:"delete",label:b.dataset.delToken});
    await loadStatus(); toast("已删除"); }).catch(()=>{});
});

/* ---------- 盲选发现 ---------- */
let chosenCategory=null;           // {id,name,path}
let searchProducts=[], searchMeta={}, sortKey="score", sortDesc=true, pageNo=1;
const compareBasket=new Map();     // "site:asin" -> product（跨站同 ASIN 不串）
const basketKey=(site,asin)=>String(site||"US").toUpperCase()+":"+String(asin||"").toUpperCase();
const detailCache={};              // "site:asin" -> detail payload

function readFilters(){
  const v=id=>$(id).value.trim();
  const body={site:$("f-site").value, keyword:v("f-kw"),
    category_origin:chosenCategory?.origin, category_id:chosenCategory?chosenCategory.id:"", category_name:chosenCategory?chosenCategory.name:"",
    price_min:v("f-pmin"), price_max:v("f-pmax"), sales_min:v("f-smin"), sales_max:v("f-smax"),
    rating_min:v("f-rating"), listing_days_max:v("f-days"), reviews_max:v("f-reviews-max"),
    fulfillment:$("f-fulfillment")?.value||"", traffic:$("f-traffic").value,
    exclude_asins:v("exclude-asins").replace(/[，\s]+/g,",").toUpperCase()||null,
    exclude_brands:v("exclude-brands").replace(/，/g,",")||null,
    limit:Number($("f-limit").value)||20, size_tier:$("f-size-tier").value,
    force_refresh:$("f-force").checked};
  const src=$("f-source")?.value;
  if(src&&src!=="auto") body.source=src;
  if($("f-pushdown-exclude")?.checked){
    const terms=typeof barrierView!=="undefined"?barrierView.current().terms:[];
    if(terms.length) body.pushdown_exclude_terms=terms.slice(0,20);
  }
  if(body.size_tier==="custom"){ body.size_max_cm=v("f-size-cm"); body.size_max_kg=v("f-size-kg"); }
  return body;
}
$("f-size-tier").onchange=e=>{
  const custom=e.target.value==="custom";
  $("f-size-cm-wrap").classList.toggle("hidden",!custom);
  $("f-size-kg-wrap").classList.toggle("hidden",!custom);
};
function renderChosenCategory(){
  $("chosen-cat").innerHTML = chosenCategory
    ? `<span class="chosen-cat">${esc(chosenCategory.name)}<button id="cat-clear" title="清除类目">×</button></span>` : "";
  updateFiltersUI(); const c=$("cat-clear"); if(c) c.onclick=()=>{ chosenCategory=null; renderChosenCategory(); };
}
/* 类目名搜索（盲选 / 趋势共用） */
async function searchCategories(site, query, optionsBox, onPick, source="auto"){
  if(!query) return toast("先输入类目名称");
  const body={site,query};
  if(source&&source!=="auto") body.source=source;
  const data=await paidCall("/api/category-search",body);
  const discovery=optionsBox.id==="cat-options";
  if(site!==$(discovery?"f-site":"t-site").value||query!==$(discovery?"f-cat-q":"t-cat-q").value.trim())return;
  if(!data) return;
  const options=data.options||[];
  optionsBox.innerHTML = options.length ? options.map((o,i)=>
    `<button data-cat="${i}"><span>${esc(o.name)}${o.path?`<small>${esc(o.path)}</small>`:""}</span></button>`).join("")
    : '<p class="empty">没搜到类目，换个名称试试。</p>';
  optionsBox.querySelectorAll("[data-cat]").forEach(b=>b.onclick=()=>{
    if(query!==$(discovery?"f-cat-q":"t-cat-q").value.trim())return toast("类目关键词已变化，请重新查询");
    onPick({...options[Number(b.dataset.cat)],origin:data.provider||"xydc"}); optionsBox.innerHTML=""; });
  if(data.cached) toast("类目结果来自缓存，未扣费");
}
$("btn-cat-search").onclick=e=>busy(e.currentTarget,()=>
  searchCategories($("f-site").value,$("f-cat-q").value.trim(),$("cat-options"),
    o=>{ chosenCategory=o; renderChosenCategory(); toast("已选类目："+o.name); },$("f-source")?.value||"auto")).catch(()=>{});

function scoreBadge(score){
  if(!has(score)) return "—";
  const n=Number(score), cls=n>=70?"":(n>=45?" mid":" low");
  return `<span class="score${cls}" title="热销分 ${esc(score)} / 100" style="--n:${Math.min(100,Math.max(0,n))}%">${esc(Math.round(n))}</span>`;
}
function moreDataHtml(p){
  const covered=["monthly_sales","rating","reviews","organic_ratio","listing_days"].filter(k=>validNumber(p[k])).length;
  const rows=[["热销分数据覆盖",covered+" / 5 · 缺项不加分"],["月销售额",money(p.monthly_revenue,p.site)],["星级",fmt(p.rating)],["评价数",num(p.reviews)],["上架日期",fmt(p.listing_date)],["上架天数",has(p.listing_days)?num(p.listing_days)+" 天":"—"],
    ["近12个月销量",num(p.annual_sales)],["月销量环比",pctRatio(p.sales_mom)],["月销量同比",pctRatio(p.sales_yoy)],
    ["价格区间",has(p.price_min)||has(p.price_max)?money(p.price_min,p.site)+" – "+money(p.price_max,p.site):"—"],
    ["类目路径",fmt(p.category_path||p.category)],["大类排名",has(p.bsr_big)?"#"+num(p.bsr_big):"—"],
    ["小类排名",has(p.bsr_small)?"#"+num(p.bsr_small):"—"],["父体 ASIN",fmt(p.parent_asin)],
    ["变体数",num(p.variants)],["配送方式",fmt(p.fulfillment)],["自然流量占比",pctPercent(p.organic_ratio)]];
  const d=detailCache[basketKey(p.site||$("f-site").value,p.asin)];
  let extra="";
  if(d){
    const x=d.detail||{};
    const drows=[["父体 ASIN",fmt(x.parent_asin)],["变体数",num(x.variants)],
      ["子体",Array.isArray(x.children)?x.children.join("、")||"—":fmt(x.children)],
      ["节点排名最大值",has(x.bsr_big)?"#"+num(x.bsr_big):"—"],["节点排名最小值",has(x.bsr_small)?"#"+num(x.bsr_small):"—"],
      ["类目路径",fmt(x.category_path)],["FBA 费",money(x.fba_fee,p.site)],
      ["佣金比例",has(x.commission_pct)?Number(x.commission_pct)+"%":"—"],
      ["尺寸",fmt(x.dimensions)],["重量",fmt(x.weight)],["标价",money(x.list_price,p.site)],
      ["优惠券",fmt(x.coupon)],["当前价",money(x.price,p.site)]];
    extra=`<h3 style="margin-top:14px">补查数据 ${d.cached?'<span class="tag">缓存</span>':""}
      ${has(d.actual_cost)?`<span class="hint">实际扣费 ${esc(d.actual_cost)}</span>`:""}</h3>
      <div class="kv">${drows.map(([k,v])=>`<div><span>${k}</span><b>${esc(v)}</b></div>`).join("")}</div>
      ${warningsHtml(d)}${Object.entries(d.errors||{}).map(([k,v])=>`<p class="error">${esc(k)}：${esc(v)}</p>`).join("")}
      ${d.unavailable_note?`<p class="hint">${esc(d.unavailable_note)}</p>`:""}`;
  }
  return `<div class="kv">${rows.map(([k,v])=>`<div><span>${k}</span><b>${esc(v)}</b></div>`).join("")}</div>
    ${extra}
    <div class="actions">
    <button class="small" data-quick-profit="${esc(p.asin)}">${icon("calc")}试算利润</button>
    ${p.isDemo?"":`<button class="small" data-detail="${esc(p.asin)}">${d?"重新补查":"补查更多数据"}</button>`}
    <span class="hint">缺少的指标以「—」表示。</span></div>`;
}
/* 对比篮 */
$("btn-compare-toggle").onclick=()=>{ $("compare-box").classList.toggle("hidden"); renderCompare(); };
function eligibleComparison(){
  return [...compareBasket.values()].filter(p=>barrierView.passes(dataIndex.get(dataKey(p))||p));
}
function renderCompare(){
  const box=$("compare-box"), items=eligibleComparison(),hidden=compareBasket.size-items.length;
  $("compare-count").textContent=items.length;
  $("btn-compare-toggle").title=hidden?`有 ${hidden} 件商品因门槛排除已暂时隐藏`:"查看商品对比";
  document.querySelectorAll("[data-compare]").forEach(b=>{const on=compareBasket.has(basketKey(b.dataset.site,b.dataset.compare));
    b.classList.toggle("on",on);b.setAttribute("aria-pressed",String(on));});
  if(box.classList.contains("hidden")) return;
  box.classList.toggle("demo-compare",MODE==="real"&&items.some(p=>p.isDemo));
  if(!items.length&&hidden){box.innerHTML=`<p class="empty">对比篮里的 ${hidden} 件商品因门槛排除已暂时隐藏。清空排除即可查看。</p>`;return;}
  if(!items.length){ box.innerHTML='<p class="empty">对比篮是空的，点商品行的「对比」加入。</p>'; return; }
  const fields=[["热销分",p=>fmt(p.score&&Math.round(p.score))],["售价",p=>money(p.price,p.site)],
    ["月销量",p=>num(p.monthly_sales)],["月销售额",p=>money(p.monthly_revenue,p.site)],
    ["评分",p=>has(p.rating)?"★ "+p.rating:"—"],["评论数",p=>num(p.reviews)],
    ["上架天数",p=>has(p.listing_days)?num(p.listing_days)+" 天":"—"],["品牌",p=>fmt(p.brand)],
    ["类目",p=>fmt(p.category)],["自然流量占比",p=>pctPercent(p.organic_ratio)]];
  box.innerHTML=`<div class="section-block"><div class="row-between wrap"><h3>对比篮（${items.length}）</h3>
    <div class="toolbar"><button class="small primary" id="compare-calc">${icon("calc")}反推采购上限</button><button class="small" id="compare-add-all">全部加候选</button>
    <button class="small" id="compare-clear">清空</button></div></div>
    ${hidden?`<p class="hint">另有 ${hidden} 件商品因门槛排除已暂时隐藏，不参加试算或批量加入候选。</p>`:""}
    <div class="table-wrap compare-table"><table><thead><tr><th>指标</th>
    ${items.map(p=>`<th>${asinLink(p.asin,p.site||"US")} <span class="tag">${esc(p.site||"US")}</span><div class="hint" style="max-width:200px">${esc((p.title||"").slice(0,60))}</div>
      <button class="small" data-compare-remove="${esc(basketKey(p.site,p.asin))}">移除</button></th>`).join("")}</tr></thead>
    <tbody>${fields.map(([k,f])=>`<tr><td class="hint">${k}</td>
      ${items.map(p=>`<td class="num">${esc(f(p))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`;
}
/* 事件委托：对比篮移除/清空/全部加候选 */
$("compare-box").addEventListener("click",async e=>{
  const rm=e.target.closest("[data-compare-remove]");
  if(rm){ compareBasket.delete(rm.dataset.compareRemove); renderCompare();
    document.querySelectorAll("[data-compare]").forEach(b=>
      b.classList.toggle("on",compareBasket.has(basketKey(b.dataset.site,b.dataset.compare))));
    return; }
  if(e.target.id==="compare-clear"){ compareBasket.clear(); renderCompare();
    document.querySelectorAll("[data-compare].on").forEach(b=>b.classList.remove("on")); return; }
  if(e.target.closest("#compare-calc"))return compareCaps();
  if(e.target.id==="compare-add-all"){
    await busy(e.target,async()=>{
      const rows=eligibleComparison();if(!rows.length)return;
      if(rows.some(p=>p.isDemo)&&MODE==="real") return toast("请先移除对比篮中的示例商品");
      const result=await post("/api/candidates/batch",{products:rows
        .map(p=>({...p,site:p.site||"US",source:p.isDemo?"演示数据":"对比篮"}))});
      rows.forEach(p=>addedKeys.add(dataKey(p)));if(searchProducts.length)renderResults();
      toast(`新增 ${result.added} 个候选，更新 ${result.updated} 个`); refreshCandCount(); }).catch(()=>{}); }
});

/* ---------- 候选池 ---------- */
const CAND_STATUSES=["待验证","跟进中","已立项","已放弃"];
let candidates=[],candPage=1,candTotal=0;
const candSelection=new Set();
function setCount(total){
  candTotal=total;const badge=$("cand-count");badge.textContent=num(total);
  badge.classList.toggle("hidden",!total);
}
async function refreshCandCount(){
  try{const data=await api("/api/candidates/count",{signal:abortable("cand-count")});setCount(data.total);}
  catch(err){if(!isAbort(err))$("cand-count").classList.add("hidden");}
}
function setCandidateSelection(){
  const boxes=[...document.querySelectorAll(".cand-check")];
  let count=0;
  for(const el of boxes){
    el.checked=candSelection.has(Number(el.value));if(el.checked)count++;
    el.closest("tr").classList.toggle("selected",el.checked);
  }
  if($("cand-check-all")){
    $("cand-check-all").checked=count===boxes.length;
    $("cand-check-all").indeterminate=count>0&&count<boxes.length;
  }
  $("cand-clear").classList.toggle("hidden",!candSelection.size);
  $("cand-clear").textContent=`已选 ${candSelection.size} 个 · 清空选择`;
  $("btn-cand-monitor").textContent=candSelection.size?`刷新选中 (${candSelection.size})`:"刷新全部监控";
}
$("cand-clear").onclick=()=>{candSelection.clear();setCandidateSelection();};
async function loadCandidates(){
  const params=new URLSearchParams({page:candPage,limit:25,q:$("cand-q").value.trim(),
    status:$("cand-status-filter").value,site:$("cand-site").value,watch:$("cand-watch-only").checked?1:0,
    sort:$("cand-order").value});
  const data=await api("/api/candidates?"+params,{signal:abortable("candidates")});
  candidates=data.candidates; candPage=data.page; setCount(data.total);
  const sel=$("cand-status-filter"),cur=sel.value;
  const statuses=[...new Set([...CAND_STATUSES,...data.statuses,cur].filter(Boolean))];
  sel.innerHTML='<option value="">全部状态</option>'+statuses.map(s=>`<option>${esc(s)}</option>`).join("");
  sel.value=cur;
  $("cand-total").textContent=`匹配 ${num(data.matched)} 个 · 全库 ${num(data.total)} 个`;
  pagerView($("cand-pager"),data.page,data.matched,data.limit,n=>{candPage=n;loadCandidates().catch(onError);});
  renderCandidates();setCandidateSelection();
}
function renderCandidates(){
  const rows=candidates;
  const box=$("candidate-list");
  if(!rows.length){ box.innerHTML=`<p class="empty">${candTotal?"没有匹配的候选，试试其他条件。":"候选池为空，可在下方导入 ASIN 或从盲选结果添加。"}</p>`; return; }
  box.innerHTML=`<div class="table-wrap"><table><thead><tr>
    <th><input type="checkbox" id="cand-check-all" title="全选本页" aria-label="全选本页"></th><th>商品</th><th>售价</th>
    <th>月销量</th><th>评分 / 评论</th><th>状态</th><th>优先级</th><th>标签</th><th>监控</th><th>备注</th><th>操作</th>
    </tr></thead><tbody>
    ${rows.map(c=>`<tr data-cand="${c.id}">
      <td><input type="checkbox" class="cand-check" value="${c.id}" aria-label="选择 ${esc(c.asin)}"></td>
      <td>${synthetic(c.asin)?`<span class="prod-title">${esc(c.title||c.asin)}</span>`:`<a class="prod-title" href="${amazonUrl(c.asin,c.site||"US")}" target="_blank" rel="noopener">${esc(c.title||c.asin)}</a>`}
        <div class="hint">${asinLink(c.asin,c.site||"US")} · ${esc(c.site||"US")}${c.brand?" · "+esc(c.brand):""}${c.source?" · "+esc(c.source==="import"?"批量导入":c.source):""}</div></td>
      <td class="num">${money(c.price,c.site)}</td><td class="num">${num(c.monthly_sales)}</td>
      <td class="num">${has(c.rating)?"★ "+esc(c.rating):"—"}<div class="hint">${num(c.reviews)} 条</div></td>
      <td><select data-field="status">${[...new Set([c.status||"待验证",...CAND_STATUSES])]
        .map(s=>`<option ${s===c.status?"selected":""}>${esc(s)}</option>`).join("")}</select>${c.needs_review?'<div class="tag warn">立项依据待复核</div>':""}</td>
      <td><select data-field="priority">${["高","中","低"].map(s=>
        `<option ${s===(c.priority||"中")?"selected":""}>${s}</option>`).join("")}</select></td>
      <td><input data-field="tags" value="${esc(c.tags||"")}" placeholder="逗号分隔" style="min-width:110px"></td>
      <td><button class="small ${c.watch?"on":""}" data-watch>${c.watch?"监控中":"开启监控"}</button></td>
      <td><input data-field="note" value="${esc(c.note||"")}" placeholder="备注" style="min-width:110px"></td>
      <td><div class="ops">
        <button class="small" data-cand-analyze="${esc(c.asin)}" data-site="${esc(c.site||"US")}">深度分析</button>
        <button class="small" data-gate="${esc(c.asin)}" data-site="${esc(c.site||"US")}">合规核验</button>
        <button class="small" data-snapshots="${esc(c.asin)}" data-site="${esc(c.site||"US")}">监控记录</button>
        <button class="small danger" data-cand-del="${c.id}">删除</button>
      </div></td></tr>`).join("")}
    </tbody></table></div>`;
}
/* 事件委托：候选池行内编辑/监控/删除/分析/记录（容器只绑一次） */
$("candidate-list").addEventListener("change",async e=>{
  const box=$("candidate-list");
  if(e.target.id==="cand-check-all"||e.target.matches(".cand-check")){
    const targets=e.target.id==="cand-check-all"?box.querySelectorAll(".cand-check"):[e.target];
    for(const c of targets)candSelection[e.target.checked?"add":"delete"](Number(c.value));
    setCandidateSelection();return;
  }
  const el=e.target.closest("[data-field]"); if(!el) return;
  const tr=el.closest("tr[data-cand]"), cand=candidates.find(c=>c.id===Number(tr.dataset.cand));
  if(!cand) return;
  const key=el.dataset.field, value=el.value;
  el.disabled=true;
  try{
    const saved=await put("/api/candidates",{id:cand.id,[key]:value,expected_updated_at:cand.updated_at});
    cand.updated_at=saved.updated_at;
    cand[key]=value;toast("已保存");
    if(key==="status"&&($("cand-status-filter").value||cand.needs_review)){
      candSelection.delete(cand.id);loadCandidates().catch(onError);
    }
  }catch(err){el.value=cand[key]??"";toast(err.message);}
  finally{el.disabled=false;}
});
$("candidate-list").addEventListener("click",async e=>{
  const watch=e.target.closest("[data-watch]"), delBtn=e.target.closest("[data-cand-del]"),
        ana=e.target.closest("[data-cand-analyze]"), snap=e.target.closest("[data-snapshots]");
  const gate=e.target.closest("[data-gate]");
  if(gate)return setGateProduct(gate.dataset.gate,gate.dataset.site);
  if(watch){ const tr=watch.closest("tr[data-cand]"),
      cand=candidates.find(c=>c.id===Number(tr.dataset.cand)); if(!cand) return;
    await busy(watch,async()=>{
      const saved=await put("/api/candidates",{id:cand.id,watch:!cand.watch,expected_updated_at:cand.updated_at});
      cand.updated_at=saved.updated_at;
      cand.watch=!cand.watch;watch.classList.toggle("on",cand.watch);
      watch.textContent=cand.watch?"监控中":"开启监控";
      if(!cand.watch&&$("cand-watch-only").checked){candSelection.delete(cand.id);await loadCandidates();}
    }).catch(()=>{}); return;
  }
  if(delBtn){
    const id=Number(delBtn.dataset.candDel), item=candidates.find(c=>c.id===id);
    if(!await confirmDialog({title:"从候选池移除商品？",message:item.site+" · "+item.asin,okText:"删除",danger:true})) return;
    await busy(delBtn,async()=>{
      await del("/api/candidates?id="+id);candSelection.delete(id);addedKeys.delete(dataKey(item));
      if(searchProducts.length)renderResults();
      await loadCandidates();
    }).catch(()=>{});return;
  }
  if(ana){ $("a-force").checked=false;$("a-asin").value=ana.dataset.candAnalyze; $("a-site").value=ana.dataset.site;
    gotoPage("asin",{hashPath:"#/asin/"+ana.dataset.site+"/"+ana.dataset.candAnalyze}); runAsin(); return; }
  if(snap) await busy(snap,()=>showSnapshots(snap.dataset.snapshots,snap.dataset.site)).catch(()=>{});
});
function filterCandidates(){candPage=1;candSelection.clear();loadCandidates().catch(onError);}
$("cand-q").addEventListener("input",debounce(filterCandidates,160));
["cand-status-filter","cand-watch-only","cand-site"].forEach(id=>$(id).onchange=filterCandidates);
$("cand-order").onchange=()=>{candPage=1;loadCandidates().catch(onError);};
$("btn-cand-import").onclick=e=>busy(e.currentTarget,async()=>{
  const text=$("imp-asins").value.trim(); if(!text) return toast("先粘贴 ASIN 列表");
  const data=await post("/api/candidates/import",{asins:text,site:$("imp-site").value});
  $("imp-msg").textContent=`新增 ${num(data.added)} 个 · 重复 ${num(data.duplicates)} 个 · 无效 ${num(data.invalid)} 个`;
  if(!data.invalid)$("imp-asins").value="";
  candPage=1;await loadCandidates();
}).catch(()=>{});
$("btn-cand-export").onclick=()=>{
  if(!candTotal)return toast("候选池是空的");
  const a=document.createElement("a");a.href="/api/candidates/export.csv";a.download="candidates.csv";a.click();
};
$("btn-cand-monitor").onclick=e=>busy(e.currentTarget,async()=>{
  const ids=[...candSelection];
  if(!ids.length&&MODE==="real"&&($("cand-site").value||$("cand-q").value.trim()||$("cand-status-filter").value)){
    if(!await confirmDialog({title:"刷新全库监控？",message:"未勾选任何商品，将包含筛选范围外所有已开启监控的商品。下一步将核对额度。",okText:"查看预计用量"}))return;
  }
  const body={ids};
  const msrc=$("cand-monitor-source")?.value;
  if(msrc&&msrc!=="auto") body.source=msrc;
  const data=await paidCall("/api/candidates/monitor",body);
  if(!data) return;
  const delta=(v,moneyFmt,site)=>{ if(!has(v)) return "—"; const n=Number(v);
    const s=(n>0?"+":"")+num(n);
    return n===0?"持平":(moneyFmt?(n>0?"+":"−")+money(Math.abs(n),site):s); };
  $("monitor-result").innerHTML=`<div class="section-block">
    <h3>${data.mode==="demo"?"演示快照 · 沿用已有数值":"监控刷新结果"} <button id="monitor-close" class="text-btn small">收起</button> ${data.mode==="real"?`<span class="hint">用量 ${esc(costHonestText(data))}</span>`:""}</h3>
    ${warningsHtml(data)}<div class="table-wrap"><table><thead><tr><th>ASIN</th><th class="num">售价</th><th class="num">价格变化</th>
    <th class="num">月销量</th><th class="num">销量变化</th><th class="num">评分</th><th class="num">评分变化</th><th class="num">节点排名最小 / 最大</th><th class="num">检查时间</th></tr></thead>
    <tbody>${(data.results||[]).map(r=>`<tr><td>${asinLink(r.asin,r.site||"US")} <span class="hint">${esc(r.site||"US")}</span></td>
      <td class="num">${money(r.price,r.site)}</td><td class="num">${delta(r.delta&&r.delta.price,true,r.site)}</td>
      <td class="num">${num(r.monthly_sales)}</td><td class="num">${delta(r.delta&&(r.delta.monthly_sales??r.delta.sales))}</td>
      <td class="num">${has(r.rating)?"★ "+esc(r.rating):"—"}</td><td class="num">${delta(r.delta&&r.delta.rating)}</td>
      <td class="num">${has(r.bsr_small)?"#"+num(r.bsr_small):"—"} / ${has(r.bsr_big)?"#"+num(r.bsr_big):"—"}</td>
      <td class="num">${esc(r.error||r.checked_at||"—")}</td></tr>`).join("")}</tbody></table></div></div>`;
  $("monitor-close").onclick=()=>$("monitor-result").replaceChildren();
  await loadCandidates();
}).catch(()=>{});
async function showSnapshots(asin,site){
  const data=await api("/api/candidates/snapshots?"+new URLSearchParams({asin,site}),{signal:abortable("snapshots")});
  const rows=data.snapshots||[];
  $("snapshot-box").innerHTML=`<div class="card"><div class="row-between wrap">
    <h2>监控记录 · ${esc(asin)} · ${esc(site)} · ${MODE==="real"?"真实":"演示"}</h2><button class="small" id="snap-close">关闭</button></div>
    ${rows.length?`<div class="table-wrap"><table><thead><tr><th>时间</th><th>售价</th><th>月销量</th>
      <th>评分</th><th>节点排名最小</th><th>节点排名最大</th></tr></thead><tbody>
      ${rows.map(s=>`<tr><td class="num">${esc(s.checked_at||s.created_at||"—")}</td>
        <td class="num">${money(s.price,s.site)}</td><td class="num">${num(s.monthly_sales)}</td>
        <td class="num">${has(s.rating)?"★ "+esc(s.rating):"—"}</td>
        <td class="num">${has(s.bsr_small)?"#"+num(s.bsr_small):"—"}</td>
        <td class="num">${has(s.bsr_big)?"#"+num(s.bsr_big):"—"}</td></tr>`).join("")}
      </tbody></table></div>`:'<p class="empty">还没有监控记录，批量刷新后会生成。</p>'}</div>`;
  $("snap-close").onclick=()=>$("snapshot-box").innerHTML="";
  $("snapshot-box").scrollIntoView({behavior:"smooth"});
}

/* ---------- 深度分析 ---------- */
/* 数据模块中文名：界面不出现英文工具名 */
const SECTION_NAMES={get_asin_variations:"变体结构",get_asin_bsr:"类目排名",get_asin_info_trends:"近期价格与优惠",get_asin_info:"商品信息",get_asin_traffic:"流量结构",
  get_asin_orders_last_30_days:"近30天订单",get_asin_order_trends:"订单趋势",
  get_asin_keywords:"关键词",get_parent_asin_ad_overview:"父体广告",
  get_asin_reviews:"评论",asin_info:"商品信息",traffic:"流量结构",keywords:"关键词",
  product_search:"Sorftime 商品搜索",category_tree:"本站点完整类目树",category_name_search:"Sorftime 类目搜索",category_trend:"Sorftime 类目趋势",
  category_products:"Sorftime 类目商品",product_detail:"商品详情",product_variations:"变体结构",
  product_trend:"历史趋势",product_content:"商品文案与五点",product_traffic_terms:"流量词",
  product_sp_ad_structure:"SP 广告结构",product_reviews:"商品评论",product_customers_say:"买家综合印象 (Customers Say)",
  potential_product:"Sorftime 隐赚选品",category_low_price_search:"Sorftime 低价类目检索",
  category_low_price_products:"Sorftime 低价类目商品",consumer_demand_market_search:"细分需求市场",
  consumer_demand_search:"消费者需求词",unmet_demand_search_from_name:"未满足需求搜索",
  unmet_demand_return_reasons:"退货原因分析",unmet_demand_review_insights:"评论洞察",
  patent_search_from_keyword:"关键词专利检索",patent_request:"专利详情查询",patent_search_from_image:"以图搜外观专利"};
const KEY_NAMES={ad_ratio:"广告流量占比",traffic_share:"流量份额",fbaFee:"FBA 费",referralFeeRatio:"佣金比例",ratings:"评分",stars:"星级",country:"站点",currency:"币种",streetDate:"上架日期",orders_last_30_days:"近 30 天订单",cost_credits:"额度用量",asin:"ASIN",title:"标题",brand:"品牌",price:"售价",current_price:"售价",
  rating:"评分",star:"评分",reviews:"评论数",review_count:"评论数",monthly_sales:"月销量",
  sales:"销量",orders:"订单量",order_count:"订单量",revenue:"销售额",monthly_revenue:"月销售额",
  category:"类目",category_path:"类目路径",bsr:"类目排名",rank:"排名",bsr_small:"小类排名",
  bsr_big:"大类排名",parent_asin:"父体 ASIN",variants:"变体数",variant_count:"变体数",
  listing_date:"上架日期",listing_days:"上架天数",organic_ratio:"自然流量占比",
  organic_traffic:"自然流量",ad_traffic:"广告流量",traffic:"流量",keyword:"关键词",
  search_volume:"搜索量",impressions:"曝光",clicks:"点击",conversion_rate:"转化率",cvr:"转化率",
  ctr:"点击率",acos:"广告花费占比",spend:"广告花费",fba_fee:"FBA 费",commission:"佣金",
  commission_pct:"佣金比例",dimensions:"尺寸",weight:"重量",coupon:"优惠券",list_price:"标价",
  fulfillment:"配送方式",seller_count:"卖家数",month:"月份",date:"日期",growth:"增长率",
  share:"占比",count:"数量",total:"合计",avg_price:"平均售价",new_ratio:"新品占比"};
Object.assign(KEY_NAMES,viewLabels);
const keyLabel=k=>Object.hasOwn(KEY_NAMES,k)?KEY_NAMES[k]:/^[\u3400-\u9fff]+$/.test(k)?k:"其他指标";
const kvHtml=rows=>rows.length?`<div class="kv">${rows.map(([k,v])=>
  `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>`
  :'<p class="hint">暂无可读指标。</p>';

let lastAsinData=null,askPrompt="",researchPrompt="",profitRevision=0;
async function copyPrompt(text){
  if(!text)return toast("暂无可复制的提示词");
  toast(await copyText(text)?"已复制提示词，发送到外部前请检查敏感信息":"复制失败，请检查剪贴板权限");
}
function syncAnalysisContext(){
  if(!lastAsinData)return;
  const same=$("a-asin").value.trim().toUpperCase()===lastAsinData.asin&&$("a-site").value===lastAsinData.site;
  for(const id of ["decision-header","asin-header","asin-tabs"])$(id).classList.toggle("hidden",!same);
}
$("a-asin").addEventListener("input",syncAnalysisContext);
$("a-site").addEventListener("change",syncAnalysisContext);
$("a-asin").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.isComposing)runAsin();});

$("btn-asin").onclick=()=>runAsin();
async function runAsin(){
  syncAnalysisContext();
  const asin=$("a-asin").value.trim().toUpperCase(),site=$("a-site").value;
  if(!/^[A-Z0-9]{10}$/.test(asin)) return toast("ASIN 应为 10 位字母数字");
  await busy($("btn-asin"),async()=>{
    const body={asin,site,force_refresh:$("a-force").checked};
    const src=$("a-source")?.value;
    if(src&&src!=="auto") body.source=src;
    const data=await paidCall("/api/asin",body);
    if(!data) return;
    if(asin!==$("a-asin").value.trim().toUpperCase()||site!==$("a-site").value)return toast("原商品分析已完成，可从查询历史查看");
    renderAsin(data);
    toast(billingText(data)||(data.cached?"已读取缓存，未扣费":Object.keys(data.errors||{}).length?"部分数据未取得，请核对缺口":data.reused_segments?.length?"已复用部分已查数据":"分析完成"));
  }).catch(()=>{});
}
/* 一屏决策头卡：后端给 decision/scorecard 才显示结论，否则 Hold 待核占位，不编造分数 */
function renderDecisionHeader(data){
  const box=$("decision-header"); if(!box) return;
  if(!data.decision&&!data.scorecard){
    const count=Object.keys(data.sections||{}).length;
    box.innerHTML=`<div class="review-line"><span class="tag warn">待核验</span>已保存 ${count} 个数据模块 · 请核对利润、供应商和合规证据后再立项</div>`;
    return;
  }
  const p=data.product||{}, d=data.decision||data.scorecard||{};
  const verdict=String(d.verdict||d.decision||"").toLowerCase();
  const badge={go:["go","Go 可推进"],fix:["fix","Fix 先修正"],hold:["","Hold 待核"],
    kill:["kill","Kill 不做"]}[verdict]||["","Hold 待核"];
  const dims=d.dimensions||d.scores||{};
  const dimRows=[["需求","demand"],["竞争","competition"],["新品","newness"],["利润","profit"],["合规","compliance"]]
    .map(([label,key])=>{ const v=dims[key]??dims[label];
      const n=has(v)&&isFinite(Number(v))?Math.max(0,Math.min(100,Number(v))):null;
      return `<div class="dim-row"><span>${label}</span>
        <span class="bar-track"><span class="bar-fill" style="width:${n??0}%"></span></span>
        <span class="num">${n===null?"—":Math.round(n)}</span></div>`; }).join("");
  const margin=d.margin_pct??d.contribution_margin_pct, funding=d.funding_peak??d.funding_peak_usd;
  const reds=d.redlines||d.blockers||[];
  box.innerHTML=`<div class="card decision-card">
    <div><span class="decision-badge ${badge[0]}">${badge[1]}</span>
      <p class="hint" style="margin:10px 0 0">${esc(data.asin||"")} · ${esc(data.site||"")} 站
      ${verdict?"":"· 决策评分后端未提供，先按核对数据人工判断"}</p></div>
    <div>${dimRows}</div>
    <div class="decision-core">
      <div class="stat"><small>到手价</small><strong>${esc(money(p.price,p.site))}</strong></div>
      <div class="stat"><small>贡献毛利率</small><strong>${has(margin)?esc(pct(margin,"auto")):"—"}</strong></div>
      <div class="stat"><small>资金峰值</small><strong>${has(funding)?esc(money(funding,data.site)):"—"}</strong></div>
      ${Array.isArray(reds)&&reds.length
        ? `<div class="redline bad">红线拦截：${reds.map(esc).join("；")}</div>`
        : `<div class="redline">合规 / 专利 / 认证尚未核验，见「合规门禁」与「立项核验」。</div>`}
    </div></div>`;
}
function renderAsin(data){
  data.product={...(data.product||{}),site:data.site};
  lastAsinData=data;askPrompt="";profitRevision++;syncAnalysisContext();
  $("checklist-list").replaceChildren();$("ask-q").value="";
  $("profit-currency").textContent=currency(data.site);
  $("profit-result").replaceChildren(); $("profit-extra").replaceChildren(); $("ask-result").replaceChildren();
  $("btn-ask-copy-prompt").classList.add("hidden");
  document.querySelector('[data-tab="report"]').click();
  renderDecisionHeader(data);
  const p=data.product||{}, site=data.site||$("a-site").value, img=safeImage(p.image);
  $("asin-header").innerHTML=`<div class="card product-header">
    ${img?`<img class="header-thumb" src="${esc(img)}" alt="">`:'<span class="header-thumb thumb-empty">无图</span>'}
    <div class="product-header-main">
      ${synthetic(data.asin)?`<span class="prod-title">${esc(p.title||data.asin)}</span>`:`<a class="prod-title" href="${amazonUrl(data.asin,site)}" target="_blank" rel="noopener noreferrer">${esc(p.title||data.asin)}</a>`}
      <div class="hint" style="margin-top:6px">${asinLink(data.asin,site)} · ${esc(p.brand||"—")}
        ${has(p.price)?" · "+money(p.price,p.site):""}${has(p.rating)?" · ★ "+esc(p.rating):""}
        ${has(p.reviews)?" · "+num(p.reviews)+" 条评论":""}</div></div>
    <div class="product-header-side">
      <span class="pill ${data.mode==="real"?"green":"amber"}">${esc(site)} 站 · ${esc(providerLabel(data))}</span>
      ${data.saved_at?`<span class="hint">本地快照 · ${esc(data.saved_at.slice(0,16))}</span>`:data.mode==="real"?`<span class="hint">用量 ${esc(costHonestText(data))}</span>`:""}
      <button id="btn-asin-add-cand">加入候选池</button>
    </div></div>`;
  $("btn-asin-add-cand").disabled=data.mode==="demo"&&(MODE==="real"||!synthetic(data.asin));
  if($("btn-asin-add-cand").disabled)$("btn-asin-add-cand").title="演示数据不得写入真实商品，请手动导入 ASIN";
  $("btn-asin-add-cand").onclick=e=>busy(e.currentTarget,async()=>{
    await post("/api/candidates",{asin:data.asin,site,title:p.title,brand:p.brand,
      price:p.price,rating:p.rating,reviews:p.reviews,monthly_sales:p.monthly_sales,category:p.category,source:data.mode==="demo"?"演示数据":"深度分析"});
    trackMetric({event_type:"round",page:"asin",site,credits_cost:0,points_cost:0,clicks:Math.max(1,metricRoundClicks),elapsed_ms:metricRoundStart?Math.max(0,Date.now()-metricRoundStart):0,candidate_count:1});
    toast("已加入候选池："+data.asin); refreshCandCount(); }).catch(()=>{});
  $("asin-tabs").classList.remove("hidden");
  renderReport(data); renderEvidence(data); prefillProfit(data);
  loadChecklist(data.asin).catch(onError);
}
document.querySelectorAll(".tab").forEach(btn=>btn.onclick=()=>{
  document.querySelectorAll(".tab").forEach(b=>b.classList.toggle("active",b===btn));
  document.querySelectorAll(".tab-page").forEach(s=>
    s.classList.toggle("hidden",s.id!=="tab-"+btn.dataset.tab));
});
function sectionEntries(data){
  return Object.entries(data.sections||{}).map(([k,v],i)=>
    [SECTION_NAMES[k]||("数据模块 "+(i+1)), v]);
}
function renderReport(data){
  const p=data.product||{}, entries=sectionEntries(data);
  const errors=Object.values(data.errors||{});
  const summary=[["ASIN",data.asin],["站点 / 币种",data.site+" / "+currency(data.site)],["采集时间",data.created_at||data.saved_at||"—"],["售价",money(p.price,data.site)],["评分",has(p.rating)?"★ "+p.rating:"—"],
    ["评论数",num(p.reviews)],["品牌",fmt(p.brand)],
    ["数据完整度",entries.length+" 个模块"+(errors.length?"，"+errors.length+" 个未取到":"")]];
  $("tab-report").innerHTML=`
    <div class="row-between wrap"><h2>综合报告
      <span class="tag ${data.mode==="real"?"real":""}">${esc(providerLabel(data))}</span></h2>
      <div class="toolbar"><button class="small" id="btn-report-prompt">复制 AI 解读提示词</button>
      <button class="small" id="btn-report-export">导出 HTML</button></div></div>
    <p class="hint">本地版生成简报 + AI 提示词。以下指标直接来自已查询数据，缺数据处明确标注，不做推测。
      ${data.saved_at?"已读取本地快照，本次未扣费。":data.mode==="real"?"用量 "+esc(costHonestText(data))+"。":""}
      ${data.reused_segments?.length?"已复用此前查过的数据，未重复扣费。":""}</p>
    ${warningsHtml(data)}${unavailableToolsHtml(data)}<div class="section-block"><h3>执行摘要</h3>${kvHtml(summary)}</div>
    ${productViews(data)}
    <div class="section-block"><h3>风险与缺口</h3>
      ${errors.length?errors.map(e=>`<p class="error">${esc(e)}</p>`).join(""):""}
      <p class="hint">差评痛点需在 VOC 页导入或粘贴评论；合规、专利、供应商报价与样品仍需人工核验，见「立项核验」。</p></div>
    <div class="section-block"><h3>下一步行动</h3>
      <p>到「利润测算」核完整成本，到「立项核验」生成清单逐项落实，再决定是否立项。</p></div>`;
  $("btn-report-prompt").onclick=e=>busy(e.currentTarget,async()=>{
    if(data.saved_at&&!data.evidence_id)return toast("旧快照缺少证据编号，请先重新分析，避免错用新证据");
    const r=await post("/api/research",{asin:data.asin,site:data.site,mode:data.mode,evidence_id:data.evidence_id,question:"请给出综合报告结论、依据、风险与下一步。"});
    if(data===lastAsinData)await copyPrompt(r.prompt);
  }).catch(()=>{});
  $("btn-report-export").onclick=()=>{
    const clone=$("tab-report").cloneNode(true);
    clone.querySelectorAll("button").forEach(b=>b.remove());
    const head=$("decision-header")?$("decision-header").innerHTML:"";
    const css="body{font:15px/1.6 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;color:#111827;max-width:960px;margin:32px auto;padding:0 24px}"+
      "h2{font-size:22px}h3{font-size:16px;margin:22px 0 8px}.hint{color:#6b7280;font-size:13px}"+
      ".section-block{border-top:1px solid #e5e7eb;padding:14px 0}"+
      ".kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:6px 28px}"+
      ".kv div{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid #e5e7eb;padding:6px 0}"+
      ".kv span{color:#4b5563}.kv b{text-align:right;font-variant-numeric:tabular-nums}"+
      ".tag{border:1px solid #e5e7eb;border-radius:999px;padding:1px 9px;font-size:12px;color:#4b5563}"+
      ".card{border:1px solid #e5e7eb;border-radius:12px;padding:18px 20px;margin-bottom:14px}"+
      ".decision-card{display:grid;grid-template-columns:1.2fr 1.4fr 1fr;gap:20px}"+
      ".decision-badge{display:inline-flex;border-radius:999px;padding:4px 14px;font-weight:700;background:#fffbeb;color:#b45309}"+
      ".dim-row{display:grid;grid-template-columns:64px 1fr 44px;gap:10px;align-items:center;font-size:13px;padding:3px 0}"+
      ".bar-track{height:10px;background:#eef0f3;border-radius:999px;overflow:hidden;display:block}"+
      ".bar-fill{height:100%;background:#0066cc;display:block}.num{text-align:right;font-variant-numeric:tabular-nums}"+
      ".stat small{color:#6b7280;display:block}.stat strong{font-size:19px}"+
      ".redline{border:1px solid rgba(180,83,9,.35);background:#fffbeb;border-radius:8px;padding:9px 12px;font-size:13px}"+
      ".error{color:#b91c1c}@media print{body{margin:0;max-width:none}.card,.section-block{break-inside:avoid}}";
    const html="<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"+
      "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>"+
      esc(data.asin)+" 综合报告</title><style>"+css+exportStyle()+"</style></head><body>"+
      "<h1>"+esc(data.site)+" · "+esc(data.asin)+"</h1>"+head+clone.innerHTML+"</body></html>";
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([html],{type:"text/html"}));
    a.download=data.site+"-"+data.asin+"-report.html";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000); };
}
function renderEvidence(data){
  const entries=sectionEntries(data), errors=Object.values(data.errors||{});
  $("tab-evidence").innerHTML=`<h2>核对数据</h2>
    <p class="hint">每个数据模块的可读指标，可与亚马逊前台逐项核对。</p>
    ${unavailableToolsHtml(data)}
    ${productViews(data)}
    ${errors.length?`<div class="section-block"><h3>未取到的数据</h3>
      ${errors.map(e=>`<p class="error">${esc(e)}</p>`).join("")}
      <div class="actions"><button id="btn-retry-asin">重新查询（先确认扣费）</button></div></div>`:""}`;
  const retry=$("btn-retry-asin");
  if(retry) retry.onclick=()=>{ $("a-force").checked=false; runAsin(); };
}
$("btn-ask").onclick=e=>{ if(!lastAsinData) return toast("先生成分析");
  busy(e.currentTarget,async()=>{
    const active=lastAsinData,question=$("ask-q").value.trim();
    if(active.saved_at&&!active.evidence_id)return toast("此旧快照未关联唯一证据，请先重新分析");
    const data=await post("/api/research",{asin:active.asin,site:active.site,mode:active.mode,
      evidence_id:active.evidence_id,question});
    if(active!==lastAsinData||question!==$("ask-q").value.trim())return;
    askPrompt=data.prompt||"";
    $("btn-ask-copy-prompt").classList.toggle("hidden",!askPrompt);
    $("ask-result").innerHTML=`<div class="section-block">
      <p class="hint">本地版生成简报 + AI 提示词</p>
      ${data.answer?`<pre class="answer">${esc(data.answer)}</pre>`:""}
      ${data.brief?`<h3>研究简报</h3><pre class="answer">${esc(data.brief)}</pre>`:""}
      ${data.citations&&data.citations.length?`<p class="hint">引用数据：${data.citations.map(c=>esc(SECTION_NAMES[c]||"数据模块")).join("、")}</p>`:""}
      </div>`;
  }).catch(()=>{}); };
$("btn-ask-copy-prompt").onclick=()=>copyPrompt(askPrompt);
$("ask-q").oninput=()=>{askPrompt="";$("btn-ask-copy-prompt").classList.add("hidden");$("ask-result").replaceChildren();};

/* 利润：正算 + 反推 */
let profitMode="forward";
function profitScope(){
  profitRevision++;$("profit-result").replaceChildren();$("profit-extra").replaceChildren();
  const skip=profitMode==="reverse"&&!$("p-include-extras").checked;
  for(const id of ["p-returns","p-ads"])$(id).disabled=skip;
  $("profit-scope").textContent=(skip?"本次不扣广告与退货损失，仅作粗筛。":"按单件计入退货损失与广告费。")+"统一使用 "+currency(lastAsinData?.site)+"，不自动换汇或核算税率。无费用填 0。";
}
$("tab-profit").addEventListener("input",profitScope);
$("profit-mode").querySelectorAll("button").forEach(b=>b.onclick=()=>{
  profitMode=b.dataset.mode;
  $("profit-mode").querySelectorAll("button").forEach(x=>x.classList.toggle("active",x===b));
  document.querySelectorAll("[data-profit]").forEach(el=>
    el.classList.toggle("hidden",el.dataset.profit!==profitMode));
  profitScope();
});
function prefillProfit(data){
  const p=data.product||{}, notes=[];
  const info=data.sections?.get_asin_info?.data?.entities?.find?.(x=>x?.asin===data.asin)||{};
  $("p-include-extras").checked=true;
  profitScope();
  for(const el of document.querySelectorAll('#tab-profit input[type="number"]')){
    el.value="";
    el.placeholder=el.defaultValue?"如 "+el.defaultValue:"必填";
  }
  $("p-target-margin").value="30"; $("p-cvr").value="10";
  if(validNumber(p.price)){ $("p-price").value=p.price; notes.push("售价"); }
  const fba=p.fba_fee??info.fbaFee;
  if(validNumber(fba)){ $("p-fba").value=fba;notes.push("FBA（仓储另核）"); }
  const comm=validNumber(p.commission_pct)?p.commission_pct:validNumber(info.referralFeeRatio)?
    (info.referralFeeRatio<=1?Number((info.referralFeeRatio*100).toFixed(4)):info.referralFeeRatio):null;
  if(validNumber(comm)){ $("p-commission").value=comm;notes.push("佣金"); }
  $("profit-prefill-note").textContent=notes.length
    ? "已从分析数据预填："+notes.join("、")+"；其余成本请手动补。"
    : "分析数据里没有售价 / FBA / 佣金，请手动填写。";
}
$("btn-profit").onclick=e=>busy(e.currentTarget,async()=>{
  const v=id=>$(id).value;
  for(const el of document.querySelectorAll('#tab-profit input[type="number"]')){
    if(!el.offsetWidth) continue;
    if(profitMode==="reverse"&&!$("p-include-extras").checked&&["p-returns","p-ads"].includes(el.id)) continue;
    if(!validNumber(el.value)||Number(el.value)<0||el.id==="p-price"&&Number(el.value)<=0||
      (["p-commission","p-target-margin","p-cvr"].includes(el.id)&&Number(el.value)>100)){
      el.focus(); return toast("请补齐可见成本，免费项填 0，比例为 0–100%");
    }
  }
  const base={price:v("p-price"),packaging:v("p-packaging"),freight:v("p-freight"),
    commission_pct:v("p-commission"),fba:v("p-fba"),returns:v("p-returns"),ads:v("p-ads")};
  const body=profitMode==="forward"
    ? {...base,purchase:v("p-purchase"),cvr_pct:v("p-cvr")}
    : {...base,target_margin_pct:v("p-target-margin"),include_extras:$("p-include-extras").checked};
  const revision=profitRevision,site=lastAsinData?.site;
  const r=await post("/api/profit",body);
  if(revision!==profitRevision)return;
  const amount=v=>money(v,site);
  const stat=(k,val)=>`<div class="stat"><small>${k}</small><strong>${esc(val)}</strong></div>`;
  if(profitMode==="forward"){
    $("profit-result").innerHTML=
      stat("单件贡献（扣广告后）",amount(r.contribution))+
      stat("贡献率",has(r.margin_pct)?Number(r.margin_pct).toFixed(1)+"%":"—")+
      stat("广告前贡献",amount(r.contribution_before_ads))+
      stat("保本 ACOS",has(r.break_even_acos_pct)?Number(r.break_even_acos_pct).toFixed(1)+"%":"—")+
      stat("保本 CPC",amount(r.break_even_cpc))+
      stat("佣金 / 固定成本",amount(r.commission)+" / "+amount(r.fixed_cost));
    $("profit-extra").innerHTML=r.contribution_before_ads<=0?'<p class="redline bad">广告前已无正贡献，不存在正的保本广告出价。</p>':"";
  }else{
    $("profit-result").innerHTML=
      stat("采购、包装与头程合计上限",amount(r.cost_cap))+
      stat("采购价上限",amount(r.purchase_cap))+
      stat("目标单件利润",amount(r.target_profit))+
      stat("佣金",amount(r.commission));
    const sens=r.sensitivity||[];
    $("profit-extra").innerHTML=sens.length?`${r.feasible===false?'<p class="redline bad">采购上限为负，当前假设下无法达到目标毛利率。</p>':""}<div class="section-block"><h3>不同目标率下的采购价上限</h3>
      <div class="kv">${sens.map(s=>`<div><span>毛利率 ${esc(s.margin_pct)}%</span>
        <b>${esc(amount(s.purchase_cap))}</b></div>`).join("")}</div></div>`:"";
  }
}).catch(()=>{});

/* 立项核验 */
async function loadChecklist(asin){
  const site=lastAsinData?.site||"US";
  const data=await api("/api/checklist?"+new URLSearchParams({asin,site}),{signal:abortable("checklist")});
  if(lastAsinData?.asin!==asin||lastAsinData?.site!==site)return;
  drawChecklist(data.checklist||[]);
}
function drawChecklist(rows){
  $("checklist-list").innerHTML=rows.length?`<div class="table-wrap"><table>
    <thead><tr><th>核验项</th><th>状态</th><th>负责人</th><th>备注</th><th>操作</th></tr></thead>
    <tbody>${rows.map(r=>`<tr data-check="${r.id}"><td>${esc(r.item)}</td>
    <td><select data-cf="status">${["待办","进行中","已完成","不通过"].map(s=>
      `<option ${s===r.status?"selected":""}>${s}</option>`).join("")}</select></td>
    <td><input data-cf="owner" value="${esc(r.owner||"")}"></td>
    <td><input data-cf="note" value="${esc(r.note||"")}"></td>
    <td><button class="small danger" data-check-del="${r.id}">删除</button></td></tr>`).join("")}
    </tbody></table></div>`:'<p class="empty">暂无清单，点上方按钮生成。</p>';
}
/* 事件委托：立项核验 */
$("checklist-list").addEventListener("change",async e=>{
  const el=e.target.closest("[data-cf]"); if(!el) return;
  const tr=el.closest("tr[data-check]"), id=Number(tr.dataset.check);
  el.disabled=true;
  try{await put("/api/checklist",{id,[el.dataset.cf]:el.value});toast("已保存");}
  catch(err){toast(err.message);if(lastAsinData)await loadChecklist(lastAsinData.asin).catch(onError);}
  finally{el.disabled=false;}
});
$("checklist-list").addEventListener("click",async e=>{
  const b=e.target.closest("[data-check-del]"); if(!b) return;
  if(!await confirmDialog({title:"删除这条核验项？",okText:"删除",danger:true})) return;
  await del("/api/checklist?id="+b.dataset.checkDel).catch(err=>toast(err.message));
  if(lastAsinData) loadChecklist(lastAsinData.asin).catch(onError);
});
$("btn-checklist-gen").onclick=e=>{ if(!lastAsinData) return toast("先生成分析");
  busy(e.currentTarget,async()=>{
    const active=lastAsinData;
    const data=await post("/api/checklist",{asin:active.asin,site:active.site});
    if(active!==lastAsinData)return;
    drawChecklist(data.checklist||[]);toast(data.existing?"已保留原有清单和进度":"核验清单已生成");
  }).catch(()=>{}); };

/* ---------- 证据研究 ---------- */
$("btn-research").onclick=e=>busy(e.currentTarget,async()=>{
  const asin=$("r-asin").value.trim().toUpperCase();
  if(!/^[A-Z0-9]{10}$/.test(asin))return toast("请输入已分析的 10 位 ASIN");
  const site=$("r-site").value,question=$("r-q").value.trim();
  const data=await post("/api/research",{asin,site,question});
  if(asin===$("r-asin").value.trim().toUpperCase()&&site===$("r-site").value&&question===$("r-q").value.trim())renderResearch(data);
}).catch(()=>{});
function renderResearch(data){
  researchPrompt=data.prompt||"";
  $("btn-copy-prompt").classList.toggle("hidden",!researchPrompt);
  $("research-result").innerHTML=`<div class="section-block">
    <p class="hint">本地版生成简报 + AI 提示词${data.mode==="demo"?" · 演示数据":""}</p>
    ${data.answer?`<h3>回答</h3><pre class="answer">${esc(data.answer)}</pre>`:""}
    ${data.brief?`<h3>研究简报</h3><pre class="answer">${esc(data.brief)}</pre>`:""}
    ${data.citations&&data.citations.length?`<p class="hint">引用数据：${data.citations.map(c=>esc(SECTION_NAMES[c]||"数据模块")).join("、")}</p>`:""}
    ${!data.answer&&!data.brief?'<p class="empty">暂无简报，先到「深度分析」查这个 ASIN。</p>':""}
    </div>`;
}
for(const id of ["r-q","r-asin","r-site"])$(id).oninput=()=>{
  researchPrompt="";$("btn-copy-prompt").classList.add("hidden");$("research-result").replaceChildren();
};
$("btn-copy-prompt").onclick=()=>copyPrompt(researchPrompt);

/* ---------- 1688 货源 ---------- */
let sourcingRows=[], sourcingEditId=null,sourcingStamp=null;
async function loadSourcing(){
  const data=await api("/api/sourcing",{signal:abortable("sourcing")}); sourcingRows=data.sourcing||[];
  $("sourcing-list").innerHTML=sourcingRows.length?`<div class="table-wrap"><table>
    <thead><tr><th>ASIN</th><th>供应商</th><th>链接</th><th>MOQ</th><th>单价</th><th>交期</th>
    <th>样品</th><th>备注</th><th>操作</th></tr></thead><tbody>
    ${sourcingRows.map(r=>{ const link=safeUrl(r.product_link); return `<tr>
      <td>${esc(r.site||"US")} · ${r.asin?asinLink(r.asin,r.site||"US"):"—"}</td><td>${esc(r.supplier||"—")}</td>
      <td>${link?`<a href="${esc(link)}" target="_blank" rel="noopener">打开</a>`:"—"}</td>
      <td>${esc(r.moq||"—")}</td><td>${esc(r.unit_price||"—")}</td><td>${esc(r.lead_time||"—")}</td>
      <td><select data-sample="${r.id}">${["未打样","已下单样品","样品在途","已验样","样品不合格"]
        .map(s=>`<option ${s===r.sample_status?"selected":""}>${s}</option>`).join("")}</select></td>
      <td>${esc(r.note||"—")}</td>
      <td><div class="ops"><button class="small" data-src-edit="${r.id}">编辑</button>
        <button class="small danger" data-src-del="${r.id}">删除</button></div></td></tr>`; }).join("")}
    </tbody></table></div>`:'<p class="empty">暂无货源记录。</p>';
}
/* 事件委托：1688 货源 */
$("sourcing-list").addEventListener("change",async e=>{
  const sel=e.target.closest("[data-sample]"); if(!sel) return;
  const row=sourcingRows.find(r=>r.id===Number(sel.dataset.sample))||{};
  sel.disabled=true;
  try{
    const updated=await put("/api/sourcing",{id:row.id,sample_status:sel.value,expected_updated_at:row.updated_at});
    row.sample_status=sel.value;row.updated_at=updated.updated_at;
    if(row.id===sourcingEditId){$("src-sample").value=sel.value;sourcingStamp=row.updated_at;}
    toast("已保存");
  }catch(err){sel.value=row.sample_status;toast(err.message);}
  finally{sel.disabled=false;}
});
$("sourcing-list").addEventListener("click",async e=>{
  const ed=e.target.closest("[data-src-edit]"), delBtn=e.target.closest("[data-src-del]");
  if(ed){ const r=sourcingRows.find(x=>x.id===Number(ed.dataset.srcEdit)); if(!r) return;
    sourcingEditId=r.id;sourcingStamp=r.updated_at;$("src-site").value=r.site||"US";
    $("src-asin").value=r.asin||""; $("src-supplier").value=r.supplier||"";
    $("src-link").value=r.product_link||""; $("src-moq").value=r.moq||"";
    $("src-price").value=r.unit_price||""; $("src-lead").value=r.lead_time||"";
    $("src-sample").value=r.sample_status||"未打样"; $("src-note").value=r.note||"";
    $("btn-src-add").textContent="保存修改"; $("btn-src-cancel").classList.remove("hidden"); return; }
  if(delBtn){ if(!await confirmDialog({title:"删除这条货源记录？",okText:"删除",danger:true})) return;
    try{await del("/api/sourcing?id="+delBtn.dataset.srcDel);}
    catch(err){return toast(err.message);}
    if(sourcingEditId===Number(delBtn.dataset.srcDel))resetSourcingForm();
    loadSourcing().catch(()=>{}); }
});
function resetSourcingForm(){
  sourcingEditId=null;sourcingStamp=null;$("src-sample").value="未打样";$("src-site").value="US";
  ["src-asin","src-supplier","src-link","src-moq","src-price","src-lead","src-note"]
    .forEach(id=>$(id).value="");
  $("btn-src-add").textContent="添加记录"; $("btn-src-cancel").classList.add("hidden");
}
$("btn-src-cancel").onclick=resetSourcingForm;
$("btn-src-add").onclick=e=>busy(e.currentTarget,async()=>{
  const body={site:$("src-site").value,asin:$("src-asin").value.trim().toUpperCase(),supplier:$("src-supplier").value.trim(),
    product_link:$("src-link").value.trim(),moq:$("src-moq").value.trim(),
    unit_price:$("src-price").value.trim(),lead_time:$("src-lead").value.trim(),
    sample_status:$("src-sample").value,note:$("src-note").value.trim()};
  if(sourcingEditId)await put("/api/sourcing",{...body,id:sourcingEditId,expected_updated_at:sourcingStamp});
  else await post("/api/sourcing",body);
  resetSourcingForm(); $("src-msg").textContent="已保存。"; await loadSourcing();
}).catch(()=>{});

/* ---------- 类目趋势 ---------- */
let trendCategory=null;
function renderTrendChosen(){
  $("trend-result").replaceChildren();
  $("trend-chosen-cat").innerHTML=trendCategory
    ? `<span class="chosen-cat">${esc(trendCategory.name)}<button id="trend-cat-clear" title="清除类目">×</button></span>` : "";
  const c=$("trend-cat-clear");
  if(c) c.onclick=()=>{ trendCategory=null; renderTrendChosen(); };
}
$("btn-trend-cat-search").onclick=e=>busy(e.currentTarget,()=>
  searchCategories($("t-site").value,$("t-cat-q").value.trim(),$("trend-cat-options"),
    o=>{ trendCategory=o; renderTrendChosen(); toast("已选类目："+o.name); },$("t-source")?.value||"auto")).catch(()=>{});
$("btn-trend").onclick=e=>busy(e.currentTarget,async()=>{
  if(!trendCategory) return toast("先搜类目并点选一个");
  const selected=trendCategory;
  const body={site:$("t-site").value,category_origin:trendCategory.origin,category_id:trendCategory.id,category_name:trendCategory.name};
  const src=$("t-source")?.value;
  if(src&&src!=="auto") body.source=src;
  const data=await paidCall("/api/category-trend",body);
  if(!data||selected!==trendCategory)return;
  renderTrend(data);
}).catch(()=>{});
function renderTrend(data){
  const brands=data.brands||[], bands=data.price_bands||[],cr=data.concentration?.cr3;
  const cr3=!cr||!has(cr.lower)?"—":has(cr.point)?pctRatio(cr.point):pctRatio(cr.lower)+" 至 "+pctRatio(cr.upper);
  const maxBand=Math.max(1,...bands.map(b=>Number(b.count)||0));
  $("trend-result").innerHTML=`
    <p class="hint">${esc(data.category_name)} · ${esc(data.site)} 站 · ${data.mode==="demo"?"演示数据":data.saved_at?"历史快照":(data.provider==="sorftime"?"Sorftime 最新 Top100 样本":"西柚样本")}${has(data.actual_cost)&&!data.saved_at?" · 用量 "+esc(data.actual_cost)+" "+billingUnit(data):""}。销量有效 ${num(data.coverage?.sales)} 件，价格有效 ${num(data.coverage?.price)} 件，环比有效 ${num(data.coverage?.momentum)} 件。</p>
    ${warningsHtml(data)}${unavailableToolsHtml(data)}<div class="stats">
      <div class="stat"><small>前三品牌销量占比 CR3</small><strong>${esc(cr3)}</strong></div>
      <div class="stat"><small>样本商品数</small><strong>${esc(num(data.sample_count))}</strong></div>
      <div class="stat"><small>平均售价</small><strong>${esc(money(data.avg_price,data.site))}</strong></div>
      <div class="stat"><small>样本总月销量</small><strong>${esc(num(data.total_sales))}</strong></div>
      <div class="stat"><small>新品占比</small><strong>${esc(pct(data.new_ratio))}</strong></div>
      <div class="stat"><small>趋势动量</small><strong>${esc(pctPercent(data.momentum))}</strong></div>
    </div>
    <div class="card"><h2>品牌集中度</h2>
      ${brands.length?`<div class="table-wrap"><table><thead><tr><th>品牌</th><th>商品数</th>
        <th>份额</th><th>月销量</th></tr></thead><tbody>
        ${brands.map(b=>`<tr><td>${esc(b.brand||"—")}</td><td class="num">${num(b.count)}</td>
          <td class="num">${pct(b.share)}</td><td class="num">${num(b.sales)}</td></tr>`).join("")}
        </tbody></table></div>`:'<p class="empty">暂无品牌数据。</p>'}
    </div>
    <div class="card"><h2>价格带分布</h2>
      ${bands.length?`<div class="bars">${bands.map(b=>`<div class="bar-row">
        <span>${esc(b.label||"—")}</span>
        <span class="bar-track"><span class="bar-fill" style="display:block;width:${Math.round((Number(b.count)||0)/maxBand*100)}%"></span></span>
        <span class="num">${num(b.count)} 个</span></div>`).join("")}</div>`
        :'<p class="empty">暂无价格带数据。</p>'}
      ${data.note?`<p class="hint" style="margin-top:14px">${esc(data.note)}</p>`:""}
    </div>`;
}

/* ---------- Skill 工作台 ---------- */
let skillRows=[],skillEditId=null,skillStamp=null,skillType="全部";
const skillKinds=new Map([
  ["盲选预设",["sliders","应用到盲选","blue"]],
  ["本地筛选",["list","筛选已有结果","teal"]],
  ["利润规则",["calc","利润试算","violet"]],
  ["报告模板",["jobs","复制模板","gold"]],
  ["提示词",["copy","复制提示词","indigo"]],
  ["规则",["shield","复制清单","slate"]]
]);
let savedSkills=new Set();
try{
  const ids=JSON.parse(preference.get("skillPins")||"[]");
  if(Array.isArray(ids))savedSkills=new Set(ids.filter(Number.isInteger));
}catch(_){}
const skillName=s=>s.name.replace(/^盲选预设\s*·\s*/,"");
function validateBlind(content){
  const p=parsePreset(content);
  const numbers=["price_min","price_max","sales_min","sales_max","rating_min","listing_days_max","reviews_max","size_max_cm","size_max_kg","limit"];
  if(p.barriers!==undefined)p.barriers=barrierView.validate(p.barriers);
  const allowed=[...numbers,"barriers","keyword","category_name","category_id","category_origin","site","traffic","fulfillment","pushdown_exclude_terms","size_tier","exclude_asins","exclude_brands","source"];
  if(!p||Array.isArray(p)||!allowed.some(key=>has(p[key])))throw new Error("没有识别到盲选条件，可使用「读取当前盲选条件」生成预设。");
  if(/^\s*[\[{]/.test(content)){
    try{JSON.parse(content);}catch(_){throw new Error("请检查 JSON 的引号、逗号与括号。");}
  }
  for(const key of numbers){
    if(has(p[key])&&(!["number","string"].includes(typeof p[key])||!String(p[key]).trim()||!validNumber(p[key])||Number(p[key])<0))throw new Error("条件必须填写非负数字 · "+key);
  }
  for(const k of ["price","sales"]){
    if(has(p[k+"_min"])&&has(p[k+"_max"])&&Number(p[k+"_min"])>Number(p[k+"_max"]))throw new Error("最低值不能大于最高值。");
  }
  if(has(p.limit)&&(!Number.isInteger(Number(p.limit))||p.limit<1||p.limit>100))throw new Error("返回数量应为 1–100 的整数。");
  if(["sales_min","sales_max","listing_days_max","reviews_max"].some(k=>has(p[k])&&!Number.isInteger(Number(p[k]))))throw new Error("销量、评论上限与上架天数应为非负整数。");
  if(p.rating_min>5)throw new Error("星级应在 0–5 之间。");
  if(p.site)p.site=String(p.site).toUpperCase();
  for(const [key,id] of [["site","f-site"],["size_tier","f-size-tier"],["traffic","f-traffic"],["fulfillment","f-fulfillment"]]){
    if(has(p[key])&&![...$(id).options].some(o=>o.value===String(p[key])))throw new Error("站点、配送、流量或尺寸选项无效 · "+key);
  }
  if(p.size_tier==="custom"&&!(Number(p.size_max_cm)>0))throw new Error("自定义尺寸需要填写最长边上限。");
  return p;
}
function decodeLocal(content){
  let spec;
  try{spec=JSON.parse(content);}catch(_){throw new Error("本地筛选需要有效的 JSON，可读取当前条件或填入示例。");}
  if(!spec?.ranges||Array.isArray(spec.ranges)||typeof spec.ranges!=="object"||!Object.keys(spec.ranges).length)
    throw new Error("请在 ranges 中填写至少一项指标范围。");
  const rules=Object.entries(spec.ranges).map(([key,bounds])=>{
    const col=localColumns.find(c=>c[0]===key);
    if(!col)throw new Error("不支持的本地指标 · "+key);
    const [,label,ceiling]=col;
    const invalid=()=>{throw new Error(label+" 范围无效，请检查 min 和 max。");};
    if(!bounds||typeof bounds!=="object"||Object.keys(bounds).some(x=>!["min","max"].includes(x)))invalid();
    const values=["min","max"].map(side=>{
      const v=bounds[side];
      if(!has(v))return null;
      if(!["string","number"].includes(typeof v)||!String(v).trim()||!validNumber(v)||Number(v)<0||ceiling&&Number(v)>ceiling)invalid();
      return Number(v);
    });
    const [min,max]=values;
    if((min===null&&max===null)||(min!==null&&max!==null&&min>max))invalid();
    return {key,label,min,max};
  });
  return {note:String(spec.note||""),rules};
}
function rangeLabel(name,min,max){
  if(!has(min)&&!has(max))return "";
  return name+(has(min)&&has(max)?` ${num(min)}–${num(max)}`:has(min)?` ≥ ${num(min)}`:` ≤ ${num(max)}`);
}
function skillDetails(s){
  const content=s.content||"";
  if(s.kind==="盲选预设"){
    const p=validateBlind(content);
    const filters=[p.site||"US",p.keyword,p.category_name,rangeLabel("售价 "+currencySymbol(p.site),p.price_min,p.price_max),
      rangeLabel("月销",p.sales_min,p.sales_max),rangeLabel("星级",p.rating_min,null),
      rangeLabel("天数",null,p.listing_days_max),rangeLabel("评论",null,p.reviews_max),p.fulfillment||"",
      p.traffic==="organic"?"自然流量为主":p.traffic==="ads"?"广告流量为主":"",
      p.size_tier?`最长边 ≤ ${p.size_tier==="custom"?p.size_max_cm:p.size_tier} cm`:"",
      has(p.size_max_kg)?`重量 ≤ ${p.size_max_kg} kg`:"",p.exclude_brands?"已排除品牌":"",p.exclude_asins?"已排除 ASIN":"",
      ...(p.barriers?barrierView.describe(p.barriers).map(s=>"排除 "+s):[]),
      p.barriers?.strict?"隐藏待核实":""].filter(Boolean);
    const note=p.note||(!content.trim().startsWith("{")?"复核上新时间、流量与评价门槛。文字中的额外淘汰条件需手动检查。":"应用后可调整筛选参数，手动搜索才发起查询。");
    return {note,filters,body:content,help:`只填入筛选条件，最多返回 ${p.limit||20} 件。${p.size_tier?"包含尺寸补查，请核对确认窗中的预计用量。":"真实付费查询需要另行确认。"}`};
  }
  if(s.kind==="本地筛选"){
    const {rules,note}=decodeLocal(content);
    return {note:note||"只筛选已加载的数据。",filters:rules.map(r=>rangeLabel(r.label,r.min,r.max)),body:content,
      help:"只在已加载的结果上筛选。将替换现有本地筛选并取消勾选。缺少对应数据的商品将跳过。"};
  }
  return {note:content.split("\n")[0],body:content,filters:[],help:s.kind==="利润规则"?"试算基于你填写的数值，本页规则供核对。":"复制后补充所需资料，工作台不会自动运行提示词。"};
}
function skillCard(s){
  const [glyph,action,tone]=skillKinds.get(s.kind)||skillKinds.get("规则");
  const title=skillName(s),saved=savedSkills.has(s.id);
  let info;
  try{info=skillDetails(s);}catch(err){info={note:err.message,filters:[],invalid:true};}
  const chips=info.filters.slice(0,4).map((v,i)=>`<span${i===3?' class="sk-fourth"':""}>${esc(v)}</span>`).join("");
  const more=info.filters.length-4;
  return `<article class="sk-item sk-${tone}" data-skill="${s.id}">
    <div class="sk-card-top"><span class="sk-symbol">${icon(glyph)}</span><span class="sk-kind">${esc(s.kind)}</span>
      <button class="icon-btn sk-pin" type="button" data-pin="${s.id}" aria-pressed="${saved}" aria-label="${saved?"取消收藏":"收藏"} ${esc(title)}" title="${saved?"取消收藏":"收藏"}">${icon("bookmark")}</button>
    </div>
    <h3><button class="sk-title" data-view-skill="${s.id}" title="${esc(title)}">${esc(title)}</button></h3>
    <p class="sk-summary${info.invalid?" error":""}">${esc(info.note||"尚未添加使用说明")}</p>
    ${chips?`<div class="sk-chips sk-card-chips">${chips}
      ${more>0?`<span class="sk-more-wide" title="${esc(info.filters.slice(4).join(" · "))}">+${more}</span>`:""}
      ${more>=0?`<span class="sk-more" title="${esc(info.filters.slice(3).join(" · "))}">+${more+1}</span>`:""}</div>`:""}
    <div class="sk-foot">
      <button class="text-btn small sk-apply" data-skill-apply="${s.id}" ${info.invalid?"disabled":""}>${action.startsWith("复制")?icon("copy"):""}${action}${action.startsWith("复制")?"":icon("next")}</button>
      <button class="ghost small" data-view-skill="${s.id}">详情</button>
      <button class="ghost small" data-skill-edit="${s.id}">编辑</button>
    </div></article>`;
}
function renderSkills(){
  const q=$("skill-search").value.trim().toLowerCase();
  const filtered=skillRows.filter(s=>!q||[s.name,s.kind,s.content].join(" ").toLowerCase().includes(q));
  const accepts=(s,kind)=>kind==="全部"||(kind==="收藏"?savedSkills.has(s.id):s.kind===kind);
  const types=[...new Set(["全部","收藏",...skillKinds.keys(),...skillRows.map(s=>s.kind)])];
  $("sk-kinds").innerHTML=types.map(kind=>{
    const n=filtered.filter(s=>accepts(s,kind)).length;
    return `<button type="button" data-skill-type="${esc(kind)}" aria-pressed="${skillType===kind}">${kind==="收藏"?icon("bookmark"):""}${esc(kind)} <span>${n}</span></button>`;
  }).join("");
  const rows=filtered.filter(s=>accepts(s,skillType)).sort((a,b)=>
    Number(savedSkills.has(b.id))-Number(savedSkills.has(a.id))||types.indexOf(a.kind)-types.indexOf(b.kind)||a.id-b.id);
  $("skill-count").textContent=q||skillType!=="全部"?`${rows.length} / ${skillRows.length}`:String(skillRows.length);
  $("skills-list").innerHTML=rows.length?rows.map(skillCard).join(""):`<div class="card empty">
    ${skillType==="收藏"&&!q?"点击卡片右上角的书签即可收藏常用 Skill。":"没有匹配的 Skill。"}
    <button class="text-btn" id="sk-all">查看全部</button></div>`;
}
async function loadSkills(){
  const data=await api("/api/skills",{signal:abortable("skills")});
  skillRows=data.skills||[]; renderSkills();
}
$("sk-kinds").onclick=e=>{
  const b=e.target.closest("[data-skill-type]");if(!b)return;
  skillType=b.dataset.skillType;renderSkills();
  [...$("sk-kinds").children].find(el=>el.dataset.skillType===skillType)?.focus({preventScroll:true});
};
$("skill-search").oninput=renderSkills;
function clearSkillFilter(){$("skill-search").value="";skillType="全部";renderSkills();}
function pinSkill(id){
  if(savedSkills.has(id))savedSkills.delete(id);else savedSkills.add(id);
  preference.set("skillPins",JSON.stringify([...savedSkills]));renderSkills();
}
function viewSkill(s){
  let info;
  try{info=skillDetails(s);}catch(err){info={invalid:true,body:s.content,filters:[],help:err.message};}
  const action=(skillKinds.get(s.kind)||skillKinds.get("规则"))[1];
  showDialog(skillName(s),`<div class="sk-detail">
    <div class="tag">${esc(s.kind)}</div>
    ${info.filters.length?`<p>${esc(info.note)}</p><div class="sk-chips">${info.filters.map(v=>`<span>${esc(v)}</span>`).join("")}</div>`:""}
    <p class="hint">${esc(info.help)}</p>
    ${info.filters.length?`<details><summary>完整预设</summary><pre class="answer">${esc(info.body)}</pre></details>`:`<pre class="answer">${esc(info.body)}</pre>`}
    <div class="actions"><button class="small danger" id="sk-delete" data-skill-del="${s.id}">删除</button>
      <button class="small" id="sk-clone">另存为</button><button class="small" id="sk-change">编辑</button>
      ${s.kind==="利润规则"?'<button class="small" id="sk-copy-rule">复制规则</button>':""}
      <button class="small primary" id="sk-run" ${info.invalid?"disabled":""}>${action}</button>
    </div></div>`);
  const close=()=>$("work-dialog").close();
  $("sk-run").onclick=()=>{close();applySkill(s.id).catch(onError);};
  if($("sk-copy-rule"))$("sk-copy-rule").onclick=()=>{close();copySkill(s);};
  $("sk-change").onclick=()=>{close();editSkill(s);};
  $("sk-clone").onclick=()=>{close();editSkill({...s,id:null,name:s.name+" · 副本"});};
  $("sk-delete").onclick=async()=>{
    close();
    if(!await confirmDialog({title:"删除这个 Skill？",message:s.name,okText:"删除",danger:true}))return;
    try{
      await del("/api/skills?id="+s.id);
      savedSkills.delete(s.id);preference.set("skillPins",JSON.stringify([...savedSkills]));
      await loadSkills();toast("已删除");
    }catch(err){onError(err);}
  };
}
$("skills-list").onclick=e=>{
  const b=e.target.closest("button");if(!b)return;
  if(b.id==="sk-all")return clearSkillFilter();
  const id=Number(b.closest("[data-skill]")?.dataset.skill),s=skillRows.find(r=>r.id===id);
  if(!s)return;
  if(b.hasAttribute("data-pin"))return pinSkill(id);
  if(b.hasAttribute("data-skill-edit"))return editSkill(s);
  if(b.hasAttribute("data-view-skill"))return viewSkill(s);
  if(b.hasAttribute("data-skill-apply"))applySkill(id).catch(onError);
};

/* 结构化预设：优先解析 JSON，其次 key=value / 中文描述 */
function parsePreset(content){
  try{ const obj=JSON.parse(content); if(obj&&typeof obj==="object") return obj; }catch(e){}
  const out={};
  const grab=(keys)=>{ for(const k of keys){
    const m=content.match(new RegExp(k+"\\s*[:=：]\\s*([^\\n,，;；]+)")); if(m) return m[1].trim(); } };
  out.keyword=grab(["keyword","关键词"]); out.site=grab(["site","站点"])||content.match(/站点\s+([A-Za-z]{2})\b/)?.[1];
  const range=(label,a,b)=>{ const m=content.match(new RegExp(label+"\\s*(\\d+(?:\\.\\d+)?)\\s*[-~～]\\s*(\\d+(?:\\.\\d+)?)"));
    if(m){ out[a]=m[1]; out[b]=m[2]; } };
  range("售价","price_min","price_max"); range("月销量","sales_min","sales_max");
  const rating=content.match(/评分\s*(?:>=|≥|不低于)?\s*([\d.]+)/); if(rating) out.rating_min=rating[1];
  const days=content.match(/上架天数\s*(?:<=|≤|不超过)?\s*(\d+)/); if(days) out.listing_days_max=days[1];
  if(/自然流量为主/.test(content))out.traffic="organic";
  if(/广告流量为主/.test(content))out.traffic="ads";
  return out;
}
function applyPreset(p){
  resetFilters();
  const set=(id,v)=>{ if(has(v)) $(id).value=v; };
  set("f-site",p.site); set("f-kw",p.keyword); set("f-pmin",p.price_min); set("f-pmax",p.price_max);
  set("f-smin",p.sales_min); set("f-smax",p.sales_max); set("f-rating",p.rating_min);
  set("f-days",p.listing_days_max); set("f-reviews-max",p.reviews_max); set("f-fulfillment",p.fulfillment); set("f-traffic",p.traffic); set("f-limit",p.limit);
  if($("f-pushdown-exclude"))$("f-pushdown-exclude").checked=Array.isArray(p.pushdown_exclude_terms)&&p.pushdown_exclude_terms.length>0;
  if(has(p.size_tier)){ $("f-size-tier").value=p.size_tier; $("f-size-tier").dispatchEvent(new Event("change")); }
  set("f-size-cm",p.size_max_cm); set("f-size-kg",p.size_max_kg);
  set("exclude-brands",p.exclude_brands); set("exclude-asins",p.exclude_asins);
  if(p.category_id||p.category_name){
    chosenCategory={origin:p.category_origin,id:p.category_id||"",name:p.category_name||p.category_id,path:p.category_path||""};
    renderChosenCategory(); $("f-advanced").open=true;
  }
  if(has(p.listing_days_max)||has(p.reviews_max)||p.fulfillment||p.traffic||p.size_tier||p.exclude_brands||p.exclude_asins) $("f-advanced").open=true;
  if(p.barriers!==undefined)barrierView.change(barrierView.validate(p.barriers));
  updateFiltersUI();
}
async function copySkill(s){
  const ok=await copyText(s.content||"");
  if(ok)return toast("已复制 · "+skillName(s));
  showDialog("请手动复制",`<textarea rows="10" readonly id="sk-copy-text">${esc(s.content||"")}</textarea>`);
  $("sk-copy-text").select();
}
async function applySkill(id){
  const s=skillRows.find(row=>row.id===id);
  if(!s)return;
  if(s.kind==="盲选预设"){
    applyPreset(validateBlind(s.content));
    gotoPage("search");toast("已填入「"+skillName(s)+"」，点击搜索后才更新结果");
  }else if(s.kind==="本地筛选"){
    const decoded=decodeLocal(s.content);
    if(!searchProducts.length){
      showDialog("暂无可筛选的商品",`<p>先打开一个本地商品批次或搜索商品，再应用这条规则。</p>
        <div class="actions"><button id="sk-open-import">四源导入</button><button class="primary" id="sk-open-search">盲选发现</button></div>`);
      for(const page of ["search","import"])$("sk-open-"+page).onclick=()=>{$("work-dialog").close();gotoPage(page);};
      return;
    }
    if(selection.size&&!await confirmDialog({title:"更换本地筛选？",message:`将取消当前勾选的 ${selection.size} 件商品，对比篮保持不变。`,okText:"应用筛选"}))return;
    $("in-results").value="";$("focus-filter").value="";
    localRules=decoded.rules;showLocalRules();filterLocal();
    gotoPage("search");setFilterFold(true);
    toast(`${skillName(s)} · 匹配 ${visibleRows.length} 件，未扣费`);
  }else if(s.kind==="利润规则")openSkillCalculator(s);
  else await copySkill(s);
}
function skillHelp(){
  const k=$("sk-kind").value,b=$("btn-sk-from-search");
  b.classList.toggle("hidden",!["盲选预设","本地筛选"].includes(k));
  if(k==="盲选预设"){
    b.textContent="读取当前盲选条件";
    $("sk-help").textContent="可用当前站点、关键词和门槛排除等条件生成预设。不保存强制刷新和本批保留记录。";
  }else if(k==="本地筛选"){
    b.textContent=localRules.length?"读取本地筛选范围":"填入范围示例";
    $("sk-help").textContent="可从盲选结果里的「本地筛选」读取指标范围，或按示例填写 min、max。自然流量用 0–100。";
  }else{
    $("sk-help").textContent="首行作为卡片摘要。"+(k==="利润规则"?"文字用作核对清单，试算使用统一公式。":"保存后可查看完整内容或复制。");
  }
  $("sk-msg").textContent="";
}
function editSkill(s={}){
  skillEditId=s.id||null;skillStamp=s.updated_at;
  $("sk-name").value=s.name||"";
  $("sk-kind").value=s.kind||"盲选预设";
  $("sk-content").value=s.content||"";
  $("sk-editor-title").textContent=skillEditId?"编辑 Skill":"新建 Skill";
  $("btn-sk-add").textContent=skillEditId?"保存修改":"保存 Skill";
  skillHelp();$("sk-editor").showModal();$("sk-name").focus();
}
$("sk-kind").onchange=skillHelp;
$("sk-new").onclick=()=>editSkill();
$("btn-sk-cancel").onclick=()=>$("sk-editor").close();
$("btn-sk-from-search").onclick=()=>{
  const local=$("sk-kind").value==="本地筛选";
  const data=local?{ranges:localRules.length?Object.fromEntries(localRules.map(({key,min,max})=>[key,{min,max}])):{monthly_sales:{min:300},reviews:{max:200}}}:readFilters();
  if(!local){delete data.force_refresh;data.barriers=barrierView.current();}
  Object.keys(data).forEach(k=>{if(!has(data[k]))delete data[k];});
  $("sk-content").value=JSON.stringify(data,null,2);
  if(!$("sk-name").value.trim())$("sk-name").value=(local?"本地筛选 ":"盲选预设 ")+new Date().toLocaleDateString("zh-CN");
  $("sk-msg").textContent=local&&!localRules.length?"已填入示例，请按需调整。":"已读取条件。";
};
$("sk-form").onsubmit=async e=>{
  e.preventDefault();
  const body={name:$("sk-name").value.trim(),kind:$("sk-kind").value,content:$("sk-content").value.trim()};
  const btn=$("btn-sk-add");
  if(btn.disabled)return;
  btn.disabled=true;
  try{
    if(!body.name||!body.kind||!body.content)throw new Error("请补齐名称、类型和内容。");
    if(skillRows.some(x=>x.id!==skillEditId&&x.name.trim().toLowerCase()===body.name.toLowerCase()))throw new Error("已有同名 Skill，请换一个名称。");
    if(body.kind==="盲选预设")validateBlind(body.content);
    if(body.kind==="本地筛选")decodeLocal(body.content);
    if(skillEditId)await put("/api/skills",{...body,id:skillEditId,expected_updated_at:skillStamp});
    else await post("/api/skills",body);
    $("sk-editor").close();$("skill-search").value="";skillType=body.kind;
    await loadSkills();toast("已保存 · "+body.name);
  }catch(err){if($("sk-editor").open)$("sk-msg").textContent=err.message;else onError(err);}
  finally{btn.disabled=false;}
};

// Inputs are session-only. Each comparison uses one unit per ad order and fixed ad spend per unit.
function skillEconomics(x){
  const gross=x.price*(1-x.fee/100)-x.cost;
  const base=gross-x.ads;
  const nextPrice=x.price*(1-x.off/100);
  const stress=nextPrice*(1-x.fee/100)-x.cost-x.extra-x.ads;
  const cpc=has(x.cvr)?gross*x.cvr/100:null;
  const target=has(x.cvr)&&has(x.goal)?(gross-x.price*x.goal/100)*x.cvr/100:null;
  return {base,gross,cpc,target,stress,margin:base/x.price,stressMargin:stress/nextPrice,
    growth:base>0&&stress>0?base/stress-1:null};
}
function openSkillCalculator(s){
  const fields=[
    ["price","每件成交价","0.01"],["fee","佣金率 %",0,100],
    ["cost","其他单件成本",0],["ads","单件广告费",0],
    ["cvr","广告转化率 %",0,100],["goal","目标贡献率 %",0,100],
    ["off","额外降价 %",0,99.99],["extra","单件成本增加",0]
  ];
  const curList=["USD","GBP","EUR","CAD","AUD","JPY","MXN","INR","AED","BRL","SAR"];
  showDialog("利润与出价试算",`<form id="sk-calc">
    <div class="row-between wrap" style="margin-bottom:10px">
      <p class="hint" id="sk-cur-note" style="margin:0">所有金额统一使用 USD。其他单件成本含采购、包装、头程、FBA、仓储和退货，排除佣金与广告费。无费用项填 0。</p>
      <label class="inline-label">币种<select name="currency" id="sk-currency">${curList.map(c=>`<option value="${c}"${c==="USD"?" selected":""}>${c}</option>`).join("")}</select></label>
    </div>
    <div class="sk-math">${fields.map(([key,name,min,max])=>`<label>${name}
      <input type="number" name="${key}" ${key==="cvr"||key==="goal"?"":"required"} min="${min}" step="any" ${max?`max="${max}"`:""} ${key==="off"||key==="extra"?'value="0"':key==="cvr"||key==="goal"?'placeholder="测算出价时填写"':'placeholder="请输入"'}></label>`).join("")}</div>
    <div id="sk-output" aria-live="polite"></div>
    <p class="hint">计算目标出价需填写广告转化率和目标贡献率。假设每笔广告订单售出一件，压力情景下的佣金率和单件广告费保持不变。出价上限向下取到 0.01 单位。</p>
    <details><summary>${esc(skillName(s))} · 查看规则</summary><pre class="answer">${esc(s.content)}</pre></details>
    <div class="actions"><button type="reset">重置</button><button type="submit" class="primary">计算</button></div>
    </form>`);
  const form=$("sk-calc"),out=$("sk-output"),curSel=$("sk-currency");
  const fmtCur=v=>moneyCurrency(v,curSel.value||"USD");
  const maxClick=v=>!has(v)?"—":v>=0.01?fmtCur(Math.floor((v+1e-10)*100)/100):v>0?"低于 "+fmtCur(0.01):"无可用出价";
  const compute=()=>{
    const cur=curSel.value||"USD";
    $("sk-cur-note").textContent=`所有金额统一使用 ${cur}。其他单件成本含采购、包装、头程、FBA、仓储和退货，排除佣金与广告费。无费用项填 0。`;
    if(!form.checkValidity()){out.replaceChildren();return;}
    const x=Object.fromEntries([...new FormData(form)].filter(([k])=>k!=="currency").map(([k,v])=>[k,has(v)?Number(v):null]));
    const r=skillEconomics(x);
    const growth=r.growth===null?(r.base<=0?"基准贡献不为正":"无法靠增量补回"):pctRatio(r.growth);
    out.innerHTML=`<div class="sk-totals">${[
      ["广告后单件贡献",fmtCur(r.base),r.base<=0],["广告后贡献率",pctRatio(r.margin),r.margin<=0],
      ["保本 CPC",maxClick(r.cpc),has(r.cpc)&&r.cpc<=0],["目标 CPC 上限",maxClick(r.target),has(r.target)&&r.target<=0],
      ["压力情景单件贡献",fmtCur(r.stress),r.stress<=0],["保住总贡献的销量增幅",growth,r.growth===null]
    ].map(([name,value,bad])=>`<div><small>${name}</small><strong class="${bad?"error":""}">${esc(value)}</strong></div>`).join("")}</div>`;
  };
  form.oninput=compute;curSel.onchange=compute;form.onreset=()=>setTimeout(()=>{out.replaceChildren();$("sk-cur-note").textContent="所有金额统一使用 USD。其他单件成本含采购、包装、头程、FBA、仓储和退货，排除佣金与广告费。无费用项填 0。";},0);
  form.onsubmit=e=>{e.preventDefault();compute();};
}


/* ---------- 查询历史 ---------- */
const HISTORY_KINDS={search:"盲选发现",asin:"深度分析",category:"类目搜索",detail:"更多数据补查",
  monitor:"候选监控",trend:"类目趋势",research:"证据研究",batch:"批量分析",quota:"额度查询",
  import:"四源导入",voc:"VOC 痛点",compliance:"合规门禁",keywords:"词海供需",
  potential:"Sorftime 隐赚选品","low-price":"Sorftime 低价蓝海",demand:"Sorftime 消费者需求",
  fetch:"Sorftime 评论直拉",patent_draft:"Sorftime 专利检索草稿",ai:"本地 CLI AI 分析"};
const JOB_KIND_NAMES={...HISTORY_KINDS,
  "category-search":"类目搜索","category-trend":"类目趋势","asin/batch":"批量分析",
  "candidates/monitor":"候选监控刷新","sorftime/potential":"Sorftime 隐赚选品",
  "sorftime/low-price":"Sorftime 低价蓝海","sorftime/demand":"Sorftime 消费者需求",
  "voc/fetch":"Sorftime 评论直拉","compliance/patent-search":"Sorftime 专利检索","ai/run":"本地 CLI AI 分析"};
function cursorButtons(box,stack,nextBefore,go){
  const pager=document.createElement("div");pager.className="toolbar cursor-pager";
  const add=(title,next)=>{
    const el=document.createElement("button");el.textContent=title;el.className="small";
    el.onclick=()=>go(next).catch(onError);
    pager.append(el);
  };
  if(stack.length)add("上一页",stack.slice(0,-1));
  if(nextBefore)add("下一页",[...stack,nextBefore]);
  if(pager.childElementCount)box.append(pager);
}
let historyStack=[];
async function loadHistory(stack=[]){
  $("history-page-list").innerHTML='<p class="empty">正在读取记录…</p>';
  $("history-pager").replaceChildren();
  $("hist-msg").textContent="";
  const before=stack[stack.length-1];
  const kind=$("hist-kind").value, q=$("hist-q").value.trim();
  aborters["history-item"]?.abort();
  const signal=abortable("history");
  const params=new URLSearchParams({kind,q});
  if(before)params.set("before",before);
  let data;
  try{data=await api("/api/history?"+params,{signal});}
  catch(e){if(!isAbort(e))$("history-page-list").textContent="历史读取失败，请重试";throw e;}
  if(signal.aborted||kind!==$("hist-kind").value||q!==$("hist-q").value.trim())return;
  const rows=data.history||[];
  if(!rows.length&&stack.length)return loadHistory(stack.slice(0,-1));
  historyStack=stack;
  if(data.next_before||stack.length){
    $("hist-msg").textContent=`第 ${stack.length+1} 页 · 每页最多 100 条`;
    cursorButtons($("history-pager"),stack,data.next_before,loadHistory);
  }
  $("history-page-list").innerHTML=rows.length?`<div class="table-wrap"><table>
    <thead><tr><th>时间</th><th>类型</th><th>摘要</th><th class="num">预计扣费</th><th class="num">实际扣费</th>
    <th>Token</th><th>状态</th><th>操作</th></tr></thead><tbody>
    ${rows.map(h=>`<tr><td class="num">${esc(h.created_at||"—")}</td>
      <td>${esc(HISTORY_KINDS[h.kind]||"查询")}${h.mode==="demo"?' <span class="tag">演示</span>':""}</td>
      <td>${esc(h.summary||"—")}</td>
      <td class="num">${esc(fmt(h.estimated_cost))}</td>
      <td class="num">${esc(fmt(h.actual_cost))}</td>
      <td>${esc(h.token_label||"—")}</td><td>${esc(h.status||"完成")}</td>
      <td><div class="ops"><button class="small" data-hist-restore="${h.id}">恢复结果</button>
        <button class="small danger" data-hist-del="${h.id}">删除</button></div></td></tr>`).join("")}
    </tbody></table></div>`:'<p class="empty">暂无记录。</p>';
}
/* 事件委托：查询历史 */
$("history-page-list").addEventListener("click",async e=>{
  const delBtn=e.target.closest("[data-hist-del]"), rs=e.target.closest("[data-hist-restore]");
  if(delBtn){ if(!await confirmDialog({title:"删除这条历史？",okText:"删除",danger:true})) return;
    await del("/api/history?id="+delBtn.dataset.histDel).catch(err=>toast(err.message));
    loadHistory(historyStack).catch(()=>{}); return; }
  if(rs) await busy(rs,()=>restoreHistory(Number(rs.dataset.histRestore))).catch(()=>{});
});
$("btn-history-refresh").onclick=()=>loadHistory().catch(e=>toast(e.message));
$("btn-history-filter").onclick=()=>loadHistory().catch(e=>toast(e.message));
$("hist-q").addEventListener("input",debounce(()=>loadHistory().catch(err=>{ if(!isAbort(err)) toast(err.message); }),200));
$("hist-kind").addEventListener("change",()=>loadHistory().catch(err=>{ if(!isAbort(err)) toast(err.message); }));
$("hist-q").addEventListener("keydown",e=>{ if(e.key==="Enter") loadHistory().catch(err=>toast(err.message)); });
/* 从历史快照恢复：找到商品列表回盲选，找到分析数据回深度分析 */
function findPayload(node,depth=0){
  if(!node||typeof node!=="object"||depth>4) return null;
  if(Array.isArray(node.products)) return {type:"search",data:node};
  if(node.sections&&typeof node.sections==="object") return {type:"asin",data:node};
  for(const v of Object.values(node)){ const hit=findPayload(v,depth+1); if(hit) return hit; }
  return null;
}
async function restoreHistory(id){
  const signal=abortable("history-item");
  const item=await api("/api/history/item?id="+id,{signal});
  if(signal.aborted||currentPage!=="history")return;
  let payload=item.payload??item; if(typeof payload==="string"){try{payload=JSON.parse(payload);}catch(e){}}
  if(item.kind==="trend"){
    if(!payload.price_bands)return toast("旧记录仅保存类目编号，没有可恢复的样本，不会重新查询");
    gotoPage("trend");$("t-site").value=payload.site||"US";trendCategory={id:payload.category_id,name:payload.category_name};
    renderTrendChosen();renderTrend({...payload,saved_at:item.created_at});return;
  }
  if(item.kind==="research"){
    gotoPage("research");$("r-asin").value=payload.asin||"";$("r-site").value=payload.site||"US";$("r-q").value=payload.question||"";
    renderResearch(payload);if(!payload.answer&&!payload.brief)toast("旧记录只保存了问题，未替换成新证据");return;
  }
  const found=findPayload(payload);
  if(found&&found.type==="search"){
    gotoPage("search");
    applyPreset(found.data.filters||{});
    showSearchResults({...found.data,mode:item.mode||found.data.mode||"unknown",saved_at:item.created_at});
    toast("已恢复搜索结果（未重新扣费）"); return;
  }
  /* 深度分析历史只存 {asin,site}：按 evidence 读回 sections，不重新付费查询 */
  const asin=(found&&found.data.asin)||payload.asin||item.asin;
  const site=(found&&found.data.site)||payload.site||item.site||"US";
  if(payload.detail){
    showDialog("补查记录 · "+(asin||""),genericKv(payload.detail));return;
  }
  if(Array.isArray(payload.results)){
    showDialog("监控记录",genericTable(payload.results,[["site","站点"],["asin","ASIN"],["price","售价",1,money],["monthly_sales","月销量",1,num],["rating","星级",1],["checked_at","时间"],["error","失败原因"],["warnings","待复查"]]));return;
  }
  if(Array.isArray(payload.options)){
    showDialog("类目记录",genericTable(payload.options,[["name","类目"],["path","路径"],["id","ID"]]));return;
  }
  if(found&&found.type==="asin"&&found.data.sections){
    $("a-asin").value=asin||""; $("a-site").value=site;
    gotoPage("asin",{hashPath:"#/asin/"+site+"/"+asin});
    const base=found.data, info=base.sections.get_asin_info||{};
    const itemInfo=info.data?.entities?.find?.(p=>p?.asin===asin)||info.data?.list?.find?.(p=>p?.asin===asin)||info;
    const product=base.product||{title:itemInfo.title,brand:itemInfo.brand,rating:itemInfo.stars??itemInfo.rating,
      price:itemInfo.price,reviews:itemInfo.ratings??itemInfo.reviews,image:itemInfo.bigPicUrl||itemInfo.smallPicUrl};
    renderAsin({...base,product,site,mode:item.mode||base.mode,saved_at:item.created_at,actual_cost:0});
    toast("已恢复深度分析（未重新扣费）"); return;
  }
  if(asin){
    const evidenceId=payload.evidence_id||item.evidence_id;
    const urls=evidenceId?["/api/evidence?id="+encodeURIComponent(evidenceId)]:[];
    for(const url of urls){
      try{
        const ev=await api(url,{signal});
        if(signal.aborted||currentPage!=="history")return;
        let data=ev.payload??ev.evidence??ev;
        if(Array.isArray(data)) data=data.find(x=>x&&x.sections)||data[0];
        if(typeof data==="string"){ try{data=JSON.parse(data);}catch(e){} }
        if(data&&data.payload) data=data.payload;
        const hit=findPayload(data);
        if(hit&&hit.type==="asin"){
          if((item.mode&&ev.mode&&item.mode!==ev.mode)||ev.asin!==asin||ev.site!==site)continue;
          const d={...hit.data,asin:hit.data.asin||asin,site:hit.data.site||site,saved_at:ev.created_at,actual_cost:0};
          $("a-asin").value=asin; $("a-site").value=site;
          gotoPage("asin",{hashPath:"#/asin/"+site+"/"+asin}); renderAsin(d);
          toast("已从已存证据恢复深度分析（未重新扣费）"); return;
        }
      }catch(e){if(isAbort(e))return; /* 旧证据不可读时下方提示 */ }
    }
    $("a-asin").value=asin; $("a-site").value=site;
    gotoPage("asin",{hashPath:"#/asin/"+site+"/"+asin});syncAnalysisContext();
    toast("这条历史只有 ASIN，已存证据里没找到分析结果；点「生成分析」会先确认扣费");
    return;
  }
  toast("这条历史没有可恢复的结果");
}

/* ---------- 设置 ---------- */
$("btn-add-token").onclick=e=>busy(e.currentTarget,async()=>{
  const token=$("s-token").value.trim(); if(!token) return toast("先粘贴 Token");
  await post("/api/settings",{action:"add",label:$("s-label").value.trim(),token});
  $("s-token").value=""; $("s-label").value="";
  $("settings-msg").textContent="Token 已添加。"; await loadStatus();
}).catch(()=>{});
$("btn-clear-tokens").onclick=async e=>{
  if(!await confirmDialog({title:"清空全部 Token？",message:"清空后回到演示模式。",okText:"清空",danger:true})) return;
  busy(e.currentTarget,async()=>{
    await post("/api/settings",{action:"clear"});
    $("settings-msg").textContent="已清空全部 Token。"; await loadStatus();
  }).catch(()=>{}); };
$("btn-quota").onclick=e=>busy(e.currentTarget,async()=>{
  const account=tokenSignature;
  const data=await post("/api/quota",{});
  if(account!==tokenSignature)return;
  const rows=data.tokens||data.quotas||data.results||[];
  $("quota-result").innerHTML=`<div class="section-block"><h3>额度</h3>
    ${rows.length?`<div class="kv">${rows.map(r=>`<div><span>${esc(r.label||"Token")}</span>
      <b>${esc(fmt(r.remaining??r.quota?.remaining??r.error??(typeof r.quota==="number"?r.quota:null)??r.balance??r.message))}</b></div>`).join("")}</div>`
      :`<p class="hint">${esc(data.message||"额度查询完成。")}</p>`}</div>`;
  loadStatus().catch(()=>{});
}).catch(()=>{});
$("btn-tools").onclick=e=>busy(e.currentTarget,async()=>{
  const account=tokenSignature;
  const data=await api("/api/tools");
  if(account!==tokenSignature)return;
  const tools=data.tools||[];
  const names=tools.map(t=>SECTION_NAMES[t.name||t]).filter(Boolean);
  if(!data.configured&&!tools.length){
    $("tools-list").textContent=data.message||"尚未配置数据源，当前仅使用本地演示。";return;
  }
  $("tools-list").innerHTML=`<div class="section-block"><h3>可用数据清单</h3>
    <p class="hint">已确认 ${tools.length} 项数据能力可用${names.length?"，包括："+esc([...new Set(names)].join("、")):""}。</p></div>`;
}).catch(()=>{});


/* ---------- 新模块：四源导入 / VOC / 合规 / 词海（后端未就绪时明确报错） ---------- */
function backendPending(box, err, what){
  box.innerHTML=`<div class="redline" style="margin-top:14px">${esc(what)}未完成 · ${esc(err.message)}</div>`;
}
function genericKv(obj){
  if(!obj||typeof obj!=="object") return "";
  const rows=Object.entries(obj).filter(([,v])=>v===null||["string","number","boolean"].includes(typeof v));
  return rows.length?`<div class="kv">${rows.map(([k,v])=>
    `<div><span>${esc(KEY_NAMES[k]||k)}</span><b>${esc(fmt(v))}</b></div>`).join("")}</div>`:"";
}
function genericTable(rows, cols){
  if(!Array.isArray(rows)||!rows.length) return "";
  return `<div class="table-wrap"><table><thead><tr>${cols.map(([k,label,num])=>
    `<th${num?' class="num"':""}>${esc(label)}</th>`).join("")}</tr></thead><tbody>
    ${rows.map(r=>`<tr>${cols.map(([k,,num,fmtFn])=>
      `<td${num?' class="num"':""}>${esc(fmtFn?fmtFn(r[k],r):fmt(r[k]))}</td>`).join("")}</tr>`).join("")}
    </tbody></table></div>`;
}
async function fileBase64(file){
  if(file.size>14*1024*1024)throw new Error("文件超过 14 MiB，请分批导入");
  return new Promise((resolve,reject)=>{
    const r=new FileReader();
    r.onload=()=>resolve(String(r.result).split(",")[1]);
    r.onerror=r.onabort=()=>reject(new Error("文件读取失败，请重新选择"));
    r.readAsDataURL(file);
  });
}
let previewRevision=0;
let previewHash=null;
const importFile=$("imp2-file"), commitButton=$("btn-import-commit");
function invalidatePreview(){
  previewRevision++;previewHash=null;commitButton.disabled=true;
  $("imp2-msg").textContent="";$("import-result").replaceChildren();
}
invalidatePreview();
for(const id of ["imp2-file","imp2-source","imp2-site","imp2-kind","imp2-content","imp-sheet"]){
  $(id).addEventListener("input",invalidatePreview);
}
function resetSheets(){$("sheet-label").classList.add("hidden");$("imp-sheet").replaceChildren();}
$("imp2-content").oninput=()=>{importFile.value="";resetSheets();};
importFile.onchange=()=>{resetSheets();if(importFile.files.length)$("imp2-content").value="";};
async function importPayload(){
  const file=importFile.files?.[0];
  const body={provider:$("imp2-source").value,site:$("imp2-site").value,
    dataset_kind:$("imp2-kind").value,filename:file?.name||"paste.csv"};
  if(!file){
    if(!$("imp2-content").value.trim())throw new Error("请选择文件或粘贴表格内容");
    return {...body,content:$("imp2-content").value};
  }
  return {...body,sheet:$("imp-sheet").value||null,content_base64:await fileBase64(file)};
}
const importCounts=d=>kvHtml([["原始行数",num(d.total_rows)],["有效行数",num(d.valid_rows)],
  ["无效行数",num(d.rejected_rows)],["重复行数",num(d.duplicate_rows??(d.total_rows-d.valid_rows-d.rejected_rows))]]);
const openBatch=(id,kind)=>["keyword","keywords","aba","poe"].includes(kind)?"":`<button data-batch="${esc(id)}" class="small">查看商品</button>`;
$("btn-import-preview").onclick=e=>busy(e.currentTarget,async()=>{
  invalidatePreview();
  try{
    const revision=previewRevision,body=await importPayload(),data=await post("/api/import/preview",body);
    if(revision!==previewRevision)return;
    if(data.sheet_names?.length>1){
      $("sheet-label").classList.remove("hidden");
      $("imp-sheet").replaceChildren(...data.sheet_names.map(name=>new Option(name,name,false,name===data.sheet)));
    }
    const mapRows=Object.entries(data.mapping||{}).map(([from,to])=>({from,to}));
    $("import-result").innerHTML=`<div class="section-block"><h3>映射预览 · ${esc(body.site)}</h3>
      ${importCounts(data)}
      ${data.sheet_warning?`<p class="redline">首页无法作为表格读取：${esc(data.sheet_warning)}。请选择工作表后重新预览。</p>`:""}
      <p class="hint">${esc(data.sheet)} · ${esc(data.encoding||"XLSX")} · ${esc(data.dataset_kind)}。预览只展示前 20 行，缺失字段不按 0 计算。</p>
      ${data.warning_rows?`<p class="redline">${num(data.warning_rows)} 行存在无效数值或日期，相关字段将留空。请先核对。</p>
      ${genericTable(data.preview_rows.filter(x=>x._parse_warnings),[["_source_row","原始行"],["_parse_warnings","警告"]])}`:""}
      <h3>字段对应</h3>${genericTable(mapRows,[["from","表格字段"],["to","入库字段"]])}
      ${data.unmapped_headers.length?`<p class="hint">忽略未识别字段 · ${esc(data.unmapped_headers.join("、"))}</p>`:""}
      ${data.duplicate_headers.length?`<p class="hint">同一字段多次映射，保留首列 · ${esc(data.duplicate_headers.map(x=>x.kept).join("、"))}</p>`:""}
      <h3>有效行预览（前 20 条）</h3>
      ${genericTable(data.preview_rows,mapRows.map(({from,to})=>[to,from]))}
      ${data.rejected.length?`<h3>无效行（前 20 条）</h3>${genericTable(data.rejected,[["source_row","原始行"],["reasons","原因"]])}`:""}
      </div>`;
    previewHash=data.fingerprint;
    commitButton.disabled=!data.valid_rows;
    $("imp2-msg").textContent=data.valid_rows?"预览完成，尚未入库。":"无有效行，请检查表头及数据类型。";
  }catch(err){backendPending($("import-result"),err,"预览");}
}).catch(()=>{});
commitButton.onclick=async()=>{
  if(!previewHash)return toast("请先预览当前表格");
  commitButton.disabled=true;
  try{
    const revision=previewRevision,hash=previewHash,body=await importPayload();
    if(revision!==previewRevision)return toast("文件或选项已变更，请重新预览");
    if(!await confirmDialog({title:"确认导入有效行？",message:body.provider+" · "+body.site+" 站 · 仅保存在本机",okText:"确认导入"}))return;
    if(revision!==previewRevision)return toast("文件或选项已变更，请重新预览");
    const result=await post("/api/import/commit",{...body,fingerprint:hash});
    if(revision!==previewRevision)return toast("原批次已保存，请查看导入批次");
    const info=result.batch||result,bid=info.id||info.batch_id;
    previewHash=null;
    $("import-result").innerHTML=`<div class="section-block"><h3>${result.duplicate?"已存在相同批次，本次未重复导入":"已保存批次"} #${esc(bid)}</h3>${importCounts(info)}
      <div class="actions">${openBatch(bid,info.dataset_kind)}<button data-keywords-batch="${esc(bid)}" data-keywords-site="${esc(body.site)}" class="small">查询关键词</button></div></div>`;
    $("imp2-msg").textContent="";
  }catch(err){previewHash=null;backendPending($("import-result"),err,"导入");}
  finally{commitButton.disabled=!previewHash;}
};
async function listBatches(stack=[]){
  invalidatePreview();
  const before=stack[stack.length-1],revision=previewRevision;
  const {batches,next_before}=await api("/api/import/batches"+(before?"?before="+before:""),{signal:abortable("batches")});
  if(revision!==previewRevision)return;
  $("import-result").innerHTML=`<div class="section-block"><h3>导入批次 · 第 ${stack.length+1} 页（每页最多 50 批）</h3>
    ${batches.length?`<div class="table-wrap"><table><thead><tr><th>批次</th><th>来源</th><th>站点</th><th>有效 / 原始行</th><th>导入时间</th><th>操作</th></tr></thead>
    <tbody>${batches.map(b=>`<tr><td>${esc(b.id)}</td><td>${esc(b.provider||"本地")}</td><td>${esc(b.site)}</td><td>${num(b.valid_rows)} / ${num(b.total_rows)}</td>
      <td>${esc(b.created_at)}</td><td>${openBatch(b.id,b.dataset_kind)} <button class="small" data-keywords-batch="${esc(b.id)}" data-keywords-site="${esc(b.site)}">词海供需</button></td></tr>`).join("")}</tbody></table></div>`:'<p class="empty">还没有导入批次。</p>'}</div>`;
  cursorButtons($("import-result"),stack,next_before,listBatches);
}
$("btn-import-batches").onclick=e=>busy(e.currentTarget,()=>listBatches()).catch(()=>{});
$("import-result").onclick=e=>{
  const b=e.target.closest("button");if(!b)return;
  if(b.dataset.keywordsSite){
    $("kw-site").value=b.dataset.keywordsSite;$("kw-batch").value=b.dataset.keywordsBatch||"";
    $("kw-asin").value="";$("kw-q").value="";gotoPage("keywords");$("btn-keywords").click();return;
  }
  if(b.dataset.batch)busy(b,()=>loadImportPage(b.dataset.batch,0)).catch(()=>{});
};
async function loadImportPage(id,offset){
  const data=await api("/api/import/products?"+new URLSearchParams({id,offset}),{signal:abortable("import-page")});
  if(!data.products.length)return toast("该批次未找到商品，请按批次查询关键词或细分市场");
  gotoPage("search");applyPreset({site:data.site});showSearchResults(data);setFilterFold(true);
}
let vocRevision=0;
for(const id of ["voc-asins","voc-content","voc-file","voc-site","voc-source"])$(id).oninput=()=>{
  vocRevision++;$("voc-result").replaceChildren();
  if(id==="voc-content")$("voc-file").value="";
  if(id==="voc-file"&&$("voc-file").files.length)$("voc-content").value="";
};
$("btn-voc-analyze").onclick=e=>busy(e.currentTarget,async()=>{
  const revision=++vocRevision,file=$("voc-file").files?.[0];
  const asins=$("voc-asins").value.trim().toUpperCase().split(/[\s,，;；]+/).filter(Boolean);
  const content=$("voc-content").value;
  if(!file&&!content.trim())return toast("先选评论 CSV 或粘贴评论文本");
  try{
    if(asins.some(a=>!/^[A-Z0-9]{10}$/.test(a)))return toast("请检查 ASIN 格式");
    const body={asins,site:$("voc-site").value,source:$("voc-source").value,filename:file?.name,
      content_base64:file?await fileBase64(file):null,content:file?"":content};
    if(vocRevision!==revision)return;
    const data=await post("/api/voc/analyze",body);
    if(vocRevision===revision)renderVoc(data);
  }catch(err){ backendPending($("voc-result"),err,"VOC 痛点分析"); }
}).catch(()=>{});
$("btn-voc-load").onclick=e=>busy(e.currentTarget,async()=>{
  const asins=$("voc-asins").value.trim().toUpperCase().split(/[\s,，;；]+/).filter(Boolean);
  const revision=++vocRevision,params=new URLSearchParams({site:$("voc-site").value});
  asins.forEach(asin=>params.append("asin",asin));
  try{
    const data=await api("/api/voc?"+params,
      {signal:abortable("voc")});
    if(vocRevision===revision)renderVoc(data.result||data);
  }catch(err){ if(!isAbort(err)) backendPending($("voc-result"),err,"VOC 已存结果"); }
}).catch(()=>{});
function renderVoc(data){
  const pains=(data.pain_matrix?.matrix||[]).filter(r=>r.frequency>0)
    .map(r=>({...r,quote:r.quotes.map(item=>item.quote).join(" / ")}));
  let csHtml="";
  if(Object.hasOwn(data,"customers_say")){
    const cs=data.customers_say;
    if(cs===null||cs===undefined){
      csHtml='<p class="hint">Customers Say 暂无汇总数据（该站点不支持或无返回），以下统计仅基于已拉取评论。</p>';
    }else csHtml=customersView(cs);
  }
  if(data.warning)csHtml+='<p class="redline">'+esc(data.warning)+'</p>';
  $("voc-result").innerHTML=`<div class="section-block"><h3>痛点矩阵${data.provider==="sorftime"?' <span class="tag real">Sorftime 评论直拉</span>':""}</h3>
    ${warningsHtml(data)}${unavailableToolsHtml(data)}
    ${data.message&&data.mode==="demo"?`<p class="hint">${esc(data.message)}</p>`:""}
    ${has(data.inserted)?`<p class="hint">新增 ${num(data.inserted)} 条，已存 ${num(data.existing)} 条${has(data.duplicate_count)?"，本次重复 "+num(data.duplicate_count)+" 条":""}${has(data.actual_cost)&&data.provider==="sorftime"?" · 实耗 "+esc(data.actual_cost)+" Points":""}。以下统计本次样本。</p>`:""}
    ${data.limited?'<p class="redline">已存评论超过 5,000 条，仅展示最近样本。</p>':""}
    ${kvHtml([["去重后评论",num(data.total_reviews)],["无星级",num(data.unrated_count)],["低星评论",num(data.low_star_count)],["低星占已评分评论",pctRatio(data.low_star_share)]])}
    ${csHtml}
    <p class="hint">痛点占比以 1–3 星评论为分母，同一条评论可包含多个痛点。已存结果最多读取最近 5,000 条。</p>
    ${pains.length?genericTable(pains,[["label","痛点"],["frequency","频次",1],["share","低星占比",1,pctRatio],["quote","评论原文"]]):
      '<p class="empty">未识别到低星痛点。请核对评论的星级标记及正文。</p>'}
    ${data.improvements?.length?`<h3>改款与卖点建议</h3>${genericTable(data.improvements,[["label","痛点"],["supply_action","供应商改进项"],["bullet_response","文案回应"]])}`:""}</div>`;
}

const ipCatalog=[
  ["uspto_trademark","USPTO 商标检索","https://tmsearch.uspto.gov/"],
  ["uspto_patent","USPTO 专利检索","https://ppubs.uspto.gov/pubwebapp/"],
  ["google_patents","Google Patents","https://patents.google.com/"],
  ["wipo_design","WIPO 全球外观","https://www3.wipo.int/designdb/en/"]
];
function renderComplianceLinks(){
  const q=encodeURIComponent($("comp-query").value.trim());
  $("compliance-links").innerHTML=ipCatalog.map(([id,label,url])=>
    `<a class="button small" href="${esc(url+(id==="google_patents"&&q?"?q="+q:""))}" target="_blank" rel="noopener noreferrer">${label}</a>`).join("");
}
function complianceBody(){
  return {site:$("comp-site").value,asin:$("comp-asin").value.trim().toUpperCase(),query:$("comp-query").value.trim(),
    category:$("comp-category").value,copy:$("comp-copy").value,
    attributes:Object.fromEntries([...document.querySelectorAll("[data-attr]")].map(c=>[c.dataset.attr,c.checked]))};
}
function resetGate(){
  $("compliance-result").replaceChildren();$("comp-msg").textContent="";renderComplianceLinks();
}
let gateDirty=false;
async function setGateProduct(asin,site){
  if(gateDirty&&!await confirmDialog({title:"放弃尚未保存的核验内容？",okText:"继续切换"}))return;
  gateDirty=false;
  $("comp-site").value=site;$("comp-asin").value=asin;$("comp-category").value="";
  $("comp-query").value="";$("comp-copy").value="";
  document.querySelectorAll("[data-attr]").forEach(el=>el.checked=false);
  resetGate();gotoPage("compliance");$("btn-compliance-load").click();
}
$("open-compliance").onclick=()=>{if(lastAsinData)setGateProduct(lastAsinData.asin,lastAsinData.site);};
$("open-sourcing").onclick=async()=>{
  if(!lastAsinData)return;
  if(sourcingEditId||["src-asin","src-supplier","src-link","src-price","src-moq","src-note","src-lead"].some(id=>$(id).value.trim())){
    if(!await confirmDialog({title:"清空尚未保存的货源表单？",message:"已入库记录不受影响。",okText:"切换商品"}))return;
  }
  resetSourcingForm();$("src-site").value=lastAsinData.site;$("src-asin").value=lastAsinData.asin;gotoPage("sourcing");
};
for(const el of document.querySelectorAll("#page-compliance .grid input,#page-compliance .grid select,#page-compliance .grid textarea")){
  el.addEventListener("input",()=>{gateDirty=true;resetGate();});
}
renderComplianceLinks();
$("compliance-result").addEventListener("input",()=>{gateDirty=true;});
function gateView(data){
  const findings=data.copy_scan?.findings||[],gate=data.gate||{},checks=data.ip_checks||[];
  const status={Hold:"待人工核验",Kill:"存在冲突",Pass:"资料已核验"}[gate.status]||"待人工核验";
  const options=(items,current)=>items.map(([k,label])=>`<option value="${k}" ${current===k?"selected":""}>${label}</option>`).join("");
  const ipChoices=[["pending","待核验"],["no_conflict","未发现冲突"],["similar_avoid","相似，需规避"],["infringing","存在冲突"]];
  const certChoices=[["pending","待核验"],["done","已核验"],["na","不适用"]];
  const checkRow=(id,label,description,values,state,evidence)=>`<div class="verify-row">
    <div><b>${esc(label)}</b><small>${esc(description)}</small></div>
    <select id="${id}-status" aria-label="${esc(label)} 核验状态">${options(values,state)}</select>
    <input id="${id}-evidence" aria-label="${esc(label)} 核验依据" value="${esc(evidence)}" maxlength="1000" placeholder="证据编号、日期或不适用理由"></div>`;
  $("compliance-result").innerHTML=`<div class="section-block">
    <h3>${esc(data.site)} · ${esc(data.asin||"未绑定商品")} <span id="gate-result" class="tag ${gate.can_approve?"real":"warn"}">${status}</span></h3>
    <p class="hint">${esc(data.checked_at)} · 扫描仅预览，不会自动保存或替代人工判断。立项前需填写非示例商品、类目、检索词、文案和每项核验依据。</p>
    ${findings.length?genericTable(findings,[["term","命中词"],["message","待复核问题"]]):
       `<p class="hint">${data.copy_scan?.has_copy?"当前关键词规则未命中。":"未提供文案，不能通过核验。"}</p>`}
    <h3>知识产权核查</h3>
    ${ipCatalog.map(([id,label],i)=>{const c=checks.find(x=>x.id===id)||{};
      return checkRow("ip-"+i,label,"请人工检索并记录结论",ipChoices,c.conclusion,c.evidence_path);}).join("")}
    <h3>产品与站点核验</h3>
    ${data.certifications.map((r,i)=>checkRow("cert-"+i,r.item,r.reason,certChoices,r.status,r.evidence)).join("")}
    <div class="actions"><button class="primary" id="save-gate" ${!data.asin?"disabled":""}>保存人工核验</button>
      <span class="hint">即使不适用，也请写明判断依据。请勿粘贴凭据。</span></div></div>`;
  $("save-gate").onclick=e=>busy(e.currentTarget,async()=>{
    const body=complianceBody(),signature=JSON.stringify(complianceBody());
    body.ip_checks=ipCatalog.map(([id],i)=>({id,conclusion:$("ip-"+i+"-status").value,evidence_path:$("ip-"+i+"-evidence").value}));
    body.certifications=data.certifications.map((r,i)=>({item:r.item,status:$("cert-"+i+"-status").value,evidence:$("cert-"+i+"-evidence").value}));
    const saved=await post("/api/compliance/check",body);
    if(signature!==JSON.stringify(complianceBody()))return toast("已保存提交时的核验，当前改动尚未保存");
    gateDirty=false;gateView(saved);toast(saved.gate.can_approve?"已保存，可回候选池更新状态":"已保存，仍有未核验项或风险");
  }).catch(()=>{});
}
$("btn-compliance-check").onclick=e=>busy(e.currentTarget,async()=>{
  const body=complianceBody();
  if(!body.asin&&!body.copy.trim()&&!body.category)return toast("请先填写 ASIN、类目或待扫描文案");
  if(body.asin&&$("save-gate")&&!await confirmDialog({title:"重新扫描并重置本次人工结论？",message:"可先返回查看最近核查。"}))return;
  const data=await post("/api/compliance/check",{...body,preview:true});
  if(JSON.stringify(complianceBody())===JSON.stringify(body))gateView(data);
}).catch(()=>{});
$("btn-compliance-load").onclick=e=>busy(e.currentTarget,async()=>{
  const {site,asin}=complianceBody(),signature=JSON.stringify(complianceBody());
  if(gateDirty&&!await confirmDialog({title:"用最近保存的记录替换当前核验内容？",okText:"读取记录"}))return;
  if(!/^[A-Z0-9]{10}$/.test(asin))return toast("请先填写有效 ASIN");
  const {record}=await api("/api/compliance/latest?"+new URLSearchParams({site,asin}));
  if(signature!==JSON.stringify(complianceBody()))return;
  if(!record)return toast("暂无该商品的人工核查记录");
  $("comp-category").value=record.category;$("comp-query").value=record.query;$("comp-copy").value=record.copy;
  for(const el of document.querySelectorAll("[data-attr]"))el.checked=!!record.attributes?.[el.dataset.attr];
  gateDirty=false;renderComplianceLinks();gateView(record);
}).catch(()=>{});
for(const id of ["kw-site","kw-asin","kw-batch","kw-q"])$(id).addEventListener("input",()=>{
  aborters.keywords?.abort();$("keywords-result").replaceChildren();
});
async function loadKeywords(stack=[]){
  const params=new URLSearchParams({site:$("kw-site").value});
  const asin=$("kw-asin").value.trim().toUpperCase(), q=$("kw-q").value.trim();
  if(asin) params.set("asin",asin); if(q) params.set("q",q);
  if($("kw-batch").value)params.set("batch",$("kw-batch").value);
  try{
    const before=stack[stack.length-1];if(before)params.set("before",before);
    const signal=abortable("keywords");
    $("keywords-result").replaceChildren();
    const data=await api("/api/keywords?"+params,{signal});
    if(signal.aborted)return;
    const rows=data.keywords||[];
    $("keywords-result").innerHTML=`<div class="section-block"><h3>词海结果 · 第 ${stack.length+1} 页 · ${rows.length} 条</h3>
      <p class="hint">供需比 = 搜索量 ÷ 在售竞品。隐含 CPA = CPC ÷ 转化率，非实际广告成本。点击 CR3 只在前三份额齐全时计算，不同批次可能使用不同时间窗。</p>
      ${rows.length?genericTable(rows,[["keyword","关键词 / 市场"],["batch_id","批次"],["cluster","细分市场 / 类目"],["asin_1","点击第一 ASIN"],["sfr","搜索频率排名",1,num],
        ["search_volume","搜索量",1,v=>num(v)],["competitors","在售竞品",1,v=>num(v)],
        ["demand_supply_ratio","供需比",1,v=>has(v)?Number(v).toFixed(2):"—"],
        ["paid_share","付费占比",1,pctRatio],["click_share_1","第一点击份额",1,pctRatio],
        ["click_cr3","点击 CR3",1,(v,r)=>r?.share_status==="quarantined"?"请核对份额":pctRatio(v)],
        ["return_rate","退货率",1,pctRatio],["cvr","转化率",1,pctRatio],
        ["cpc","CPC",1,v=>money(v,data.site)],["cpa","隐含 CPA",1,v=>money(v,data.site)]])
        :'<p class="empty">本地暂无匹配项。请先导入带关键词或搜索词列的表格。</p>'}</div>`;
    cursorButtons($("keywords-result"),stack,data.next_before,loadKeywords);
  }catch(err){ if(!isAbort(err)) backendPending($("keywords-result"),err,"词海供需"); }
}
$("btn-keywords").onclick=e=>busy(e.currentTarget,()=>loadKeywords()).catch(()=>{});

/* Restore from the original JSON bytes: do not round numeric values in a JS parse/stringify cycle. */
let restoreState=null;
function resetRestore(){restoreState=null;$("backup-commit").disabled=true;$("backup-summary").replaceChildren();}
$("backup-file").onchange=resetRestore;
$("backup-preview").onclick=e=>busy(e.currentTarget,async()=>{
  resetRestore();
  const file=$("backup-file").files?.[0];if(!file)return toast("请选择自己的完整备份文件");
  if(file.size>95*1024*1024)throw new Error("文件超过 95 MiB，请使用本地数据库备份");
  const raw=await file.text();
  if(!raw.trim().startsWith("{"))throw new Error("备份不是 JSON 对象");
  JSON.parse(raw);
  const result=await api("/api/backup/import",{method:"POST",body:'{"backup":'+raw+'}'});
  if(file!==$("backup-file").files?.[0])return;
  const names={candidates:"候选",skills:"技能",history:"历史",evidence:"证据",checklist:"清单",sourcing:"货源",import_batches:"批次",
    imported_rows:"导入行",keyword_obs:"关键词记录",voc_reviews:"评论",candidate_snapshots:"监控记录",compliance_checks:"合规核查",
    product_facts:"观测事实",usage_metrics:"效率统计"};
  $("backup-summary").innerHTML=`<p class="redline">${esc(result.exported_at)} · v${esc(result.version)} · 确认后将完整替换以上业务表（保留本机凭据与已有付费任务记录，恢复前先自动创建并校验保护快照）。${result.version===2?"旧版无校验码，请务必核对来源。":""}</p>`+
    genericTable(Object.entries(names).map(([k,label])=>({label,now:result.current[k]??0,next:result.manifest[k]??0})),
                 [["label","项目"],["now","当前",1,num],["next","备份",1,num]]);
  restoreState={raw,token:result.restore_token,file};$("backup-commit").disabled=false;
}).catch(err=>backendPending($("backup-summary"),err,"校验"));
$("backup-commit").onclick=async e=>{
  const state=restoreState;
  if(!state||!await confirmDialog({title:"确定完整替换本机业务数据？",message:"当前所有业务表将被备份内容完整替换（保留本机凭据及已有付费任务记录，同任务编号以本机为准）。系统会先创建并校验恢复前数据库快照，再执行写入。",okText:"替换并恢复",danger:true}))return;
  e.target.disabled=true;
  try{
    if(state.file!==$("backup-file").files?.[0])throw new Error("文件已变化，请重新预览");
    const result=await api("/api/backup/import",{method:"POST",body:'{"confirm":true,"restore_token":'+JSON.stringify(state.token)+',"backup":'+state.raw+'}'});
    resetRestore();$("backup-file").value="";$("backup-summary").textContent="已恢复。恢复前快照："+result.snapshot;
    try{sessionStorage.setItem("restoreNotice","已恢复，原始快照保存在 private-data/backups/"+result.snapshot);}catch{}
    location.reload();
  }catch(err){resetRestore();backendPending($("backup-summary"),err,"恢复");}
};
try{const note=sessionStorage.getItem("restoreNotice");if(note){$("settings-msg").textContent=note;sessionStorage.removeItem("restoreNotice");}}catch{}
/* ---------- 任务抽屉 ---------- */
let jobsTimer=null;
function jobKindTitle(kind){
  const clean=String(kind||"").replace(/^\/api\//,"");
  return JOB_KIND_NAMES[clean]||HISTORY_KINDS[clean]||clean||"查询任务";
}
async function pollJobs(){
  try{
    const data=await api("/api/jobs?extended=1",{signal:abortable("jobs")});
    const jobs=data.jobs||data.items||[];
    const active=jobs.filter(j=>/queued|running|pending|dispatching/i.test(j.status||"")).length;
    $("jobs-count").textContent=active; $("jobs-count").classList.toggle("hidden",!active);
    $("job-list").innerHTML=jobs.length?jobs.map(j=>{
      const unit=billingUnit(j);
      const isAi=j.kind==="/api/ai/run"||j.kind==="ai/run"||j.is_ai;
      const basis=unit==="Points"&&has(j.actual_cost)?(j.cost_source==="receipt"?"（实耗回执）":"（预估）"):"";
      const delta=has(j.audit_balance_delta)?` · 余额变动 ${esc(j.audit_balance_delta)} ${unit}`:"";
      const recon=has(j.reconciled_balance)?` · 异步对账余额 ${esc(j.reconciled_balance)} ${unit}`:"";
      return `<div class="job-row">
      <div class="row-between"><b>${esc(j.title||jobKindTitle(j.kind))}</b>
      <span class="tag">${esc(({done:"已完成",running:"执行中",failed:"失败",pending:"等待中",partial:"部分完成",unknown:"待核账",cancelled:"取消后续"})[j.status]||j.status||"—")}</span></div>
      <div class="hint">${esc(j.created_at||"")} · 预计 ${esc(fmt(j.estimated_cost))} ${unit}
      ${has(j.actual_cost)?" · 实际 "+esc(j.actual_cost)+" "+unit+basis:j.status==="running"?" · 已完成 "+num(j.completed||0)+" 项":" · 扣费未知，请核对账单"}${delta}${recon}
      ${j.current?" · "+esc(SECTION_NAMES[j.current]||j.current):""}</div>
      ${j.status==="running"&&!j.cancelling&&has(j.id)
        ?`<button class="small" data-job-cancel="${esc(j.id)}" data-job-ai="${isAi?"1":""}">取消未派发项</button>`:""}
      </div>`;
    }).join(""):'<p class="empty">暂无任务。</p>';
  }catch(err){
    if(isAbort(err)) return;
    $("jobs-count").textContent="0";
    $("job-list").innerHTML='<p class="empty">无法读取任务。请刷新后核对，避免重复提交。</p>';
  }
}
function setJobsOpen(open){
  $("job-drawer").classList.toggle("hidden",!open);
  clearInterval(jobsTimer); jobsTimer=null;
  if(open){ pollJobs(); jobsTimer=setInterval(pollJobs,5000); }
}
$("btn-jobs").onclick=()=>setJobsOpen($("job-drawer").classList.contains("hidden"));
$("btn-jobs-close").onclick=()=>setJobsOpen(false);
$("job-list").addEventListener("click",async e=>{
  const b=e.target.closest("[data-job-cancel]"); if(!b) return;
  try{ await post("/api/jobs/"+encodeURIComponent(b.dataset.jobCancel)+"/cancel",b.dataset.jobAi?{kind:"ai"}:{});
    toast("已请求取消任务"); pollJobs(); }
  catch(err){ toast("取消失败："+err.message); }
});

/* ---------- 键盘快捷键：/ 聚焦搜索，Esc 关闭，j/k 浏览，c 对比，a 加候选 ---------- */
let kbIndex=-1;
document.addEventListener("keydown",e=>{
  if($("work-dialog").open||$("sk-editor").open||$("modal-root").childElementCount||e.isComposing) return;
  if(e.key==="Escape"&&document.body.classList.contains("nav-open")){closeNav();$("nav-toggle").focus();return;}
  const tag=(e.target.tagName||"").toLowerCase();
  const typing=tag==="input"||tag==="textarea"||tag==="select"||e.target.isContentEditable;
  if(e.key==="Escape"){
    if(!$("job-drawer").classList.contains("hidden")) setJobsOpen(false);
    else if(!$("compare-box").classList.contains("hidden")) $("compare-box").classList.add("hidden");
    else if(typing) e.target.blur();
    return;
  }
  if(typing||e.metaKey||e.ctrlKey||e.altKey) return;
  if(e.key==="/"){ e.preventDefault();
    const id={search:"f-kw",candidates:"cand-q",history:"hist-q",keywords:"kw-q",skills:"skill-search"}[currentPage]||"f-kw";
    if(id==="f-kw"){if(currentPage!=="search")gotoPage("search"); setFilterFold(false);}
    const el=$(id); if(el) el.focus(); return; }
  const rows=[...document.querySelectorAll("#search-results tr[data-row-asin]")];
  if(!rows.length||currentPage!=="search") return;
  if(e.key==="j"||e.key==="k"){
    kbIndex=Math.max(0,Math.min(rows.length-1,kbIndex+(e.key==="j"?1:-1)));
    rows.forEach((r,i)=>r.classList.toggle("kb-focus",i===kbIndex));
    rows[kbIndex].scrollIntoView({block:"nearest"}); return; }
  const row=rows[kbIndex]; if(!row) return;
  if(e.key==="c"){ const b=row.querySelector("[data-compare]"); if(b) b.click(); }
  if(e.key==="a"){ const b=row.querySelector("[data-add]"); if(b) b.click(); }
});



/* ---------- v3.1：Sorftime 设置 / 本地 CLI AI 引擎 / 蓝海发现 / 评论直拉 / 专利草稿 ---------- */
function renderSorftimeStatus(s){
  const box=$("sf-status"), capNote=$("sf-cap-note");
  if(!box) return;
  const sf=s?.providers?.sorftime||{};
  const cap=s?.server_caps?.sorftime;
  if(capNote) capNote.textContent=`Points 计费 · Windows DPAPI 加密${has(cap)?" · 单次上限 "+cap+" Points":""}`;
  if($("btn-sf-clear")) $("btn-sf-clear").disabled=!sf.configured;
  box.innerHTML=sf.configured
    ? `<div class="table-wrap"><table><thead><tr><th>名称</th><th>状态</th><th>操作</th></tr></thead><tbody>
        <tr><td>${esc(sf.label||"Sorftime")}</td><td><span class="tag real">已配置（DPAPI 加密）</span></td>
        <td><button type="button" class="small danger" data-del-sf="${esc(sf.label||"Sorftime")}">删除</button></td></tr>
      </tbody></table></div>`
    : '<p class="empty">尚未配置 Sorftime API Key。配置后可使用 Sorftime 专属站与蓝海/VOC/专利接口。</p>';
}
if($("sf-status"))$("sf-status").addEventListener("click",async e=>{
  const b=e.target.closest("[data-del-sf]"); if(!b) return;
  if(!await confirmDialog({title:"删除 Sorftime 凭据？",message:b.dataset.delSf,okText:"删除",danger:true})) return;
  await busy(b,async()=>{
    await post("/api/settings",{provider:"sorftime",action:"delete",label:b.dataset.delSf});
    $("sf-msg").textContent="已删除 Sorftime 凭据。";
    await loadStatus(); toast("已删除 Sorftime 凭据");
  }).catch(()=>{});
});
if($("btn-sf-add"))$("btn-sf-add").onclick=e=>busy(e.currentTarget,async()=>{
  const key=$("sf-key").value.trim(), label=$("sf-label").value.trim();
  if(!key) return toast("先粘贴 Sorftime API Key");
  const body={provider:"sorftime",action:"add",key};
  if(label) body.label=label;
  await post("/api/settings",body);
  $("sf-key").value=""; $("sf-label").value="";
  $("sf-msg").textContent="Sorftime 凭据已保存。";
  await loadStatus(); toast("Sorftime 凭据已保存");
}).catch(()=>{});
if($("btn-sf-clear"))$("btn-sf-clear").onclick=async e=>{
  if(!await confirmDialog({title:"清空 Sorftime 凭据？",message:"删除后不再通过 Sorftime 发起付费查询。",okText:"删除",danger:true})) return;
  busy(e.currentTarget,async()=>{
    await post("/api/settings",{provider:"sorftime",action:"clear"});
    $("sf-msg").textContent="已删除 Sorftime 凭据。";
    await loadStatus(); toast("已删除 Sorftime 凭据");
  }).catch(()=>{});
};
if($("btn-sf-quota"))$("btn-sf-quota").onclick=e=>busy(e.currentTarget,async()=>{
  const account=tokenSignature;
  const data=await post("/api/quota",{source:"sorftime"});
  if(account!==tokenSignature) return;
  const rows=data.quotas||[];
  const left=data.quota?.credit_left;
  $("sf-quota-result").innerHTML=`<div class="section-block"><h3>Sorftime Points 余额</h3>
    ${rows.length?`<div class="kv">${rows.map(r=>`<div><span>${esc(r.label||"Sorftime")}</span>
      <b>${has(r.remaining)?esc(num(r.remaining))+" Points":esc(fmt(r.quota?.credit_left))}</b></div>`).join("")}</div>`
      :has(left)?`<div class="kv"><div><span>可用余额</span><b>${esc(num(left))} Points</b></div></div>`
      :'<p class="hint">当前未配置 Sorftime 凭据，无法查询真实 Points 余额。</p>'}</div>`;
  loadStatus().catch(()=>{});
}).catch(()=>{});

/* ---------- 本地 AI CLI 状态、金丝雀检测与小白安装教程 ---------- */
let AI_CLI_STATUS=null, AI_OS="windows";
const CANARY_LABELS={not_required:"免金丝雀检测",passed:"安全检测已通过",required:"待运行安全检测",failed:"安全检测未通过",missing:"未检测到命令"};
const DEGRADE_REASONS={
  no_evidence:"本机暂无该商品的已存证据、候选或 VOC 评论，请先执行深度分析或导入评论。",
  not_installed:"本机未检测到所选 CLI 命令，请按设置页小白安装教程安装并登录后重试。",
  canary_required:"所选引擎尚未通过金丝雀安全检测，请先到设置页运行一键安全检测。",
  canary_failed:"所选引擎金丝雀安全检测未通过，已禁止自动调用，改用离线提示词。",
  timeout:"本地 CLI 响应超时，已降级为离线提示词，可手动复制执行。",
  cli_error:"本地 CLI 调用返回异常，已降级为离线提示词。"
};
function updateAiEngineHints(){
  for(const p of ["ai","ask-ai"]){
    const engine=$(p+"-engine").value;
    const ready=AI_CLI_STATUS?.engines?.[engine]?.installed||STATUS_DATA?.ai_cli?.available?.includes(engine);
    $(p==="ai"?"ai-engine-hint":"ask-ai-status").textContent=ready?"使用已保存证据，模型费用按本地账户计":"未就绪时可复制离线提示词";
  }
}
for(const p of ["ai","ask-ai"]){
  $(p+"-engine").onchange=()=>{updateAiEngineHints();loadModels(p);};
  $(p+"-refresh").onclick=()=>loadModels(p,true);
  $(p+"-model").onchange=()=>modelHint(p);
  $(p+"-check").onclick=e=>busy(e.currentTarget,async()=>{
    const engine=$(p+"-engine").value,model=$(p+"-model").value;
    const r=await post("/api/ai/cli/canary",{engine,model:model||undefined});
    toast(r.enabled?"金丝雀检测通过":"检测未通过，请检查本地 CLI");
    if(engine===$(p+"-engine").value)loadModels(p);
  }).catch(()=>{});
}
function renderAiCliCards(){
  const box=$("ai-cli-list"); if(!box) return;
  const engines=AI_CLI_STATUS?.engines;
  if(!engines){ box.innerHTML='<p class="empty">点击「重新探测本机 CLI」查看状态与教程。</p>'; return; }
  const order=["codebuddy","agy","codex"].filter(k=>Object.hasOwn(engines,k));
  box.innerHTML=`<div class="cli-grid">${order.map(key=>{
    const e=engines[key], g=e.guide||{};
    const installCmd=AI_OS==="macos"?(g.macos||g.windows||""):(g.windows||g.macos||"");
    const needCanary=key!=="codebuddy"&&e.installed;
    const cmdLine=(label,cmd)=>cmd?`<div class="cli-cmd"><span class="cli-cmd-label">${esc(label)}</span><code>${esc(cmd)}</code><button type="button" class="small" data-copy-cmd="${esc(cmd)}">复制</button></div>`:"";
    return `<article class="cli-card" data-cli-engine="${esc(key)}">
      <div class="row-between wrap">
        <div><b>${esc(g.name||key)}</b> <code class="cli-id">${esc(key)}</code></div>
        <div class="toolbar">
          <span class="tag ${e.installed?"real":"warn"}">${e.installed?"已安装":"未安装"}</span>
          <span class="tag ${e.enabled?"real":""}">${esc(CANARY_LABELS[e.canary]||e.canary||"—")}</span>
        </div>
      </div>
      ${e.version?`<p class="hint">版本：${esc(e.version)}</p>`:""}
      ${g.prerequisite?`<p class="hint">前置依赖：${esc(g.prerequisite)}</p>`:""}
      ${cmdLine(AI_OS==="macos"?"1. 安装命令 (macOS)":"1. 安装命令 (Windows)",installCmd)}
      ${cmdLine("2. 登录命令",g.login)}
      ${cmdLine("3. 验证命令",g.verify)}
      ${g.steps?`<p class="hint">步骤说明：${esc(g.steps)}</p>`:""}
      <div class="actions">
        ${needCanary?`<button type="button" class="small primary" data-canary="${esc(key)}">${e.canary==="passed"?"重新运行金丝雀检测":"运行金丝雀安全检测"}</button>`
          :key==="codebuddy"?`<span class="hint">${e.installed?"CodeBuddy 已默认开启安全只读模式，可直接使用。":"安装并登录后即可免检测直接使用。"}</span>`
          :'<span class="hint">安装并登录后点击上方「重新探测本机 CLI」，再运行金丝雀检测。</span>'}
      </div>
    </article>`;
  }).join("")}</div>`;
}
async function loadAiCliStatus(){
  const box=$("ai-cli-list");
  try{
    const data=await api("/api/ai/cli/status",{signal:abortable("ai-cli-status")});
    AI_CLI_STATUS=data;
    renderAiCliCards();
    updateAiEngineHints();
    return data;
  }catch(err){
    if(isAbort(err)) return null;
    if(box) box.innerHTML=`<p class="redline">探测本地 CLI 失败：${esc(err.message)}</p>`;
    return null;
  }
}
if($("btn-ai-status-refresh"))$("btn-ai-status-refresh").onclick=e=>busy(e.currentTarget,()=>loadAiCliStatus()).catch(()=>{});
if($("ai-os-switch"))$("ai-os-switch").onclick=e=>{
  const b=e.target.closest("[data-ai-os]"); if(!b) return;
  AI_OS=b.dataset.aiOs;
  $("ai-os-switch").querySelectorAll("button").forEach(x=>x.classList.toggle("active",x===b));
  renderAiCliCards();
};
if($("ai-cli-list"))$("ai-cli-list").onclick=async e=>{
  const cp=e.target.closest("[data-copy-cmd]");
  if(cp){
    toast(await copyText(cp.dataset.copyCmd)?"已复制命令":"复制失败，请手动选中复制");
    return;
  }
  const cb=e.target.closest("[data-canary]");
  if(cb){
    await busy(cb,async()=>{
      try{
        const res=await post("/api/ai/cli/canary",{engine:cb.dataset.canary});
        toast(res.enabled?"金丝雀安全检测通过，引擎已启用":"金丝雀检测未通过："+(CANARY_LABELS[res.canary]||res.canary));
        await loadAiCliStatus();
        loadStatus().catch(()=>{});
      }catch(err){
        if(err.status===429) toast("已有 AI 任务或金丝雀检测正在运行，请稍后再试");
        else throw err;
      }
    }).catch(()=>{});
  }
};
for(const id of ["btn-ai-goto-settings","ask-ai-guide-link"]){
  if($(id)) $(id).onclick=()=>{ gotoPage("settings"); setTimeout(()=>$("ai-cli-settings-card")?.scrollIntoView({behavior:"smooth"}),80); };
}

/* 本地 CLI AI 执行与安全 DOM 排版 */
let activeAiReqId=null;
function renderAiSafeReport(box, data){
  box.replaceChildren();
  const wrap=document.createElement("div");
  wrap.className="section-block ai-result-block";
  const head=document.createElement("div");
  head.className="row-between wrap";
  const title=document.createElement("h3");
  title.textContent=data.degraded?"已降级为离线提示词（纯文本）":"本地 AI 分析报告";
  const tools=document.createElement("div");
  tools.className="toolbar";
  const tag=document.createElement("span");
  tag.className="tag "+(data.degraded?"warn":"real");
  tag.textContent=(data.engine||"cli")+" · "+(data.degraded?"离线降级":"CLI 完成");
  tools.append(tag);
  const copyBtn=document.createElement("button");
  copyBtn.type="button"; copyBtn.className="small";
  const plainText=cleanReport(String(data.degraded?data.prompt||"":data.text||""),!data.degraded);
  copyBtn.textContent=data.degraded?"复制离线提示词":"复制纯文本";
  copyBtn.onclick=()=>copyPrompt(plainText);
  tools.append(copyBtn);
  if(data.degraded){
    const guideBtn=document.createElement("button");
    guideBtn.type="button"; guideBtn.className="small";
    guideBtn.textContent="去设置页看安装教程";
    guideBtn.onclick=()=>{ gotoPage("settings"); setTimeout(()=>$("ai-cli-settings-card")?.scrollIntoView({behavior:"smooth"}),80); };
    tools.append(guideBtn);
  }
  head.append(title,tools);
  wrap.append(head);
  if(data.degraded){
    const warn=document.createElement("p");
    warn.className="redline";
    warn.textContent="降级原因："+(DEGRADE_REASONS[data.reason]||data.reason||"本地 CLI 不可用")+"（下方提示词仅以纯文本展示，未执行任何脚本）。";
    wrap.append(warn);
  }else{
    const meta=document.createElement("p");
    meta.className="hint";
    meta.textContent=`引擎：${data.engine||"—"} · 工作台额外用量 ${num(data.actual_cost??0)}`;
    wrap.append(meta);
  }
  const pre=document.createElement("pre");
  pre.className="answer ai-plain-output";
  pre.textContent=plainText||"（未返回内容）";
  wrap.append(pre);
  if(!data.degraded)formatReport(wrap,tools,pre,plainText);
  box.append(wrap);
}
function renderAiError(box, err){
  box.replaceChildren();
  const p=document.createElement("p");
  p.className="redline bad";
  if(err.status===429){
    p.textContent="已有本地 AI 任务正在运行（HTTP 429），请等待当前任务结束或先点击「取消 AI 任务」。";
  }else if(err.status===409){
    p.textContent="本次 AI 任务已取消或期间发生了数据变更/备份恢复（HTTP 409），结果已安全丢弃，请确认数据后重试。";
  }else{
    p.textContent="本地 CLI AI 运行失败："+err.message;
  }
  box.append(p);
}
async function runCliAiFlow({engine,model,includeVoc,asin,site,question,evidenceId,resultBox,runBtn,cancelBtn}){
  if(!asin&&!evidenceId) return toast("请先输入有效 ASIN 或先完成商品分析");
  if(asin&&!/^[A-Z0-9]{10}$/.test(asin)) return toast("ASIN 应为 10 位字母或数字");
  const reqId=newRequestId();
  activeAiReqId=reqId;
  const body={engine,site:site||"US",question:question||"请基于已保存证据给出立项结论、核心依据、风险缺口与下一步行动。",include_voc:!!includeVoc,request_id:reqId};
  if(model) body.model=model;
  if(evidenceId) body.evidence_id=evidenceId;
  else if(asin) body.asin=asin;
  if(cancelBtn){ cancelBtn.classList.remove("hidden"); cancelBtn.disabled=false; }
  resultBox.replaceChildren();
  const loading=document.createElement("p"); loading.className="hint"; loading.textContent="正在调用本地 CLI AI 引擎，请稍候…";
  resultBox.append(loading);
  try{
    const data=await busy(runBtn,()=>post("/api/ai/run",body));
    if(data) renderAiSafeReport(resultBox,data);
  }catch(err){
    renderAiError(resultBox,err);
  }finally{
    if(activeAiReqId===reqId) activeAiReqId=null;
    if(cancelBtn) cancelBtn.classList.add("hidden");
  }
}
async function cancelActiveAi(btn){
  if(!activeAiReqId) return toast("当前没有运行中的 AI 任务");
  btn.disabled=true;
  try{
    await post("/api/jobs/"+encodeURIComponent(activeAiReqId)+"/cancel",{kind:"ai"});
    toast("已发送 AI 任务取消信号");
  }catch(err){ toast("取消失败："+err.message); }
}
if($("btn-ai-run"))$("btn-ai-run").onclick=()=>runCliAiFlow({
  engine:$("ai-engine").value, model:$("ai-model").value,
  includeVoc:$("ai-include-voc").checked, asin:$("r-asin").value.trim().toUpperCase(),
  site:$("r-site").value, question:$("r-q").value.trim(),
  resultBox:$("ai-result"), runBtn:$("btn-ai-run"), cancelBtn:$("btn-ai-cancel")
});
if($("btn-ai-cancel"))$("btn-ai-cancel").onclick=e=>cancelActiveAi(e.currentTarget);
if($("btn-ask-ai"))$("btn-ask-ai").onclick=()=>{
  if(!lastAsinData) return toast("请先生成商品深度分析");
  runCliAiFlow({
    engine:$("ask-ai-engine").value, model:$("ask-ai-model").value,
    includeVoc:$("ask-ai-voc").checked, asin:lastAsinData.asin, site:lastAsinData.site,
    evidenceId:lastAsinData.evidence_id||null, question:$("ask-q").value.trim(),
    resultBox:$("ask-ai-output"), runBtn:$("btn-ask-ai"), cancelBtn:$("btn-ask-ai-cancel")
  });
};
if($("btn-ask-ai-cancel"))$("btn-ask-ai-cancel").onclick=e=>cancelActiveAi(e.currentTarget);

/* ---------- Sorftime 蓝海发现（隐赚选品 / 低价蓝海 / 消费者需求） ---------- */
if($("sf-explore-tabs"))$("sf-explore-tabs").onclick=e=>{
  const b=e.target.closest("[data-sf-tab]"); if(!b) return;
  const tab=b.dataset.sfTab;
  $("sf-explore-tabs").querySelectorAll(".sf-tab").forEach(x=>x.classList.toggle("active",x===b));
  ["potential","low-price","demand"].forEach(k=>$("sf-tab-"+k)?.classList.toggle("hidden",k!==tab));
};
function syncLowPriceFields(){
  const isSearch=$("sf-lp-mode")?.value!=="products";
  document.querySelectorAll(".sf-lp-search-only").forEach(el=>el.classList.toggle("hidden",!isSearch));
}
if($("sf-lp-mode")){ $("sf-lp-mode").onchange=syncLowPriceFields; syncLowPriceFields(); }
function syncDemandFields(){
  const mode=$("sf-dem-mode")?.value||"market";
  document.querySelectorAll(".sf-dem-f").forEach(el=>{
    const modes=(el.dataset.dem||"").split(/\s+/);
    el.classList.toggle("hidden",!modes.includes(mode));
  });
}
if($("sf-dem-mode")){ $("sf-dem-mode").onchange=syncDemandFields; syncDemandFields(); }

function extractRecords(data){
  if(Array.isArray(data)) return data;
  if(!data||typeof data!=="object") return [];
  for(const k of ["list","items","records","products","categories","patents","rows","results","data"]){
    if(Array.isArray(data[k])) return data[k];
  }
  return [];
}
function renderGenericDataView(box, title, data, extraBanner=""){
  const rows=extractRecords(data.data);
  let bodyHtml="";
  if(rows.length&&typeof rows[0]==="object"&&rows[0]!==null){
    const keys=[...new Set(rows.slice(0,10).flatMap(r=>Object.keys(r||{})))].filter(k=>k!=="group"&&!/image|img|url|pic/i.test(k)).slice(0,10);
    bodyHtml=`<div class="table-wrap"><table><thead><tr>${keys.map(k=>`<th>${esc(keyLabel(k))}</th>`).join("")}<th>快捷操作</th></tr></thead><tbody>
      ${rows.slice(0,50).map(r=>{
        const asin=r.asin||r.ASIN||"";
        const nodeId=r.node_id||r.nodeId||r.category_id||"";
        const demandId=r.demand_id||r.demandId||"";
        const ops=[];
        if(/^[A-Z0-9]{10}$/i.test(String(asin))) ops.push(`<button type="button" class="small" data-sf-asin="${esc(String(asin).toUpperCase())}" data-sf-site="${esc(data.site||"US")}">深度分析</button>`);
        if(nodeId) ops.push(`<button type="button" class="small" data-sf-node="${esc(String(nodeId))}">查类目低价品</button>`);
        if(demandId) ops.push(`<button type="button" class="small" data-sf-did="${esc(String(demandId))}">查退货/洞察</button>`);
        return `<tr>${keys.map(k=>{
          const v=r[k];
          const txt=displayValue(k,v,data.site);
          return `<td>${esc(txt)}</td>`;
        }).join("")}<td><div class="ops">${ops.join("")||"—"}</div></td></tr>`;
      }).join("")}</tbody></table></div>`;
  }else if(data.data&&typeof data.data==="object"&&!Array.isArray(data.data)&&Object.keys(data.data).length){
    bodyHtml=recordView(data.data,data.site);
  }else{
    bodyHtml=`<p class="empty">${esc(data.message||"未返回匹配记录。")}</p>`;
  }
  box.innerHTML=`<div class="section-block">
    <div class="row-between wrap"><h3>${esc(title)} <span class="tag ${data.mode==="real"?"real":"warn"}">${esc(providerLabel(data))}</span></h3>
      <span class="hint">${esc(data.site||"US")} 站${has(data.actual_cost)&&data.mode==="real"?" · 实耗 "+esc(data.actual_cost)+" "+billingUnit(data):""}${rows.length?" · 返回 "+rows.length+" 条":""}</span></div>
    ${extraBanner}${warningsHtml(data)}${unavailableToolsHtml(data)}${overview(rows,data.site)}${bodyHtml}</div>`;
}
if($("sf-explore-result"))$("sf-explore-result").onclick=e=>{
  const a=e.target.closest("[data-sf-asin]");
  if(a){ $("a-asin").value=a.dataset.sfAsin; $("a-site").value=a.dataset.sfSite||"US"; gotoPage("asin",{hashPath:"#/asin/"+(a.dataset.sfSite||"US")+"/"+a.dataset.sfAsin}); return; }
  const n=e.target.closest("[data-sf-node]");
  if(n){ $("sf-lp-mode").value="products"; syncLowPriceFields(); $("sf-lp-node").value=n.dataset.sfNode; $("sf-explore-tabs").querySelector('[data-sf-tab="low-price"]').click(); toast("已填入类目编号，点击查询获取类目下低价商品"); return; }
  const d=e.target.closest("[data-sf-did]");
  if(d){ $("sf-dem-mode").value="returns"; syncDemandFields(); $("sf-dem-did").value=d.dataset.sfDid; $("sf-explore-tabs").querySelector('[data-sf-tab="demand"]').click(); toast("已填入需求编号，可查退货原因或评论洞察"); }
};
if($("btn-sf-potential"))$("btn-sf-potential").onclick=e=>busy(e.currentTarget,async()=>{
  const body={site:$("sf-pot-site").value, delivery_type:$("sf-pot-delivery").value, page:Number($("sf-pot-page").value)||1};
  const opt=[["keyword","sf-pot-kw",false],["price_min","sf-pot-pmin",true],["price_max","sf-pot-pmax",true],
             ["month_sales_volume_min","sf-pot-smin",true],["month_sales_volume_max","sf-pot-smax",true]];
  for(const [k,id,isNum] of opt){ const v=$(id).value.trim(); if(v!=="") body[k]=isNum?Number(v):v; }
  const data=await paidCall("/api/sorftime/potential",body);
  if(!data) return;
  renderGenericDataView($("sf-explore-result"),"Sorftime 隐赚选品结果",data);
}).catch(()=>{});
if($("btn-sf-low-price"))$("btn-sf-low-price").onclick=e=>busy(e.currentTarget,async()=>{
  const mode=$("sf-lp-mode").value, nodeId=$("sf-lp-node").value.trim();
  if(mode==="products"&&!nodeId) return toast("查询类目商品必须填写类目编号");
  const body={site:"US",mode,page:Number($("sf-lp-page").value)||1};
  if(nodeId) body.node_id=nodeId;
  if(mode==="search"){
    const fields=[["average_price_min","sf-lp-pmin"],["average_price_max","sf-lp-pmax"],
      ["average_star_min","sf-lp-star-min"],["average_star_max","sf-lp-star-max"],
      ["average_weight_max","sf-lp-weight-max"],["average_volume_max","sf-lp-vol-max"],
      ["amazon_owned_product_ratio_max","sf-lp-amz-max"],["three_month_new_product_ratio_min","sf-lp-new-min"]];
    for(const [k,id] of fields){ const v=$(id).value.trim(); if(v!=="") body[k]=Number(v); }
  }
  const data=await paidCall("/api/sorftime/low-price",body);
  if(!data) return;
  renderGenericDataView($("sf-explore-result"),mode==="products"?"Sorftime 低价类目商品":"Sorftime 低价蓝海类目",data);
}).catch(()=>{});
if($("btn-sf-demand"))$("btn-sf-demand").onclick=e=>busy(e.currentTarget,async()=>{
  const mode=$("sf-dem-mode").value, body={site:"US",mode};
  if(mode==="search"){
    const name=$("sf-dem-name").value.trim(); if(!name) return toast("请填写检索值 (name)");
    body.query_type=Number($("sf-dem-qtype").value)||3; body.name=name; body.page=Number($("sf-dem-page").value)||1;
  }else if(mode==="unmet"){
    const dn=$("sf-dem-dname").value.trim(); if(!dn) return toast("请填写需求词 (demand_name)");
    body.demand_name=dn; body.page=Number($("sf-dem-page").value)||1;
  }else if(mode==="returns"||mode==="insights"){
    const did=$("sf-dem-did").value.trim(); if(!did) return toast("请填写需求编号");
    body.demand_id=did;
    if(mode==="insights") body.sentiment=Number($("sf-dem-sentiment").value)||2;
  }else{
    body.page=Number($("sf-dem-page").value)||1;
  }
  const data=await paidCall("/api/sorftime/demand",body);
  if(!data) return;
  renderGenericDataView($("sf-explore-result"),"Sorftime 消费者需求结果",data);
}).catch(()=>{});

/* ---------- VOC Sorftime 一键直拉评论 ---------- */
if($("btn-voc-fetch"))$("btn-voc-fetch").onclick=e=>busy(e.currentTarget,async()=>{
  const asin=$("vf-asin").value.trim().toUpperCase(), site=$("vf-site").value;
  if(!/^[A-Z0-9]{10}$/.test(asin)) return toast("请输入 10 位有效 ASIN");
  const body={asin,site,page:Number($("vf-page").value)||1};
  const star=$("vf-star").value, rtype=$("vf-type").value, startdt=$("vf-startdt").value;
  if(star) body.star=star;
  if(rtype) body.review_type=rtype;
  if(startdt) body.query_startdt=startdt;
  $("vf-msg").textContent="";
  const data=await paidCall("/api/voc/fetch",body);
  if(!data) return;
  $("voc-asins").value=asin; $("voc-site").value=site;
  renderVoc(data);
  $("vf-msg").textContent=data.mode==="demo"?(data.message||"演示模式未调用上游"):`已拉取并分析（新增 ${num(data.inserted)} 条，低星 ${num(data.low_star_count)} 条）`;
}).catch(()=>{});

/* ---------- 合规门禁：Sorftime 专利检索草稿（未过门禁） ---------- */
function syncPatentMode(){
  const mode=$("pat-mode")?.value||"keyword";
  document.querySelectorAll(".pat-f").forEach(el=>el.classList.toggle("hidden",el.dataset.pat!==mode));
  const hi=mode==="detail"||mode==="image";
  if($("pat-highcost-wrap")) $("pat-highcost-wrap").classList.toggle("hidden",!hi);
  if($("pat-highcost-ack")) $("pat-highcost-ack").checked=false;
  if($("pat-highcost-text")) $("pat-highcost-text").textContent=
    `我已确认本次高价专利查询单次预计消耗 ${mode==="image"?450:150} Points，授权单次发起（不可批量/自动重试），且结果不自动通过合规门禁。`;
}
if($("pat-mode")){ $("pat-mode").onchange=syncPatentMode; syncPatentMode(); }
async function imageFileToBase64(file){
  if(file.size>4*1024*1024) throw new Error("本地图片不能超过 4 MB，请压缩后重试");
  return new Promise((resolve,reject)=>{
    const r=new FileReader();
    r.onload=()=>resolve(String(r.result).split(",")[1]||"");
    r.onerror=r.onabort=()=>reject(new Error("图片读取失败"));
    r.readAsDataURL(file);
  });
}
if($("btn-patent-search"))$("btn-patent-search").onclick=e=>busy(e.currentTarget,async()=>{
  const mode=$("pat-mode").value, site=$("pat-site").value;
  const asin=$("pat-asin").value.trim().toUpperCase();
  if(asin&&!/^[A-Z0-9]{10}$/.test(asin)) return toast("关联 ASIN 需为 10 位字母或数字");
  const body={mode,site};
  if(asin) body.asin=asin;
  if(mode==="keyword"){
    const kw=$("pat-keyword").value.trim(); if(!kw) return toast("请输入专利检索关键词");
    body.keyword=kw;
    const appName=$("pat-applicant").value.trim(); if(appName) body.applicant=appName;
    const pg=Number($("pat-page").value); if(pg>=1) body.page_index=pg;
  }else if(mode==="detail"){
    const pub=$("pat-pubno").value.trim(); if(!pub) return toast("请输入单个专利公开号");
    if(!$("pat-highcost-ack").checked) return toast("高价专利详情（150 Points）必须先勾选高危授权确认框");
    body.publication_no=pub; body.high_cost_ack=true;
  }else if(mode==="image"){
    const file=$("pat-image-file").files?.[0], imgUrl=$("pat-image-url").value.trim();
    if(!file&&!imgUrl) return toast("请输入图片 URL 或选择 < 4 MB 的本地图片");
    if(!$("pat-highcost-ack").checked) return toast("以图搜外观专利（450 Points）必须先勾选高危授权确认框");
    body.image=file?await imageFileToBase64(file):imgUrl;
    body.query_mode=Number($("pat-query-mode").value)||1;
    const pkw=$("pat-prod-kw").value.trim(); if(pkw) body.product_keyword=pkw;
    body.high_cost_ack=true;
  }
  $("pat-msg").textContent="";
  const data=await paidCall("/api/compliance/patent-search",body);
  if(!data) return;
  const banner=`<div class="redline bad"><b>未过门禁（${esc(data.gate_status||"unverified_draft")}）· 仅供人工核实，不自动放行已立项</b>${data.note?" — "+esc(data.note):""}</div>`;
  renderGenericDataView($("patent-result"),"专利检索草稿结果",data,banner);
  $("pat-msg").textContent="已返回检索草稿，请将核实结论手动录入上方「知识产权核查」并保存。";
}).catch(()=>{});


/* ---------- v3.3：断点 0 费用回放恢复 + 14 天本地效率统计 ---------- */
if($("btn-replay-dismiss"))$("btn-replay-dismiss").onclick=clearPendingPaid;
if($("btn-replay-recover"))$("btn-replay-recover").onclick=e=>busy(e.currentTarget,async()=>{
  const rec=loadPendingPaid();
  if(!rec||!rec.request_id||!rec.path){ clearPendingPaid(); return toast("没有待恢复的付费任务"); }
  const data=await post(rec.path,{request_id:rec.request_id,replay_only:true});
  clearPendingPaid();
  if(rec.path==="/api/search"&&Array.isArray(data.products)){
    gotoPage("search"); showSearchResults(data);
  }else if(rec.path==="/api/asin"&&data.sections){
    $("a-asin").value=data.asin||""; $("a-site").value=data.site||rec.site||"US";
    gotoPage("asin",{hashPath:"#/asin/"+(data.site||rec.site||"US")+"/"+(data.asin||"")});
    renderAsin(data);
  }else if(rec.path==="/api/asin/batch"&&Array.isArray(data.results)){
    gotoPage("search");
    if(typeof applyBatchBackfill==="function") applyBatchBackfill(data);
  }else if(rec.path==="/api/category-trend"){
    gotoPage("trend"); renderTrend(data);
  }else if(rec.path==="/api/voc/fetch"){
    gotoPage("voc"); renderVoc(data);
  }else if(rec.path==="/api/compliance/patent-search"){
    gotoPage("compliance");
    const banner=`<div class="redline bad"><b>未过门禁（${esc(data.gate_status||"unverified_draft")}）· 仅供人工核实，不自动放行已立项</b></div>`;
    renderGenericDataView($("patent-result"),"专利检索草稿（0 费用回放）",data,banner);
  }else if(rec.path.startsWith("/api/sorftime/")){
    gotoPage("search");
    if($("sf-explore-panel")) $("sf-explore-panel").open=true;
    renderGenericDataView($("sf-explore-result"),"Sorftime 蓝海结果（0 费用回放）",data);
  }else{
    showDialog("已 0 费用恢复上次结果",genericKv(data)||`<pre class="answer">${esc(JSON.stringify(data,null,2))}</pre>`);
  }
  toast("已 0 费用回放恢复上次结果");
}).catch(()=>{});
showReplayBanner();

async function loadMetricsSummary(){
  const box=$("metrics-summary"); if(!box) return;
  try{
    const d=await api("/api/metrics/summary?days=14",{signal:abortable("metrics-summary")});
    const sec=has(d.avg_elapsed_ms)?(Number(d.avg_elapsed_ms)/1000).toFixed(1)+" 秒":"—";
    const pages=Object.entries(d.page_clicks||{}).map(([k,v])=>`${PAGES[k]?.[0]||k} ${num(v)} 次`).join(" · ");
    box.innerHTML=`<div class="stats">
      <div class="stat"><small>单候选品均值消耗 (Credits)</small><strong>${has(d.credits_per_candidate)?esc(d.credits_per_candidate):"—"}</strong></div>
      <div class="stat"><small>单候选品均值消耗 (Points)</small><strong>${has(d.points_per_candidate)?esc(d.points_per_candidate):"—"}</strong></div>
      <div class="stat"><small>单轮平均点击</small><strong>${has(d.avg_clicks)?esc(d.avg_clicks):"—"}</strong></div>
      <div class="stat"><small>搜索到短名单耗时</small><strong>${esc(sec)}</strong></div>
    </div>
    <p class="hint" style="margin-top:10px">近 ${num(d.days)} 天共记录 ${num(d.rounds)} 轮、产出 ${num(d.candidate_count)} 个候选（含未知扣费 ${num(d.unknown_rounds)} 轮、预估扣费 ${num(d.estimated_rounds)} 轮）。${pages?"页面点击："+esc(pages):""}</p>`;
  }catch(err){
    if(!isAbort(err)) box.innerHTML=`<p class="redline">效率统计读取失败：${esc(err.message)}</p>`;
  }
}
if($("metrics-panel"))$("metrics-panel").ontoggle=e=>{ if(e.target.open) loadMetricsSummary(); };
if($("btn-metrics-refresh"))$("btn-metrics-refresh").onclick=e=>busy(e.currentTarget,loadMetricsSummary).catch(()=>{});
