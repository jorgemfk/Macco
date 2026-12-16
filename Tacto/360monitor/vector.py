import math

def vector(x,y):
    if any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>20 for v in (x,y)):
        raise ValueError('X/Y must be finite numbers in [-20,20]')
    return round(x),round(y)

def polar(angle,speed):
    return vector(speed*math.sin(math.radians(angle)),speed*math.cos(math.radians(angle)))

def angle(v):
    return math.degrees(math.atan2(v[0],v[1]))%360

def sectors(v):
    a=angle(v); i=int((a+15)%360/30)
    return [(i+j)%12 for j in (-1,0,1)]

def command(v):
    x,y=vector(*(v or (0,0))); return f'CMD_MOVE#1#{x}#{y}#8#0\n'

def capped(v, speed):
    """Strict radial cap after integer rounding."""
    x,y=vector(*v); mag=math.hypot(x,y)
    if mag<=speed: return x,y
    x,y=round(x*speed/mag),round(y*speed/mag)
    while math.hypot(x,y)>speed:
        if abs(x)>=abs(y): x-=1 if x>0 else -1
        else: y-=1 if y>0 else -1
    return x,y
