import unittest, math, time
from vector import *
import app
class VectorTests(unittest.TestCase):
 def test_cardinal(self):
  self.assertEqual([polar(a,20) for a in (0,90,180,270)],[(0,20),(20,0),(0,-20),(-20,0)])
 def test_diagonal(self):
  self.assertEqual(command((5,10)), 'CMD_MOVE#1#5#10#8#0\n'); self.assertAlmostEqual(angle((5,10)),26.565051,places=5)
  self.assertEqual(sectors((5,10)),[0,1,2])
 def test_stop(self): self.assertEqual(command(None),'CMD_MOVE#1#0#0#8#0\n')
 def test_invalid(self):
  for v in [(21,0),(float('nan'),0),(True,0),(None,0)]:
   with self.assertRaises(ValueError): vector(*v)
 def test_safety(self):
  app.state.update(sensor='ok',scan_time=time.monotonic(),sectors=[200]*12)
  self.assertTrue(app.safe((5,10))); app.state['sectors'][2]=40; self.assertFalse(app.safe((5,10)))
 def test_manual(self):
  app.state['mode']='manual'; old=app.C['speed']; app.C['speed']=20
  try:
   r=app.app.test_client().post('/api/action',json={'action':'move','x':5,'y':10},headers={'X-Token':app.token}); self.assertEqual(r.status_code,200); self.assertEqual(app.manual,(5,10))
  finally: app.C['speed']=old
