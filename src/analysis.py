"""SQL отвечает за витрины. Python проверяет входы и оценивает неопределённость."""
import random
from datetime import datetime
from decimal import Decimal
from statistics import correlation, mean, median

from psycopg import sql
from .database import SCHEMA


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


def results(db, *, schema=SCHEMA):
    """Используем тот же снимок для всех запросов внутри транзакции."""
    with db.transaction():
        db.execute(sql.SQL('SET LOCAL search_path TO {}, pg_temp').format(sql.Identifier(schema)))
        return _results(db)


def _results(db):
    def export(value):
        # Агрегация в БД точная. Для статистики и JSON приводим NUMERIC к float.
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, datetime):
            return value.strftime('%Y-%m-%d %H:%M')
        return value

    def records(query, params=None):
        return [{k: export(v) for k,v in row.items()} for row in db.execute(query, params)]

    trades = records('SELECT * FROM trades ORDER BY hour_msk,asset_id')
    hourly = records('SELECT * FROM hourly ORDER BY hour_msk,policy')
    kpi = {r['policy']: r for r in records('SELECT * FROM kpi ORDER BY policy')}
    # Сравниваем с той же базой. Деньги пропущенных сделок не реинвестируются.
    delta = records("""SELECT hour_msk, SUM(CASE WHEN policy='all' THEN -pnl ELSE pnl END) AS diff
                       FROM hourly WHERE policy IN ('all','frozen')
                       GROUP BY hour_msk ORDER BY hour_msk""")
    gaps = records('SELECT * FROM gap ORDER BY asset_id')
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
        selected = records('SELECT * FROM decisions WHERE policy=%s AND take ORDER BY asset_id',
                           (policy,))
        profit = sorted(t['net'] for t in selected)
        kpi[policy].update(median=median(profit), without_top5=sum(profit[:-5]))
        for haircut in [0, .03, .05, .08]:
            # Моделируем снижение выручки при той же сумме входа и тех же расходах.
            net = sum(r['net'] - haircut*r['sold'] for r in selected)
            stress.append(dict(policy=policy, haircut=haircut, pnl=net))

    return dict(kpi=kpi, metrics=metrics, effects=effects, n_pairs=len(gaps),
                failed=sum(r['live_state']=='failed' for r in gaps),
                overlap=db.execute('SELECT COUNT(*) AS n FROM pairs JOIN positions USING(asset_id)').fetchone()['n'],
                ci=interval([r['diff'] for r in delta]), hours=len(delta), stress=stress,
                by_stake=records('SELECT * FROM by_stake ORDER BY stake,take'),
                calibration=records('SELECT * FROM calibration ORDER BY band'), hourly=hourly,
                trades=trades, gaps=gaps)
