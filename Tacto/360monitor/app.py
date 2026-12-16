import argparse, json, math, os, random, secrets, signal, socket, threading, time, hmac
from pathlib import Path
from collections import Counter, deque
from brain import INITIAL, validate
from vector import vector, polar, angle, sectors, command, capped
from safety import sectorize, assess, headings
from mutator import ask, prompt_for, decode

ROOT=Path(__file__).resolve().parent
CARDINAL={"forward":0,"right":90,"back":180,"left":270}
VERSION="3.0"

def load_config(path):
    defaults=json.loads((ROOT/"config.json").read_text())
    cfg={**defaults,**json.loads(Path(path).read_text())}
    for key,lo,hi in [
        ("correction_attempts",0,100),("speed",1,20),("pulse_seconds",.05,1),
        ("clearance_cm",30,1600),("hard_stop_cm",30,1600),("max_scan_age",.1,1),
        ("min_points_per_sector",1,100),("api_timeout",1,900),("retry_delay",0,60),
        ("decision_seconds",.2,120),("mutation_seconds",1,86400),("mutation_movements",1,100000),
        ("minimum_interval",1,86400),("motor_timeout",.05,1)]:
        v=cfg[key]
        if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi: raise ValueError(f"Configuración inválida: {key}")
    for key in ("correction_attempts","min_points_per_sector","mutation_movements","autonomous_heading_step","port","motor_port"):
        if type(cfg[key]) is not int: raise ValueError(f"Debe ser entero: {key}")
    if not 1<=cfg["port"]<=65535 or not 1<=cfg["motor_port"]<=65535: raise ValueError("Puerto inválido")
    if cfg["hard_stop_cm"]>cfg["clearance_cm"]: raise ValueError("hard_stop_cm debe ser <= clearance_cm")
    if cfg["angle_sign"] not in (-1,1) or cfg["autonomous_heading_step"] not in (5,10,15,30): raise ValueError("Configuración angular inválida")
    if type(cfg["front_angle_deg"]) not in (int,float) or not math.isfinite(cfg["front_angle_deg"]): raise ValueError("front_angle_deg inválido")
    for key in ("allow_physical","self_mask_enabled"):
        if type(cfg[key]) is not bool: raise ValueError(f"{key} debe ser booleano")
    if not isinstance(cfg["self_mask"],list) or len(cfg["self_mask"])>24: raise ValueError("self_mask inválida")
    for m in cfg["self_mask"]:
        if set(m)!={"angle_deg","half_width_deg","range_cm","tolerance_cm"}: raise ValueError("Campos de máscara inválidos")
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in m.values()): raise ValueError("Máscara no numérica")
        if not (0<=m["angle_deg"]<360 and 0<m["half_width_deg"]<=5 and 2<=m["range_cm"]<cfg["hard_stop_cm"] and 0<m["tolerance_cm"]<=2): raise ValueError("Máscara fuera de límites")
    return cfg

class Controller:
    def __init__(self, config, source="sim", data=None, llm=ask, sender=None):
        self.c=config; self.source=source; self.data=Path(data or ROOT/"data"); self.data.mkdir(parents=True,exist_ok=True)
        self.physical=source=="lidar" and config["allow_physical"]
        self.llm=llm; self.sender=sender
        self.motor_socket = None
        self.lock=threading.RLock(); self.shutdown=threading.Event()
        self.token=os.environ.get("HEXAPOD_TOKEN") or secrets.token_urlsafe(24)
        self.visits=Counter(); self.experience=Counter(); self.previous=None
        self.candidate=None; self.epoch=0; self.worker=None
        self.manual=None; self.manual_until=0; self.active_until=0; self.last_decision=0; self.last_stop_try=0
        self.last_change=time.monotonic(); self.last_request=self.last_change-config["minimum_interval"]
        self.fn=validate(INITIAL); self.next_generation=0
        self.s={"version":VERSION,"mode":"observe","generation":0,"brain":INITIAL.copy(),"sensor":"starting",
                "scan_time":0,"scan":[],"masked_scan":[],"sectors":[None]*12,"raw_sectors":[None]*12,
                "sector_counts":[0]*12,"minima":[None]*12,"direction":None,"commands":0,"mutation":"idle",
                "attempt":0,"pending":None,"enabled":True,"stop_pending":False,"scores":{},"history":[],
                "llm_error":"","sensor_error":"","tcp_error":"","control_error":"","storage_error":"",
                "decision":{"code":"observe","reason":"Modo observación"},"last_command":None,"tcp_status":"not_tested" if self.physical else "simulation",
                "events":deque(maxlen=80)}
        for p in sorted(self.data.glob("generation_*.json")):
            try:
                g=int(p.stem.split("_")[1]); self.next_generation=max(self.next_generation,g+1)
                b=json.loads(p.read_text()); fn=validate(b)
                self.s["history"].append({"generation":g,"brain":b})
                self.s.update(brain=b,generation=g); self.fn=fn
            except Exception as e:
                self.log("history_invalid",file=p.name,error=str(e))
        if not self.s["history"]: self.activate(INITIAL)

    def log(self,kind,**data):
        event={"time":time.strftime("%Y-%m-%d %H:%M:%S"),"kind":kind,**data}
        self.s["events"].appendleft(event)
        try:
            with (self.data/"events.jsonl").open("a",encoding="utf-8") as f:
                f.write(json.dumps(event,ensure_ascii=False,allow_nan=False)+"\n")
        except Exception as e: self.s["storage_error"]=str(e)

    def connect_motor(self):

        if self.motor_socket is not None:
            return

        sock = socket.create_connection(
            (
                self.c["motor_host"],
                self.c["motor_port"]
            ),
            timeout=self.c["motor_timeout"]
        )

        self.motor_socket = sock

        print("[TCP] Servidor de movimiento conectado")

    def close_motor(self):

        with self.lock:

            sock = self.motor_socket
            self.motor_socket = None

            if sock is not None:

                try:
                    sock.close()

                except OSError:
                    pass

                print("[TCP] Conexión cerrada")
                
    def activate(self,b):
        # Preserve history format; publish only after successful persistence.
        fn=validate(b); g=self.next_generation
        path=self.data/f"generation_{g:06}.json"; tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(b,ensure_ascii=False,indent=2),encoding="utf-8"); tmp.replace(path)
        self.next_generation=g+1; self.fn=fn
        self.s["history"].append({"generation":g,"brain":b})
        self.s.update(brain=b,generation=g,commands=0,pending=None,mutation="idle",llm_error="",scores={})
        self.last_change=time.monotonic(); self.experience.clear()
        self.log("activated",generation=g,brain=b)

    def sensor_update(self,pts):
        report=sectorize(pts,self.c)
        with self.lock:
            self.s.update(report,sensor="ok",sensor_error="",scan_time=time.monotonic())
            if self.active_until and not self.check(self.s["direction"])["allowed"]:
                self.s["decision"]=self.check(self.s["direction"]); self.stop_motion()

    def sensor_failure(self,error):
        with self.lock:
            self.s.update(sensor="error",sensor_error=str(error),scan_time=0)
            if self.active_until: self.stop_motion()

    def sensor_loop(self):
        laser=None; started=False
        try:
            if self.source=="lidar":
                import ydlidar as y
                y.os_init(); laser=y.CYdLidar()
                opts={"SerialPort":self.c["lidar_port"],"SerialBaudrate":230400,
                    "LidarType":y.TYPE_TRIANGLE,"DeviceType":y.YDLIDAR_TYPE_SERIAL,
                    "ScanFrequency":10.0,"SampleRate":4,"SingleChannel":False,
                    "MaxAngle":180.0,"MinAngle":-180.0,"MaxRange":16.0,"MinRange":0.02,"Intenstiy":True}
                for k,v in opts.items(): laser.setlidaropt(getattr(y,"LidarProp"+k),v)
                if not laser.initialize() or not laser.turnOn(): raise RuntimeError("No se pudo iniciar YDLIDAR")
                started=True; scan=y.LaserScan()
            while not self.shutdown.is_set():
                if laser is not None:
                    if not laser.doProcessSimple(scan):
                        self.sensor_failure("Error al leer escaneo"); self.shutdown.wait(.05); continue
                    pts=[]
                    for i in range(scan.points.size()):
                        p=scan.points[i]; a=float(p.angle); r=float(p.range)*100
                        if math.isfinite(a) and 2<=r<=1600:
                            pts.append(((self.c["angle_sign"]*(math.degrees(a)-self.c["front_angle_deg"]))%360,r))
                else:
                    t=time.monotonic()
                    pts=[(a,max(35,145+90*math.sin(math.radians(a)*2+t*.12)+30*math.cos(math.radians(a)*3-t*.2))) for a in range(360)]
                self.sensor_update(pts); self.shutdown.wait(.08)
        except Exception as e:
            self.sensor_failure(e)
            with self.lock: self.log("sensor_error",error=str(e))
        finally:
            if laser is not None:
                try:
                    if started: laser.turnOff()
                    laser.disconnecting()
                except Exception: pass

    def check(self,v,now=None):
        return assess(v,self.s,self.c,time.monotonic() if now is None else now)

    def send(self, v):

        cmd = command(v)

        with self.lock:

            if self.physical:

                if self.sender:

                    self.sender(cmd)

                else:

                    try:

                        # Conectar únicamente si no existe socket
                        self.connect_motor()

                        # Reutilizar la conexión existente
                        self.motor_socket.sendall(cmd.encode())

                        print("[TCP] Enviado:", cmd.strip())

                    except OSError as e:

                        print("[TCP] Error:", str(e))

                        self.close_motor()

                        # Propagar el error al supervisor
                        raise

            self.s.update(
                last_command=cmd.strip(),
                tcp_status=(
                    "sent_no_ack"
                    if self.physical
                    else "simulation"
                ),
                tcp_error=""
            )

        return cmd.strip()
    
    def stop_motion(self,force=False):
        required=force or self.active_until or self.s["stop_pending"]
        self.active_until=0; self.s["direction"]=None
        if not required: return True
        self.last_stop_try=time.monotonic()
        try:
            self.send((0,0)); self.s["stop_pending"]=False; return True
        except Exception as e:
            self.s.update(stop_pending=True,mode="observe",tcp_error=str(e),tcp_status="stop_failed")
            self.manual=None; self.log("stop_failed",error=str(e)); return False

    def cancel_manual(self):
        self.manual=None; self.manual_until=0

    def choose(self):
        scores={}; candidates={}; any_allowed=False
        for a in range(0,360,self.c["autonomous_heading_step"]):
            v=polar(a,self.c["speed"]); v=capped(v,self.c["speed"])
            if not self.check(v)["allowed"]: continue
            any_allowed=True
            distance=min(self.s["minima"][j] for j in sectors(v))
            speed=max(1,self.c["speed"]*min(1,distance/(2*self.c["clearance_cm"])))
            v=capped(polar(a,speed),self.c["speed"])
            if not self.check(v)["allowed"]: continue
            d=f"S{int((angle(v)+15)%360/30):02}"; c=min(distance/300,1)
            f=dict(clearance=c,novelty=1/(1+self.visits[d]),persistence=float(d==self.previous),
                   risk=1-c,noise=random.random(),attraction=1-abs(c-.45))
            scores[str(a)]=self.fn(f); candidates[str(a)]=v
        self.s["scores"]=scores
        if not scores:
            reasons=headings(self.s,self.c,time.monotonic())
            r=next(iter(reasons.values()))
            if r["code"] in ("body_clearance","sensor_stale","unknown"): self.s["decision"]=r
            else: self.s["decision"]={"code":"all_blocked","reason":"Ningún rumbo disponible"}
            self.experience["blocked"]+=1; self.experience[self.s["decision"]["code"]]+=1
            return None
        if random.random()<self.s["brain"]["rest_probability"]:
            self.s["decision"]={"code":"rest","reason":"Reposo elegido por el cerebro"}; self.experience["rest"]+=1; return None
        return candidates[max(scores,key=scores.get)]

    def mutation_worker(self,old,exp,job_epoch,initial_error):
        error=initial_error; raw=""
        for i in range(1,self.c["correction_attempts"]+2):
            with self.lock:
                if self.epoch!=job_epoch or self.shutdown.is_set(): return
                self.s.update(attempt=i,mutation="generating" if i==1 else "correcting")
            full,prompt=prompt_for(old,exp,i,error,raw)
            raw=""
            try:
                raw=self.llm(self.c,prompt)
                b=decode(raw,old,full)
                with self.lock:
                    if self.epoch!=job_epoch or self.shutdown.is_set(): return
                    self.candidate=b; self.s.update(pending=b,mutation="validated",llm_error="")
                    self.log("candidate",attempt=i,method="expression" if full else "feature_delta",brain=b,response=raw,prompt=prompt)
                return
            except Exception as e:
                error=f"{type(e).__name__}: {e}"
                with self.lock:
                    if self.epoch!=job_epoch or self.shutdown.is_set(): return
                    self.s["llm_error"]=error
                    self.log("correction",attempt=i,method="expression" if full else "feature_delta",error=error,response=raw,prompt=prompt)
                if self.shutdown.wait(self.c["retry_delay"]): return
        with self.lock:
            if self.epoch==job_epoch:
                self.s["mutation"]="exhausted"; self.log("mutation_exhausted",attempts=self.s["attempt"])

    def start_mutation(self,error=""):
        if self.candidate is not None or (self.worker is not None and self.worker.is_alive()): return False
        self.last_request=time.monotonic()
        self.s.update(mutation="generating",attempt=0,llm_error="")
        self.worker=threading.Thread(target=self.mutation_worker,args=(self.s["brain"].copy(),dict(self.experience),self.epoch,error),daemon=True)
        self.worker.start(); return True

    def cancel_mutation(self):
        self.epoch+=1; self.candidate=None; self.last_request=time.monotonic(); self.s.update(pending=None,mutation="idle")
        self.log("mutation_cancelled")

    def brain_runtime_failure(self,e):
        error=f"{type(e).__name__}: {e}"
        self.s.update(control_error=error,mode="observe"); self.stop_motion(force=True)
        self.log("brain_runtime_error",error=error,brain=self.s["brain"])
        failed_brain=self.s["brain"].copy(); self.cancel_mutation()
        # Use a known validated fallback; never resume motion automatically.
        try:
            prior=next((h["brain"] for h in reversed(self.s["history"][:-1]) if h["brain"]!=failed_brain),INITIAL)
            self.activate(prior)
        except Exception as ex: self.s["storage_error"]=str(ex)
        self.repair_error=error+"; failed policy: "+json.dumps(failed_brain,ensure_ascii=False)

    def tick(self):
        with self.lock:
            now=time.monotonic()
            if self.active_until:
                safe=self.check(self.s["direction"],now)
                if now>=self.active_until or not safe["allowed"] or self.s["mode"]=="observe":
                    if not safe["allowed"]: self.s["decision"]=safe
                    self.stop_motion()
            if self.s["stop_pending"]:
                if now-self.last_stop_try>=.5: self.stop_motion()
                return
            if self.candidate is not None and not self.active_until:
                try: self.activate(self.candidate)
                except Exception as e:
                    self.s.update(storage_error=str(e),mutation="exhausted",pending=None); self.log("activation_failed",error=str(e))
                self.candidate=None
            if getattr(self,"repair_error",None) and self.start_mutation(self.repair_error):
                self.repair_error=None
            if self.s["enabled"] and self.s["mode"]=="auto" and now-self.last_request>=self.c["minimum_interval"] and (
                now-self.last_change>=self.c["mutation_seconds"] or self.s["commands"]>=self.c["mutation_movements"]):
                self.start_mutation()
            if self.active_until: return
            if self.s["mode"]=="manual":
                if self.manual is None: return
                v=self.manual; valid=now<self.manual_until; self.cancel_manual()
                if not valid: return
            elif self.s["mode"]=="auto":
                if now-self.last_decision<self.c["decision_seconds"]: return
                self.last_decision=now
                try: v=self.choose()
                except Exception as e: self.brain_runtime_failure(e); return
                if v is None: return
            else: return
            r=self.check(v); self.s["decision"]=r
            if not r["allowed"]:
                self.experience["blocked"]+=1; self.experience[r["code"]]+=1; return
            try:
                # Mark uncertain movement before send; if send fails, always attempt STOP.
                self.active_until=time.monotonic()+self.c["pulse_seconds"]; self.s["direction"]=v
                cmd=self.send(v)
                self.active_until=time.monotonic()+self.c["pulse_seconds"]
            except Exception as e:
                err=str(e); self.s.update(tcp_error=err,tcp_status="send_failed",mode="observe"); self.cancel_manual()
                self.log("movement_failed",error=err); stopped=self.stop_motion(force=True)
                if stopped: self.s.update(tcp_error=err,tcp_status="movement_failed_stop_sent")
                return
            self.previous=f"S{int((angle(v)+15)%360/30):02}"
            self.visits[self.previous]+=1; self.experience[self.previous]+=1; self.s["commands"]+=1
            self.log("movement",direction=v,angle=round(angle(v),2),magnitude=round(math.hypot(*v),2),command=cmd,physical=self.physical)

    def control_loop(self):
        while not self.shutdown.wait(.05):
            try: self.tick()
            except Exception as e:
                with self.lock:
                    self.s.update(control_error=str(e),mode="observe"); self.cancel_manual(); self.stop_motion(force=True); self.log("control_error",error=str(e))
        with self.lock: self.stop_motion(force=self.physical)

    def snapshot(self):
        with self.lock:
            d=dict(self.s); d["events"]=list(d["events"])
            d["age"]=round(time.monotonic()-d.pop("scan_time"),2) if self.s["scan_time"] else None
            d["elapsed"]=round(time.monotonic()-self.last_change); d["source"]=self.source; d["physical"]=self.physical
            d["config"]=self.c; d["experience"]=dict(self.experience); d["headings"]=headings(self.s,self.c,time.monotonic())
            d["safe_headings"]=sum(r["allowed"] for r in d["headings"].values())
            d["llm_busy"]=self.worker is not None and self.worker.is_alive()
            d["error"]=next((d[k] for k in ("tcp_error","sensor_error","control_error","llm_error","storage_error") if d[k]),"")
            # All mutable nested values copied within lock
            return json.loads(json.dumps(d,allow_nan=False))

    def action(self,b):
        a=b.get("action")
        with self.lock:
            if a in ("stop","observe","manual","auto"):
                self.cancel_manual(); self.s["mode"]="observe"; self.s["scores"]={}
                if not self.stop_motion(force=a=="stop" or (self.physical and a in ("manual","auto","observe"))): return {"error":"STOP pendiente; no se autoriza movimiento"},409
                self.s["mode"]="observe" if a=="stop" else a
                self.last_decision=0
                self.s["decision"]={"code":self.s["mode"],"reason":"Movimiento detenido" if self.s["mode"]=="observe" else "Modo "+self.s["mode"]}
            elif a=="move" and self.s["mode"]=="manual":
                try:
                    v=vector(b.get("x"),b.get("y")) if "x" in b or "y" in b else polar(CARDINAL[b.get("direction")],self.c["speed"])
                    v=capped(v,self.c["speed"])
                except (ValueError,KeyError,TypeError): return {"error":"Vector inválido: X,Y entre -20 y 20"},400
                self.cancel_manual()
                if not self.stop_motion(force=v==(0,0)): return {"error":"STOP pendiente"},409
                if v==(0,0): return {"ok":True,"vector":v},200
                r=self.check(v); self.s["decision"]=r
                if not r["allowed"]: return {"error":r["reason"],"decision":r,"vector":v},409
                self.manual=v; self.manual_until=time.monotonic()+1
                return {"ok":True,"vector":v,"status":"queued"},200
            elif a=="mutate":
                if not self.start_mutation(): return {"error":"Ya hay una solicitud o resultado pendiente; espera a que termine"},409
            elif a=="toggle": self.s["enabled"]=not self.s["enabled"]
            elif a=="cancel": self.cancel_mutation()
            elif a=="restore":
                h=next((h for h in self.s["history"] if h["generation"]==b.get("generation")),None)
                if h is None: return {"error":"Generación desconocida"},400
                self.cancel_mutation(); self.cancel_manual(); self.s["mode"]="observe"
                if not self.stop_motion(force=True): return {"error":"STOP pendiente"},409
                self.candidate=h["brain"]; self.s.update(pending=self.candidate,mutation="validated")
            else: return {"error":"Acción inválida o modo incompatible"},400
            return {"ok":True,"mode":self.s["mode"]},200

def create_app(controller):
    from flask import Flask, jsonify, request, render_template
    app=Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"]=16384
    @app.after_request
    def nocache(response):
        response.headers["Cache-Control"]="no-store, max-age=0"
        response.headers["X-Hexapod-Version"]=VERSION
        return response
    @app.get("/")
    def index(): return render_template("index.html",version=VERSION)
    @app.get("/api/state")
    def state(): return jsonify(controller.snapshot())
    @app.get("/api/scan")
    def scan():
        s=controller.snapshot()
        return jsonify({k:s[k] for k in ("scan","masked_scan","sectors","sensor","age","headings","safe_headings","version")})
    @app.get("/api/movement")
    def movement():
        s=controller.snapshot()
        return jsonify({k:s[k] for k in ("mode","direction","commands","last_command","physical","decision","tcp_status","tcp_error","version")})
    @app.post("/api/action")
    def action():
        if not hmac.compare_digest(request.headers.get("X-Token",""),controller.token): return jsonify(error="Token incorrecto"),403
        b=request.get_json(silent=True)
        if not isinstance(b,dict): return jsonify(error="JSON inválido"),400
        data,status=controller.action(b); return jsonify(data),status
    return app

def main():
    p=argparse.ArgumentParser(); p.add_argument("--source",choices=("sim","lidar"),default="sim"); p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--config",default=str(ROOT/"config.json")); p.add_argument("--data",default=str(ROOT/"data"))
    args=p.parse_args(); c=Controller(load_config(args.config),args.source,args.data); app=create_app(c)
    print("Hexapod Evolution V3 | Control token:",c.token,flush=True)
    print("Modo inicial: observación | Movimiento físico:",c.physical,flush=True)
    ts=[threading.Thread(target=c.sensor_loop,daemon=True),threading.Thread(target=c.control_loop,daemon=True)]
    for t in ts: t.start()
    def terminate(*_): raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    try: app.run(host=args.host,port=c.c["port"],threaded=True,use_reloader=False)
    finally:
        c.shutdown.set(); ts[1].join(3); ts[0].join(3)
        c.close_motor()
if __name__=="__main__": main()
