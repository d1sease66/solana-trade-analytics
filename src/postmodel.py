"""Учебный перенос этапа PostModel::decide из Rust в Python.

Здесь уже есть предсказания деревьев в SOL для каждой пары (bid, stake).
Архив с доходностями GBDT в процентах сюда НЕ подаётся. Весов PostModel
в проекте нет. Никаких подключений к сети или отправки заявок.
"""
from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Arm:
    bid: float                 # бюджет комиссии, SOL
    stake: float               # размер позиции, SOL
    raw: float                 # прогноз результата в SOL до калибровки
    knots: tuple[tuple[float, float], ...] = ()


def calibrate(x, knots):
    """Интерполяция по точкам изотонической калибровки. На краях берём константу."""
    if not knots:
        return x
    xs, ys = zip(*knots)
    if not all(map(isfinite, xs + ys)) or any(
        xs[i] >= xs[i+1] or ys[i] > ys[i+1] for i in range(len(xs)-1)
    ):
        raise ValueError('Ожидаются возрастающие X и неубывающие Y')
    i = bisect_right(xs, x)
    if i == 0:
        return ys[0]
    if i == len(xs):
        return ys[-1]
    weight = (x - xs[i-1]) / (xs[i] - xs[i-1])
    return ys[i-1] + weight * (ys[i] - ys[i-1])


def decide(arms, *, gap_by_kind, kind, default_gap, tau, sol_pair=True, gap_nonsol=None):
    """Возвращает (вариант, оценка в SOL) или None. tau задаётся в SOL."""
    gap = gap_by_kind.get(kind, default_gap)
    if not sol_pair and gap_nonsol is not None:
        gap = gap_nonsol
    if not (isfinite(gap) and isfinite(tau)):
        raise ValueError('Некорректный порог или поправка')

    best = None
    for arm in arms:
        if not all(map(isfinite, (arm.bid, arm.stake, arm.raw))) or arm.stake <= 0 or arm.bid < 0:
            raise ValueError('Некорректный сценарий')
        # Чем больше позиция, тем больше абсолютная поправка на отличие исполнения.
        # Комиссию второй раз не списываем, она входит в результат сценария.
        value = calibrate(arm.raw, arm.knots) - gap * arm.stake
        if best is None or value >= best[1]:  # при равенстве Rust max_by берёт последний
            best = (arm, value)
    return best if best is not None and best[1] > tau else None


if __name__ == '__main__':
    # Все числа в этом примере условные. Они не входят в аналитический отчёт.
    demo = [Arm(0.01, 1, 0.09, ((0, 0), (0.10, 0.08))), Arm(0.02, 3, 0.11)]
    print(decide(demo, gap_by_kind={'A': 0.03}, kind='A', default_gap=0.04, tau=0.02))
