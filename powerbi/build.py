"""Создать переносимый Power BI Project. Нужны результаты run.py и ml.train.

Таблицы встроены в M-выражения. Power BI читает их локально без файловых путей.
Python пересобирает проект заново, поэтому ручные изменения храните в копии.
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT = HERE/'TradeFilter.Report'
MODEL = HERE/'TradeFilter.SemanticModel'
DEF = REPORT/'definition'
BASE = 'https://developer.microsoft.com/json-schemas/fabric/'
R = 'item/report/definition/'


def write(path, data, schema=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    if schema:
        data = {'$schema': BASE+schema+'/schema.json', **data}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def read(name):
    with (ROOT/name).open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def literal(value, kind):
    if kind=='string':
        return '"'+value.replace('"','""')+'"'
    return str(int(value)) if kind=='int64' else str(float(value))


def table(name, description, rows, columns, formulas):
    # Типы задаём явно, чтобы десятичный разделитель ОС не менял числа.
    types = {'string':'text', 'double':'number', 'int64':'Int64.Type'}
    fields = ', '.join(f'{key} = {types[kind]}' for key,kind in columns.items())
    records = [', '.join(literal(row[k],v) for k,v in columns.items()) for row in rows]
    query = ['// Фиксированный срез из CSV проекта. Строки исключают адреса и ключи.',
             'let', '    Source = #table(type table ['+fields+'], {',
             ',\n'.join('        {'+row+'}' for row in records),'    })', 'in', '    Source']
    return dict(name=name,description=description,
        columns=[dict(name=k,dataType=v,sourceColumn=k,summarizeBy='none') for k,v in columns.items()],
        partitions=[dict(name=name,mode='import',source=dict(type='m',expression=query))],
        measures=[dict(name=label,expression=expr,formatString=fmt,description=note)
                  for label,expr,fmt,note in formulas])


def make_tables():
    preds = read('results/ml/predictions.csv')
    old = {r['asset_id']:r for r in read('data/forecasts.csv')}
    if len(preds)!=238 or {r['asset_id'] for r in preds} != set(old):
        raise ValueError('Прогнозы должны относиться к тем же 238 позициям')
    decisions, test = [], []
    for row in preds:
        key = row['asset_id']
        flags = {'1. Все входы':True, '2. GBDT ≥ 2%':float(old[key]['frozen'])>=.02,
                 '3. Новый GBDT ≥ 2%':float(old[key]['refit'])>=.02,
                 '4. Уровень ≥ 2':int(row['tier'])>=2,
                 '5. Классификатор ≥ 50%':int(row['selected'])==1}
        for rule, chosen in flags.items():
            decisions.append(dict(Asset=key, Rule=rule, Taken=int(chosen), Stake=row['stake'],
                                  Net=row['net'], Win=row['win'], Leader=row['leader']))
        test.append(dict(Asset=key, Band=row['bucket'], Probability=row['prob'], Win=row['win'],
                         ErrorSq=row['squared_error'], PriorSq=row['prior_error'], Leader=row['leader']))
    folds = [dict(Day=r['day'], Algorithm=r['model'], N=r['n'], Error=r['brier'])
             for r in read('results/ml/folds.csv')]
    gaps = [dict(State=r['live_state'], Asset=r['asset_id'], Sim=r['benchmark'], Actual=r['live_net'],
                 EntryDiff=r['entry_effect'], SaleDiff=r['sale_residual'], Costs=r['cost_effect'],
                 Miss=r['failures']) for r in read('results/gaps.csv')]
    text, num, integer = 'string','double','int64'
    pct, money, count, precision = '0.00%', '0.00;-0.00;0.00', '0','0.0000'
    # Одна сделка имеет пять строк в Rules. Контекст одного правила обязателен.
    def single(expr):
        return "IF(HASONEVALUE('Rules'[Rule]), "+expr+")"

    return [
        table('Rules','Одна позиция для каждого правила. Сравниваем правила по столбцам.',decisions,
              dict(Asset=text,Rule=text,Taken=integer,Stake=num,Net=num,Win=integer,Leader=text),[
            ('Сделки',single("SUM('Rules'[Taken])"),count,'Число выбранных входов.'),
            ('Оборот SOL',single("SUMX('Rules', 'Rules'[Taken] * 'Rules'[Stake])"),money,'Сумма ставок выбранных входов.'),
            ('Итог SOL',single("SUMX('Rules', 'Rules'[Taken] * 'Rules'[Net])"),money,'Чистый результат после издержек.'),
            ('ROI','DIVIDE([Итог SOL], [Оборот SOL])',pct,'Отношение сумм с защитой от деления на ноль.'),
            ('В плюс',"""DIVIDE(SUMX('Rules', 'Rules'[Taken] * 'Rules'[Win]), [Сделки])""",pct,'Доля прибыльных среди выбранных.')]),
        table('Test','Один токен на строку. Тест вероятности положительного результата.',test,
              dict(Asset=text,Band=text,Probability=num,Win=integer,ErrorSq=num,PriorSq=num,Leader=text),[
            ('Тестовые позиции',"COUNTROWS('Test')",count,'Количество позиций в контексте.'),
            ('Прогноз',"AVERAGE('Test'[Probability])",pct,'Средняя вероятность прибыли.'),
            ('Факт',"AVERAGE('Test'[Win])",pct,'Доля прибыльных позиций.'),
            ('Brier модели',"AVERAGE('Test'[ErrorSq])",precision,'Средний квадрат ошибки вероятности.'),
            ('Brier базы',"AVERAGE('Test'[PriorSq])",precision,'Вероятность базы равна доле успехов на обучении.')]),
        table('Validation','Три окна до теста. Каждая строка описывает один алгоритм и день.', folds,
              dict(Day=text,Algorithm=text,N=integer,Error=num),[
            ('Brier CV',"""DIVIDE(SUMX('Validation', 'Validation'[N] * 'Validation'[Error]), SUM('Validation'[N]))""",precision,'Средняя ошибка по позициям с весами по размеру окна.')]),
        table('Pairs','Отдельные пары виртуальных и фактических сделок.',gaps,
              dict(Asset=text,State=text,Sim=num,Actual=num,EntryDiff=num,SaleDiff=num,Costs=num,Miss=num),[
            ('Пар',"COUNTROWS('Pairs')",count,'Включены неисполненные попытки.'),
            ('Симуляция',"SUM('Pairs'[Sim])",money,'Виртуальный результат приведён к реальной ставке.'),
            ('Исполнение',"SUM('Pairs'[Actual])",money,'Чистый результат журнала.'),
            ('Разница','[Исполнение] - [Симуляция]',money,'Отрицательное значение означает потери относительно симуляции.'),
            ('Вход',"SUM('Pairs'[EntryDiff])",money,'Влияние цены входа.'),
            ('Продажа',"SUM('Pairs'[SaleDiff])",money,'Остаток выручки и различий учёта.'),
            ('Расходы',"SUM('Pairs'[Costs])",money,'Влияние издержек.'),
            ('Сбои',"SUM('Pairs'[Miss])",money,'Дельта при неисполнении.'),
            ('Невязка','[Разница] - [Вход] - [Продажа] - [Расходы] - [Сбои]',money,'Контрольное равенство с учётом округления.')])
    ]


def expr(value):
    return {'expr':{'Literal':{'Value':value}}}


def visual(page_id, index, box, title, kind, table_name, columns, measures):
    """PBIR хранит отдельный JSON на визуал. Каждый элемент ссылается на поля модели."""
    uid = page_id[:10]+f'{index:010x}'
    x,y,width,height = box
    def projection(prop, role):
        field = {role:{'Expression':{'SourceRef':{'Entity':table_name}},'Property':prop}}
        return dict(field=field,queryRef=table_name+'.'+prop,nativeQueryRef=prop)

    dims = [projection(c,'Column') for c in columns]
    values = [projection(c,'Measure') for c in measures]
    if kind=='tableEx':
        roles = {'Values':{'projections':dims+values}}
    elif kind=='slicer':
        roles = {'Values':{'projections':dims}}
    else:
        roles = {'Y':{'projections':values}}
        if dims:
            roles['Category'] = {'projections':dims}
    query = dict(queryState=roles)
    if dims and kind!='slicer':
        query['sortDefinition'] = dict(sort=[dict(field=dims[0]['field'],direction='Ascending')])
    style = {'title':[{'properties':{'show':expr('true'),'text':expr("'"+title+"'"),
                                     'fontSize':expr('13D'),'bold':expr('true')}}],
             'border':[{'properties':{'show':expr('true'),'radius':expr('8D')}}]}
    spec = dict(visualType=kind, query=query,visualContainerObjects=style,drillFilterOtherVisuals=True)
    if kind=='card':
        spec['objects']={'labels':[{'properties':{'displayUnits':expr('0D'),'fontSize':expr('26D')}}],
                         'categoryLabels':[{'properties':{'show':expr('false')}}]}
    write(DEF/'pages'/page_id/'visuals'/uid/'visual.json',
          dict(name=uid,position=dict(x=x,y=y,z=index*1000,width=width,height=height,tabOrder=index),
               visual=spec),R+'visualContainer/2.1.0')


def build():
    tables = make_tables()
    # Единый источник формул для документации и model.bim.
    notes = ['# Меры Power BI', 'Исходные формулы DAX и пояснения к ним.']
    for t in tables:
        notes.append('## '+t['name'])
        for m in t['measures']:
            notes.extend(['### '+m['name'], m['description'],
                          '```dax\n'+m['name']+' = '+m['expression']+'\n```'])
    (HERE/'measures.md').write_text('\n\n'.join(notes)+'\n',encoding='utf-8')
    write(HERE/'TradeFilter.pbip',dict(version='1.0',artifacts=[dict(report=dict(path=REPORT.name))],
          settings=dict(enableAutoRecovery=False)),'pbip/pbipProperties/1.0.0')
    write(MODEL/'definition.pbism',dict(version='1.0',settings={}), 'item/semanticModel/definitionProperties/1.0.0')
    write(MODEL/'model.bim',dict(name='TradeFilter',compatibilityLevel=1600,
          model=dict(culture='ru-RU',sourceQueryCulture='en-US',defaultPowerBIDataSourceVersion='powerBI_V3',
                     tables=tables,annotations=[dict(name='__PBI_TimeIntelligenceEnabled',value='0')])))
    write(REPORT/'definition.pbir',dict(version='4.0',datasetReference=dict(byPath=dict(path='../'+MODEL.name))),
          'item/report/definitionProperties/2.0.0')
    write(DEF/'version.json',{'version':'2.0.0'},R+'versionMetadata/1.0.0')
    write(DEF/'report.json',dict(themeCollection={}),R+'report/2.0.0')
    ids = [f'{i:010x}abcde12345' for i in [1,2,3]]
    write(DEF/'pages/pages.json',dict(pageOrder=ids,activePageName=ids[0]),R+'pagesMetadata/1.0.0')
    for page, title in zip(ids,['01   Отбор сделок','02   Проверка модели','03   Исполнение']):
        write(DEF/'pages'/page/'page.json',dict(name=page,displayName=title,displayOption='FitToPage',
              width=1280,height=720),R+'page/2.0.0')

    # Изолированные таблицы сознательно не соединены. Пары и тест относятся к разным окнам.
    def render(page, specs):
        for number, spec in enumerate(specs,1):
            visual(page,number,*spec)
    def cards(table, names):
        return [((20+i*314,18,298,128),n,'card',table,[],[n]) for i,n in enumerate(names)]
    chart = 'clusteredColumnChart'
    render(ids[0],[
        ((20,18,605,332),'01   Чистый результат виртуальных сделок, SOL',chart,'Rules',['Rule'],['Итог SOL']),
        ((641,18,619,332),'ROI по правилам отбора',chart,'Rules',['Rule'],['ROI']),
        ((20,366,955,334),'Сравнение на одной выборке · 238 позиций до отбора','tableEx','Rules',
         ['Rule'],['Сделки','Оборот SOL','Итог SOL','ROI','В плюс']),
        ((991,366,269,334),'Профиль лидера','slicer','Rules',['Leader'],[])])
    render(ids[1],cards('Test',['Тестовые позиции','Факт','Brier модели','Brier базы'])+[
        ((20,162,700,315),'Вероятность прибыли по диапазонам прогноза',chart,'Test',['Band'],['Прогноз','Факт']),
        ((736,162,524,315),'Валидация · меньше Brier лучше',chart,'Validation',['Algorithm'],['Brier CV']),
        ((20,493,700,207),'Калибровка на тесте','tableEx','Test',['Band'],['Тестовые позиции','Прогноз','Факт']),
        ((736,493,524,207),'Проверка по дням · 15–17 ноября','lineChart','Validation',['Day'],['Brier CV'])])
    # Для линий по дням добавляем легенду, иначе визуал усреднит алгоритмы.
    file = next((DEF/'pages'/ids[1]/'visuals').glob('*0000000008/visual.json'))
    obj = json.loads(file.read_text(encoding='utf-8'))
    obj['visual']['query']['queryState']['Series']={'projections':[dict(
        field={'Column':{'Expression':{'SourceRef':{'Entity':'Validation'}},'Property':'Algorithm'}},
        queryRef='Validation.Algorithm',nativeQueryRef='Algorithm')]}
    write(file,obj)
    render(ids[2],cards('Pairs',['Пар','Симуляция','Исполнение','Разница'])+[
        ((20,162,840,310),'Разложение разницы, SOL',chart,'Pairs',['State'],['Вход','Продажа','Расходы','Сбои']),
        ((876,162,384,310),'Статус исполнения','slicer','Pairs',['State'],[]),
        ((20,488,1240,212),'Сверка по статусу · невязка должна быть равна нулю','tableEx','Pairs',
         ['State'],['Пар','Симуляция','Исполнение','Разница','Вход','Продажа','Расходы','Сбои','Невязка'])])


if __name__ == '__main__':
    build()
