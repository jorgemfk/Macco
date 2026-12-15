import json, math, random, socket, threading, time, urllib.request, os, argparse, secrets, hmac, signal
from pathlib import Path
from collections import deque, Counter
from flask import Flask, jsonify, request, render_template_string
from brain import INITIAL, FEATURES, validate, parse
from vector import vector, polar, angle, sectors, command
ROOT=Path(__file__).resolve().parent
C=json.loads((ROOT/'config.json').read_text()); DATA=ROOT/'data'; DATA.mkdir(exist_ok=True)
parser=argparse.ArgumentParser(); parser.add_argument('--source',choices=['sim','lidar'],default='sim'); parser.add_argument('--host',default='127.0.0.1'); args=parser.parse_args() if __name__=='__main__' else parser.parse_args([])
assert 0<=C['correction_attempts']<=100 and 0<C['pulse_seconds']<=1 and 0<C['speed']<=20 and C['clearance_cm']>=30
app=Flask(__name__); lock=threading.RLock(); shutdown=threading.Event(); token=os.environ.get('HEXAPOD_TOKEN') or secrets.token_urlsafe(24)
state={'mode':'observe','generation':0,'brain':INITIAL.copy(),'scan':[],'sectors':[None]*12,'scan_time':0,'sensor':'starting','direction':None,'commands':0,'mutation':'idle','attempt':0,'error':'','pending':None,'last_change':time.monotonic(),'last_request':0,'events':deque(maxlen=80),'history':[],'enabled':True,'stop_pending':False,'scores':{},'source':args.source}
visits=Counter(); experience=Counter(); previous=None; candidate=None; epoch=0; manual=None; manual_until=0; active_until=0; last_decision=0
DIRS={f'S{i:02}':i*30 for i in range(12)}
CARDINAL={'forward':0,'right':90,'back':180,'left':270}
def log(kind,**data):
    event={'time':time.strftime('%Y-%m-%d %H:%M:%S'),'kind':kind,**data}
    with lock:
        state['events'].appendleft(event)
        with (DATA/'events.jsonl').open('a') as f: f.write(json.dumps(event,ensure_ascii=False)+'\n')
def save_brain(b,g):
    p=DATA/f'generation_{g:06}.json'; tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(b,indent=2)); tmp.replace(p)
    state['history'].append({'generation':g,'brain':b})
for p in sorted(DATA.glob('generation_*.json')):
    try:
        b=json.loads(p.read_text()); validate(b); g=int(p.stem.split('_')[1]); state['history'].append({'generation':g,'brain':b}); state.update(brain=b,generation=g)
    except Exception: pass
if not state['history']: save_brain(INITIAL,0)
def sensor():
    laser=None; started=False
    try:
        if args.source=='lidar':
            import ydlidar as y
            y.os_init(); laser=y.CYdLidar()
            for k,v in {'SerialPort':'/dev/ttyUSB0','SerialBaudrate':230400,'LidarType':y.TYPE_TRIANGLE,'DeviceType':y.YDLIDAR_TYPE_SERIAL,'ScanFrequency':10.0,'SampleRate':4,'SingleChannel':False,'MaxAngle':180.0,'MinAngle':-180.0,'MaxRange':16.0,'MinRange':0.02,'Intenstiy':True}.items(): laser.setlidaropt(getattr(y,'LidarProp'+k),v)
            if not laser.initialize() or not laser.turnOn(): raise RuntimeError('LiDAR initialization failed')
            started=True; scan=y.LaserScan()
        while not shutdown.is_set():
            pts=[]
            if laser:
                if not laser.doProcessSimple(scan):
                    with lock: state.update(sensor='read error',scan_time=0)
                    shutdown.wait(.05); continue
                for i in range(scan.points.size()):
                    p=scan.points[i]; a=float(p.angle); r=float(p.range)*100
                    if math.isfinite(a) and 2<=r<=1600: pts.append(((C['angle_sign']*(math.degrees(a)-C['front_angle_deg']))%360,r))
            else:
                t=time.monotonic(); pts=[(a, max(20,130+90*math.sin(math.radians(a)*2+t*.12)+30*math.cos(math.radians(a)*3-t*.2))) for a in range(360)]
            bins=[[] for _ in range(12)]
            for a,r in pts: bins[int((a+15)%360/30)].append(r)
            with lock: state.update(scan=pts,sectors=[round(min(b),1) if len(b)>=C['min_points_per_sector'] else None for b in bins],scan_time=time.monotonic(),sensor='ok')
            shutdown.wait(.08)
    except Exception as e:
        with lock: state.update(sensor=str(e),scan_time=0)
        log('sensor_error',error=str(e))
    finally:
        if laser:
            if started: laser.turnOff()
            laser.disconnecting()
def safe(direction):
    if state['sensor']!='ok' or time.monotonic()-state['scan_time']>.6: return False
    if not direction or direction==(0,0): return False
    ds=state['sectors']; return all(ds[j] is not None and ds[j]>=C['clearance_cm'] for j in sectors(direction)) and all(d is not None and d>=30 for d in ds)
def send(direction):
    cmd=command(direction)
    if args.source=='lidar' and C['allow_physical']:
        with socket.create_connection(('127.0.0.1',5002),timeout=.25) as s: s.sendall(cmd.encode())
    return cmd.strip()
def stop_motion():
    global active_until
    if active_until or state['stop_pending']:
        try: send(None); state['stop_pending']=False
        except OSError as e: state.update(stop_pending=True,mode='observe',error=str(e))
    active_until=0; state['direction']=None

def choose():
    from brain import compile_expression
    fn=compile_expression(state['brain']['expression']); scores={}
    for d,a in DIRS.items():
        v=polar(a,C['speed'])
        if not safe(v): continue
        clearance=min(min(state['sectors'][j] for j in sectors(v))/300,1); f=dict(clearance=clearance,novelty=1/(1+visits[d]),persistence=float(d==previous),risk=1-clearance,noise=random.random(),attraction=1-abs(clearance-.45))
        scores[d]=fn(f)
    state['scores']=scores
    if not scores or random.random()<state['brain']['rest_probability']: return None
    a=DIRS[max(scores,key=scores.get)]
    # Speed adapts to available clearance, independently of the mutable expression.
    distance=min(state['sectors'][j] for j in sectors(polar(a,C['speed'])))
    speed=max(1,round(C['speed']*min(1,distance/(2*C['clearance_cm']))))
    return polar(a,speed)

def mutation_worker(old, exp, generation, job_epoch):
    global candidate
    prompt='Create a different robot decision brain based on experience. Return exactly one JSON object with keys name, expression, rest_probability. Example: '+json.dumps(INITIAL)+'. Expression scores a safe direction; use only variables '+', '.join(FEATURES)+' (0..1), numeric constants -10..10, + - * / and abs(). No other code. rest_probability 0..0.4. Avoid division by zero. Current brain: '+json.dumps(old)+' Experience: '+json.dumps(exp)
    base=prompt
    for i in range(C['correction_attempts']+1):
        if shutdown.is_set(): break
        with lock:
            if epoch!=job_epoch: return
            state.update(attempt=i+1,mutation='generating' if i==0 else 'correcting')
        raw=''
        try:
            req=urllib.request.Request('http://127.0.0.1:8000/api/chat',data=json.dumps({'model':C['model'],'stream':False,'messages':[{'role':'system','content':'Return one JSON object only.'},{'role':'user','content':prompt}]}).encode(),headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=C['api_timeout']) as r: raw=json.loads(r.read(65536))['message']['content']
            b=parse(raw)
            if b['expression']==old['expression'] and b['rest_probability']==old['rest_probability']: raise ValueError('Behavior unchanged; change expression or rest_probability')
            with lock:
                if epoch!=job_epoch: return
                candidate=b; state.update(pending=b,mutation='validated',error=''); log('candidate',attempt=i+1,brain=b)
            return
        except Exception as e:
            error=f'{type(e).__name__}: {e}'
            with lock:
                if epoch!=job_epoch: return
                state['error']=error; log('correction',attempt=i+1,error=error,response=raw,prompt=prompt)
            prompt=base+'\nPrevious invalid response: '+raw[:3000]+'\nValidation error: '+error[:500]+'\nFix this error. Return all three exact keys and a valid changed expression.'
            shutdown.wait(C['retry_delay'])
    with lock:
        if epoch==job_epoch: state['mutation']='exhausted'; log('mutation_exhausted',attempts=state['attempt'])
def start_mutation():
    if state['mutation'] in ('generating','correcting','validated'): return False
    state.update(last_request=time.monotonic(),mutation='generating',attempt=0,error='')
    threading.Thread(target=mutation_worker,args=(state['brain'].copy(),dict(experience),state['generation'],epoch),daemon=True).start(); return True

def control():
    global candidate,previous,active_until,last_decision,manual,manual_until
    while not shutdown.wait(.05):
        with lock:
            now=time.monotonic()
            try:
                if active_until and (now>=active_until or not safe(state['direction']) or state['mode']=='observe'): stop_motion()
                if state['stop_pending']: stop_motion(); continue
                if candidate is not None and not active_until:
                    g=state['generation']+1; save_brain(candidate,g); state.update(brain=candidate,generation=g,pending=None,mutation='idle',last_change=now,commands=0); candidate=None; experience.clear(); log('activated',generation=g)
                if state['enabled'] and state['mode']=='auto' and now-state['last_request']>=C['minimum_interval'] and (now-state['last_change']>=C['mutation_seconds'] or state['commands']>=C['mutation_movements']): start_mutation()
                if active_until or now-last_decision<C['decision_seconds']: continue
                last_decision=now
                if state['mode']=='auto': d=choose()
                elif state['mode']=='manual' and now<manual_until: d=manual; manual=None; manual_until=0
                else: continue
                if d is None or not safe(d): experience['rest_or_blocked']+=1; continue
                active_until=now+C['pulse_seconds']; state['direction']=d; cmd=send(d); previous=f'S{int((angle(d)+15)%360/30):02}'; visits[previous]+=1; experience[previous]+=1; state['commands']+=1; log('movement',direction=d,angle=round(angle(d),2),magnitude=round(math.hypot(*d),2),command=cmd,physical=args.source=='lidar' and C['allow_physical'])
            except Exception as e:
                state.update(error=str(e),mode='observe'); stop_motion(); log('control_error',error=str(e))
    with lock: stop_motion()
@app.get('/')
def index(): return render_template_string((ROOT/'templates/index.html').read_text())
@app.get('/api/state')
def snapshot():
    with lock:
        d=dict(state); d['events']=list(d['events']); d['age']=round(time.monotonic()-d.pop('scan_time'),2); d['elapsed']=round(time.monotonic()-d.pop('last_change')); d['physical']=args.source=='lidar' and C['allow_physical']; d['config']=C; d['experience']=dict(experience); return jsonify(d)
@app.post('/api/action')
def action():
    global manual,manual_until,candidate,epoch,last_decision
    if not hmac.compare_digest(request.headers.get('X-Token',''),token): return jsonify(error='Unauthorized'),403
    b=request.get_json(silent=True) or {}; a=b.get('action')
    with lock:
        if a=='stop': state['mode']='observe'; manual=None; stop_motion()
        elif a in ('auto','manual','observe'):
            stop_motion(); manual=None; manual_until=0; state['mode']=a if not state['stop_pending'] else 'observe'
        elif a=='move' and state['mode']=='manual':
            try:
                if 'x' in b or 'y' in b: v=vector(b.get('x'),b.get('y'))
                else: v=polar(CARDINAL[b.get('direction')],C['speed'])
            except (ValueError,KeyError,TypeError): return jsonify(error='Invalid joystick vector'),400
            stop_motion(); manual=None; manual_until=0
            if state['stop_pending']: return jsonify(error='STOP pending'),409
            if v!=(0,0):
                # Manual vectors obey the configured radial speed cap.
                mag=math.hypot(*v)
                if mag>C['speed']: v=polar(angle(v),C['speed'])
                manual=v; manual_until=time.monotonic()+1; last_decision=0
        elif a=='mutate': start_mutation()
        elif a=='toggle': state['enabled']=not state['enabled']
        elif a=='cancel': epoch+=1; candidate=None; state.update(pending=None,mutation='idle')
        elif a=='restore':
            match=next((h for h in state['history'] if h['generation']==b.get('generation')),None)
            if not match: return jsonify(error='Unknown generation'),400
            epoch+=1; candidate=match['brain']; state.update(pending=candidate,mutation='validated'); state['mode']='observe'; stop_motion()
        else: return jsonify(error='Invalid action'),400
    return jsonify(ok=True)
if __name__=='__main__':
    print('Control token:',token,flush=True)
    threading.Thread(target=sensor,daemon=True).start(); t=threading.Thread(target=control,daemon=True); t.start()
    def terminate(*_): raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    try: app.run(host=args.host,port=C['port'],threaded=True,use_reloader=False)
    finally: shutdown.set(); t.join(3)
