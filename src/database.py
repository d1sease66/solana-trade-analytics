"""Подключение к PostgreSQL и транзакционная загрузка трёх архивных таблиц."""
import csv
import os
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {'positions': 238, 'forecasts': 238, 'pairs': 127}
SCHEMA = 'trade_filter'
MARKER = 'solana-trade-analytics / snapshot v1'


def connect():
    """Пароль psycopg получает из PGPASSWORD или стандартного файла .pgpass."""
    return psycopg.connect(
        host=os.getenv('PGHOST', '127.0.0.1'), port=os.getenv('PGPORT', '55432'),
        dbname=os.getenv('PGDATABASE', 'trade_filter'), user=os.getenv('PGUSER', 'analyst'),
        connect_timeout=5, row_factory=dict_row,
    )


def load(db, folder=ROOT / 'data', *, schema=SCHEMA):
    """Перезагружаем только схему проекта. Ошибка откатывает и DDL, и данные."""
    name = sql.Identifier(schema)
    with db.transaction():
        existing = db.execute(
            "SELECT obj_description(oid, 'pg_namespace') AS marker "
            "FROM pg_catalog.pg_namespace WHERE nspname = %s", (schema,)
        ).fetchone()
        if existing is None:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(name))
            db.execute(sql.SQL('COMMENT ON SCHEMA {} IS {}').format(name, sql.Literal(MARKER)))
        elif existing['marker'] != MARKER:
            raise ValueError(f'Схема {schema} не принадлежит проекту. Выберите отдельную БД.')

        db.execute(sql.SQL('SET LOCAL search_path TO {}, pg_temp').format(name))
        db.execute((ROOT/'sql/schema.sql').read_text(encoding='utf-8'))
        # Без CASCADE. Никакие таблицы вне схемы проекта не очищаются.
        db.execute('TRUNCATE forecasts, positions, pairs')
        for table, expected in COUNTS.items():
            ident = sql.Identifier(table)
            with (folder/f'{table}.csv').open(encoding='utf-8', newline='') as f:
                # COPY ... HEADER MATCH проверяет порядок и имена колонок на сервере.
                # Не допускаем специальных чисел, которые PostgreSQL хранит в NUMERIC.
                for row in csv.reader(f):
                    if any(not v.strip() or v.strip().lower().lstrip('+-') in
                           {'nan', 'inf', 'infinity'} for v in row):
                        raise ValueError(f'{table}: пропуск или нечисловое значение')
                f.seek(0)
                statement = sql.SQL('COPY {} FROM STDIN (FORMAT CSV, HEADER MATCH)').format(ident)
                with db.cursor().copy(statement) as copy:
                    copy.write(f.read())
            n = db.execute(sql.SQL('SELECT count(*) AS n FROM {}').format(ident)).fetchone()['n']
            if n != expected:
                raise ValueError(f'{table}: ожидалось {expected}, загружено {n}')

        db.execute((ROOT/'sql/analysis.sql').read_text(encoding='utf-8'))
        error = db.execute('''SELECT MAX(ABS(delta-entry_effect-sale_residual-cost_effect-failures))
                              AS discrepancy FROM gap''').fetchone()['discrepancy']
        if error > Decimal('0.00000001'):
            raise ValueError('Сумма эффектов не совпала с разрывом')
