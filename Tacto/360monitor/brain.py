import ast, math, json, random, operator
FEATURES=('clearance','novelty','persistence','risk','noise','attraction')
INITIAL={'name':'Explorador inicial','expression':'0.7*clearance + 0.6*novelty + 0.2*persistence - risk + 0.1*noise','rest_probability':0.05}
OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
def compile_expression(expression):
    if not isinstance(expression,str) or len(expression)>300: raise ValueError('expression must be a string of at most 300 characters')
    tree=ast.parse(expression,mode='eval')
    if len(list(ast.walk(tree)))>80: raise ValueError('expression too complex')
    def build(n):
        if isinstance(n,ast.Constant) and type(n.value) in (int,float) and abs(n.value)<=10: return lambda f:n.value
        if isinstance(n,ast.Name) and n.id in FEATURES: return lambda f:f[n.id]
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
            a=build(n.operand); return lambda f:-a(f) if isinstance(n.op,ast.USub) else a(f)
        if isinstance(n,ast.BinOp) and type(n.op) in OPS:
            a,b=build(n.left),build(n.right); op=OPS[type(n.op)]; return lambda f:op(a(f),b(f))
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='abs' and len(n.args)==1 and not n.keywords:
            a=build(n.args[0]); return lambda f:abs(a(f))
        raise ValueError('Forbidden expression node: '+type(n).__name__)
    fn=build(tree.body)
    # Conservative interval proof: every feature ranges from 0 to 1.
    # Reject possible zero denominators, not just sampled division by zero.
    def bounds(n):
        if isinstance(n,ast.Constant): return n.value,n.value
        if isinstance(n,ast.Name): return 0.,1.
        if isinstance(n,ast.UnaryOp):
            lo,hi=bounds(n.operand)
            return (-hi,-lo) if isinstance(n.op,ast.USub) else (lo,hi)
        if isinstance(n,ast.Call):
            lo,hi=bounds(n.args[0]); return (0 if lo<=0<=hi else min(abs(lo),abs(hi)),max(abs(lo),abs(hi)))
        a,b=bounds(n.left); c,d=bounds(n.right)
        if isinstance(n.op,ast.Add): return a+c,b+d
        if isinstance(n.op,ast.Sub): return a-d,b-c
        if isinstance(n.op,ast.Div):
            if c<=0<=d: raise ValueError("Division denominator may reach zero")
            c,d=1/d,1/c
        vals=(a*c,a*d,b*c,b*d)
        return min(vals),max(vals)
    lo,hi=bounds(tree.body)
    if not all(math.isfinite(x) and abs(x)<=1000 for x in (lo,hi)):
        raise ValueError("Score interval exceeds safe numeric limits")
    def score(f):
        v=fn(f)
        if not math.isfinite(v) or abs(v)>1000: raise ValueError('score not finite or too large')
        return v
    return score

def validate(b):
    if not isinstance(b,dict) or set(b)!=set(INITIAL): raise ValueError('Required exact keys: name, expression, rest_probability')
    if not isinstance(b['name'],str) or not 1<=len(b['name'])<=80: raise ValueError('Invalid name')
    p=b['rest_probability']
    if type(p) not in (int,float) or not 0<=p<=0.4: raise ValueError('rest_probability must be 0..0.4')
    fn=compile_expression(b['expression']); rng=random.Random(42); scores=[]
    for v in (0,0.5,1): scores.append(fn(dict.fromkeys(FEATURES,v)))
    for _ in range(500): scores.append(fn({k:rng.random() for k in FEATURES}))
    if max(scores)-min(scores)<1e-6: raise ValueError('Constant decision score')
    return fn

def parse(raw):
    raw=raw.strip()
    if raw.startswith('```') and raw.endswith('```'): raw=raw.split('\n',1)[1][:-3].strip()
    def pairs(items):
        d={}
        for k,v in items:
            if k in d: raise ValueError('Duplicate key: '+k)
            d[k]=v
        return d
    b=json.loads(raw,object_pairs_hook=pairs); validate(b); return b

def check_changed(old,new):
    """Compare ranking, not spelling. Include realistic correlated features."""
    before,after=validate(old),validate(new)
    if abs(old["rest_probability"]-new["rest_probability"])>=0.02-1e-9:
        return
    rng=random.Random(391)
    for _ in range(120):
        batch=[]
        for i in range(12):
            c=rng.uniform(.2,1)
            batch.append(dict(clearance=c,risk=1-c,attraction=1-abs(c-.45),
                              novelty=rng.random(),persistence=float(i==0),noise=rng.random()))
        a=[before(f) for f in batch]; b=[after(f) for f in batch]
        if max(range(12),key=a.__getitem__)!=max(range(12),key=b.__getitem__): return
    raise ValueError("Behavior unchanged: change priority of a feature significantly or rest_probability by at least 0.02")

def parse_object(raw):
    raw=raw.strip()
    if raw.startswith('```') and raw.endswith('```'):
        raw=raw.split('\n',1)[1][:-3].strip()
    def pairs(items):
        d={}
        for k,v in items:
            if k in d: raise ValueError("Duplicate key: "+k)
            d[k]=v
        return d
    obj=json.loads(raw,object_pairs_hook=pairs)
    if not isinstance(obj,dict): raise ValueError("Expected JSON object")
    return obj

def linear_coeffs(node):
    """Extract affine coefficients if possible; otherwise leave expression intact."""
    if isinstance(node,ast.Constant) and type(node.value) in (int,float): return float(node.value),{}
    if isinstance(node,ast.Name) and node.id in FEATURES: return 0.,{node.id:1.}
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
        c,d=linear_coeffs(node.operand); s=-1 if isinstance(node.op,ast.USub) else 1
        return c*s,{k:v*s for k,v in d.items()}
    if isinstance(node,ast.BinOp):
        c,a=linear_coeffs(node.left); d,b=linear_coeffs(node.right)
        if isinstance(node.op,(ast.Add,ast.Sub)):
            s=1 if isinstance(node.op,ast.Add) else -1
            return c+s*d,{k:a.get(k,0)+s*b.get(k,0) for k in set(a)|set(b)}
        if isinstance(node.op,ast.Mult) and (not a or not b):
            if a: c,d,a,b=d,c,b,a
            return c*d,{k:c*v for k,v in b.items()}
        if isinstance(node.op,ast.Div) and not b and d:
            return c/d,{k:v/d for k,v in a.items()}
    raise ValueError("Not affine")

def apply_patch(old,patch):
    if set(patch)!={"name","feature","delta","rest_probability"}: raise ValueError("Required exact keys: name, feature, delta, rest_probability")
    f=patch["feature"]; d=patch["delta"]
    if f not in FEATURES: raise ValueError("feature must be one of "+", ".join(FEATURES))
    if type(d) not in (int,float) or not math.isfinite(d) or not .15<=abs(d)<=2:
        raise ValueError("delta must be a nonzero number, magnitude 0.15..2")
    try:
        _,coeff=linear_coeffs(ast.parse(old["expression"],mode="eval").body)
    except ValueError:
        exp=f"({old['expression']}) + ({d:.5g})*{f}"
    else:
        coeff[f]=coeff.get(f,0)+d
        # Normalize the complete affine policy if necessary, maintaining relative priorities.
        max_c=max(1.,max(abs(x) for x in coeff.values())/9.)
        exp=" + ".join(f"({coeff[k]/max_c:.5g})*{k}" for k in FEATURES if abs(coeff.get(k,0))>1e-8)
    new=dict(name=patch["name"],expression=exp,rest_probability=patch["rest_probability"])
    validate(new); check_changed(old,new); return new
