-- Одна строка = один токен, прошедший исходные правила торговой стратегии.
-- До JOIN Python проверяет взаимно однозначное соответствие ключей.
CREATE VIEW trades AS
SELECT p.*, f.frozen, f.refit, p.net / p.stake AS realized
FROM positions AS p JOIN forecasts AS f USING (asset_id);

-- Сохраняем отклонённые сделки с нулевым вкладом. Так обе политики можно
-- сравнивать по одним часам, включая периоды, когда фильтр не открыл позиций.
CREATE VIEW decisions AS
SELECT t.*, policy,
    CASE policy WHEN 'all' THEN 1
                WHEN 'frozen' THEN frozen >= 0.02
                WHEN 'refit' THEN refit >= 0.02
                WHEN 'tier' THEN tier >= 2 END AS take
FROM trades t CROSS JOIN
    (SELECT 'all' AS policy UNION ALL SELECT 'frozen'
     UNION ALL SELECT 'refit' UNION ALL SELECT 'tier');

-- Для разного размера позиций используем отношение сумм, а не среднее ROI.
CREATE VIEW kpi AS
SELECT policy, SUM(take) AS n, SUM(take*stake) AS turnover,
       SUM(take*net) AS pnl, SUM(take*cost) AS costs,
       SUM(take*net) / NULLIF(SUM(take*stake),0) AS roi,
       1.0*SUM(take*(net>0)) / NULLIF(SUM(take),0) AS win_rate,
       SUM(take*net) / NULLIF(SUM(take*sold),0) AS breakeven_sales_loss
FROM decisions GROUP BY policy;

CREATE VIEW hourly AS
WITH by_hour AS (
    SELECT hour_msk, policy, SUM(net*take) AS pnl, SUM(take) AS n
    FROM decisions GROUP BY hour_msk, policy
)
SELECT *, SUM(pnl) OVER (PARTITION BY policy ORDER BY hour_msk
                         ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumulative
FROM by_hour;

-- Проверяем, в каких диапазонах прогноз систематически завышен.
-- Единица веса здесь сделка, так как модель предсказывает доходность позиции.
CREATE VIEW calibration AS
SELECT CASE WHEN frozen<0 THEN '1. <0%'
            WHEN frozen<0.02 THEN '2. 0–2%'
            WHEN frozen<0.05 THEN '3. 2–5%'
            WHEN frozen<0.10 THEN '4. 5–10%' ELSE '5. 10%+' END AS band,
       COUNT(*) AS n, AVG(frozen) AS prediction, AVG(realized) AS actual,
       AVG(frozen-realized) AS bias, SUM(net) AS pnl
FROM trades GROUP BY band;

-- В архиве реальные и виртуальные ставки различаются. Для сопоставления
-- масштабируем paper линейно. Это допущение игнорирует влияние размера на цену.
CREATE VIEW gap AS
WITH normalized AS (
    SELECT *, live_stake/paper_stake AS scale,
           live_net + live_stake + live_costs AS live_gross
    FROM pairs
), amounts AS (
    SELECT *, scale*paper_net AS benchmark,
           scale*(paper_net+paper_stake+paper_costs) AS paper_gross
    FROM normalized
), bridge AS (
    SELECT *, paper_gross*paper_entry/NULLIF(live_entry,0) AS mid FROM amounts
)
SELECT asset_id, live_state, benchmark, live_net, live_net-benchmark AS delta,
       CASE WHEN live_state='closed' THEN mid-paper_gross ELSE 0 END AS entry_effect,
       CASE WHEN live_state='closed' THEN live_gross-mid ELSE 0 END AS sale_residual,
       CASE WHEN live_state='closed' THEN scale*paper_costs-live_costs ELSE 0 END AS cost_effect,
       CASE WHEN live_state='failed' THEN live_net-benchmark ELSE 0 END AS failures
FROM bridge;

-- Изменение состава портфеля может влиять на общий ROI. Смотрим внутри размеров.
CREATE VIEW by_stake AS
SELECT stake, take, COUNT(*) AS n, SUM(net) AS pnl,
       SUM(net)/SUM(stake) AS roi, AVG(net>0) AS win_rate
FROM decisions WHERE policy='frozen'
GROUP BY stake,take ORDER BY stake,take;
