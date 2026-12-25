import sqlite3
import unittest

from src.analysis import interval, load, ranks, results
from src.postmodel import Arm, calibrate, decide


class Snapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = sqlite3.connect(':memory:')
        load(cls.db)
        cls.r = results(cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_control_totals(self):
        base, selected = self.r['kpi']['all'], self.r['kpi']['frozen']
        self.assertEqual((base['n'], selected['n']), (238, 172))
        self.assertEqual((base['turnover'], selected['turnover']), (606, 472))
        self.assertAlmostEqual(base['pnl'], 40.235989016)
        self.assertAlmostEqual(selected['roi'], 39.9238791/472)
        self.assertEqual(self.r['overlap'], 3)

    def test_schema_rejects_bad_data(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('INSERT INTO positions SELECT * FROM positions LIMIT 1')
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO forecasts VALUES ('missing',0,0)")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('UPDATE positions SET cost=cost+1')
        self.db.rollback()

    def test_gap_identity(self):
        self.assertEqual((self.r['n_pairs'], self.r['failed']), (127, 6))
        for r in self.r['gaps']:
            self.assertAlmostEqual(r['delta'], r['entry_effect']+r['sale_residual']+
                                   r['cost_effect']+r['failures'])

    def test_stake_composition(self):
        rows = self.r['by_stake']
        skipped = {r['stake']: r['n'] for r in rows if not r['take']}
        self.assertEqual(skipped, {2: 65, 4: 1})
        self.assertEqual(sum(r['n'] for r in rows), 238)

    def test_window(self):
        for name, row in self.r['kpi'].items():
            seq = [h for h in self.r['hourly'] if h['policy'] == name]
            self.assertAlmostEqual(seq[-1]['cumulative'], row['pnl'])

    def test_uncertainty(self):
        self.assertEqual(interval([0,0,0],draws=100), [0,0])
        self.assertLess(self.r['ci'][0], 0)
        self.assertGreater(self.r['ci'][1], 0)
        self.assertEqual(ranks([9,1,1]), [2,.5,.5])

    def test_cost_stress(self):
        for name in self.r['kpi']:
            net = [r['pnl'] for r in self.r['stress'] if r['policy'] == name]
            self.assertEqual(net, sorted(net,reverse=True))
            self.assertAlmostEqual(net[0], self.r['kpi'][name]['pnl'])


class Policy(unittest.TestCase):
    def test_knots(self):
        knots = ((0,0),(2,1))
        self.assertEqual([calibrate(x,knots) for x in (-1,1,4)], [0,.5,1])

    def test_strict_cutoff_and_gap(self):
        args = dict(gap_by_kind={'A':.125}, kind='A', default_gap=.25, tau=.125)
        arm = Arm(.01, 1, .25)
        self.assertIsNone(decide([arm], **args))
        self.assertIsNone(decide([], **args))
        self.assertEqual(decide([arm], **args, sol_pair=False, gap_nonsol=0), (arm,.25))


if __name__ == '__main__':
    unittest.main()
