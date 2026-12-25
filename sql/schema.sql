PRAGMA foreign_keys=ON;
CREATE TABLE positions (
    asset_id TEXT PRIMARY KEY NOT NULL,
    hour_msk TEXT NOT NULL,
    tier INTEGER NOT NULL CHECK(tier IN (1,2,3,4)),
    stake REAL NOT NULL CHECK(stake>0),
    sold REAL NOT NULL CHECK(sold>=0),
    cost REAL NOT NULL CHECK(cost>=0),
    net REAL NOT NULL,
    CHECK(ABS(sold-stake-cost-net)<1e-8)
);
CREATE TABLE forecasts (
    asset_id TEXT PRIMARY KEY REFERENCES positions(asset_id) NOT NULL,
    frozen REAL NOT NULL,
    refit REAL NOT NULL
);
CREATE TABLE pairs (
    asset_id TEXT PRIMARY KEY NOT NULL,
    hour_msk TEXT NOT NULL,
    live_state TEXT NOT NULL CHECK(live_state IN ('closed','failed')),
    live_stake REAL NOT NULL CHECK(live_stake>0),
    paper_stake REAL NOT NULL CHECK(paper_stake>0),
    live_net REAL NOT NULL, paper_net REAL NOT NULL,
    live_costs REAL NOT NULL CHECK(live_costs>=0),
    paper_costs REAL NOT NULL CHECK(paper_costs>=0),
    live_entry REAL NOT NULL, paper_entry REAL NOT NULL,
    CHECK(live_state='failed' OR (live_entry>0 AND paper_entry>0))
);
