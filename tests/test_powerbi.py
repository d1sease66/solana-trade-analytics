"""Структурные проверки PBIP без подключения к Power BI Service."""
import json
import unittest
from pathlib import Path
from powerbi.build import MODEL, DEF, read, make_tables


class BI(unittest.TestCase):
    def test_model_matches_export(self):
        model = json.loads((MODEL/'model.bim').read_text(encoding='utf-8'))['model']
        self.assertEqual(model['tables'], make_tables())

    def test_report_bindings(self):
        tables = {t['name']:t for t in make_tables()}
        pages = json.loads((DEF/'pages/pages.json').read_text())['pageOrder']
        self.assertEqual(len(pages),3)
        count = 0
        for page in pages:
            seen = set()
            for f in (DEF/'pages'/page).glob('visuals/*/visual.json'):
                v = json.loads(f.read_text(encoding='utf-8'))
                self.assertNotIn(v['name'],seen)
                seen.add(v['name'])
                pos = v['position']
                self.assertLessEqual(pos['x']+pos['width'],1280)
                self.assertLessEqual(pos['y']+pos['height'],720)
                for role in v['visual']['query']['queryState'].values():
                    for proj in role['projections']:
                        key, field = next(iter(proj['field'].items()))
                        entity = field['Expression']['SourceRef']['Entity']
                        self.assertIn(field['Property'], [p['name'] for p in tables[entity][key.lower()+'s']])
                count += 1
        self.assertEqual(count,19)

    def test_rule_totals(self):
        # Пересчитываем число входов и результат прямо по строкам M-таблицы.
        tables = make_tables()
        def records(table):
            parts = table['partitions'][0]['source']['expression'][3]
            return [json.loads('['+line.strip().rstrip(',')[1:-1]+']') for line in parts.splitlines()]
        rules, test, validation, pairs = map(records,tables)
        self.assertEqual(list(map(len,[rules,test,validation,pairs])),[1190,238,12,127])
        expected = read('results/kpi.csv') + [read('results/ml/policies.csv')[1]]
        for number, name in enumerate(['all','frozen','refit','tier','Model'],1):
            ref = next(x for x in expected if x['policy']==name)
            selected = [r for r in rules if r[1].startswith(str(number)) and r[2]]
            self.assertEqual(len(selected),int(ref['n']))
            self.assertAlmostEqual(sum(r[4] for r in selected),float(ref['pnl']))
            self.assertAlmostEqual(sum(r[3] for r in selected),float(ref['turnover']))
        for state, asset, sim, live, *terms in pairs:
            self.assertAlmostEqual(sum(terms),live-sim)
