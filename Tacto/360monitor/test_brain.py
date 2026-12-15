import unittest,json
from brain import *
class Tests(unittest.TestCase):
 def test_initial(self): self.assertTrue(callable(validate(INITIAL)))
 def test_parse(self): self.assertEqual(parse('```json\n'+json.dumps(INITIAL)+'\n```'),INITIAL)
 def test_invalid(self):
  for e in ['__import__("os")','clearance/0','1','clearance**2','foo','clearance/(risk-risk)']:
   with self.subTest(e=e),self.assertRaises(Exception): validate(dict(INITIAL,expression=e))
 def test_missing(self):
  with self.assertRaises(ValueError): parse('{"name":"x"}')
 def test_duplicate(self):
  with self.assertRaises(ValueError): parse('{"name":"x","name":"y"}')
if __name__=='__main__': unittest.main()
