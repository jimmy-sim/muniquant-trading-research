"""Only artificial strategies, returns and hypothetical fields."""
import unittest
from dataclasses import replace

from mq import selection
from mq.backtest import Run
from mq.scoring import points


def example(sr, closes=10):
    v = (0.,) * 239 if sr is None else (0., .001, -.0004) * 79 + (0., 0.)
    return Run(sr, .3, 50, .25, 5, 20, closes, 5, 5, .1, .2, .15, 1, 70, v)


def row(sr, **overrides):
    r = dict(sr=sr, net_pct=.5, ex_best_pct=.25, sr_p10=sr-.1, closes=10, orders=20,
             peak_lots=1, points=example(sr).scenarios())
    r.update(overrides)
    return r


class ChallengerTests(unittest.TestCase):
    def setUp(self):
        self.rows = {'floor':[row(2), row(2)], 'mean':[row(1.5), row(3)]}

    def decide(self, supported=True):
        specs = [dict(label=k, family="daily", kind="daily", rule=dict(exit="signal"))
                 for k in self.rows]
        discovery = dict(rows={k:dict(supported=(k=='floor' or supported)) for k in self.rows})
        return selection.select(discovery,dict(rows=self.rows),{},specs,'floor',9)

    def test_one_challenger_does_not_replace_lead(self):
        self.rows['runner']=[row(1.6),row(2.5)]
        d = self.decide()
        self.assertEqual((d['lead'], d['challenger'], d['fallback']), ('floor', 'mean', None))
        self.assertEqual([s['label'] for s in d['shortlist']], ['floor', 'mean'])

    def test_deduplicate_the_fallback(self):
        specs = [dict(label=k, kind="daily", family=k, rule=dict(exit="signal")) for k in self.rows]
        info = dict(rows={k:dict(supported=True) for k in self.rows})
        d = selection.select(info,dict(rows=self.rows),{},specs,'floor',9)
        self.assertEqual((d['challenger'],d['fallback']),('mean','mean'))
        self.assertEqual(len(d['shortlist']),2)

    def test_no_cherry_picking_or_weak_support(self):
        self.assertIsNone(self.decide(False)['challenger'])
        for change in (dict(ex_best_pct=0),dict(sr_p10=0),dict(closes=7),dict(net_pct=0),
                       dict(peak_lots=2),dict(peak_lots=2,sizing=dict(supported=False))):
            with self.subTest(change=change):
                self.rows['mean'][0] = row(1.5,**change)
                self.assertIsNone(self.decide()['challenger'])
        self.rows['mean'][0] = row(1.5,peak_lots=2,sizing=dict(supported=True))
        self.assertEqual(self.decide()['challenger'],'mean')
        self.rows['mean'] = [row(1.5),row(2.5)]
        self.assertIsNone(self.decide()['challenger'])
        self.assertIsNone(selection.highest_average(None,['mean'],self.rows))

    def test_low_activity_is_still_eligible_in_original_ranking(self):
        self.rows = {'floor':[row(2.6,closes=7)]*2}
        self.assertEqual(self.decide()['lead'],'floor')


class PairedTests(unittest.TestCase):
    def test_trade_penalty_can_change_winner(self):
        a,b = example(2.8,5),example(.5,8)
        pair = selection.paired_review([a],[b],4)
        self.assertEqual(pair['points'],[9.53,-2.85,-12.75])
        self.assertIn('field changes winner',pair['flags'])
        self.assertIn('points differ from Sharpe',pair['flags'])
        self.assertIn('under 8',pair['flags'])
        self.assertEqual(points(10,7,-2,3),87.5)

    def test_matched_differences_not_subtraction_of_medians(self):
        a = [example(1),example(2),example(3)]
        b = [example(0),example(1),example(3)]
        first = selection.paired_review(a,b,6)
        other = selection.paired_review(a,[b[2],b[0],b[1]],6)
        self.assertEqual(first['points'],[19.8,9.9,4.95])
        self.assertEqual(first['ties'],[1,1,1])
        self.assertEqual(other['points'],[39.6,19.8,9.9])
        self.assertEqual(first,selection.paired_review(a,b,6))

    def test_no_additional_credit_past_eight_and_saturation(self):
        same = selection.paired_review([example(2,8)],[example(2,90)],9)
        self.assertEqual(same['points'],[0,0,0])
        self.assertEqual(same['ties'],[1,1,1])
        self.assertIn('path can erase gap',same['flags'])
        v = selection.paired_review([example(4)],[example(3)],11)
        self.assertEqual(v['points'][0],0)
        self.assertNotIn('field changes winner',v['flags'])

    def test_no_false_certainty_from_blank_or_unpaired_draws(self):
        blank=example(None,0)
        r=selection.paired_review([blank],[example(1)],42)
        self.assertEqual(r['path']['valid'],0)
        self.assertTrue(all(v<0 for v in r['points']))
        self.assertIsNone(r['median_sr'])
        self.assertIn('few defined resamples', r['flags'])
        for a,b in (([],[]), ([blank],[]), ([blank],[replace(blank,returns=(0.,)*120)])):
            with self.assertRaises(ValueError):
                selection.paired_review(a,b,4)
