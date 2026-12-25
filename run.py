"""Сборка аналитического кейса. Python и PostgreSQL."""
import csv
import json


from src.analysis import results
from src.database import ROOT, connect, load


def main():
    output = ROOT / 'results'
    output.mkdir(exist_ok=True)
    # Одна транзакция на загрузку, проверки и расчёт отчёта.
    with connect() as db, db.transaction():
        load(db)
        report = results(db)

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
