import math, time, threading, atexit
from flask import Flask, jsonify, render_template, request
import ydlidar
from movement import Movement
movement=Movement()
app=Flask(__name__)
lock=threading.Lock(); stop=threading.Event(); capture=threading.Event()
state={'status':'iniciando','points':[], 'sectors':[], 'nearest':None,'hz':0,'seq':0,'reference':False,'timestamp':0}

def worker():
    laser=ydlidar.CYdLidar(); baseline=None; samples=None; started=False
    try:
        ydlidar.os_init()
        for k,v in {'SerialPort':'/dev/ttyUSB0','SerialBaudrate':230400,'LidarType':ydlidar.TYPE_TRIANGLE,'DeviceType':ydlidar.YDLIDAR_TYPE_SERIAL,'ScanFrequency':10.0,'SampleRate':4,'SingleChannel':False,'MaxAngle':180.0,'MinAngle':-180.0,'MaxRange':16.0,'MinRange':0.02,'Intenstiy':True}.items():
            laser.setlidaropt(getattr(ydlidar,'LidarProp'+k),v)
        if not laser.initialize() or not laser.turnOn(): raise RuntimeError('No se pudo iniciar LiDAR')
        started=True; scan=ydlidar.LaserScan(); begin=time.monotonic(); last=begin; hz=0; seq=0
        while not stop.is_set() and ydlidar.os_isOk():
            if not laser.doProcessSimple(scan):
                with lock: state['status']='error de lectura'
                stop.wait(.05); continue
            now=time.monotonic()
            if now-begin<2: continue
            hz=0.85*hz+0.15/(max(now-last,.001)); last=now
            pts=[]; bins={}
            for i in range(scan.points.size()):
                p=scan.points[i]; r=float(p.range); a=float(p.angle)
                if not math.isfinite(a) or not .02<=r<=16: continue
                deg=math.degrees(a)%360; b=int(deg/2)%180
                bins[b]=min(r,bins.get(b,16)); pts.append({'a':round(deg,2),'r':round(r,3),'x':round(r*math.cos(a),3),'y':round(r*math.sin(a),3),'i':float(p.intensity) if math.isfinite(p.intensity) else 0,'b':b})
            if capture.is_set(): capture.clear(); samples=[]; baseline=None
            if samples is not None:
                samples.append(bins)
                if len(samples)>=20:
                    import statistics
                    baseline={b:statistics.median(v) for b in range(180) if len(v:=[s[b] for s in samples if b in s])>=10}; samples=None
            sectors=[{'sector':i,'distance':None,'count':0} for i in range(12)]
            for p in pts:
                b=p.pop('b'); ref=baseline.get(b) if baseline is not None else None
                p['motion']=ref is not None and abs(ref-p['r'])>.18
                s=sectors[int(p['a']/30)%12]; s['count']+=1; s['distance']=p['r'] if s['distance'] is None else min(s['distance'],p['r'])
            seq+=1
            with lock: state.update(status='capturando referencia' if samples is not None else 'activo',points=pts,sectors=sectors,nearest=min(pts,key=lambda p:p['r']) if pts else None,hz=round(hz,1),seq=seq,reference=baseline is not None,timestamp=time.time())
    except Exception as e:
        with lock: state['status']=str(e)
    finally:
        if started: laser.turnOff()
        laser.disconnecting()

@app.get('/')
def index(): return render_template('radar.html')
@app.get('/api/scan')
def scan_api():
    with lock: data=dict(state)
    data['stale']=time.time()-data['timestamp']>1
    return jsonify(data)
@app.post('/api/reference')
def reference(): capture.set(); return jsonify(accepted=True)
@app.get('/api/movement')
def movement_status(): return jsonify(movement.snapshot())
@app.post('/api/movement')
def movement_command():
    body=request.get_json(silent=True) or {}
    if not isinstance(body,dict): return jsonify(error='JSON inválido'),400
    direction=body.get('direction'); owner=body.get('owner')
    if not isinstance(direction,str) or direction not in movement.DIRECTIONS or not isinstance(owner,str) or not 1<=len(owner)<=100:
        return jsonify(error='Comando inválido'),400
    try: movement.command(direction,owner)
    except ValueError as e: return jsonify(error=str(e)),409
    except OSError: return jsonify(error='Servidor TCP no disponible; parada pendiente'),503
    return jsonify(movement.snapshot())
if __name__=='__main__':
    t=threading.Thread(target=worker,daemon=True); t.start()
    try: app.run(host='0.0.0.0',port=5050,threaded=True,use_reloader=False)
    finally: movement.close(); stop.set(); t.join(5)
