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
