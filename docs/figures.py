"""Пересобрать иллюстрации для README из результатов анализа и обучения."""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / 'results'
INK, GREEN, RUST, MUTED, GRID = '#153349', '#007661', '#b14829', '#486476', '#e3eaf0'
plt.rcParams.update({'font.family':'DejaVu Sans', 'font.size':12, 'text.color':INK,
                     'axes.spines.top':False, 'axes.spines.right':False,
                     'axes.spines.left':False, 'axes.spines.bottom':False})


def number(x, places=2):
    return f'{x:.{places}f}'.replace('.', ',').replace('-', '−')


def canvas(title, subtitle, height):
    fig = plt.figure(figsize=(11.5,height), facecolor='white')
    fig.text(.035,1-.48/height,title,weight='bold',size=19)
    fig.text(.035,1-.84/height,subtitle,color=MUTED,size=11.6)
    return fig


def policies(summary):
    with (RESULTS/'ml/policies.csv').open(encoding='utf-8') as file:
        forest = next(row for row in csv.DictReader(file) if row['policy']=='Model')
    k = summary['kpi']
    rows = [k['all'],k['frozen'],forest,k['refit'],k['tier']]
    labels = ['Все позиции','GBDT ≥ 2%','Случайный лес','Обновлённый GBDT','Rocket ≥ 2']
    fig = canvas('Что меняется при отборе сделок',
                 'Одни и те же 238 виртуальных позиций. Длины полос сравнимы внутри каждого столбца.',4.95)
    colors = [INK,GREEN,MUTED,MUTED,MUTED]
    for i, (metric, title) in enumerate([('turnover','Оборот, SOL'), ('pnl','Чистый результат, SOL')]):
        ax = fig.add_axes([.267 + .367*i,.15,.317,.55])
        values = [float(r[metric]) for r in rows]
        ax.set(xlim=(0,max(values)*1.32),ylim=(4.5,-.5))
        ax.axis('off')
        ax.set_title(title,loc='left',pad=8,fontsize=12,weight='bold')
        ax.barh(range(5),values,height=.47,color=colors)
        for j,v in enumerate(values):
            ax.text(v+max(values)*.04,j,number(v,0 if i==0 else 2),va='center',color=colors[j],weight='bold')
            if not i:
                ax.text(-.73,j,labels[j],transform=ax.get_yaxis_transform(),va='center',
                        weight='bold' if j==1 else 'normal',color=colors[j])
    fig.text(.035,.058,'Порог для леса — 50% вероятности прибыли. Для обеих версий GBDT — 2% прогнозной доходности.',size=10.6,color=MUTED)
    fig.savefig(HERE/'policy-comparison.png',dpi=155)
    plt.close(fig)


def execution(summary):
    e=summary['effects']
    fig=canvas('От симуляции к реальному исполнению',
               '127 сопоставленных пар. Виртуальный результат приведён к фактическому размеру входа. Все суммы в SOL.',5.3)
    ax=fig.add_axes([.04,.18,.92,.58])
    names=['Симуляция','Цена входа','Выручка от\nпродажи','Расходы','Неудачные\nпопытки','Реальный\nрезультат']
    vals=[e[k] for k in ['benchmark','entry_effect','sale_residual','cost_effect','failures','live_net']]
    ax.set(xlim=(-.5,5.5),ylim=(-1.1,19.5),yticks=[],xticks=range(6))
    ax.set_xticklabels(names,fontsize=11.4)
    ax.tick_params(length=0,pad=7,labelcolor=INK)
    ax.axhline(0,color=MUTED,linewidth=.7)
    running=0
    for i,v in enumerate(vals):
        total = i in (0,5)
        start = 0 if total else running
        running=start+v
        color=INK if total else RUST
        ax.bar(i,v,bottom=start,width=.63,color=color)
        if i<5:
            ax.plot([i+.315,i+.685],[running,running],ls='--',lw=1,color=MUTED)
        ax.text(i,max(start,running)+.55,('+' if v>0 else '')+number(v),ha='center',weight='bold',color=color)
    fig.text(.035,.05,'Компоненты округлены отдельно. Остаток по продаже включает различия в правилах выхода и учёте.',size=10.6,color=MUTED)
    fig.savefig(HERE/'execution-gap.png',dpi=155)
    plt.close(fig)


if __name__ == '__main__':
    data=json.loads((RESULTS/'summary.json').read_text(encoding='utf-8'))
    policies(data)
    execution(data)
