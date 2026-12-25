"""Обучение на последовательных временных окнах. Запуск из корня: python -m ml.train."""
from pathlib import Path
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits
from inspect import signature

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'ml'
SEED = 42
# Время округлено вниз. Последняя часть 17 ноября уже относится к тесту.
# Убираем весь час 22:00 перед тестом и по одному часу перед валидацией.
TEST = pd.Timestamp('2026-11-17 23:00')
GAP = pd.Timedelta(hours=1)
STARTS = list(pd.date_range('2026-11-15', periods=3, freq='D'))
CUTOFF = 0.50
NUM = ['score', 'tier', 'stake', 'sin_hour', 'cos_hour']
FEATURES = NUM + ['leader']


def dataset(path=ROOT/'data/training.csv'):
    """Цель — положительный итог виртуальной позиции после записанных расходов."""
    df = pd.read_csv(path, parse_dates=['hour_msk']).sort_values(
        ['hour_msk', 'asset_id']).reset_index(drop=True)
    if len(df) != 1586 or df.asset_id.duplicated().any() or df.isna().any().any():
        raise ValueError('Нарушена полнота или уникальность среза')
    if not np.isfinite(df[['net','score','stake','tier']]).all().all() or (df.stake<=0).any():
        raise ValueError('Проверьте числовые поля')
    # Угол сохраняет близость 23:00 и 00:00. Дата и ID не идут в признаки.
    phase = 2*np.pi*df.hour_msk.dt.hour/24
    df['sin_hour'], df['cos_hour'] = np.sin(phase), np.cos(phase)
    df['win'] = (df.net > 0).astype(int)
    # Результат единственной неудачной попытки оставляем в обучающей истории.
    if df[df.asset_id.str.startswith('T')].hour_msk.min() != TEST or df[df.asset_id.str.startswith('H')].hour_msk.max() > TEST:
        raise ValueError('Временная граница расходится с источником')
    return df


def windows(df):
    """Расширяющееся обучение. Валидационные строки могут стать прошлым следующего шага."""
    for start in STARTS:
        stop = min(start + pd.Timedelta(days=1), TEST-GAP)
        train = df[df.hour_msk < start-GAP]
        valid = df[(df.hour_msk >= start) & (df.hour_msk < stop)]
        yield start.strftime('%d.%m'), train, valid


def pipeline(name):
    # Фиксируем сложность до теста. Небольшие деревья снижают риск переобучения.
    models = {
        'Prior': DummyClassifier(strategy='prior'),
        'Logistic': LogisticRegression(C=0.3, max_iter=1000, solver='liblinear', random_state=SEED),
        'Forest': RandomForestClassifier(n_estimators=200, min_samples_leaf=20,
                                         max_depth=5, random_state=SEED, n_jobs=1),
        'Boosting': HistGradientBoostingClassifier(max_iter=70, learning_rate=.05,
                        max_leaf_nodes=7, min_samples_leaf=30, l2_regularization=2,
                        early_stopping=False, random_state=SEED)
    }
    # Преобразования заново обучаются внутри каждого окна. Неизвестный лидер
    # не ломает расчёт. Для него все индикаторы категории будут нулевыми.
    # В scikit-learn 1.2 параметр sparse переименовали в sparse_output.
    # Для линейного алгоритма оставляем разреженные индикаторы категорий.
    option = 'sparse_output' if 'sparse_output' in signature(OneHotEncoder).parameters else 'sparse'
    encoding = {option: name=='Logistic'}
    prep = ColumnTransformer([
        ('numeric', StandardScaler(), NUM),
        ('leader', OneHotEncoder(handle_unknown='ignore', **encoding), ['leader'])
    ], sparse_threshold=1.0)
    return make_pipeline(prep, models[name])


def fit_predict(name, train, future):
    # Явный список FEATURES исключает net, win, состояние выхода и код токена.
    estimator = pipeline(name).fit(train[FEATURES], train.win)
    prob = estimator.predict_proba(future[FEATURES])[:, 1]
    if not np.all(np.isfinite(prob) & (prob >= 0) & (prob <= 1)):
        raise ValueError('Модель вернула недопустимые вероятности')
    return estimator, prob


def scores(y, prob):
    return {'brier': brier_score_loss(y, prob), 'auc': roc_auc_score(y, prob),
            'logloss': log_loss(y, prob)}


def validate(df):
    """Brier — средняя квадратичная ошибка вероятности. Меньше означает лучше."""
    rows = []
    for day, past, valid in windows(df):
        for name in ['Prior','Logistic','Forest','Boosting']:
            _, prob = fit_predict(name, past, valid)
            rows.append(dict(day=day, model=name, train_n=len(past), n=len(valid),
                             **scores(valid.win, prob)))
    folds = pd.DataFrame(rows)
    # Каждая сделка получает один голос даже при неодинаковой длине окон.
    ranking = (folds.assign(sse=folds.brier*folds.n).groupby('model')[['sse','n']].sum())
    ranking['brier'] = ranking.sse/ranking.n
    return folds, ranking[['n','brier']].sort_values('brier')


def policy(name, df):
    """Фиксированные размеры и выходы, без реинвестирования пропущенных ставок."""
    return dict(policy=name, n=len(df), turnover=df.stake.sum(), pnl=df.net.sum(),
                roi=df.net.sum()/df.stake.sum() if len(df) else None,
                win_rate=df.win.mean() if len(df) else None)


def train():
    data = dataset()
    past = data[data.hour_msk < TEST-GAP]
    # Обе выгрузки содержат час 23:00. В тесте только строки второго архива.
    test = data[data.asset_id.str.startswith('T')].copy()
    folds, ranking = validate(past)
    winner = ranking.index[0]   # здесь ещё нет ни одной метрики на тесте
    model, prob = fit_predict(winner, past, test)
    _, reference = fit_predict('Prior', past, test)
    test['prob'] = prob
    test['selected'] = (test.prob >= CUTOFF).astype(int)
    test['squared_error'] = (test.prob-test.win)**2
    test['prior_error'] = (reference-test.win)**2
    test['bucket'] = pd.cut(test.prob, [0,.3,.4,.5,.6,.7,1.01], right=False,
                            labels=['00–30%', '30–40%', '40–50%', '50–60%', '60–70%', '70–100%'])
    calibration = test.groupby('bucket',observed=True).agg(
        n=('win','size'), forecast=('prob','mean'), actual=('win','mean')).reset_index()

    # Перестановка перемешивает только одну колонку. Падение качества после
    # перемешивания показывает зависимость модели от признака, не причинность.
    imp = permutation_importance(model, test[FEATURES], test.win, scoring='neg_brier_score',
                                 n_repeats=20, random_state=SEED)
    importance = pd.DataFrame({'feature':FEATURES, 'delta_brier':imp.importances_mean,
                               'std':imp.importances_std}).sort_values('delta_brier', ascending=False)
    policies = pd.DataFrame([policy('All', test), policy('Model', test[test.selected==1])])
    stats = {'winner':winner, 'train_n':len(past), 'test_n':len(test),
             'purged_n':len(data)-len(past)-len(test), 'cutoff':CUTOFF,
             'test':scores(test.win,prob), 'prior':scores(test.win,reference)}
    OUT.mkdir(parents=True,exist_ok=True)
    for name, frame in [('folds',folds),('ranking',ranking.reset_index()),('policies',policies),
                        ('calibration',calibration),('importance',importance),
                        ('predictions',test.drop(columns=['sin_hour','cos_hour']))]:
        frame.to_csv(OUT/f'{name}.csv', index=False)
    (OUT/'metrics.json').write_text(json.dumps(stats,indent=2, allow_nan=False),encoding='utf-8')
    # Этот файл создаётся локально. Не загружайте чужие файлы joblib.
    joblib.dump(model, OUT/'classifier.joblib', compress=3)
    print(ranking.round(5), stats, policies.round(4), sep='\n')


if __name__ == '__main__':
    with threadpool_limits(limits=1):
        train()
