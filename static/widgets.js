"use strict";
// Shared inline symbols keep the workstation usable without external font or icon services.
const symbols = {
  sliders:"M3 6h5m4 0h9M3 12h11m4 0h3M3 18h2m4 0h12M8 4h4v4H8zM14 10h4v4h-4zM5 16h4v4H5z",
  up:"m6 15 6-6 6 6",down:"m6 9 6 6 6-6",next:"m9 6 6 6-6 6",prev:"m15 6-6 6 6 6",
  close:"M6 6l12 12M6 18 18 6",plus:"M5 12h14M12 5v14",check:"m4 12 5 5L20 6",
  add:"M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4zM9 10h6m-3-3v6",
  bookmark:"M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4z",
  panel:"M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2ZM9 4v16",
  menu:"M3 6h18M3 12h18M3 18h18",
  shield:"M12 2 3.5 5v6c0 5.5 4.7 9 8.5 11 3.8-2 8.5-5.5 8.5-11V5zM8 12l2.6 2.6 5.5-5.5",
  jobs:"M9 5H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-4M9 3h6v4H9zM8 12h8m-8 4h6",
  info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.2",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.9q-1 .3-1 2M12 17v.1",
  reset:"M3 9a9 9 0 1 1 1 8M3 3v6h6",search:"M18 10.5A7.5 7.5 0 1 1 3 10.5a7.5 7.5 0 1 1 15 0ZM16 16l5 5",
  compare:"M3 7h17l-4-4M21 17H4l4 4",download:"M12 3v12m-5-5 5 5 5-5M3 16v4h18v-4",
  list:"M4 5h16v14H4zM4 10h16M4 14.5h16M9 5v14",scatter:"M3 3v18h18M7 15h.2M12 12h.2M17 7h.2M18 14h.2M9 8h.2",
  sort:"M3 5h11M3 10h8m-8 5h5m10-11v16m-4-4 4 4 4-4",copy:"M9 9h12v12H9zM15 5V3H3v12h2",
  star:"m12 2 3 6.4 7 1-5 5 1.2 7L12 18l-6.2 3.4L7 14.4l-5-5 7-1z",
  bag:"M5 8h14l2 13H3L5 8ZM9 10V6a3 3 0 1 1 6 0v4",
  box:"M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10M7 5l9 5",
  dollar:"M12 2v20m5-16H10a3 3 0 1 0 0 6h4a3 3 0 1 1 0 6H7",
  chart:"M4 19V9m5 10V4m6 15v-7m5 7V7",price:"M3 3h9l10 10-9 9L3 12zM8 8h.2",
  revenue:"M3 17l7-7 4 4 7-9m-7 0h7v7",calc:"M5 2h14v20H5zM9 6h6m-6 5h.2m5.6 0h.2M9 15h.2m5.6 0v3M9 18h.2",
  globe:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20",
  spark:"M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"
};
function icon(name){
  return `<svg class="ico i-${name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${symbols[name]||symbols.box}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(i=>{ i.outerHTML=icon(i.dataset.icon); });
const preference={
  get(key){ try{return localStorage.getItem("awb_share_v2."+key);}catch(_){return null;} },
  set(key,value){ try{localStorage.setItem("awb_share_v2."+key,value);}catch(_){} }
};
const mobileNav=matchMedia("(max-width: 760px)");
function closeNav(){
  document.body.classList.remove("nav-open");
  $("nav-shade").classList.add("hidden");
  $("nav-toggle").setAttribute("aria-expanded",String(!mobileNav.matches&&!document.body.classList.contains("compact")));
}
function setupShell(){
  document.body.classList.toggle("compact",preference.get("compact")==="1");
  function fit(){
    closeNav(); $("nav-toggle").innerHTML=icon(mobileNav.matches?"menu":"panel");
  }
  fit(); mobileNav.addEventListener("change",fit);
  $("nav-toggle").onclick=()=>{
    if(mobileNav.matches){
      document.body.classList.add("nav-open");
      $("nav-shade").classList.remove("hidden");
      $("nav-toggle").setAttribute("aria-expanded","true");
      document.querySelector(".nav.active")?.focus();
    }else{
      preference.set("compact",document.body.classList.toggle("compact")?"1":"0");
      closeNav();
    }
  };
  $("nav-shade").onclick=closeNav;
  $("source-settings").onclick=$("setup-link").onclick=()=>gotoPage("settings");
  $("dialog-close").onclick=()=>$("work-dialog").close();
  $("work-dialog").onclick=e=>{
    if(e.target===$("work-dialog")){
      const r=e.target.getBoundingClientRect();
      if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom) e.target.close();
    }
  };
  $("help").onclick=()=>showDialog("使用说明与快捷键",`
    <p>在筛选区设置站点、价格和销量。真实查询会先显示额度，15 分钟内相同条件优先使用本地缓存。</p>
    <p>列表与分布图共用筛选条件。按热销分、销量等排序，勾选商品可跨页加入候选或对比。分布图只展示有售价及月销量的商品。</p>
    <p>热销分按月销量、星级、评论规模、自然流量和上架时间计算。缺项不加分，无指标不评分。它不代表利润或立项结论。采购前请复核成本和风险。</p>
    <div class="key-grid">${[["/","聚焦搜索"],["J / K","上下浏览"],["A","加入候选"],["C","切换对比"],["Esc","关闭弹层"]].map(([k,s])=>`<div><kbd>${k}</kbd>${s}</div>`).join("")}</div>`);
}
function showDialog(title,html){
  $("dialog-title").textContent=title;
  $("dialog-body").innerHTML=html;
  $("work-dialog").showModal();
}
function downloadRows(file, fields, rows){
  const csv="\ufeff"+[fields.map(([label])=>csvCell(label)).join(","),...rows.map(r=>fields.map(([,key])=>csvCell(r[key])).join(","))].join("\r\n");
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
  link.download=file; link.click(); setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}
function pagerView(el,n,total,size,move){
  const pages=Math.max(1,Math.ceil(total/size));
  el.classList.toggle("hidden",!total);
  const start=(n-1)*size+1, end=Math.min(n*size,total);
  el.innerHTML=`<span>${num(start)}–${num(end)} / ${num(total)} 条</span>
    <button class="icon-btn" aria-label="上一页" ${n<=1?"disabled":""}>${icon("prev")}</button>
    <span>${n} / ${pages}</span><button class="icon-btn" aria-label="下一页" ${n>=pages?"disabled":""}>${icon("next")}</button>`;
  const [back,next]=el.querySelectorAll("button");
  back.onclick=()=>move(n-1); next.onclick=()=>move(n+1);
}

// Local vector miniatures for synthetic products only. Never fill in missing real product images.
function illustration(index){
  const colors=["#1f7886","#ffb348","#ef705e","#35539a","#7b4c9e","#278b65","#f299aa","#c63d35"];
  const many=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join("");
  const grad=`<defs><linearGradient id="metal${index}" x1="0" x2=".4" y2="1"><stop stop-color="white"/><stop offset=".6" stop-color="#e0e6ed"/><stop offset="1" stop-color="#9ba9b8"/></linearGradient>
    <linearGradient id="ink${index}" x1="0" y1="0" x2=".1" y2="1"><stop stop-color="#566579"/><stop offset="1" stop-color="#192339"/></linearGradient></defs>`;
  const metal=`url(#metal${index})`,ink=`url(#ink${index})`;
  const art={
    1:()=>`<g transform="rotate(-24 40 40)"><rect x="9" y="16" rx="5" width="62" height="50" fill="${ink}"/><rect x="10" y="14" rx="4" width="60" height="48" fill="${metal}"/>${many(20,i=>`<rect x="${14+(i%5)*10.7}" y="${18+Math.floor(i/5)*10}" width="9" height="8" rx="2" fill="${colors[(i+Math.floor(i/5))%8]}"/>`)}</g>`,
    2:()=>`<g transform="rotate(-16 40 40)"><rect x="10" y="11" width="61" height="61" rx="11" fill="${ink}"/><rect x="9" y="8" width="62" height="59" rx="10" fill="${metal}"/><rect x="12" y="10" width="56" height="54" rx="9" fill="#1e2a40"/>${many(64,i=>`<ellipse cx="${17+(i%8)*6.6}" cy="${15+Math.floor(i/8)*6.3}" rx="3.1" ry="3" fill="${colors[(i*5+Math.floor(i/8)*3)%8]}"/><circle cx="${16+(i%8)*6.6}" cy="${14+Math.floor(i/8)*6.3}" r="1.1" fill="#fffb"/>`)}</g>`,
    3:()=>many(8,i=>`<g transform="translate(${13+18*(i%4)} ${i<4?28:50})"><circle r="10" fill="${colors[i]}"/><ellipse rx="4" ry="2" cx="-3" cy="-4" fill="#fff6"/></g>`),
    4:()=>`<g transform="translate(40 39) scale(1 .67) rotate(36) translate(-40 -40)"><rect x="12" y="11" width="60" height="63" rx="6" fill="#b08e66"/><rect x="10" y="8" width="60" height="60" rx="6" fill="#f6deb3"/>${many(9,i=>`<circle cx="${20+i%3*20}" cy="${18+Math.floor(i/3)*20}" r="7" fill="${['#e09d6b','#9db4a3','#fef9e7'][(i+Math.floor(i/3))%3]}"/>`)}</g>`,
    5:()=>`<g transform="rotate(-25 40 40)"><rect x="7" y="21" width="66" height="45" rx="10" fill="#172337"/><rect x="7" y="16" width="66" height="44" rx="9" fill="${ink}" stroke="#101c30"/><rect x="11" y="19" width="58" height="37" rx="7" stroke="#8291a4" stroke-dasharray="2 1" fill="none"/><path d="M9 41H70" stroke="#0e1620" stroke-width="3"/><path d="M20 41v10" stroke="#ff9e38" stroke-width="4"/></g>`,
    6:()=>many(3,i=>`<g transform="translate(${23+i*17} ${28+i*12}) rotate(-27)"><ellipse rx="20" ry="17" cy="4" fill="#94a1b0"/><ellipse rx="20" ry="17" fill="${metal}" stroke="#b7bfcb"/><ellipse rx="16" ry="13" fill="#fff1bd" stroke="white" stroke-width="2"/><ellipse rx="6" ry="5" fill="${metal}"/><circle cx="7" cy="-7" r="2" fill="#424859"/></g>`),
    7:()=>`<path d="M27 24C27 0 53 0 53 24" fill="none" stroke="#172337" stroke-width="5"/><path d="M9 28L22 19H59L71 25V62L59 70H10Z" fill="#206464"/><rect x="9" y="25" width="51" height="45" rx="4" fill="#4e9793"/><path d="M9 34H60L71 30M17 45H52V63H17Z" stroke="#12293e" fill="none" stroke-width="2"/><path d="M30 54h11" stroke="#ffc672" stroke-width="5"/>`,
    8:()=>`<g transform="rotate(25 40 40)"><rect x="34" y="30" width="12" height="46" rx="6" fill="#579aa8"/><rect x="9" y="12" width="62" height="29" rx="10" fill="${metal}" stroke="#a7b4c2"/><rect x="15" y="17" width="50" height="17" rx="6" fill="#ed6964"/><path d="M19 21H60" stroke="#ffa595" stroke-width="2"/></g>`,
    9:()=>many(5,i=>`<g transform="rotate(${i*16-30} 40 40)"><ellipse cx="40" cy="40" rx="19" ry="30" fill="none" stroke="${colors[i]}" stroke-width="4"/><path d="M21 32v16M59 32v16" stroke="#242f40" stroke-width="7" stroke-linecap="round"/></g>`),
    10:()=>`<g transform="translate(40 40) scale(1 .8) rotate(30) translate(-40 -40)"><path d="M14 6H66L71 14V76H19L14 69Z" fill="#98704b"/><rect x="14" y="6" width="52" height="63" fill="#f4ca90" stroke="#a27846"/>${many(3,i=>`<rect x="${17+i*16}" y="9" width="13" height="40" fill="#d4a367" stroke="#bf8a52"/><path d="M${19+i*16} 10v35" stroke="#b57f44" stroke-width="2"/>`)}<rect x="17" y="52" width="45" height="14" fill="#d7a363"/></g>`,
    11:()=>`<ellipse cx="39" cy="60" rx="32" ry="12" fill="#7ab6ba"/><path d="M11 55V29Q11 14 27 14H52Q64 14 68 34V55Q40 70 11 55Z" fill="#82d2cc"/><ellipse cx="40" cy="48" rx="25" ry="13" fill="#519898"/><path d="M12 42Q40 56 68 42M40 49V65" stroke="#ffcf8e" stroke-width="8" fill="none"/>`,
    12:()=>many(4,i=>`<g transform="translate(${i%2*32+9} ${Math.floor(i/2)*30+6})"><path d="M0 8 15 0 30 8V25L15 33 0 25Z" fill="${colors[i]}"/><path d="M0 8 15 0 30 8 15 16Z" fill="#fff5"/><path d="M15 16 30 8V25L15 33Z" fill="#0003"/><path d="M0 16 15 24 30 16" stroke="#172135" fill="none"/></g>`)
  };
  return `<svg class="example-art" role="img" aria-label="示例商品插图" viewBox="0 0 80 80">${grad}${art[index]?.()||""}</svg>`;
}

