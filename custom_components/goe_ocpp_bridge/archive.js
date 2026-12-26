// Native Home Assistant panel. No remote scripts or external data requests.
const markup = `
<style>
:host{display:block;height:100%;overflow:auto;background:var(--primary-background-color,#f3f6f9);color:var(--primary-text-color,#182b3c);font:14px/1.45 var(--paper-font-body1_-_font-family,Roboto,Arial,sans-serif);--line:var(--divider-color,#dce3e9);--paper:var(--card-background-color,#fff);--dim:var(--secondary-text-color,#526778);--accent:var(--primary-color,#087bba)}
*{box-sizing:border-box}header,.bar,.group,footer{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{padding:10px 18px;background:var(--app-header-background-color,var(--paper));color:var(--app-header-text-color,inherit);border-bottom:1px solid var(--line);min-height:60px}
h1,h2{margin:0;font-weight:550}h1{font-size:20px}h2{font-size:16px}
main{max-width:1450px;padding:22px;margin:auto}section,article{background:var(--paper);border:1px solid var(--line);border-radius:16px;min-width:0}
.bar,footer{justify-content:space-between}button,input,select{font:inherit;color:inherit;background:var(--paper);border:1px solid var(--line);border-radius:9px;padding:9px 11px;min-height:40px;min-width:0;max-width:100%}
button,select,summary{cursor:pointer}button:hover,summary:hover{background:color-mix(in srgb,var(--accent) 8%,var(--paper))}button:disabled{opacity:.45;cursor:default}
button#menu{border:0;background:transparent;color:inherit;font-size:21px;padding:0 6px}
label,small,#note,footer{font-size:13px;color:var(--dim)}label{display:flex;flex-direction:column;gap:5px;min-width:0}
#liveLabel{flex-direction:row;align-items:center;gap:6px;cursor:pointer}input[type=checkbox]{accent-color:var(--accent);min-height:0;width:17px;height:17px}
.filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(188px,1fr));align-items:end;gap:14px;padding:17px;margin-top:16px}
select,input{font-size:14px;color:var(--primary-text-color,#182b3c)}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}
article{padding:16px}article b{font-size:21px;font-weight:550;font-variant-numeric:tabular-nums}
canvas{display:block;width:100%;height:174px;touch-action:pan-y}article small{display:block;min-height:20px}
.log{overflow:hidden}.log .bar,footer{padding:14px 16px}.row{display:grid;grid-template-columns:140px 110px minmax(190px,1.3fr) 100px minmax(140px,1fr);align-items:center;gap:10px;padding:11px 16px}
.head{color:var(--dim);font-size:12px;background:var(--primary-background-color,#f4f7fa)}
details,footer{border-top:1px solid var(--line)}summary{list-style:none}summary::-webkit-details-marker{display:none}
time,.tx{font-variant-numeric:tabular-nums;font-size:13px}
.dir{padding:3px 8px;justify-self:start;border-radius:6px;font-size:12px;font-weight:600;background:#d9f6ec;color:#075c4b}
.rx{background:#deebff;color:#174e94}summary strong{font-weight:550;overflow-wrap:anywhere}
.summary{display:flex;justify-content:space-between;align-items:center;color:var(--dim);gap:8px;overflow-wrap:anywhere}
.summary:after{content:"⌄"}details[open] .summary:after{content:"⌃"}
pre{background:var(--primary-background-color,#f3f6f9);padding:16px;margin:0 14px 14px;overflow:auto;border-radius:10px;font-size:13px}
#error{color:var(--error-color,#b42c29)}#error:empty{display:none}#note{margin-top:8px}
[hidden]{display:none!important}.gap{padding:26px;text-align:center;color:var(--dim)}
@media(max-width:950px){.row{grid-template-columns:130px 103px 1fr 80px}.summary{grid-column:3/-1}.head{display:none}}
@media(max-width:680px){main{padding:10px}.charts{grid-template-columns:1fr;gap:10px;margin:10px 0}.group{gap:7px}.filters{grid-template-columns:repeat(2,minmax(0,1fr));padding:12px;gap:10px;margin-top:10px}.row{grid-template-columns:1fr auto;gap:5px 8px;padding:12px}.summary{grid-column:1/-1}.dir,.tx{justify-self:end}header{padding:6px 10px}input,select,button{padding:8px 6px}input[type=datetime-local]{width:100%;font-size:12px}.bar{gap:8px}article{padding:12px}canvas{height:142px}}
</style>
<header><button id="menu" aria-label="Seitenleiste umschalten">☰</button><h1>OCPP-Archiv</h1></header>
<main>
<div class="bar"><select id="entry" aria-label="Bridge"></select>
<div class="group"><label id="liveLabel"><input id="live" type="checkbox" checked>Live · 15 s</label><button id="refresh">Aktualisieren</button></div></div>
<section class="filters">
<label>Von<input id="start" type="datetime-local"></label><label>Bis (exklusiv)<input id="end" type="datetime-local"></label>
<label>Transaktion<select id="tx"><option value="">Alle Transaktionen</option></select></label>
<label>Nachrichtentyp<select id="action"><option value="">Alle Nachrichten</option></select></label>
<button id="reset">Filter zurücksetzen</button></section>
<div id="note" role="status">Archiv wird geladen …</div><p id="error" role="alert"></p>
<div class="charts">
<article><div class="bar"><h2>Ladeleistung</h2><b id="powerValue"></b></div><canvas id="power" aria-label="Ladeleistung in kW"></canvas><small id="powerInfo"></small></article>
<article><div class="bar"><h2>Zählerstand</h2><b id="energyValue"></b></div><canvas id="energy" aria-label="Übertragener Zählerstand in kWh"></canvas><small id="energyInfo"></small></article>
</div>
<section class="log"><div class="bar"><h2 id="count">Nachrichten</h2><div class="group"><button id="csv">CSV exportieren</button><button id="json">JSON exportieren</button></div></div>
<div class="row head"><span>Zeit</span><span>Richtung</span><span>Nachricht</span><span>Transaktion</span><span>Details</span></div>
<div id="rows"></div>
<footer><span id="page"></span><div class="group"><button id="prev">Neuere</button><button id="next">Ältere</button></div></footer>
</section></main>`;

const fmt=(v,n=3)=>v.toLocaleString("de-DE",{maximumFractionDigits:n});
const stamp=t=>new Date(t).toLocaleString("de-DE",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit"});
const cell=(tag,value,cls="")=>{
  const e=document.createElement(tag);e.className=cls;e.textContent=value;return e;
};
function options(el,items,first){
  const current=el.value;
  el.replaceChildren(...(first?[new Option(first,"")]:[]),...items.map(([id,text])=>new Option(text,id)));
  if([...el.options].some(o=>o.value===current))el.value=current;
}
class ArchivePanel extends HTMLElement{
  constructor(){
    super();this.attachShadow({mode:"open"}).innerHTML=markup;
    this.$=id=>this.shadowRoot.getElementById(id);
    this.version=0;this.historyIds=[null];this.rows=[];this.points=[];
    const $=this.$;
    $("menu").onclick=()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    for(const id of ["start","end","tx","action","entry"])$(id).onchange=()=>{
      if(id==="entry")$("tx").value=$("action").value="";
      this.reload();
    };
    $("reset").onclick=()=>{for(const id of ["start","end","tx","action"])$(id).value="";this.reload()};
    $("refresh").onclick=()=>this.reload();
    $("live").onchange=()=>{if($("live").checked)this.reload()};
    $("next").onclick=()=>{this.historyIds.push(this.cursor);this.load()};
    $("prev").onclick=()=>{this.historyIds.pop();this.load()};
    for(const id of ["json","csv"])$(id).onclick=()=>this.download(id);
    this.resize=new ResizeObserver(()=>this.draw());
  }
  set hass(value){this.ha=value;this.init()}
  connectedCallback(){this.init()}
  disconnectedCallback(){
    clearInterval(this.timer);this.resize.disconnect();this.active=false;this.version++;
  }
  init(){
    if(!this.isConnected||!this.ha||this.active)return;
    this.active=true;this.resize.observe(this.$("power"));this.reload();
    this.timer=setInterval(()=>{
      if(!document.hidden&&this.$("live").checked&&!this.busy&&!this.exporting&&this.historyIds.length===1)this.load();
    },15000);
  }
  async request(data){
    const res=await this.ha.callWS({type:"call_service",domain:"goe_ocpp_bridge",service:"get_archive",service_data:data,return_response:true});
    return res.response;
  }
  reload(){this.historyIds=[null];this.load()}
  filters(){
    const $=this.$, f={entry_id:$("entry").value};
    for(const k of ["start","end"])if($(k).value)f[k]=new Date($(k).value).toISOString();
    if(f.start&&f.end&&f.start>=f.end)throw Error("Das Ende muss nach dem Beginn liegen.");
    if($("tx").value)f.transaction_id=Number($("tx").value);
    return f;
  }
  controls(){
    const $=this.$;
    $("prev").disabled=this.busy||this.historyIds.length===1;
    $("next").disabled=this.busy||!this.cursor;
    for(const id of ["csv","json"])$(id).disabled=this.busy||this.exporting||!this.rows.length;
  }
  async load(){
    const $=this.$, v=++this.version;
    this.busy=true;this.controls();$("error").textContent="";
    try{
      const {entries}=await this.request({list_entries:true});
      if(v!==this.version)return;
      options($("entry"),entries.map(e=>[e.id,e.title]));
      if(!entries.length)throw Error("Keine aktive Bridge gefunden.");
      const base=this.filters(), f={...base};
      if($("action").value)f.action=$("action").value;
      const before=this.historyIds.at(-1);
      const [overview,page]=await Promise.all([this.request({...base,overview:true}),
        this.request({...f,limit:50,...(before?{before_id:before}:{})})]);
      if(v!==this.version)return;
      options($("tx"),overview.transactions.map(id=>[id,"#"+id]),"Alle Transaktionen");
      options($("action"),overview.actions.map(id=>[id,id]),"Alle Nachrichten");
      this.points=overview.points;this.rows=page.records;this.cursor=page.next_before_id;this.applied=f;
      if(!before)this.total=page.matching;
      $("note").textContent="Letzte 7 Tage · "+Intl.DateTimeFormat().resolvedOptions().timeZone+
        " · Stand "+new Date().toLocaleTimeString("de-DE")+(before?" · Live pausiert":"")+
        (overview.samples>overview.points.length?" · Kurven aus "+fmt(overview.samples)+" Messungen verdichtet":"");
      $("count").textContent=fmt(this.total)+" Nachrichten";
      $("page").textContent="Seite "+this.historyIds.length+" · "+this.rows.length+" Einträge";
      this.renderRows();this.draw();
    }catch(err){
      if(v!==this.version)return;
      this.points=[];this.rows=[];this.cursor=null;this.draw();this.renderRows();
      $("count").textContent="Nachrichten";$("page").textContent=$("note").textContent="";
      $("error").textContent=err.message||"Archiv konnte nicht geladen werden.";
    }finally{if(v===this.version){this.busy=false;this.controls()}}
  }
  renderRows(){
    const root=this.$("rows"),open=new Set([...root.querySelectorAll("details[open]")].map(e=>e.dataset.id));
    root.replaceChildren();
    if(!this.rows.length)root.append(cell("div","Keine Nachrichten für diese Auswahl.","gap"));
    for(const r of this.rows){
      const d=document.createElement("details"),s=document.createElement("summary");
      d.dataset.id=r.id;d.open=open.has(String(r.id));s.className="row";
      const rx=r.direction==="RX",data=r.data;
      const samples=data.meterValue?.[0]?.sampledValue;
      const reading=Array.isArray(samples)?samples.map(m=>m?.value+" "+m?.unit).join(" · "):"";
      const detail=data.status||data.idTagInfo?.status||reading||
        (data.meterStart!=null?data.meterStart+" Wh":data.meterStop!=null?data.meterStop+" Wh":data.reason||"JSON");
      s.append(cell("time",stamp(r.time)),cell("span",rx?"↓ Empfang":"↑ Versand",rx?"dir rx":"dir"),
        cell("strong",r.action),cell("span",r.transaction_id==null?"–":"#"+r.transaction_id,"tx"),cell("span",detail,"summary"));
      d.append(s,cell("pre",JSON.stringify(r,null,2)));root.append(d);
    }
  }
  draw(){
    for(const key of ["power","energy"]){
      const canvas=this.$(key),w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w||!h)continue;
      const ctx=canvas.getContext("2d"),ratio=devicePixelRatio||1;
      canvas.width=w*ratio;canvas.height=h*ratio;ctx.scale(ratio,ratio);
      const points=this.points.filter(p=>Number.isFinite(p[key])),unit=key==="power"?" kW":" kWh";
      const label=this.$(key+"Value"),info=this.$(key+"Info");
      ctx.fillStyle=getComputedStyle(info).color;ctx.font="12px system-ui";ctx.textAlign="center";
      canvas.onpointermove=canvas.onpointerleave=null;
      if(!points.length){
        label.textContent="–";info.textContent="";
        ctx.fillText("Keine Messwerte im Zeitraum",w/2,h/2);continue;
      }
      const first=points[0],last=points.at(-1),values=points.map(p=>p[key]);
      let lo=Math.min(...values),hi=Math.max(...values);
      if(key==="power")lo=Math.min(lo,0);
      if(lo===hi){lo-=0.001;hi+=0.001}
      const left=Math.max(...[lo,hi,(lo+hi)/2].map(n=>ctx.measureText(fmt(n)).width))+12;
      const right=w-8,bottom=h-28;
      const x=p=>first.t===last.t?(left+right)/2:left+(p.t-first.t)/(last.t-first.t)*(right-left);
      const y=p=>bottom-(p[key]-lo)/(hi-lo)*(bottom-15);
      ctx.textAlign="right";
      for(let j=0;j<=2;j++){
        const py=15+(bottom-15)*j/2;
        ctx.fillText(fmt(hi-(hi-lo)*j/2),left-9,py+4);
        ctx.strokeStyle=getComputedStyle(this.$("rows")).color;ctx.globalAlpha=.12;
        ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(right,py);ctx.stroke();ctx.globalAlpha=1;
      }
      const time=p=>new Date(p.t).toLocaleString("de-DE",{...(last.t-first.t>=86400000?{day:"2-digit",month:"2-digit"}:{}),hour:"2-digit",minute:"2-digit"});
      ctx.fillText(time(last),right,h-6);
      if(last.t>first.t){ctx.textAlign="left";ctx.fillText(time(first),left,h-6)}
      ctx.strokeStyle=key==="power"?"#079e99":"#5286e6";ctx.lineWidth=2.3;ctx.lineJoin="round";
      ctx.beginPath();points.forEach((p,i)=>{
        if(!i||p.t-points[i-1].t>Math.max(300000,3*(last.t-first.t)/points.length))ctx.moveTo(x(p),y(p));
        else ctx.lineTo(x(p),y(p));
      });ctx.stroke();ctx.fillStyle=ctx.strokeStyle;
      for(const p of points){ctx.beginPath();ctx.arc(x(p),y(p),points.length<40?2.5:1.2,0,Math.PI*2);ctx.fill()}
      const show=p=>{label.textContent=fmt(p[key])+unit;info.textContent="Messzeit "+stamp(p.t)};
      show(last);canvas.onpointerleave=()=>show(last);
      canvas.onpointermove=e=>show(points.reduce((best,p)=>Math.abs(x(p)-e.offsetX)<Math.abs(x(best)-e.offsetX)?p:best));
    }
  }
  async download(type){
    const $=this.$,f={...this.applied},pieces=[],csv=type==="csv";
    this.exporting=true;this.controls();
    const quote=s=>'"'+String(s??"").replaceAll('"','""')+'"';
    pieces.push(csv?"\uFEFFid;time;direction;action;transaction_id;pair;data\r\n":"[");
    let n=0,cursor=null;
    try{
      do{
        const page=await this.request({...f,limit:250,...(cursor?{before_id:cursor}:{})});
        for(const r of page.records){
          pieces.push(csv?[r.id,r.time,r.direction,r.action,r.transaction_id,r.pair,JSON.stringify(r.data)].map(quote).join(";")+"\r\n":(n?",":"")+JSON.stringify(r));
          n++;
        }
        cursor=page.next_before_id;
        $("note").textContent=fmt(n)+" Nachrichten exportiert …";
      }while(cursor&&this.isConnected);
      if(!this.isConnected)return;
      if(!csv)pieces.push("]");
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob(pieces,{type:csv?"text/csv;charset=utf-8":"application/json"}));
      link.download="ocpp-"+(f.transaction_id??"archiv")+"-"+Date.now()+"."+type;
      link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      $("note").textContent=fmt(n)+" Nachrichten als "+type.toUpperCase()+" exportiert";
    }catch(err){$("error").textContent="Export fehlgeschlagen: "+err.message}
    finally{this.exporting=false;this.controls()}
  }
}
if(!customElements.get("goe-ocpp-archive"))customElements.define("goe-ocpp-archive",ArchivePanel);

