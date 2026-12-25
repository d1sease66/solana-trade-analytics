"""Разовая подготовка обезличенной выгрузки из двух локальных архивов.

Для воспроизведения анализа достаточно готовых CSV. Исходные JSON в репозиторий
не входят. Переносим только явно разрешённые поля, без кошельков, токенов и имён.
"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

MSK = timezone(timedelta(hours=3))


def write(rows, path):
    with path.open('w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def prepare(source, target):
    archive = json.loads((source / 'strategy-holdout-and-live.json').read_text())
    models = json.loads((source / 'strategy-predictions.json').read_text())
    frozen = models['frozen_17nov']['pred_by_mint']
    refit = models['refit_through_17nov']['pred_by_mint']
    holdout = archive['holdout_news2446']
    pairs = archive['live_paper_same_bid']

    # Общий ID сохраняет пересечение выборок, но не публикует адрес токена.
    ids = {}
    def key(row):
        code = ids.setdefault(row['mint'], f"T{len(ids)+1:04d}")
        local = datetime.fromtimestamp(row['opened_ms'] / 1000, MSK)
        return dict(asset_id=code, hour_msk=local.strftime('%Y-%m-%d %H:00'))

    for rows in [holdout, pairs]:
        if len(set(r['mint'] for r in rows)) != len(rows):
            raise ValueError('Повтор mint внутри выборки')
    if set(frozen) != set(refit) or set(frozen) != {r['mint'] for r in holdout}:
        raise ValueError('Не все сделки имеют ровно два прогноза')

    paper, predictions = [], []
    for row in sorted(holdout, key=lambda x: x['opened_ms']):
        mint = row['mint']
        if frozen[mint] != row['forecast_at_open']:
            raise ValueError('Архив прогноза расходится с журналом')
        base = key(row)
        paper.append(dict(**base, tier=row['tier'], stake=row['stake'], sold=row['sold'],
                          cost=row['cost'], net=round(row['net'], 9)))
        predictions.append(dict(asset_id=base['asset_id'], frozen=frozen[mint], refit=refit[mint]))

    columns = ('live_state', 'live_stake', 'paper_stake', 'live_net', 'paper_net',
               'live_costs', 'paper_costs', 'live_entry', 'paper_entry')
    matched = [dict(**key(r), **{k: r[k] for k in columns})
               for r in sorted(pairs, key=lambda x: x['opened_ms'])]
    target.mkdir(exist_ok=True, parents=True)
    for name, rows in [('positions', paper), ('forecasts', predictions), ('pairs', matched)]:
        write(rows, target / f'{name}.csv')


if __name__ == '__main__':
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
