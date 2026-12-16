"""Supervisor independiente del modelo. 0° delante, 90° derecha."""
import math
from vector import angle, sectors, polar, capped

def sectorize(points, config):
    bins=[[] for _ in range(12)]
    raw=[[] for _ in range(12)]
    kept=[]; masked=[]
    for a,r in points:
        if not (math.isfinite(a) and math.isfinite(r) and r>0): continue
        a%=360; i=int((a+15)%360/30)
        raw[i].append(r)
        # Solo reflectores medidos, no un rango completo de distancias.
        mask=config["self_mask_enabled"] and any(
            abs((a-m["angle_deg"]+180)%360-180)<=m["half_width_deg"]
            and abs(r-m["range_cm"])<=m["tolerance_cm"]
            for m in config["self_mask"])
        if mask: masked.append([a,r])
        else: bins[i].append(r); kept.append([a,r])
    count=[len(b) for b in bins]
    # Incluso un punto cercano aislado permanece como evidencia de peligro.
    minima=[min(b) if b else None for b in bins]
    ds=[round(min(b),1) if len(b)>=config["min_points_per_sector"] else None for b in bins]
    return dict(scan=kept,masked_scan=masked,sectors=ds,raw_sectors=[round(min(b),1) if b else None for b in raw],sector_counts=count,minima=minima)

def assess(v, state, config, now):
    if not v or tuple(v)==(0,0):
        return {"allowed":False,"code":"zero_vector","reason":"Vector cero","sectors":[]}
    ids=sectors(v)
    def result(code, reason, blocked=()):
        return {"allowed":code=="clear","code":code,"reason":reason,"sectors":ids,"blocked_sectors":list(blocked)}
    if state["sensor"]!="ok" or not state["scan_time"] or now-state["scan_time"]>config["max_scan_age"]:
        return result("sensor_stale","LiDAR sin lectura reciente")
    ds=state["sectors"]; minima=state["minima"]
    close=[i for i,d in enumerate(minima) if d is not None and d<config["hard_stop_cm"]]
    if close:
        return result("body_clearance","Objeto dentro del perímetro de protección: "+", ".join(f"S{i:02}={minima[i]:.1f} cm" for i in close),close)
    # No sabemos si una zona sin cobertura contiene algo al alcance de las patas.
    missing=[i for i,d in enumerate(ds) if d is None]
    if missing:
        return result("unknown","Cobertura insuficiente en "+", ".join(f"S{i:02}" for i in missing),missing)
    bad=[i for i in ids if minima[i]<config["clearance_cm"]]
    if bad:
        return result("direction_blocked","Trayectoria bloqueada: "+", ".join(f"S{i:02}={minima[i]:.1f} cm" for i in bad),bad)
    return result("clear","Trayectoria permitida")

def headings(state,config,now):
    return {str(a):assess(capped(polar(a,config["speed"]),config["speed"]),state,config,now)
            for a in range(0,360,config["autonomous_heading_step"])}
