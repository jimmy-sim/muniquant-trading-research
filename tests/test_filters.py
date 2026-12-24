import unittest
from mq.filters import compare
from mq.fills import Fresh, draws, observed

FAST = Fresh(((0, 500),), ((0, 500),))
SLOW = Fresh(((0, 500),), ((2, 1250),))


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.p = [2000.] * 121
        self.u = draws(10, 3, 18)
        self.base = {1:1, 7:0, 40:-1, 45:0, 80:3, 90:0}
        self.keep = {1:1, 7:0, 80:3, 90:0}

    def test_avoided_loss_includes_spread(self):
        self.p[45] = 2020
        row = compare(self.p,self.base,self.keep,FAST,self.u)
        self.assertEqual((row['kept'],row['skipped']),(2,1))
        self.assertAlmostEqual(row['net_avoided'],25*(20+4020*.00025))
        self.assertAlmostEqual(row['net_change'],row['net_avoided'])
        self.assertAlmostEqual(row['without_best_save'],0)
        self.assertTrue(row['below_eight'])

    def test_excluding_winner_costs_money(self):
        self.p[45] = 1960
        row = compare(self.p,self.base,self.keep,FAST,self.u)
        self.assertAlmostEqual(row['net_avoided'],25*(-40+3960*.00025))
        self.assertAlmostEqual(row['net_avoided'],row['without_best_save'])

    def test_skips_can_change_next_fill(self):
        self.p[82] = 2010
        row = compare(self.p,self.base,self.keep,SLOW,self.u)
        self.assertAlmostEqual(row['retiming'],-3*25*10*1.00025)
        self.assertAlmostEqual(row['net_change'],row['retiming']+row['net_avoided'])

    def test_drops_all(self):
        row = compare(self.p,self.base,{},FAST,self.u)
        self.assertIsNone(row['delta_sr'])
        self.assertIsNone(row['wins'])
        self.assertAlmostEqual(row['net_change'],25*4000*5*.00025)
        self.assertAlmostEqual(row['without_best_save'],25*4000*2*.00025)
        self.assertTrue(all(v<0 for v in row['delta_points']))

    def test_eight_trade_multiplier(self):
        base={6*i+j:t for i in range(8) for j,t in [(1,1),(5,0)]}
        keep={k:v for k,v in base.items() if k<43}
        row=compare(self.p,base,keep,FAST,self.u)
        self.assertTrue(row['below_eight'])
        self.assertEqual((row['original'],row['kept']),(8,7))
        delta=[x-y for x,y in zip(observed(self.p,keep).scenarios(),observed(self.p,base).scenarios())]
        self.assertEqual(row['delta_points'],delta)

    def test_bad_controls_and_horizons(self):
        for bad in ({40:-1,44:0},{40:1,45:0},{40:-1},{40:0},{45:2,44:0},
                    {40:-1,41:1,45:0},{40:True,45:0},{0:1,2:0},{108:1,109:0}):
            with self.subTest(plan=bad), self.assertRaises(ValueError):
                compare(self.p,self.base,bad,FAST,self.u)
        self.assertIsNone(compare(self.p,self.base,self.base,FAST,self.u))
        for data,draw in ((self.p,[]),(self.p[:-1],self.u),(self.p,draws(9,1,17))):
            with self.assertRaises(ValueError):compare(data,self.base,self.keep,FAST,draw)

if __name__=='__main__':
    unittest.main()
