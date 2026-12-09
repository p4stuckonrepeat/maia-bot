"""Corpus allocation contract, no real evaluation PGN touched by unit tests."""
import unittest
from research.v6_tactical_dataset.corpus import partition_rows,norm

class CorpusTest(unittest.TestCase):
    def test_coupled_groups_and_repeatability(self):
        rows=[{'id':str(j),'siteyear':str(j//3),'moves':(str(j//2),)*24,
               'outcome':('win','loss','draw')[j%3],'era':197,'color':'white'} for j in range(72)]
        a,counts=partition_rows(rows,9)
        b,_=partition_rows(rows,9)
        self.assertEqual(a,b)
        x,y=a['development'],a['evaluation']
        self.assertEqual(len(x),9)
        self.assertEqual(len(y),9)
        self.assertFalse({r['siteyear'] for r in x}&{r['siteyear'] for r in y})
        self.assertFalse({r['moves'] for r in x}&{r['moves'] for r in y})
        self.assertEqual(sum(counts.values()),9)
    def test_event_normalization(self):
        self.assertEqual(norm('Rīga – 1965'), 'riga1965')

if __name__=='__main__':unittest.main()
