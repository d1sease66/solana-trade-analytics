"""SQL отвечает за витрины. Python проверяет входы и оценивает неопределённость."""
import csv
import math
import random
import sqlite3
from datetime import datetime
from pathlib import Path
from statistics import correlation, mean, median

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {'positions': 238, 'forecasts': 238, 'pairs': 127}


def load(db, folder=ROOT / 'data'):
    """Загружаем зафиксированный срез. Если файл обрезан, отчёт строить нельзя."""
    db.row_factory = sqlite3.Row
    db.executescript((ROOT / 'sql/schema.sql').read_text(encoding='utf-8'))
    with db:
        for table, expected in COUNTS.items():
            schema = db.execute(f'PRAGMA table_info({table})').fetchall()
            fields = [r['name'] for r in schema]
            placeholders = ','.join('?' for _ in fields)
            with (folder / f'{table}.csv').open(encoding='utf-8', newline='') as f:
                reader = csv.reader(f)
                if next(reader) != fields:
                    raise ValueError(f'{table}: неверная схема')
                for row in reader:
                    if len(row) != len(fields) or any(not v.strip() for v in row):
                        raise ValueError(f'{table}: пустое или лишнее поле')
                    for meta, value in zip(schema, row):
                        if meta['name'] == 'hour_msk':
                            datetime.strptime(value, '%Y-%m-%d %H:%M')
                        if meta['type'] != 'TEXT' and not math.isfinite(float(value)):
                            raise ValueError('Некорректное число')
                    db.execute(f'INSERT INTO {table} VALUES ({placeholders})', row)
            if db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] != expected:
                raise ValueError(f'{table}: неполный или другой срез')
    db.executescript((ROOT / 'sql/analysis.sql').read_text(encoding='utf-8'))
    error = db.execute('''SELECT MAX(ABS(delta-entry_effect-sale_residual-cost_effect-failures))
                          FROM gap''').fetchone()[0]
    if error > 1e-8:
        raise ValueError('Сумма эффектов не совпала с разрывом')


def ranks(values):
    """Равные значения получают средний ранг. Нумерация с 0 не меняет корреляцию."""
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[i]] == values[order[j]]:
            j += 1
        for index in order[i:j]:
            result[index] = (i+j-1)/2
        i = j
    return result


def interval(deltas, seed=42, draws=10000):
    """Парный бутстреп. Повторно выбираем часы с возвращением, а не сделки.

    Дельта уже содержит обе политики одного часа. Пересэмплируя их раздельно,
    мы потеряли бы связь. Длинные серии зависимых часов этот метод не учитывает.
    """
    rng = random.Random(seed)
    sums = sorted(sum(rng.choices(deltas, k=len(deltas))) for _ in range(draws))
    return [sums[int(draws*.025)], sums[int(draws*.975)-1]]


def results(db):
    def records(sql):
        return [dict(row) for row in db.execute(sql)]

    trades = records('SELECT * FROM trades ORDER BY hour_msk,asset_id')
    hourly = records('SELECT * FROM hourly ORDER BY hour_msk,policy')
    kpi = {r['policy']: r for r in records('SELECT * FROM kpi')}
    # Сравниваем с той же базой. Деньги пропущенных сделок не реинвестируются.
    delta = records("""SELECT hour_msk, SUM(CASE WHEN policy='all' THEN -pnl ELSE pnl END) AS diff
                       FROM hourly WHERE policy IN ('all','frozen')
                       GROUP BY hour_msk ORDER BY hour_msk""")
    gaps = records('SELECT * FROM gap')
    effects = {k: sum(row[k] for row in gaps) for k in
               ['benchmark', 'entry_effect', 'sale_residual', 'cost_effect', 'failures', 'live_net', 'delta']}
    actual = ranks([t['realized'] for t in trades])
    metrics = {}
    for model in ['frozen', 'refit']:
        errors = [t[model]-t['realized'] for t in trades]
        metrics[model] = dict(spearman=correlation(ranks([t[model] for t in trades]), actual),
                              mae=mean(map(abs, errors)), bias=mean(errors))

    stress = []
    for policy in kpi:
        selected = list(db.execute(
            'SELECT * FROM decisions WHERE policy=? AND take=1', (policy,)))
        profit = sorted(t['net'] for t in selected)
        kpi[policy].update(median=median(profit), without_top5=sum(profit[:-5]))
        for haircut in [0, .03, .05, .08]:
            # Моделируем снижение выручки при той же сумме входа и тех же расходах.
            net = sum(r['net'] - haircut*r['sold'] for r in selected)
            stress.append(dict(policy=policy, haircut=haircut, pnl=net))

    return dict(kpi=kpi, metrics=metrics, effects=effects, n_pairs=len(gaps),
                failed=sum(r['live_state']=='failed' for r in gaps),
                overlap=db.execute('SELECT COUNT(*) FROM pairs JOIN positions USING(asset_id)').fetchone()[0],
                ci=interval([r['diff'] for r in delta]), hours=len(delta), stress=stress,
                by_stake=records('SELECT * FROM by_stake'),
                calibration=records('SELECT * FROM calibration ORDER BY band'), hourly=hourly,
                trades=trades, gaps=gaps)
