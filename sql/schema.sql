-- PostgreSQL 17. Загрузчик выбирает отдельную схему до запуска этого файла.
-- Время в CSV уже округлено до часа по Москве. Часовой пояс сервера на него не влияет.
CREATE TABLE IF NOT EXISTS positions (
    asset_id text PRIMARY KEY CHECK (asset_id <> ''),
    hour_msk timestamp NOT NULL CHECK (hour_msk = date_trunc('hour', hour_msk)),
    tier smallint NOT NULL CHECK (tier BETWEEN 1 AND 4),
    stake numeric NOT NULL CHECK (stake > 0),
    sold numeric NOT NULL CHECK (sold >= 0),
    cost numeric NOT NULL CHECK (cost >= 0),
    net numeric NOT NULL,
    CHECK (abs(sold - stake - cost - net) < 0.00000001)
);

CREATE TABLE IF NOT EXISTS forecasts (
    asset_id text PRIMARY KEY REFERENCES positions(asset_id),
    frozen numeric NOT NULL,
    refit numeric NOT NULL
);

CREATE TABLE IF NOT EXISTS pairs (
    asset_id text PRIMARY KEY CHECK (asset_id <> ''),
    hour_msk timestamp NOT NULL CHECK (hour_msk = date_trunc('hour', hour_msk)),
    live_state text NOT NULL CHECK (live_state IN ('closed', 'failed')),
    live_stake numeric NOT NULL CHECK (live_stake > 0),
    paper_stake numeric NOT NULL CHECK (paper_stake > 0),
    live_net numeric NOT NULL,
    paper_net numeric NOT NULL,
    live_costs numeric NOT NULL CHECK (live_costs >= 0),
    paper_costs numeric NOT NULL CHECK (paper_costs >= 0),
    live_entry numeric NOT NULL,
    paper_entry numeric NOT NULL,
    CHECK (live_state = 'failed' OR (live_entry > 0 AND paper_entry > 0))
);
