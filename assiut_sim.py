"""Assiut Smart Pandemic Simulation (BAS221). Run this file: the browser opens.
Ch.2 distributions, Ch.3 M/M/c FIFO queue, Ch.4 periodic-review inventory.
All numbers are illustrative, not real health data."""
import heapq, json, math, os, random, webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

# The 11 markaz, north to south: (name, patients per hour)
CENTERS = [("Dairut",16),("El Qusiya",14),("Manfalut",15),("Abnub",12),("El Fath",10),("Assiut",20),
           ("Sahel Selim",7),("Abu Tig",11),("El Badari",10),("Sidfa",8),("El Ghanayem",7)]
MU, N, L, Z = 8, 24, 5, 1.65          # service rate, review period, lead time, safety factor

def exp_time(rate):                   # inverse-transform method (Ch.2)
    return -math.log(1 - random.random()) / rate

def mmc(lam, c, mu=MU):               # theoretical Lq and Wq(min) (Ch.3)
    a, rho = lam / mu, lam / (c * mu)
    if rho >= 1: return None
    s = sum(a**n / math.factorial(n) for n in range(c))
    t = a**c / math.factorial(c)
    lq = t * rho / (1 - rho)**2 / (s + t / (1 - rho))
    return lq, lq / lam * 60

class Sim:
    def __init__(self, c=3, surge=1.0, smart=0, seed=1, lead=L):
        self.lead, self.hist, self.rng = lead, [], random.Random(7)
        self.line, self.desks, self.pid = deque(), [None]*c, 0   # waiting line, providers
        self.extra = {k: dict(stock=v, R=r, Q=v, onorder=0, due=0) for k, r, v in (('serum',28,764),('vaccine',40,936))}
        random.seed(seed)
        self.c, self.surge, self.smart, self.t = c, surge, smart, 0.0
        self.central, self.ministry, self.events, self.n = 15000, False, [], 0
        self.units = []
        for i, (name, lam) in enumerate(CENTERS):
            M = math.ceil(lam*(N+L) + Z*math.sqrt(lam*(N+L)))   # order-up-to level
            self.units.append(dict(name=name, lam=lam, M=M, s=math.ceil(lam*L*1.5),
                stock=M, onorder=0, q=deque(), busy=0, served=0, short=0, wait=0.0, orders=0))
            self.push(exp_time(lam*surge), "arrive", i)
        self.push(N, "review", 0)

    def push(self, t, kind, i, qty=0):
        self.n += 1
        heapq.heappush(self.events, (t, self.n, kind, i, qty))

    def order(self, i):               # central store ships only what it has
        u = self.units[i]
        qty = min(u["M"] - u["stock"] - u["onorder"], self.central)
        if qty <= 0: return
        self.central -= qty; u["onorder"] += qty; u["orders"] += 1
        u['due'] = self.t + self.lead
        self.push(u['due'], "deliver", i, qty)
        if self.central < 8000 and not self.ministry:
            self.ministry = True
            self.push(self.t + 24, "ministry", 0, 12000)

    def use_extra(self, kind):        # (Q,R) policy for serum and vaccine
        if kind == "kit": return
        e = self.extra[kind]
        e['stock'] = max(0, e['stock'] - 1)
        if e['stock'] <= e['R'] and not e['onorder']:
            e['onorder'], e['due'] = e['Q'], self.t + self.lead

    def start(self, i):               # FIFO: first in, first out (no stack)
        u = self.units[i]
        while u["q"] and u["busy"] < self.c:
            u["wait"] += self.t - u["q"].popleft()
            u["busy"] += 1
            if u["stock"] > 0: u["stock"] -= 1
            else: u["short"] += 1
            u["served"] += 1
            desk = 0
            if i == 5:                    # first in line goes to a free provider
                desk = self.desks.index(None)
                self.desks[desk] = self.line.popleft()
                self.use_extra(self.desks[desk][1])
            self.push(self.t + exp_time(MU), "leave", i, desk)
        if self.smart and u["stock"] <= u["s"] and not u["onorder"]:
            self.order(i)             # early-warning emergency order

    def run(self, hours):
        end = self.t + hours
        while self.events[0][0] <= end:
            self.t, _, kind, i, qty = heapq.heappop(self.events)
            u = self.units[i]
            if kind == "arrive":
                u["q"].append(self.t)
                if i == 5:
                    self.pid += 1
                    x = self.rng.random()
                    self.line.append((self.pid, "serum" if x < 0.2 else "vaccine" if x < 0.5 else "kit"))
                self.push(self.t + exp_time(u["lam"]*self.surge), "arrive", i)
                self.start(i)
            elif kind == "leave":
                u["busy"] -= 1
                if i == 5: self.desks[qty] = None
                self.start(i)
            elif kind == "deliver":
                u["stock"] += qty; u["onorder"] -= qty
            elif kind == "ministry":
                self.central += qty; self.ministry = False
            else:
                for j in range(len(self.units)): self.order(j)
                self.push(self.t + N, "review", 0)
        self.t = end
        for e in self.extra.values():
            if e['onorder'] and e['due'] <= end:
                e['stock'] += e['onorder']; e['onorder'] = 0
        self.hist = [p for p in self.hist if p[0] > end - 240] + [(end, self.units[5]['stock'])]

    def state(self):
        units = [dict(u, q=len(u["q"]), wait=60*u["wait"]/max(1, u["served"])) for u in self.units]
        lam = 20*self.surge           # Assiut city: cost-based design (Ch.3)
        design = []
        for c in range(1, 8):
            r = mmc(lam, c)
            if r: design.append((c, round(r[1], 1), round(c*100 + (r[0] + lam/MU)*50)))
        return dict(t=self.t, central=self.central, ministry=self.ministry,
                    units=units, c=self.c, design=design, lead=self.lead, lam=lam, hist=self.hist,
                    extra=self.extra, line=list(self.line)[:10],
                    waits=[round(60*(self.t - a)) for a in list(self.units[5]['q'])[:10]], desks=self.desks, bench=[mmc(lam, 3), mmc(lam, 4)])

DASH = """<style>#D{direction:ltr;display:grid;grid-template-columns:1.5fr 1.3fr 1fr;gap:10px;font-size:13px}
.p{background:#121d31;border:1px solid #2b4263;border-radius:8px;padding:10px;margin-bottom:10px}.p h4{margin:0 0 8px}
.r{display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap}.big{font-size:24px;font-weight:700}
#D button{background:#16223a;color:#e6edf7;border:1px solid #2b4263;border-radius:5px}#D button.on{background:#14532d}
#D table{width:100%}#D svg{width:100%}@media(max-width:900px){#D{grid-template-columns:1fr}}</style>
<div class="p r" dir=ltr><b class=big>SMART PANDEMIC MANAGEMENT &amp; LOGISTICS COMMAND (v5)</b><span id=k_time></span><span id=k_sc></span><span id=k_top></span></div>
<div class=p dir=ltr><div class=r><h4>ASSIUT CENTER - LIVE PATIENT QUEUE (First In, First Out)</h4><button onclick="load('/crowd')" style="background:#7c2d12;color:#fff;border:0;border-radius:6px">+ Add crowd (8 patients)</button></div><svg id=k_q viewBox="0 0 1100 360" style="width:100%"><g id=k_bg></g><g id=k_pt></g></svg></div>
<div id=D><div><div class=p><h4>ASSIUT GOVERNORATE NETWORK &amp; TWO-ECHELON DISTRIBUTION MAP</h4><small>Click a center to empty its store and send a truck. Blue: delivering, grey: returning.</small><svg id=k_map viewBox="0 0 500 520"></svg></div><div class="p r" id=k_kpi></div></div>
<div><div class=p><h4>Resource Stock &amp; Live Supply Levels</h4><div id=k_res></div></div><div class=p><h4>GOVERNORATE CENTRAL WAREHOUSE</h4><div id=k_wh></div></div></div>
<div><div class=p><h4>240-HOUR TREATMENT STOCK AND FORECAST</h4><svg id=k_ch viewBox="0 0 330 200"></svg></div><div class=p><h4>BENCHMARKING (M/M/c theory)</h4><table id=k_bn></table></div><div class=p><h4>SIMULATION CONTROLLER &amp; WALKTHROUGH</h4><div id=k_st></div><p id=k_ex></p></div></div></div><hr>
<script>
let LEAD=5,SC=0;const E=i=>document.getElementById(i);
const SCN=[["NORMAL",1,3,5],["DEMAND SURGE",1.3,4,5],["SUPPLY DELAY",1,3,12],["PANDEMIC SPIKE",1.6,5,5]];
function scen(i){SC=i;E("surge").value=SCN[i][1];E("c").value=SCN[i][2];LEAD=SCN[i][3];reset()}
const STEPS=[["THE SYSTEM","One central warehouse serves 11 centers."],["THE QUEUE","Random Poisson arrivals, served first in, first out."],["STOCK AND REORDER","Kits: periodic review. Serum and vaccine: (Q,R)."],["TWO-ECHELON DISTRIBUTION","Center orders from warehouse; warehouse orders from ministry."],["SIMULATION AND THEORY","M/M/c long-run values are the reference for the simulation."]];
function step(i){E("k_ex").textContent=STEPS[i][1];[...E("k_st").children].forEach((b,j)=>b.className=i==j?"on":"")}
// approximate positions, north to south
const XY=[[55,40],[60,105],[140,165],[255,185],[300,230],[215,255],[360,330],[300,345],[420,385],[350,420],[290,475]];
function bar(p,col){return `<div class=bar><i style="width:${Math.min(100,p)}%;background:${col}"></i></div>`}
let SNAP=null,STAMP=0;
function truck(x,y,left,back){return `<g transform="translate(${x} ${y}) scale(${left?-1:1} 1)"><rect x="-15" y="-9" width="19" height="14" rx="2" fill="${back?"#64748b":"#22d3ee"}"/><path d="M4 -5h7l5 6v4H4z" fill="#e6edf7"/><circle cx="-8" cy="7" r="3.5" fill="#fff"/><circle cx="9" cy="7" r="3.5" fill="#fff"/></g>`}
function animate(now){const s=SNAP,g=E("k_tr");if(s&&g){const t=s.t+(on?Math.min(1,(now-STAMP)/500)*E("h").value:0),[hx,hy]=XY[5];let h="";
s.units.forEach((u,i)=>{if(i==5||u.due===undefined)return;const back=t>=u.due,f=back?1-(t-u.due)/s.lead:1-(u.due-t)/s.lead;
if(f<0||f>1)return;const [x,y]=XY[i];h+=truck(hx+(x-hx)*f,hy+(y-hy)*f,(x<hx)!=back,back)});g.innerHTML=h}requestAnimationFrame(animate)}
requestAnimationFrame(animate);
document.addEventListener("pointerdown",e=>{const n=e.target.closest("[data-i]");if(n)load("/drain?i="+n.dataset.i)});
const COL={kit:"#22d3ee",serum:"#3b82f6",vaccine:"#a78bfa"};
function tx(x,y,t,c="#9fb3cc",z=12){return `<text x="${x}" y="${y}" fill="${c}" font-size="${z}">${t}</text>`}
function drawQueue(s){const u=s.units[5],n=u.q,h=300/s.c,[st,col]=n>=8?["CROWDED","#ef4444"]:n>=3?["BUSY","#f59e0b"]:["SMOOTH","#22c55e"];
const box=(x,y,w,ht,f,k)=>`<rect x="${x}" y="${y}" width="${w}" height="${ht}" rx="12" fill="${f}" stroke="${k}"/>`;
let b=box(10,8,190,36,col,col)+tx(24,32,"&#9679; "+st,"#06121f",18)+tx(220,32,`Waiting: ${n}   |   Discharged: ${u.served-u.busy}   |   Average wait: ${u.wait.toFixed(1)} min`,"#e6edf7",16);
b+=box(10,100,830,150,"#0e1a2e",col)+tx(24,92,"ENTRANCE &#8594; join at the back","#9fb3cc",13)+tx(690,92,"FRONT: next to be served &#8594;",col,13);
for(let i=0;i<10;i++)b+=`<ellipse cx="${790-i*78}" cy="222" rx="24" ry="6" fill="#24344f"/>`+tx(784-i*78,243,i+1,"#64748b",11);
b+=box(10,100,Math.min(1,n/10)*830,5,col,col)+(n>10?tx(20,272,`+ ${n-10} more outside the door`,col,15):"");
for(let i=0;i<s.c;i++){const d=s.desks[i],y=55+i*h;b+=box(900,y,190,h-8,d?"#123044":"#111c2e",d?"#22d3ee":"#334155")+tx(912,y+h/2-4,"Provider "+(i+1),"#e6edf7",14)+tx(912,y+h/2+13,d?"&#9679; serving":"&#9675; free",d?"#22d3ee":"#22c55e",12)}
["Treatment kit","Serum","Vaccine"].forEach((l,i)=>b+=`<circle cx="${20+i*150}" cy="300" r="7" fill="${Object.values(COL)[i]}"/>`+tx(34+i*150,305,l));
b+=tx(20,340,`Arrival rate &#955; = ${s.lam.toFixed(0)}/h     Service rate &#956; = 8/h per provider     Providers c = ${s.c}     Load &#961; = ${(100*s.lam/(8*s.c)).toFixed(0)}%`,"#9fb3cc",14);
E("k_bg").innerHTML=b;const live={};
s.line.forEach((p,i)=>live[p[0]]=[p[1],790-i*78,180,s.waits[i]+" min",1]);
s.desks.forEach((p,i)=>{if(p)live[p[0]]=[p[1],1055,55+i*h+(h-8)/2,"",Math.min(1,(h-8)/85)]});
const g=E("k_pt");
for(const el of [...g.children]){if(!live[el.id.slice(2)]&&!el.dataset.out){el.dataset.out=1;el.style.opacity=0;el.style.transform="translate(1095px,330px)";setTimeout(()=>el.remove(),500)}}
for(const id in live){const [k,x,y,w,z]=live[id];let el=E("pt"+id);
if(!el){g.insertAdjacentHTML("beforeend",`<g id="pt${id}" style="transition:.45s;transform:translate(20px,180px)"><circle cy="-30" r="12" fill="${COL[k]}"/><path d="M-19 34V4Q-19 -15 0 -15T19 4V34Z" fill="${COL[k]}"/><text y="10" text-anchor="middle" font-size="13" font-weight="700" fill="#06121f">#${id}</text><text y="28" text-anchor="middle" font-size="10" fill="#06121f"></text></g>`);el=E("pt"+id);el.getBoundingClientRect()}
el.lastElementChild.textContent=w;el.style.transform=`translate(${x}px,${y}px) scale(${z})`}}
function dash(s){const a=s.units[5],day=Math.floor(s.t/24)+1;
const served=s.units.reduce((n,u)=>n+u.served,0),short=s.units.reduce((n,u)=>n+u.short,0),util=Math.min(100,s.lam/(s.c*8)*100);
E("k_time").textContent=`SIM TIME: Day ${day}, hour ${Math.floor(s.t%24)}`;
E("k_sc").innerHTML=SCN.map((x,i)=>`<button class="${i==SC?"on":""}" onclick="scen(${i})">${x[0]}</button>`).join("");
E("k_top").textContent=`PROVIDERS: ${s.c} | DEMAND: ${E("surge").value}x | ACTIVE CENTERS: ${s.units.filter(u=>u.stock>0).length}/11`;
const [hx,hy]=XY[5];let m=`<path d="M20 0 C60 130 190 170 225 260 S340 400 300 520" fill="none" stroke="#1d4ed8" stroke-width="10" opacity=".4"/>`;
s.units.forEach((u,i)=>{const [x,y]=XY[i],col=u.stock==0?"#e05b5b":u.stock<=u.s?"#e0a33a":"#2dd4a0";
if(i!=5){m+=`<path d="M${hx} ${hy}L${x} ${y}" stroke="${col}" stroke-dasharray="5 4" opacity=".6"/>`;}
m+=`<g data-i="${i}" style="cursor:pointer"><circle cx="${x}" cy="${y}" r="${i==5?22:11}" fill="#0c1424" stroke="${col}" stroke-width="3"/><text x="${x}" y="${y+5}" text-anchor="middle" fill="${col}">${i==5?"🏭":"+"}</text><text x="${x+(i==5?-28:16)}" y="${y+4}" text-anchor="${i==5?"end":"start"}" fill="#e6edf7" font-size="13">${u.name} ${u.stock}</text></g>`});
E("k_map").innerHTML=m+'<g id="k_tr" style="pointer-events:none"></g>';SNAP=s;STAMP=performance.now();
E("k_kpi").innerHTML=[["SYSTEM UTILISATION",util.toFixed(1)+"%"],["AVG PATIENT WAIT",a.wait.toFixed(1)+" min"],["LEAD TIME",s.lead+" h"],["SUPPLY RELIABILITY",(100-100*short/Math.max(1,served)).toFixed(1)+"%"]].map(k=>`<span>${k[0]}<br><b class=big>${k[1]}</b></span>`).join("");
drawQueue(s);
E("k_res").innerHTML=[["Treatment kits",a.stock,a.M,a.s,"#e0a33a",a.onorder],["Serum doses",s.extra.serum.stock,792,28,"#2dd4a0",s.extra.serum.onorder],["Vaccine doses",s.extra.vaccine.stock,976,40,"#22d3ee",s.extra.vaccine.onorder]].map(r=>`<div class=r><span>${r[0]}</span><b style="color:${r[4]}">${r[1]} Units</b></div>${bar(100*r[1]/r[2],r[4])}<small>Reorder point: ${r[3]} | ${r[5]?"On order: "+r[5]:"No open order"}</small>`).join("");
E("k_wh").innerHTML=`Inventory: ${s.central} kits (${(s.central/200).toFixed(0)}% full)${bar(s.central/200,"#3b82f6")}Lead time: ${s.lead} hours | ${s.ministry?"Ministry order in transit":"No ministry order"}`;
const X=t=>30+(t-Math.max(0,s.t-240))*1.1,Y=v=>180-v/a.M*165;
const rate=s.lam,fc=Math.max(0,a.stock-rate*24);
E("k_ch").innerHTML=`<line x1="30" x2="325" y1="${Y(a.s)}" y2="${Y(a.s)}" stroke="#e0a33a" stroke-dasharray="4"/><polyline fill="none" stroke="#2dd4a0" stroke-width="2" points="${s.hist.map(p=>X(p[0])+","+Y(p[1])).join(" ")}"/><line x1="${X(s.t)}" y1="${Y(a.stock)}" x2="${X(s.t+24)}" y2="${Y(fc)}" stroke="#60a5fa" stroke-dasharray="4"/><g fill="#9fb3cc" font-size="10"><text x="0" y="15">${a.M}</text><text x="5" y="180">0</text><text x="30" y="196">actual (green) | reorder (orange) | forecast 24h (blue)</text></g>`;
const f=(b,k)=>b?(k<0?"":b[k].toFixed(2)):"unstable";
E("k_bn").innerHTML=`<tr><th><th>c = 3<th>c = 4</tr><tr><td>Utilisation${[3,4].map(n=>`<td>${(100*s.lam/(n*8)).toFixed(1)}%`).join("")}</tr><tr><td>Queue Lq<td>${f(s.bench[0],0)}<td>${f(s.bench[1],0)}</tr><tr><td>Wait Wq (min)<td>${f(s.bench[0],1)}<td>${f(s.bench[1],1)}</tr>`;
if(!E("k_st").innerHTML){E("k_st").innerHTML=STEPS.map((x,i)=>`<button style="display:block;width:100%;text-align:left" onclick="step(${i})">${i+1}: ${x[0]}</button>`).join("");step(0)}}
</script>"""

PAGE = """<!doctype html><html lang=en><meta charset=utf-8><title>Assiut Simulation</title>
<style>body{font-family:Segoe UI,Tahoma;background:#0c1424;color:#e6edf7;margin:16px}
#g{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.u{background:#16223a;border-radius:10px;padding:10px;border-top:5px solid}
.bar{height:10px;background:#2a3856;border-radius:5px}.bar i{display:block;height:100%;border-radius:5px}
button,select{padding:6px 12px;margin:3px}td,th{border:1px solid #2a3856;padding:4px 10px}</style>
""" + DASH + """<h2>Markaz details</h2>
<button onclick="on=!on">Start / Pause</button><button onclick="reset()">Reset</button>
Speed <select id=h><option value=.02>Very slow<option value=.05 selected>Slow<option value=.25>Medium<option value=1>Fast</select>
Demand <select id=surge><option value=1>Normal<option value=1.3>Surge +30%<option value=1.6>Peak +60%</select>
Providers <select id=c><option>2<option selected>3<option>4<option>5</select>
Policy <select id=smart><option value=0>Periodic review<option value=1 selected>Smart (early warning)</select>
<h3 id=top></h3><div id=g></div><h3>Assiut design: cost by number of providers</h3><table id=d></table>
<script>let on=true;const $=x=>document.getElementById(x);
const q=()=>`c=${c.value}&surge=${surge.value}&smart=${smart.value}&lead=${LEAD}`;
async function load(u){const s=await(await fetch(u)).json();
top_.textContent=`Day ${1+Math.floor(s.t/24)}, hour ${Math.floor(s.t%24)} | Central warehouse: ${s.central} ${s.ministry?"(ministry order in transit)":""}`;
$('g').innerHTML=s.units.map(u=>{const p=u.stock/u.M*100;
const [col,txt]=u.stock==0?["#e05b5b","OUT OF STOCK"]:u.stock<=u.s?["#e0a33a","RUNNING LOW"]:p>50?["#2dd4a0","FULL"]:["#3b82f6","MEDIUM"];
return `<div class=u style="border-color:${col}"><b>${u.name}</b> - ${txt}<div class=bar><i style="width:${p}%;background:${col}"></i></div>
Stock ${u.stock} of ${u.M}<br>${u.onorder?'On order: '+u.onorder:'No open order'}<br>
Queue ${u.q}<br>In service ${u.busy}/${s.c} | Discharged ${u.served-u.busy}<br>
Avg wait ${u.wait.toFixed(1)} min | Shortage ${u.short} | Orders ${u.orders}</div>`}).join('');
dash(s);$('d').innerHTML='<tr><th>Providers<th>Wait (min)<th>Cost / hour</tr>'+s.design.map(r=>'<tr><td>'+r.join('<td>')).join('')}
const top_=$('top'),c=$('c'),surge=$('surge'),smart=$('smart');
function reset(){E('k_pt').innerHTML='';load('/reset?'+q())}
[c,surge,smart].forEach(e=>e.onchange=reset);
async function tick(){if(on)await load('/step?h='+$('h').value);setTimeout(tick,500)}
load('/reset?'+q()).then(tick)</script>"""

sim = Sim()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global sim
        url = urlparse(self.path)
        a = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            body, kind = PAGE, "text/html"
        else:
            if url.path == "/reset":
                sim = Sim(int(a["c"]), float(a["surge"]), int(a["smart"]), lead=int(a["lead"]))
            elif url.path == "/step":
                sim.run(float(a["h"]))
            elif url.path == "/drain":
                i = int(a["i"])
                sim.units[i]["stock"] = min(sim.units[i]["stock"], sim.units[i]["s"])
                if not sim.units[i]["onorder"]: sim.order(i)
            elif url.path == "/crowd":         # add 8 patients at once (demo)
                for _ in range(8):
                    sim.pid += 1
                    sim.line.append((sim.pid, sim.rng.choice(["kit", "serum", "vaccine"])))
                    sim.units[5]["q"].append(sim.t)
                sim.start(5)
            body, kind = json.dumps(sim.state()), "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args): pass

if __name__ == "__main__":
    online = "PORT" in os.environ                  # set by the hosting service
    host = "0.0.0.0" if online else "127.0.0.1"
    port = int(os.environ.get("PORT", 8050))
    server = HTTPServer((host, port), Handler)
    print(f"Running on port {port}  (Ctrl+C to stop)")
    if not online:
        webbrowser.open(f"http://127.0.0.1:{port}")
    server.serve_forever()
