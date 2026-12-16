import json, math, tempfile, threading, time, unittest
from pathlib import Path
from app import Controller, load_config, create_app, ROOT
from brain import INITIAL, validate, check_changed
from mutator import decode
from safety import sectorize
from vector import command

def points(ds):
    return [((i*30+offset)%360,d) for i,d in enumerate(ds) if d is not None for offset in [-4,0,4]]

class V3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.cfg=load_config(ROOT/"config.json")
        self.cfg.update(retry_delay=0,correction_attempts=2,speed=20)
        self.sent=[]; self.prompts=[]
    def controller(self,llm=None,physical=False,sender=None):
        self.cfg["allow_physical"]=physical
        return Controller(self.cfg,"lidar" if physical else "sim",self.tmp.name,
                          llm or (lambda *_: "{}"),sender or self.sent.append)
    def fresh(self,c,ds=None): c.sensor_update(points(ds or [200]*12))
    def test_real_reported_obstacles(self):
        c=self.controller();self.fresh(c,[99.3,70.4,96,275.2,250.4,130.7,5.7,7.1,123.2,145.1,181.9,120.2])
        self.assertEqual(c.snapshot()["safe_headings"],0)
        r=c.check((0,20));self.assertEqual(r["code"],"body_clearance");self.assertEqual(r["blocked_sectors"],[6,7])
        self.assertIn("5.7",r["reason"]);self.assertIn("7.1",r["reason"])
        self.fresh(c,[99.3,70.4,96,275.2,250.4,130.7,100,100,123.2,145.1,181.9,120.2])
        self.assertGreater(c.snapshot()["safe_headings"],0)
    def test_directional(self):
        c=self.controller();ds=[200]*12;ds[6]=45;self.fresh(c,ds)
        self.assertTrue(c.check((0,20))["allowed"])
        self.assertEqual(c.check((0,-20))["code"],"direction_blocked")
    def test_unknown_stale(self):
        c=self.controller();ds=[200]*12;ds[5]=None;self.fresh(c,ds)
        self.assertEqual(c.check((0,20))["code"],"unknown")
        c.s["scan_time"]-=1
        self.assertEqual(c.check((0,20))["code"],"sensor_stale")
    def test_single_close_return(self):
        c=self.controller();c.sensor_update(points([200]*12)+[(180,5.7)])
        self.assertEqual(c.check((0,20))["code"],"body_clearance")
    def test_mask_narrow(self):
        self.cfg.update(self_mask_enabled=True,self_mask=[dict(angle_deg=180,half_width_deg=2,range_cm=6,tolerance_cm=.5)])
        p=sectorize(points([200]*12)+[(180,6),(180,4),(186,6)],self.cfg)
        self.assertEqual(len(p["masked_scan"]),1);self.assertEqual(p["minima"][6],4)
    def test_manual_and_stop(self):
        c=self.controller(physical=True);self.fresh(c)
        self.assertEqual(c.action({"action":"manual"})[1],200)
        result,status=c.action({"action":"move","x":5,"y":10})
        self.assertEqual(status,200);self.assertEqual(result["vector"],(5,10))
        c.tick();self.assertEqual(self.sent[-1],"CMD_MOVE#1#5#10#8#0\n")
        c.action({"action":"stop"});self.assertEqual(self.sent[-1],command(None));self.assertEqual(c.s["mode"],"observe")
        self.assertEqual(c.action({"action":"move","x":5,"y":10})[1],400)
    def test_stop_when_observing(self):
        c=self.controller(physical=True);c.action({"action":"stop"})
        self.assertEqual(self.sent,[command(None)])
    def test_obstacle_stops_active_pulse(self):
        c=self.controller(physical=True);self.fresh(c);c.action({"action":"manual"});c.action({"action":"move","x":0,"y":10});c.tick()
        self.fresh(c,[5]+[200]*11);self.assertEqual(self.sent[-1],command(None));self.assertIsNone(c.s["direction"])
    def test_failed_stop(self):
        def fail(_): raise ConnectionError("fake port down")
        c=self.controller(physical=True,sender=fail);self.fresh(c);c.action({"action":"manual"});c.action({"action":"move","x":0,"y":10});c.tick()
        self.assertTrue(c.s["stop_pending"]);self.assertEqual(c.s["mode"],"observe");self.assertEqual(c.action({"action":"auto"})[1],409)
    def test_sim_never_sends_tcp(self):
        c=self.controller();self.fresh(c);c.action({"action":"manual"});c.action({"action":"move","x":0,"y":10});c.tick();c.action({"action":"stop"})
        self.assertEqual(self.sent,[])
    def test_repair_repeat(self):
        old=dict(INITIAL,name="Explorador seguro",rest_probability=.35)
        def llm(_,prompt):
            self.prompts.append(prompt)
            return json.dumps(old if len(self.prompts)==1 else dict(name="Curioso",feature="novelty",delta=1.0,rest_probability=.15))
        c=self.controller(llm);c.activate(old)
        self.assertTrue(c.start_mutation());c.worker.join(2)
        self.assertEqual(c.s["attempt"],2);self.assertEqual(c.s["brain"],old);self.assertEqual(c.s["mutation"],"validated")
        self.assertIn("Behavior unchanged",self.prompts[1]);self.assertIn("delta",self.prompts[1])
        c.tick();self.assertEqual(c.s["brain"]["name"],"Curioso");self.assertEqual(c.s["brain"]["rest_probability"],.15)
        self.assertTrue((Path(self.tmp.name)/"generation_000002.json").exists())
    def test_exhausted_retains_brain(self):
        c=self.controller(lambda *_:"{}");c.start_mutation();c.worker.join(2)
        self.assertEqual(c.s["attempt"],3);self.assertEqual(c.s["mutation"],"exhausted");self.assertEqual(c.s["brain"],INITIAL)
    def test_default_21_attempts(self):
        self.cfg["correction_attempts"]=20
        def llm(_,prompt):
            self.prompts.append(prompt); return "{}"
        c=self.controller(llm); c.start_mutation(); c.worker.join(2)
        self.assertEqual(len(self.prompts),21); self.assertEqual(c.s["attempt"],21)
        self.assertEqual(c.s["mutation"],"exhausted")
    def test_cancel_discards(self):
        ready=threading.Event();release=threading.Event()
        def llm(*_):
            ready.set();release.wait(2)
            return json.dumps(dict(INITIAL,rest_probability=.2))
        c=self.controller(llm);c.start_mutation();self.assertTrue(ready.wait(1));c.cancel_mutation()
        self.assertFalse(c.start_mutation());release.set();c.worker.join(2);c.tick();self.assertEqual(c.s["brain"],INITIAL)
    def test_meaningless_rewrite(self):
        with self.assertRaises(ValueError): check_changed(INITIAL,dict(INITIAL,expression="("+INITIAL["expression"]+") * 2"))
    def test_interval(self):
        with self.assertRaises(ValueError): validate(dict(INITIAL,expression="clearance / (risk - 0.3)"))
    def test_history(self):
        c=self.controller();c.activate(dict(INITIAL,name="Otra",rest_probability=.15))
        d=self.controller();self.assertEqual(d.s["generation"],1);self.assertEqual(d.s["brain"]["name"],"Otra")
    def test_rest_is_not_blocked(self):
        c=self.controller();self.fresh(c);c.action({"action":"auto"})
        from unittest.mock import patch
        with patch("app.random.random",return_value=0): c.tick()
        self.assertEqual(c.s["decision"]["code"],"rest");self.assertEqual(c.experience["rest"],1)
    def test_flask(self):
        try: import flask
        except ImportError: self.skipTest("Flask no instalado en entorno de pruebas")
        c=self.controller();self.fresh(c);client=create_app(c).test_client()
        self.assertEqual(client.get("/").status_code,200)
        for path in ("/api/state","/api/scan","/api/movement"):
            r=client.get(path);self.assertEqual(r.status_code,200);self.assertEqual(r.headers["X-Hexapod-Version"],"3.0")
        self.assertEqual(client.post("/api/action",json={"action":"manual"}).status_code,403)
        self.assertEqual(client.post("/api/action",json={"action":"manual"},headers={"X-Token":c.token}).status_code,200)
