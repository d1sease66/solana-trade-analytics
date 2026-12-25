"""Проверки на утечку, пересечение срезов и согласованность метрик."""
import unittest
try:
    from ml.train import (FEATURES, TEST, GAP, ROOT, OUT, dataset, windows, fit_predict,
                          pd, np, policy, scores)
except ModuleNotFoundError as e:
    raise unittest.SkipTest('Для ML установите requirements.txt') from e
import json


class Timeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.df = dataset()
        cls.history = cls.df[cls.df.hour_msk < TEST-GAP]
        cls.test = cls.df[cls.df.asset_id.str.startswith('T')]

    def test_splits(self):
        self.assertEqual((len(self.history),len(self.test)), (1337,238))
        self.assertLess(self.history.hour_msk.max()+GAP, self.test.hour_msk.min())
        self.assertFalse(set(self.test.asset_id) & set(self.history.asset_id))
        checked = set()
        for _, past, valid in windows(self.history):
            self.assertLess(past.hour_msk.max()+GAP,valid.hour_msk.min())
            self.assertFalse(checked & set(valid.asset_id))
            checked.update(valid.asset_id)
        self.assertEqual(len(checked),1029)

    def test_input_contract(self):
        self.assertFalse(set(FEATURES) & {'net','win','state','asset_id','hour_msk'})
        base = pd.read_csv(ROOT/'data/positions.csv')
        join = base.merge(self.test, on='asset_id',validate='one_to_one')
        self.assertEqual(len(join),238)
        for k in ['net','tier','stake']:
            np.testing.assert_allclose(join[k+'_x'],join[k+'_y'])

    def test_unknown_leader_and_no_target_dependency(self):
        # Если при прогнозировании подменить исход, оценка не должна измениться.
        _, train, future = next(windows(self.history))
        changed = future.copy()
        changed['leader'] = 'unseen'
        model, before = fit_predict('Logistic', train, changed)
        changed['net'] = 999
        changed['win'] = 1-changed.win
        np.testing.assert_allclose(before, model.predict_proba(changed[FEATURES])[:,1])

    def test_control(self):
        _, prob = fit_predict('Prior',self.history,self.test)
        np.testing.assert_allclose(prob, self.history.win.mean())
        self.assertAlmostEqual(scores(self.test.win,prob)['auc'],.5)
        self.assertAlmostEqual(policy('All',self.test)['pnl'],40.235989016)

    def test_saved_predictions(self):
        pred = pd.read_csv(OUT/'predictions.csv')
        meta = json.loads((OUT/'metrics.json').read_text())
        self.assertTrue(pred.prob.between(0,1).all())
        self.assertEqual(set(pred.asset_id),set(self.test.asset_id))
        self.assertAlmostEqual(scores(pred.win,pred.prob)['brier'],meta['test']['brier'])
        self.assertTrue((pred.selected==(pred.prob>=meta['cutoff'])).all())
        cv = pd.read_csv(OUT/'ranking.csv')
        self.assertEqual(cv.iloc[0].model, meta['winner'])
