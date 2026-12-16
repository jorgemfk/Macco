"""LLM local: generación libre restringida + reparación por edición estructurada."""
import json, urllib.request
from brain import FEATURES, parse_object, validate, check_changed, apply_patch

def ask(config,prompt):
    req=urllib.request.Request(config["api_url"],data=json.dumps({
        "model":config["model"],"stream":False,
        "messages":[{"role":"system","content":"Output one JSON object. Do not copy the current policy. Follow the requested schema exactly."},
                    {"role":"user","content":prompt}]}).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=config["api_timeout"]) as r:
        payload=json.loads(r.read(131072))
    if payload.get("error"): raise RuntimeError(str(payload["error"]))
    raw=payload["message"]["content"]
    if not isinstance(raw,str): raise ValueError("Missing model content")
    return raw

def prompt_for(old,experience,attempt,error="",raw=""):
    # First attempt and every fifth correction: a complete new policy.
    full=attempt==1 or (attempt-1)%5==0
    if full:
        p=("Write a NEW policy for scoring safe robot directions. Return exactly the keys name (string), "
           "expression (math string), rest_probability (number 0..0.4). "
           "Use ONLY clearance, novelty, persistence, risk, noise, attraction; each 0..1. "
           "Numbers -10..10. Operators + - * and abs(). No division, no code. "
           "Change relative feature priorities, not just name or formatting. "
           "Higher score means preferred direction. Safety is checked externally. ")
    else:
        feature=FEATURES[(attempt-2)%len(FEATURES)]
        p=("Choose one mutation, not a full expression. Return exactly four keys: name (string), "
           "feature (string), delta (number), rest_probability (number 0..0.4). "
           f'Use feature "{feature}" if appropriate; allowed: '+", ".join(FEATURES)+". "
           "Choose a positive or negative delta with magnitude 0.15 to 2. "
           "The controller adds your delta to that feature's weight. "
           "Do not return the old expression. Do not return ranges or arrays. ")
    p+="Current policy: "+json.dumps(old,ensure_ascii=False)+"\nRecent experience: "+json.dumps(experience)
    if error: p+="\nPrevious response was invalid: "+raw[:650]+"\nExact error: "+error[:500]+"\nFix the error using the schema requested ABOVE, not the invalid response's schema."
    return full,p

def decode(raw,old,full):
    obj=parse_object(raw)
    if not full: return apply_patch(old,obj)
    validate(obj); check_changed(old,obj); return obj
