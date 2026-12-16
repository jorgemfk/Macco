import unittest, math
from vector import *
class VectorTests(unittest.TestCase):
    def test_cardinal(self):
        self.assertEqual([polar(a,20) for a in (0,90,180,270)],[(0,20),(20,0),(0,-20),(-20,0)])
    def test_diagonal(self):
        self.assertEqual(command((5,10)), 'CMD_MOVE#1#5#10#8#0\n')
        self.assertAlmostEqual(angle((5,10)),26.565051,places=5)
        self.assertEqual(sectors((5,10)),[0,1,2])
    def test_stop(self): self.assertEqual(command(None),'CMD_MOVE#1#0#0#8#0\n')
    def test_invalid(self):
        for v in [(21,0),(float('nan'),0),(True,0),(None,0)]:
            with self.assertRaises(ValueError): vector(*v)
    def test_cap(self):
        for x in range(-20,21):
            for y in range(-20,21):
                for speed in (1,10,20): self.assertLessEqual(math.hypot(*capped((x,y),speed)),speed)
        self.assertEqual(capped((5,10),20),(5,10))
