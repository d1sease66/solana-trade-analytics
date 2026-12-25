"""Сборка аналитического кейса. Достаточно Python 3.10+ и стандартной библиотеки."""
import csv
import json
import sqlite3

from src.analysis import ROOT, load, results


def main():
    output = ROOT / 'results'
    output.mkdir(exist_ok=True)
    db = sqlite3.connect(':memory:')
    try:
        load(db)
        report = results(db)
        # Воспроизводимая копия для самостоятельных SQL-запросов.
        file_db = sqlite3.connect(output / 'case.sqlite')
        try:
            db.backup(file_db)
        finally:
            file_db.close()
    finally:
        db.close()

    for name in ('kpi', 'hourly', 'calibration', 'stress', 'gaps', 'by_stake'):
        rows = list(report[name].values()) if name == 'kpi' else report[name]
        with (output / f'{name}.csv').open('w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)

    # В браузер передаём только агрегаты. Дашборд работает без сервера и CDN.
    summary = {k: v for k,v in report.items() if k not in ('trades','gaps')}
    payload = json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2)
    (output / 'summary.json').write_text(payload, encoding='utf-8')
    template = (ROOT / 'src/dashboard.html').read_text(encoding='utf-8')
    (ROOT / 'dashboard.html').write_text(template.replace('__DATA__', payload), encoding='utf-8')
    for key, row in report['kpi'].items():
        print(f"{key:8} {row['n']:3} сделок, {row['turnover']:.0f} SOL оборота, "
              f"{row['pnl']:+.3f} SOL, ROI {row['roi']:.2%}")


if __name__ == '__main__':
    main()
