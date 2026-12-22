"use strict";
const $ = id => document.getElementById(id);
const money = cents => "$" + (cents/100).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const icons = {
 coffee: '<svg viewBox="0 0 72 72" aria-hidden="true"><path fill="#f3e9d8" d="M0 0h72v72H0z"/><g stroke="#624732" stroke-width="1.6" stroke-linejoin="round"><path fill="#dfa467" d="M17 18q0-5 6-5h26q6 0 6 6v11H29v23h26v6H17z"/><path fill="#fff5df" d="M29 20h9v4h-9zm7 10h9v6h-9zm-3 10h14v4q0 8-7 8t-7-8zm14 1h3q5 1 0 5h-3"/><circle cx="48" cy="22" r="3" fill="#fff5df"/><path d="M22 33v14m11 8h16"/></g></svg>',
 laptop: '<svg viewBox="0 0 72 72" aria-hidden="true"><path fill="#e3edf0" d="M0 0h72v72H0z"/><g stroke="#244556" stroke-width="1.6" stroke-linejoin="round"><rect x="14" y="17" width="44" height="32" rx="3" fill="#fafdfd"/><path fill="#87b4ba" d="M18 21h36v23H18z"/><path fill="#c3d4d9" d="M9 49h54l-5 5H14z"/><path d="M34 51h5M25 37l9-10m3 4 4-5" stroke="#fff" stroke-linecap="round"/></g></svg>'
};
let state;
function log(text, version=state.v) {
 const li = document.createElement("li"), num=document.createElement("span");
 num.textContent="V"+version;li.append(num,text);$("log").prepend(li);
}
function say(text,user=false) {
 const box=document.createElement("div"), who=document.createElement("b"), bubble=document.createElement("div");
 box.className=user?"message user":"message";who.textContent=user?"顾客":"售后助手";bubble.textContent=text;
 box.append(who,bubble);$("messages").append(box);$("messages").scrollTop=$("messages").scrollHeight;
}
function result(text,warn=false) {
 $("status").classList.toggle("warn",warn);$("status").textContent=text;
}
function refresh() {
 const s=state;
 $("order").textContent=sample.order+"  ·  V"+s.v;
 $("writes").textContent="申请写入 "+Number(s.done)+" 次";
 $("old").disabled=s.v===1;
 $("confirm").disabled=s.blocked;
 $("confirm").textContent=s.done?"再次提交，验证去重":s.blocked?"请先调整换货条件":"确认清单并申请换货";
 for(const id of ["stockout","low"]) $(id).disabled=s.done||s.blocked;
 $("text").disabled=s.done;$("ask").querySelector("button").disabled=s.done;
 const actions=s.done?["重新体验"]:[s.laptop?"电脑先不换了":"加回 i7 电脑",s.strict?"接受 9 bar":"只要 8 bar","两件都换",...(s.fault||s.blocked?["恢复原方案"]:[])];
 $("presets").replaceChildren(...actions.map(text=>{
  const b=document.createElement("button");b.textContent=text;b.onclick=()=>s.done?reset():change(text);return b;
 }));
}
function quote() {
 const s=state;
 const coffee=sample.coffee.options.find(v=>v.key===(s.strict?8:9));
 const laptop=sample.laptop.options.filter(v=>v.key>=7).sort((a,b)=>a.price-b.price)[0];
 s.total=0;s.blocked=!coffee||s.laptop&&!laptop;
 $("lines").innerHTML=["coffee",...(s.laptop?["laptop"]:[])].map(key=>{
  const old=sample[key], next=key==="coffee"?coffee:laptop, diff=next?next.price-old.price:0;
  s.total+=diff;
  const name=key==="coffee"?"胶囊咖啡机":"笔记本电脑";
  const spec=key==="coffee"?"1.5 L · 15 bar → "+(s.strict?8:9)+" bar":"i5 → i7 · 满足要求的最低价";
  const amount=next?money(old.price)+" → "+money(next.price):"保留容量和类型后，无可售规格";
  return '<div class="row">'+icons[key]+'<div class="item"><strong>'+name+'</strong><small>'+spec+'</small><small>'+amount+'</small></div><b class="delta">'+(next?'+'+money(diff):'无匹配')+'</b></div>';
 }).join("");
 $("label").textContent=s.blocked?"条件未满足":"待补差价 · USD";
 $("total").textContent=s.blocked?"—":money(s.total);
 $("payment").innerHTML="礼品卡<br><small>余额 "+money(sample.balance)+"</small>";
 const msg=s.blocked?"8 bar 暂无匹配。不会自动换成其他规格。":"请核对清单。提交申请后，不能再为这笔订单追加商品。";
 result(msg,s.blocked);
 log(s.blocked?"规格无匹配，停止整单申请。":"生成预览，补款 "+money(s.total)+"。订单仍为已签收。");
 refresh();
}
function change(input) {
 if(state.done||!input.trim())return;
 say(input,true);
 if(state.fault&&!/^恢复原方案$/.test(input))return say("请先点「恢复原方案」，重新核对库存和礼品卡。");
 if(/^恢复原方案$/.test(input)){state.laptop=true;state.strict=false;state.fault=null;}
 else if(/^(电脑先不换了|电脑不换了?|只换咖啡机|去掉电脑|笔记本先不换了)$/.test(input))state.laptop=false;
 else if(/^(加回 i7 电脑|两件都换|加回电脑|也换电脑)$/.test(input))state.laptop=true;
 else if(/^(只要|只换|仅限)\s*8\s*(bar)?$/i.test(input))state.strict=true;
 else if(/^(接受|改成|可以用)\s*9\s*(bar)?$/i.test(input))state.strict=false;
 else {
  state.fault="条件待核对";state.blocked=true;state.v++;
  const warning="沙盘没有完整识别本轮条件，旧报价已失效。要撤回本轮条件请点「恢复原方案」。自由对话请使用本地版。";
  say(warning);log(warning);result(warning,true);refresh();return;
 }
 const v=state.v++;
 quote();
 say("V"+v+" 已作废。"+(state.blocked?"没有可售的 8 bar 型号。您能接受 9 bar 吗？":(state.laptop?"两件一起换":"只换咖啡机")+"需补 "+money(state.total)+"，请重新确认。"));
}
function reset() {
 state={v:1,laptop:true,strict:false,done:false,fault:null};
 $("messages").replaceChildren();$("log").replaceChildren();$("text").value="";
 say("咖啡机保留容量和类型，先找 8 bar，没有就看 9、7。电脑换最便宜的 i7 或更高。补款用礼品卡。",true);
 quote();
 say("8 bar 无匹配，找到 9 bar 胶囊款和最低价 i7。两件共补 "+money(state.total)+"，礼品卡够用。还有要一起换的吗？");
}
$("ask").onsubmit=e=>{e.preventDefault();change($("text").value.trim());$("text").value="";};
$("reset").onclick=reset;
$("old").onclick=()=>{
 const msg="旧预览 V"+(state.v-1)+" 已失效，请核对 V"+state.v+"。";
 log(msg,state.v-1);result(msg,true);
};
for(const id of ["stockout","low"]) $(id).onclick=()=>{
 state.fault=id==="stockout"?"咖啡机已缺货":"礼品卡余额不足";
 log("模拟外部变化，"+state.fault+"。");refresh();
 result("已模拟"+state.fault+"。点击确认，观察提交前复核。",true);
};
$("confirm").onclick=()=>{
 if(state.done){log("重复请求命中原回执 EX-"+state.v+"，未新增申请。");result("已返回原回执 EX-"+state.v+"，仍为一次写入。");return;}
 if(state.fault){
  state.blocked=true;
  const msg=state.fault+"，申请被拦截。请恢复原方案或重置演示。";
  say(msg);log(msg);result(msg,true);refresh();return;
 }
 if(state.blocked)return;
 state.done=true;const msg="申请 EX-"+state.v+" 已登记，尚未扣款。";
 say(msg);result(msg);log("已签收 → 已申请换货。"+msg);refresh();
};
$("play").onclick=()=>{$("film").showModal();document.querySelector("video").play().catch(()=>{});};
$("close").onclick=()=>$("film").close();
$("film").onclose=()=>document.querySelector("video").pause();
reset();
