"""Разовая сборка публичного среза из закрытой книги и журнала.

Пример для владельца архивов: python -m ml.extract earlier.xlsx archive.json
Читателю проекта достаточно готового data/training.csv. Для извлечения нужен openpyxl.
"""
import csv
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MSK = timezone(timedelta(hours=3))


def extract(book, archive):
    from openpyxl import load_workbook
    sheet = load_workbook(book, read_only=True, data_only=True)['Paper по mint']
    rows = list(sheet.values)
    if rows[3][3] != 'Score Rocket' or rows[3][19] != 'Mint':
        raise ValueError('Изменился формат книги')
    later = json.loads(Path(archive).read_text(encoding='utf-8'))['holdout_news2446']
    later.sort(key=lambda r: r['opened_ms'])
    seen = set()
    public = []

    def add(mint, code, ts, profile, tier, score, stake, net, state):
        if mint in seen:
            raise ValueError('Один токен учтён дважды')
        seen.add(mint)
        # Значения взяты из двух схем. Явно приводим названия к общему словарю.
        group = {'Jito label':'jito', 'BAM':'bam', 'other/unknown':'other'}.get(profile, profile)
        public.append([code, ts.strftime('%Y-%m-%d %H:00'), group, tier, score,
                       stake, round(net,9), state])

    for i, r in enumerate(rows[4:], 1):
        ts = datetime.strptime('2026 '+r[0], '%Y %d.%m, %H:%M:%S')
        add(r[19], f'H{i:04}', ts, r[4], r[2], r[3], r[7], r[10], r[17])
    for i, r in enumerate(later, 1):
        ts = datetime.fromtimestamp(r['opened_ms']/1000, MSK)
        add(r['mint'], f'T{i:04}', ts, r['leader_label'], r['tier'], r['score'],
            r['stake'], r['net'], 'closed')
    with (ROOT/'data/training.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['asset_id','hour_msk','leader','tier','score','stake','net','state'])
        writer.writerows(public)


if __name__ == '__main__':
    extract(*sys.argv[1:])
