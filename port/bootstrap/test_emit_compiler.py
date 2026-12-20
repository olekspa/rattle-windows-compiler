"""Run with python -B bootstrap/test_emit_compiler.py."""
import unittest
from types import SimpleNamespace
from emit_compiler import decode

class DecodeTest(unittest.TestCase):
    piece = SimpleNamespace(item='test', offset=8, size=1, pointer_count=0, pe_kind=1)
    block = 'some (1 ∷ 8 ∷ 1 ∷ 0 ∷ 42 ∷ []) ∷ '

    def test_sequence(self):
        text = self.block + 'std.Option.' + self.block + '[]'
        self.assertEqual(list(decode(text, [self.piece]*2)), [[1,8,1,0,42]]*2)

    def test_invalid(self):
        for text in ('some ([]) ∷ []', self.block, self.block+'[] ', self.block*2+'[]',
                     self.block.replace('8', '9')+'[]', 'none ∷ []'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                list(decode(text, [self.piece]))

if __name__ == '__main__':
    unittest.main()
