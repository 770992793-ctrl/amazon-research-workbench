"use strict";
// AI text is never interpreted by the HTML parser. Each page has a byte budget.
function cleanReport(text,stripUntrusted=false){
  let out=text.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g,"");
  if(stripUntrusted){
    while(true){
      const next=out.replace(/<\/?UNTRUSTED_[a-z0-9_.:-]+>/gi,"");
      if(next===out)break;
      out=next;
    }
  }
  return out;
}
function textNode(parent,tag,text){
  const node=document.createElement(tag);
  if(text!==undefined)node.textContent=text;
  parent.append(node);
  return node;
}
function inlineReport(parent,line){
  let start=0,pos=0;
  for(;pos<line.length;pos++){
    const mark=line.startsWith("**",pos)?"**":line[pos]==="`"?"`":"";
    if(!mark)continue;
    const end=line.indexOf(mark,pos+mark.length);
    if(end===-1)break;
    if(pos>start)textNode(parent,"span",line.slice(start,pos));
    textNode(parent,mark==="**"?"strong":"code",line.slice(pos+mark.length,end));
    start=end+mark.length;pos=start-1;
  }
  if(start<line.length)textNode(parent,"span",line.slice(start));
}
function drawReport(root,source){
  const lines=source.split(/\r?\n/);
  let table=null,rowCount=0,stack=[],over=false;
  for(const raw of lines){
    const line=raw.trim();
    if(line.startsWith("|")&&line.includes("|",1)){
      stack=[];
      if(!table){table=textNode(root,"table");rowCount=0;over=false;}
      const cells=line.slice(1,line.endsWith("|")?-1:undefined).split("|",20);
      if(cells.every(v=>/^:?-{2,}:?$/.test(v.trim())))continue;
      if(rowCount>=200){
        if(!over)textNode(root,"small","表格仅展示前 200 行，完整内容见原文。");
        over=true;continue;
      }
      const tr=textNode(table,"tr");
      for(const value of cells){
        const cell=textNode(tr,rowCount===0?"th":"td");
        inlineReport(cell,value.trim().slice(0,512));
      }
      rowCount++;continue;
    }
    table=null;
    if(!line){stack=[];continue;}
    const list=/^([-*+]|\d{1,8}[.)])\s+/.exec(line);
    if(list){
      const depth=Math.min(5,Math.floor((raw.length-raw.trimStart().length)/2),stack.length);
      stack.length=Math.min(stack.length,depth+1);
      const kind=/^\d/.test(line)?"ol":"ul";
      if(stack[depth]?.kind!==kind){
        const container=depth?stack[depth-1].last:root;
        stack[depth]={kind,el:textNode(container,kind)};
      }
      const entry=stack[depth];entry.last=textNode(entry.el,"li");
      inlineReport(entry.last,line.slice(list[0].length));continue;
    }
    stack=[];
    const head=/^(#{1,3})\s+/.exec(line);
    const value=head?line.slice(head[0].length):line.replace(/^>\s?/,"");
    const tag=line.startsWith(">")?"blockquote":/^(?:\*\*)?(?:立项结论|核心结论|结论|建议)/.test(value)?"aside":head?"h"+(head[1].length+1):"p";
    inlineReport(textNode(root,tag),value);
  }
}
function formatReport(wrap,tools,pre,plain){
  const root=textNode(wrap,"article");
  root.className="safe-report";
  const chunks=[];
  let start=0,size=0,index=0,offset=0;
  for(const ch of plain){
    const point=ch.codePointAt(0),bytes=point<128?1:point<2048?2:point<65536?3:4;
    if(size+bytes>200*1024){chunks.push(plain.slice(start,offset));start=offset;size=0;}
    size+=bytes;offset+=ch.length;
  }
  chunks.push(plain.slice(start));
  const formatted=textNode(tools,"button","排版视图"),raw=textNode(tools,"button","纯文本原文");
  for(const b of [formatted,raw]){b.type="button";b.className="small report-view-btn";}
  function view(show){root.hidden=!show;pre.hidden=show;formatted.disabled=show;raw.disabled=!show;}
  formatted.onclick=()=>view(true);raw.onclick=()=>view(false);
  function render(){
    pre.textContent=chunks[index];root.replaceChildren();drawReport(root,chunks[index]);
    if(chunks.length>1){
      prev.disabled=index===0;next.disabled=index===chunks.length-1;
      page.textContent=`第 ${index+1} / ${chunks.length} 段 · 复制含全文`;
    }
  }
  let prev,next,page;
  if(chunks.length>1){
    prev=textNode(tools,"button","上一段");page=textNode(tools,"small");
    next=textNode(tools,"button","下一段");
    prev.onclick=()=>{index--;render();};next.onclick=()=>{index++;render();};
  }
  render();view(true);
}

const modelInfo=new Map();
function modelHint(p){
  const info=modelInfo.get(p),model=$(p+"-model").value;
  const needed=info?.installed&&info.engine!=="codebuddy"&&
    (model?!info.passed?.includes(model):info.canary!=="passed");
  $(p+"-check").hidden=!needed;
  $(p+"-model-state").textContent=needed?"该模型尚未通过金丝雀检测，当前仅生成提示词":info?.warning||"模型已就绪";
}
async function loadModels(p,refresh=false){
  const engine=$(p+"-engine").value,menu=$(p+"-model"),old=menu.value;
  const same=menu.dataset.engine===engine;
  const signal=abortable("models-"+p);
  menu.dataset.engine=engine;
  menu.replaceChildren(new Option("跟随 CLI 默认模型",""));
  menu.disabled=true;$(p+"-check").hidden=true;
  $(p+"-model-state").textContent="读取本机模型中…";
  try{
    const info=await api(`/api/ai/cli/models?engine=${engine}&refresh=${refresh?1:0}`,{signal});
    if(signal.aborted||info.engine!==engine)return;
    modelInfo.set(p,info);
    if(info.default_model)menu.options[0].text+=" · "+info.default_model;
    for(const m of info.models)menu.add(new Option((m.free?"[免费] ":"")+m.label,m.id));
    if(same&&info.models.some(m=>m.id===old))menu.value=old;
    modelHint(p);
  }catch(e){if(!signal.aborted)$(p+"-model-state").textContent="本机模型读取失败，可刷新重试";}
  finally{if(!signal.aborted)menu.disabled=false;}
}

const viewLabels={
  ASIN:"ASIN",star_rating:"评分",rating_count:"评论数",monthly_sales_volume:"月销量",monthly_sales_amount:"月销售额",
  yearly_sales_volume:"年销量",annual_sales:"年销量",month_sales:"月销量",month_sales_amount:"月销售额",month_sale_volume:"月销量",
  has_store:"品牌旗舰店",has_brand_store:"品牌旗舰店",has_video:"主图视频",a_plus:"A+ 页面",has_aplus:"A+ 页面",
  is_fba:"亚马逊配送",ships_from:"发货地",seller_country:"卖家国家",is_chinese_seller:"中国卖家",online_date:"上架日期",
  platform_fee:"平台费",package_size_cm:"包装尺寸（厘米）",weight_g:"重量（克）",subcategory_rank:"小类排名",
  variation_count:"变体数",sellers:"卖家数",buy_box_seller:"购物车卖家",buybox_seller:"购物车卖家",buybox_seller_country:"购物车卖家国家",
  category_name:"类目名称",category_id:"类目编号",category_node_id:"类目节点",node_id:"类目节点",nodeId:"类目节点",
  peak_season:"旺季",top_category:"一级类目",subcategory:"子类目",badges:"徽章",name:"名称",status:"状态",
  demand_id:"需求编号",demandId:"需求编号",demand_name:"需求名称",demand:"需求",score:"得分",average_price:"平均售价",
  average_star:"平均评分",average_sales:"平均销量",sales_volume:"销量",sales_amount:"销售额",product_count:"商品数",
  monthly_search_volume:"月搜索量",market_name:"细分市场",return_rate:"退货率",return_reason:"退货原因",reason:"原因",
  sentiment:"情绪",positive:"好评",negative:"差评",summary:"总结",content:"内容",description:"描述",quality:"质量",
  publication_no:"公开号",publication_date:"公开日期",application_no:"申请号",application_date:"申请日期",
  patent_name:"专利名称",patent_type:"专利类型",applicant:"申请人",abstract:"摘要",expiration_date:"到期日",
  legal_status:"法律状态",patent_no:"专利号",classification:"分类",site:"站点",ratio:"占比",percentage:"百分比",
  ad_share:"广告占比",organic_share:"自然占比",click_share:"点击份额",conversion_share:"转化份额",cpc:"单次点击费用",
  price_min:"最低价",price_max:"最高价",sales_mom:"销量环比",sales_yoy:"销量同比",search_term:"搜索词",term:"词条",
  original:"原文",value:"数值",amount:"金额",size:"规格",color:"颜色",material:"材质",attributes:"属性",
  parentAsin:"父体 ASIN",primaryAsin:"主商品",streetAge:"上架天数",classificationRanks:"类目排名",campaigns:"广告活动",
  categoryName:"类目名称",listPrice:"标价",product_title:"商品标题",salesRevenue:"销售额",fulfillmentType:"配送方式",
  priceDistribution:"价格分布",packageWeight:"包装重量",packageDimensions:"包装尺寸",trafficType:"流量类型",update_date:"更新日期"
};
const missing=v=>!has(v)||v===-1||v===-9999||v==="-1"||v==="-9999";
function pickField(obj,...names){for(const name of names)if(!missing(obj?.[name]))return obj[name];return null;}
function displayValue(k,v,site="US",depth=0){
  if(missing(v)||depth>3)return "—";
  if(typeof v==="boolean"||v==="true"||v==="false")return v===true||v==="true"?"是":"否";
  if(typeof v==="object"){
    const parts=Array.isArray(v)?v.slice(0,10).map(x=>displayValue(k,x,site,depth+1)):
      Object.entries(v).filter(([name])=>name!=="group"&&!/image|url|token/i.test(name)).slice(0,8)
        .map(([name,x])=>keyLabel(name)+" "+displayValue(name,x,site,depth+1));
    return parts.join(" · ")||"—";
  }
  if(k==="coupon"&&Number(v)<0)return "减 "+num(Math.abs(v))+"%";
  if(validNumber(v)){
    if(/price|fee|revenue|amount|coupon|spend|cpc|bid/i.test(k))return money(v,site);
    if(/_pct$|percentage/.test(k))return pctPercent(v);
    if(/ratio|rate|share|_mom|_yoy|growth|ctr|cvr|acos/i.test(k))return pct(v,"auto");
    if(!/(id|asin|date|month|no|year)$/i.test(k))return num(v);
  }
  return String(v);
}
function recordView(data,site){
  if(!data||typeof data!=="object")return esc(displayValue("",data,site));
  const rows=extractRecords(data);
  if(rows.length)return rows.slice(0,100).map(row=>recordView(row,site)).join("");
  return kvHtml(Object.entries(data).filter(([k])=>k!=="group"&&!/image|url|token/i.test(k))
    .map(([k,v])=>[keyLabel(k),displayValue(k,v,site)]));
}
function overview(rows,site){
  if(!rows.length)return "";
  const prices=rows.map(x=>pickField(x,"price","avg_price","average_price")).filter(validNumber).map(Number);
  return `<div class="data-note">共 ${num(rows.length)} 条 · 展示前 ${Math.min(rows.length,50)} 条${prices.length?" · 价格范围 "+money(Math.min(...prices),site)+" – "+money(Math.max(...prices),site):""}</div>`;
}

function records(value,keys=[]){
  if(Array.isArray(value))return value;
  if(!value||typeof value!=="object")return [];
  for(const k of [...keys,"data","list","items","rows","records","entities","results","products"]){
    if(Array.isArray(value[k]))return value[k];
    if(value[k]&&typeof value[k]==="object")return records(value[k],keys);
  }
  return [value];
}
function dataTable(headers,rows){
  if(!rows.length)return '<p class="hint">未取得有效明细</p>';
  return `<div class="compare-grid"><table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map((v,i)=>`<td data-label="${esc(headers[i])}">${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function rails(a,b,type=""){
  const sum=Number(a)+Number(b);
  if(![a,b].every(v=>validNumber(v)&&v>=0)||!sum)return "";
  return `<div class="mix ${type}"><i style="width:${Math.round(a/sum*1000)/10}%"></i></div>`;
}
function kpis(groups){
  return `<div class="bench-kpis">${groups.map(([label,amount,detail])=>`<div><small>${esc(label)}</small><strong>${esc(amount)}</strong><span>${esc(detail)}</span></div>`).join("")}</div>`;
}
function detailView(p,site){
  const groups=[["基础与店铺","brand top_category category_path listing_date listing_days has_store has_aplus has_video"],
    ["销量与定价","price list_price coupon monthly_sales monthly_revenue annual_sales sales_mom sales_yoy"],
    ["配送与尺寸","fulfillment ships_from dimensions weight fba_fee platform_fee commission_pct"],
    ["卖家与竞争","buy_box_seller seller_country sellers variants bsr_big bsr_small rating reviews"]];
  return `<div class="product-groups">${groups.map(([title,keys])=>`<section><h4>${title}</h4>${kvHtml(keys.split(" ").map(k=>[keyLabel(k),displayValue(k,p[k],site)]))}</section>`).join("")}</div>`;
}
function variantView(v){
  return dataTable(["序号","ASIN","规格属性","销量","统计周期"],records(v,["variations","children","variants"]).map((r,i)=>[
    i+1,esc(fmt(typeof r==="string"?r:pickField(r,"asin","variant_asin","childAsin"))),
    esc(displayValue("attributes",pickField(r,"variant_attribute","variation_attribute","attributes","attribute","property","variation","variant"))),
    num(pickField(r,"sales_volume","monthly_sales_volume","monthly_sales","sales","sale_volume","orders")),
    esc(fmt(pickField(r,"period","sales_period","stat_period","sales_amount_date","time_range","date","month","cycle")))]));
}
function monthlyPoints(value){
  const points=new Map();
  function add(month,sales){
    const m=/^(\d{4})[-/]?(0[1-9]|1[0-2])/.exec(String(month));
    if(m&&validNumber(sales)&&Number(sales)>=0)points.set(m[1]+"-"+m[2],Number(sales));
  }
  function walk(node,depth){
    if(!node||depth>5)return;
    if(Array.isArray(node)){
      for(let i=0;i<node.length;i++){
        if(typeof node[i]==="object")walk(node[i],depth+1);
        else add(node[i],node[++i]);
      }
    }else if(typeof node==="object"){
      add(pickField(node,"month","date","period","year_month","time"),pickField(node,"orders","sales","sales_volume","monthly_sales","monthly_sales_volume","value"));
      for(const [k,v] of Object.entries(node)){
        if(/^\d{6}$/.test(k))add(k,v);
        else if(/sales|volume|orders|monthly|trend|data|list|items|records|series/i.test(k)&&!/amount|price|rank|rating|revenue/i.test(k))walk(v,depth+1);
      }
    }
  }
  walk(value,0);return [...points].sort(([a],[b])=>a.localeCompare(b));
}
function trendView(value){
  const series=monthlyPoints(value);
  if(!series.length)return recordView(value);
  const max=Math.max(1,...series.map(x=>x[1])),last=series[series.length-1];
  const pts=series.map(([,y],i)=>[series.length===1?320:8+624*i/(series.length-1),152-140*y/max]);
  const coords=pts.map(x=>x.join(",")).join(" ");
  return `<figure class="volume-chart"><figcaption>月销量 · ${series.length} 个有效月份 <strong>${last[0]}　${num(last[1])} 件</strong></figcaption>
    <svg viewBox="0 0 640 164" role="img" aria-label="月销量走势，详见月度表">
    <path d="M8 12H632 M8 82H632 M8 152H632" stroke="#d7dfea" stroke-dasharray="4 4"/>
    <polygon points="${pts[0][0]},152 ${coords} ${pts[pts.length-1][0]},152" fill="#d5f2ed"/>
    <polyline points="${coords}" fill="none" stroke="#087f72" stroke-width="3"/>
    ${pts.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4" fill="#087f72"><title>${series[i].join(" · ")}</title></circle>`).join("")}</svg>
    <figcaption>${series[0][0]}<span>缺月不补零</span>${last[0]}</figcaption></figure>
    <details><summary>月度明细 · ${series.length} 个月</summary>${dataTable(["月份","月销量"],series.map(([m,y])=>[m,num(y)]))}</details>`;
}
function contentView(value){
  const r=records(value)[0]||{};
  function decoded(v){try{return typeof v==="string"?JSON.parse(v):v;}catch{return v;}}
  function images(list){
    return [list].flat(3).map(safeImage).filter(Boolean).map(u=>`<img loading="lazy" alt="商品附图" referrerpolicy="no-referrer" src="${esc(u)}">`).join("");
  }
  const bullet=decoded(pickField(r,"bullet_points","bullet_point","five_points","features","bullets","about_this_item"));
  const points=Array.isArray(bullet)?bullet:String(bullet||"").split(/\n|•/).filter(Boolean);
  const aplus=images(pickField(r,"a_plus_images","a_plus_image","aplus_images","a_plus","aplus_image"));
  const attributes=[];
  for(const entry of [r.property,r.product_info].map(decoded)){
    if(Array.isArray(entry)&&entry.length>=2&&entry.length%2===0&&entry.every(x=>typeof x==="string"||typeof x==="number")){
      for(let i=0;i<entry.length;i+=2)attributes.push([entry[i],entry[i+1]]);
      continue;
    }
    for(const raw of Array.isArray(entry)?entry:[entry]){
      const item=decoded(raw);
      if(!item)continue;
      if(Array.isArray(item))attributes.push(item);
      else if(typeof item==="object"){
        if(item.key||item.name||item.label)attributes.push([item.key||item.name||item.label,item.value??item.content]);
        else attributes.push(...Object.entries(item));
      }else attributes.push(["说明",item]);
    }
  }
  return `<h4>${esc(r.title||r.product_title||"")}</h4><div class="thumbs">${images(r.main_image)}</div>
   <ol class="bullets">${points.map(x=>`<li>${esc(displayValue("",x))}</li>`).join("")}</ol><p>${esc(r.description||"")}</p>
   ${aplus?`<details><summary>A+ 附图</summary><div class="thumbs">${aplus}</div></details>`:""}
   ${dataTable(["商品属性","属性值"],attributes.map(([k,v])=>[esc(Object.hasOwn(KEY_NAMES,k)?keyLabel(k):k),esc(displayValue("",v))]))}`;
}
function trafficView(value,site){
  const terms=records(value,["keywords","terms","traffic_terms","search_terms"]);
  const volume=r=>pickField(r,"monthly_search_volume","month_search_volume","search_volume","searches","searchVolume");
  function latest(raw){
    const v=Array.isArray(raw)?raw[raw.length-1]:raw;
    return displayValue("rank",typeof v==="object"?pickField(v,"rank","position","value"):v);
  }
  const rows=terms.slice().sort((a,b)=>(volume(b)??-1)-(volume(a)??-1)).map(r=>{
    const org=pickField(r,"organic_ratio","organic_traffic_ratio","organic_share","natural_ratio","organic_traffic_share");
    const ad=pickField(r,"ad_ratio","ad_traffic_ratio","ad_share","advertising_ratio","ad_traffic_share");
    const bidRange=pickField(r,"recommended_bid_range","suggested_bid_range");
    const bidSingle=pickField(r,"recommended_bid","suggested_bid","bid","cpc");
    const bidText=Array.isArray(bidRange)&&bidRange.length>=2?money(bidRange[0],site)+" – "+money(bidRange[1],site)
      :has(bidSingle)?money(bidSingle,site):displayValue("bid",[r.bid_min,r.bid_max].filter(has),site);
    const clk=has(r?.share_click_rate)?pctPercent(r.share_click_rate):pct(pickField(r,"click_share","click_rate"),"auto");
    const cvr=has(r?.share_conversion_rate)?pctPercent(r.share_conversion_rate):pct(pickField(r,"conversion_share","conversion_rate"),"auto");
    return [esc(fmt(pickField(r,"keyword","term","search_term","word"))),esc(fmt(pickField(r,"keyword_category","type","keyword_type","term_type","tag"))),num(volume(r)),
      pct(org,"auto")+" / "+pct(ad,"auto")+rails(org,ad),esc(bidText),clk+" / "+cvr,
      esc(latest(pickField(r,"latest_organic_position","organic_rank","organic_position","rank","natural_rank")))+" / "+esc(latest(pickField(r,"latest_ad_position","ad_rank","ad_position","sponsored_rank")))];
  });
  return dataTable(["关键词","词性","月搜索量 ↓","自然 / 广告","建议竞价","点击 / 转化份额","自然位 / 广告位"],rows);
}
function adsView(value){
  const groupsOf=value?.data||value;
  let campaigns=Array.isArray(groupsOf)&&groupsOf.some(x=>Array.isArray(x?.campaigns))
    ?groupsOf.flatMap(x=>Array.isArray(x?.campaigns)?x.campaigns:[])
    :records(groupsOf,["campaigns","campaign_list","ad_campaigns"]);
  campaigns=campaigns.filter(r=>r&&typeof r==="object"&&(r!==groupsOf||["campaign_name","campaignId","groups","ad_groups","keywords"].some(k=>k in r)));
  let groups=0;const all=new Set();
  const html=campaigns.map((c,i)=>{
    const entries=records(pickField(c,"groups","ad_groups","adGroups","ad_group_list")||[]);
    groups+=entries.length;
    const chips=[c,...entries].map(g=>{
      const words=records(pickField(g,"keywords","terms","targets","targeting","keyword_list")||[]);
      return `<p>${esc(g.group_name||g.ad_group_name||g.adid||"")} ${words.map(w=>{
        const text=typeof w==="string"?w:pickField(w,"keyword","text","term","target","name");
        if(text)all.add(text);
        return text?`<span class="term-chip">${esc(text)}</span>`:"";
      }).join("")}</p>`;
    }).join("");
    return `<details><summary>${esc(c.campaign_name||c.name||c.campaignId||"广告活动 "+(i+1))}</summary>${chips}</details>`;
  }).join("");
  return kpis([["广告活动",num(groupsOf?.campaign_count??(typeof groupsOf?.campaigns==="number"?groupsOf.campaigns:campaigns.length||null)),""],
    ["广告组",num(groupsOf?.ad_group_count??(groups||null)),""],["覆盖投放词",num(groupsOf?.keyword_count??(all.size||null)),"去重后"]])+html;
}
function customersView(value){
  const cs=value.data||value;
  const summary=pickField(cs,"summary","customer_say","customers_say","customers_say_summary","overall_summary","description","content")??(typeof cs==="string"?cs:"");
  const entries=records(cs,["dimensions","aspects","topics","details","sentiments","features","highlights","attributes","categories","tags","review_aspects"]);
  const updated=pickField(cs,"update_date","updated_at","date","update_time")??pickField(entries[0],"update_time","update_date");
  return `<section class="section-block voice-view"><h3>Customers Say 买家综合印象</h3>
    <blockquote>${esc(displayValue("",summary))}<small>更新于 ${esc(fmt(updated))}</small></blockquote>
    ${dataTable(["评价维度","总提及","好评 / 差评","买家总结原话"],entries.map(r=>{
      const pos=pickField(r,"positive","positive_count","positive_mentions","positive_num","positive_review_count");
      const neg=pickField(r,"negative","negative_count","negative_mentions","negative_num","negative_review_count");
      return [esc(fmt(pickField(r,"dimension","keyword","topic","aspect","name","title","attribute","label","feature"))),
        num(pickField(r,"total","mention","mentions","total_mentions","count","mention_count")??(validNumber(pos)&&validNumber(neg)?Number(pos)+Number(neg):null)),
        num(pos)+" / "+num(neg)+rails(pos,neg,"sentiment"),esc(fmt(pickField(r,"summary","description","text","quote","content","comment")))];}))}</section>`;
}
function productViews(data){
  const s=data.sections||{},site=data.site||"US",raw=records(s.product_detail||s.get_asin_info)[0]||{};
  const p={...raw,...data.product};
  const summary=kpis([["售价 / 标价",money(p.price,site),money(p.list_price,site)],["评分 / 评论数",fmt(p.rating),num(p.reviews)+" 条评论"],
    ["月销量 / 月销售额",num(p.monthly_sales),money(p.monthly_revenue,site)],["年销量",num(p.annual_sales),"件"],
    ["FBA 费 / 佣金",money(p.fba_fee,site),pctPercent(p.commission_pct)],["卖家 / 变体",num(p.sellers)+" / "+num(p.variants),displayValue("badges",p.badges)]]);
  const views={product_variations:variantView,get_asin_variations:variantView,product_trend:trendView,get_asin_order_trends:trendView,
    product_content:contentView,product_traffic_terms:trafficView,get_asin_keywords:trafficView,product_sp_ad_structure:adsView,get_parent_asin_ad_overview:adsView};
  return summary+`<div class="section-block"><h3>商品详情</h3>${detailView(p,site)}</div>`+
    Object.entries(s).filter(([k])=>!["product_detail","get_asin_info"].includes(k)).map(([k,v])=>
      `<div class="section-block"><h3>${esc(SECTION_NAMES[k]||"参考数据")}</h3>${Object.hasOwn(views,k)?views[k](v,site):recordView(v,site)}</div>`).join("");
}
function exportStyle(){
  const css=Array.from(document.styleSheets).find(x=>x.href?.endsWith("style.css"));
  return Array.from(css?.cssRules||[]).filter(r=>/bench-kpis|product-groups|compare-grid|volume-chart|thumbs|term-chip|mix|bullets/.test(r.cssText)).map(r=>r.cssText).join("");
}

let updateReady=false;
function setupUpdates(status){
  if(updateReady)return;
  updateReady=true;
  const auto=$("automatic-update"),banner=$("release-banner"),dialog=$("release-dialog"),result=$("update-result");
  auto.checked=status.update_settings?.automatic!==false;
  $("client-version").textContent=$("side-version").textContent="v"+status.app_version;
  let ignored=status.update_settings?.ignored||"",latest;
  function save(){
    return post("/api/settings",{action:"update_preferences",automatic:auto.checked,ignored});
  }
  auto.onchange=()=>save().catch(()=>{auto.checked=!auto.checked;toast("设置保存失败");});
  async function check(force){
    if(force)result.textContent="正在检查…";
    const r=await api("/api/app/update/check?force="+Number(force));
    const labels={current:"已是最新版本",unsupported:"仅已配置数据源的 Windows 桌面版可更新",rate_limited:"检查频率受限，请稍后再试",offline:"当前无法检查更新"};
    result.textContent=labels[r.status]||"发现新版本 v"+r.latest_version;
    banner.hidden=true;
    if(!r.has_update||(!force&&ignored===r.latest_version))return;
    latest=r;
    banner.textContent="新版本 v"+r.latest_version+" 可用　查看更新内容 →";
    banner.hidden=false;
  }
  banner.onclick=()=>{
    $("release-title").textContent="更新至 v"+latest.latest_version;
    $("release-notes").textContent=latest.notes||"暂无更新说明";
    $("install-status").textContent=latest.signed_assets?"":"未提供签名更新包，请手动下载。";
    $("install-release").disabled=!latest.signed_assets;
    dialog.showModal();
  };
  $("check-update").onclick=e=>busy(e.currentTarget,()=>check(true)).catch(()=>{result.textContent="检查失败";});
  $("close-release").onclick=()=>dialog.close();
  $("ignore-release").onclick=async()=>{
    ignored=latest.latest_version;
    try{await save();banner.hidden=true;dialog.close();}catch{toast("设置保存失败");}
  };
  $("manual-release").onclick=()=>{
    const url=latest.release_url;
    if(/^https:\/\/github\.com\/770992793-ctrl\/amazon-research-workbench\/releases\/tag\/v?\d+\.\d+\.\d+$/.test(url)){
      if(window.pywebview?.api)window.pywebview.api.open_external(url);
      else window.open(url,"_blank","noopener");
    }
  };
  $("install-release").onclick=e=>busy(e.currentTarget,async()=>{
    $("install-status").textContent="正在下载并验证签名…";
    const r=await post("/api/app/update/install",{confirm:true,version:latest.latest_version});
    $("install-status").textContent=({unsupported:"当前环境不支持安装",installing:"即将退出并重启",busy:"正在更新",manual_required:"请手动下载并安装"})[r.status]||"更新未完成，请重新检查版本或手动下载。";
  }).catch(()=>{$("install-status").textContent="未能确认更新结果";});
  if(status.desktop)setTimeout(()=>{if(auto.checked)check(false).catch(()=>{});},3000);
}
