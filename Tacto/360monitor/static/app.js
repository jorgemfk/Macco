"use strict";
const $=id=>document.getElementById(id), show=(id,v)=>{$(id).textContent=typeof v==="string"?v:JSON.stringify(v,null,2)};
const el=(tag,txt,cl)=>{let e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cl)e.className=cl;return e};
let current=null;
$("token").value=sessionStorage.getItem("hexapod_v3_token")||"";
$("saveToken").onclick=()=>{sessionStorage.setItem("hexapod_v3_token",$("token").value);show("feedback","Token guardado en esta pestaña.")};
async function act(action,extra={}){
 try{
  let r=await fetch("/api/action",{method:"POST",headers:{"Content-Type":"application/json","X-Token":$("token").value},body:JSON.stringify({action,...extra})}),d=await r.json();
  $("feedback").className="feedback"+(!r.ok?" error":"");
  show("feedback",!r.ok?r.status+" · "+d.error:d.vector?"Vector aceptado "+d.vector.join(", "):"Acción aceptada");
 }catch(e){$("feedback").className="feedback error";show("feedback","Sin respuesta del servidor: "+e)}
}
document.querySelectorAll("[data-action]").forEach(b=>b.onclick=()=>act(b.dataset.action));
document.querySelectorAll("[data-dir]").forEach(b=>b.onclick=()=>act("move",{direction:b.dataset.dir}));
$("restore").onclick=()=>{if($("history").value!==""&&confirm("¿Restaurar generación en modo observación?"))act("restore",{generation:Number($("history").value)})};
const radians=a=>a*Math.PI/180;
function radar(s){
 const c=$("radar").getContext("2d"),cx=260,cy=260,R=218,scale=R/400;
 c.clearRect(0,0,520,520);
 let step=s.config.autonomous_heading_step;
 for(let [a,r] of Object.entries(s.headings)){
  a=Number(a);c.beginPath();c.moveTo(cx,cy);c.arc(cx,cy,R,radians(a-step/2-90),radians(a+step/2-90));c.closePath();
  c.fillStyle=r.allowed?"#234638":r.code==="unknown"||r.code==="sensor_stale"?"#303940":"#492934";c.fill();
 }
 c.strokeStyle="#5c747b";c.lineWidth=.65;
 for(let cm of [100,200,300,400]){c.beginPath();c.arc(cx,cy,cm*scale,0,2*Math.PI);c.stroke()}
 for(let i=0;i<12;i++){let a=radians(i*30-15);c.beginPath();c.moveTo(cx,cy);c.lineTo(cx+R*Math.sin(a),cy-R*Math.cos(a));c.stroke()}
 c.font="11px system-ui";c.textAlign="center";c.textBaseline="middle";c.fillStyle="#c1ced4";
 for(let i=0;i<12;i++){let a=radians(i*30);c.fillText("S"+String(i).padStart(2,"0"),cx+(R+13)*Math.sin(a),cy-(R+13)*Math.cos(a))}
 for(let [a,t] of [[0,"F"],[90,"D"],[180,"A"],[270,"I"]]){let b=radians(a);c.font="bold 13px system-ui";c.fillText(t,cx+248*Math.sin(b),cy-248*Math.cos(b))}
 function dots(points,color){for(let [a,r] of points){if(r>400)continue;let b=radians(a);c.fillStyle=typeof color==="function"?color(r):color;c.fillRect(cx+r*scale*Math.sin(b)-1,cy-r*scale*Math.cos(b)-1,2.5,2.5)}}
 dots(s.scan,r=>r<s.config.hard_stop_cm?"#ff7d86":r<s.config.clearance_cm?"#f0c17f":"#b9edc9");
 dots(s.masked_scan,"#ffbd42");
 for(let [r,col] of [[s.config.hard_stop_cm,"#ff7987"],[s.config.clearance_cm,"#f3bf6b"]]){c.strokeStyle=col;c.lineWidth=1.4;c.setLineDash([5,4]);c.beginPath();c.arc(cx,cy,r*scale,0,2*Math.PI);c.stroke();c.setLineDash([])}
 c.fillStyle="#f1f6f8";c.beginPath();c.moveTo(cx,cy-10);c.lineTo(cx-7,cy+8);c.lineTo(cx+7,cy+8);c.closePath();c.fill();
 if(Array.isArray(s.direction)){let [x,y]=s.direction,m=Math.hypot(x,y);if(m){let len=R*.65*m/20,tx=cx+x/m*len,ty=cy-y/m*len;
  c.strokeStyle="#6be3ff";c.lineWidth=3;c.beginPath();c.moveTo(cx,cy);c.lineTo(tx,ty);c.stroke();c.fillStyle="#6be3ff";c.beginPath();c.arc(tx,ty,5,0,2*Math.PI);c.fill()}}
}
let joy=$("joystick"),jc=joy.getContext("2d"),drag=false,jv=[0,0];
function drawJoy(){jc.clearRect(0,0,240,240);jc.strokeStyle="#4f6572";jc.lineWidth=1;
 for(let r of [50,100]){jc.beginPath();jc.arc(120,120,r,0,Math.PI*2);jc.stroke()}
 jc.beginPath();jc.moveTo(20,120);jc.lineTo(220,120);jc.moveTo(120,20);jc.lineTo(120,220);jc.stroke();
 jc.fillStyle="#6bcddd";jc.beginPath();jc.arc(120+jv[0]*5,120-jv[1]*5,9,0,Math.PI*2);jc.fill();
 show("vector","X="+jv[0]+" · Y="+jv[1]+" · magnitud "+Math.hypot(...jv).toFixed(1));
}
function point(e){let r=joy.getBoundingClientRect(),x=((e.clientX-r.left)/r.width*240-120)/5,y=(120-(e.clientY-r.top)/r.height*240)/5,m=Math.hypot(x,y);
 if(m>20){x*=20/m;y*=20/m}jv=[Math.round(x),Math.round(y)];drawJoy()}
joy.onpointerdown=e=>{if(!current||current.mode!=="manual"||current.stop_pending)return;drag=true;joy.setPointerCapture(e.pointerId);point(e)};
joy.onpointermove=e=>{if(drag)point(e)};
joy.onpointerup=e=>{if(!drag)return;point(e);drag=false;act("move",{x:jv[0],y:jv[1]});jv=[0,0];drawJoy()};
joy.onpointercancel=()=>{if(drag){drag=false;jv=[0,0];drawJoy();act("stop")}};drawJoy();
function render(s){
 current=s;
 $("status").className="statusbar"+(s.physical?" physical":"");
 show("status",(s.physical?"MOVIMIENTO FÍSICO HABILITADO":"SIN MOVIMIENTO FÍSICO")+" · "+s.source+" · LiDAR "+s.sensor+" · "+s.safe_headings+"/"+Object.keys(s.headings).length+" rumbos permitidos · V"+s.version);
 show("mode",({auto:"AUTÓNOMO",manual:"MANUAL",observe:"OBSERVACIÓN"})[s.mode]||s.mode);
 show("age",s.age==null?"Sin lectura":s.age+" s");radar(s);
 show("mask","Perímetro "+s.config.hard_stop_cm+" cm · trayectoria "+s.config.clearance_cm+" cm · máscara "+(s.config.self_mask_enabled?"ACTIVA":"desactivada")+" · "+s.masked_scan.length+" puntos filtrados");
 $("sectorGrid").replaceChildren(...s.sectors.map((v,i)=>{
  let cl=s.minima[i]!=null&&s.minima[i]<s.config.hard_stop_cm?"bad":v==null?"":v<s.config.clearance_cm?"bad":"clear";
  let e=el("div",undefined,"sector "+cl);
  e.append(el("span","S"+String(i).padStart(2,"0")+" · "+i*30+"°"),el("strong",v==null?"?":v.toFixed(1)+" cm"),el("small","Bruto "+(s.raw_sectors[i]??"?")+" · n="+s.sector_counts[i]));return e}));
 for(let id of ["auto","manual","observe"])$(id).classList.toggle("selected",s.mode===id);
 document.querySelectorAll("[data-dir]").forEach(b=>b.disabled=s.mode!=="manual"||s.stop_pending);
 $("decision").className="notice"+(!["clear","rest","observe","manual","auto"].includes(s.decision.code)||s.stop_pending?" bad":"");
 show("decision",s.stop_pending?"STOP pendiente: movimiento inhibido":s.decision.reason);
 show("activeVector",s.direction?"("+s.direction.join(", ")+")":"(0, 0)");
 show("commands",String(s.commands));show("lastCommand",s.last_command||"—");
 show("generation","Generación "+s.generation);show("brainName",s.brain.name);show("expression",s.brain.expression);
 show("rest",(s.brain.rest_probability*100).toFixed(0)+"%");show("elapsed",s.elapsed+" s");show("experience",s.experience);
 let vals=Object.entries(s.scores).sort((a,b)=>b[1]-a[1]),lo=Math.min(...vals.map(x=>x[1])),hi=Math.max(...vals.map(x=>x[1]));
 $("scores").replaceChildren(...vals.map(([a,v])=>{let e=el("div",undefined,"score"),b=el("div",undefined,"bar"),i=el("i");i.style.width=(hi===lo?100:5+95*(v-lo)/(hi-lo))+"%";b.append(i);e.append(el("span",a+"°"),b,el("span",v.toFixed(3)));return e}));
 if(!vals.length)$("scores").append(el("span","Sin puntuaciones disponibles","muted"));
 let h=$("history"),old=h.value;
 if(h.options.length!==s.history.length){h.replaceChildren(...s.history.map(x=>new Option(x.generation+" — "+x.brain.name,x.generation)));if(old!=="")h.value=old;else h.value=String(s.generation)}
 show("mutStatus",({idle:"En espera",generating:"Generando",correcting:"Corrigiendo",validated:"Validado",exhausted:"Agotado"})[s.mutation]||s.mutation);
 show("model",s.config.model+" · Hailo local");show("attempt",s.attempt+" / "+(s.config.correction_attempts+1));$("progress").max=s.config.correction_attempts+1;$("progress").value=s.attempt;
 show("evolution",s.enabled?"Activa":"Pausada");show("toggle",s.enabled?"Pausar evolución":"Activar evolución");
 show("busy",s.llm_busy?"Solicitud local en curso. Cancelar descarta el resultado; espera a que finalice.":"");
 show("mutationRule","Cada "+s.config.mutation_seconds+" s o "+s.config.mutation_movements+" movimientos; intervalo mínimo "+s.config.minimum_interval+" s.");
 show("pending",s.pending||"—");
 $("diagnostics").replaceChildren(...[["LiDAR",s.sensor_error],["TCP",s.tcp_error,s.tcp_status],["Qwen",s.llm_error],["Control / ejecución",s.control_error],["Persistencia",s.storage_error]].map(([name,error,status])=>{
  let e=el("div",undefined,error?"error":"");e.append(el("b",name),el("span",error||status||"Sin error reportado"));return e}));
 $("events").replaceChildren(...s.events.slice(0,60).map(e=>{let row=el("div",undefined,"event");row.append(el("span",e.time),el("b",e.kind),el("span",e.error||(e.direction?JSON.stringify(e.direction)+" · "+e.command:e.brain?e.brain.name:"")));return row}));
}
async function refresh(){try{let r=await fetch("/api/state",{cache:"no-store"});if(!r.ok)throw Error(r.status);let s=await r.json();if(!s.version||!s.version.startsWith("3."))throw Error("Servidor no es V3");render(s)}catch(e){current=null;show("status","Monitor desconectado · "+e);document.querySelectorAll("[data-dir]").forEach(b=>b.disabled=true)}finally{setTimeout(refresh,500)}}
refresh();
