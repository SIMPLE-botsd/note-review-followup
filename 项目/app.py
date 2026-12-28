import json
from html import escape
from pathlib import Path

from web import application, field, number, serve


DEMO = json.loads(Path(__file__).with_name('demo.json').read_text(encoding='utf-8'))
MAIN, FOLLOW = '主问', '追问'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS deck(id INTEGER PRIMARY KEY, title TEXT NOT NULL, cards TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS session(id INTEGER PRIMARY KEY, deck INTEGER NOT NULL REFERENCES deck(id),
    previous INTEGER UNIQUE REFERENCES session(id), ordering TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempt(session INTEGER NOT NULL REFERENCES session(id), position INTEGER NOT NULL,
    event TEXT NOT NULL, PRIMARY KEY(session,position));
'''


def parse_cards(text):
    cards = []
    names = set()
    for line_no, line in enumerate(text.splitlines(), 1):
        parts = [part.strip() for part in line.split('|')]
        if len(parts) != 7 or not all(parts):
            raise ValueError(f'第 {line_no} 行应有七个非空字段')
        topic, source, quote, prompt, correct, follow, follow_correct = parts
        if topic in names or prompt == follow:
            raise ValueError('知识点名须唯一，主问与追问须不同')
        names.add(topic)
        card = {'topic': topic, 'source': source, 'quote': quote}
        for kind, question, answers in [(MAIN, prompt, correct), (FOLLOW, follow, follow_correct)]:
            accepted = [part.strip() for part in answers.split('/')]
            if not all(accepted) or any(len(answer) > 300 for answer in accepted):
                raise ValueError('答案别名不能为空，每个答案最多 300 字符')
            card[kind] = {'question': question, 'answers': accepted}
        cards.append(card)
    if not 1 <= len(cards) <= 100:
        raise ValueError('每组需要 1 至 100 个知识点')
    return cards


def select_question(order, history, adaptive=True):
    if not adaptive:
        sequence = [(index, kind) for kind in (MAIN, FOLLOW) for index in order]
        return sequence[len(history)] if len(history) < len(sequence) else None
    if history:
        last = history[-1]
        if last['kind'] == MAIN and not last['correct']:
            return last['card'], FOLLOW
    tried = {event['card'] for event in history}
    return next(((index, MAIN) for index in order if index not in tried), None)


def lookup(cards, index):
    card = cards[index]
    return {'source': card['source'], 'quote': card['quote']}


def assess(cards, order, history, answer, adaptive=True):
    current = select_question(order, history, adaptive)
    if current is None or not answer.strip():
        raise ValueError('本轮已结束或答案为空')
    index, kind = current
    accepted = cards[index][kind]['answers']
    correct = any(answer.strip().casefold() == option.casefold() for option in accepted)
    event = dict(card=index, kind=kind, answer=answer.strip(), correct=correct,
                 evidence=None if correct else lookup(cards, index))
    upcoming = select_question(order, [*history, event], adaptive)
    if upcoming is None:
        action = '结束本轮'
    elif not adaptive:
        action = '按固定顺序'
    elif upcoming[1] == FOLLOW:
        action = '同点追问'
    else:
        action = '下一知识点'
    event['action'] = action
    return event


def weak_points(history):
    latest = {event['card']: event['correct'] for event in history}
    return {index for index, correct in latest.items() if not correct}


def new_round(database, deck, cards, previous=None, history=()):
    weak = weak_points(history)
    order = sorted(range(len(cards)), key=lambda index: index not in weak)
    session = database.execute('INSERT INTO session(deck,previous,ordering) VALUES (?,?,?)',
                               (deck, previous, json.dumps(order))).lastrowid
    return f'/{session}'


def home(database):
    links = []
    for row in database.execute('''SELECT session.id, deck.title, count(attempt.position) AS total
                                   FROM session JOIN deck ON session.deck=deck.id
                                   LEFT JOIN attempt ON attempt.session=session.id
                                   GROUP BY session.id ORDER BY session.id DESC'''):
        links.append(f'<p><a href="/{row["id"]}">练习 #{row["id"]} · {escape(row["title"])} · 已答 {row["total"]} 题</a></p>')
    return f'''<h1>用自己的笔记练习短答</h1><section><h2>继续练习或回看答卷</h2>{''.join(links) or '暂无记录'}</section>
        <section><h2>新建复习组</h2><form method="post" action="/start">
        <label>名称<input name="title" required value="{escape(DEMO['title'])}"></label>
        <details><summary>编辑笔记与答案（默认使用 sqlite3 文档示例）</summary>
        <p>每行填 知识点|出处|原文|主问|答案|追问|答案。多个可接受答案用 / 隔开。</p>
        <textarea name="cards" required rows="12">{escape(DEMO['cards'])}</textarea></details>
        <button>开始复习</button></form></section>'''


def feedback(cards, event, position):
    card = cards[event['card']]
    question = card[event['kind']]
    status = '答对' if event['correct'] else '未匹配'
    evidence = event['evidence']
    source = ''
    if evidence:
        source = f'''<blockquote>回查原文 · {escape(evidence['source'])}<br>{escape(evidence['quote'])}</blockquote>'''
    return f'''<article><h3>第 {position} 题 · {escape(card['topic'])} · {status}</h3>
        <p>{escape(question['question'])}</p><p>你的答案　{escape(event['answer'])}<br>接受答案　{escape(' / '.join(question['answers']))}</p>
        {source}<small>选题动作 · {event['action']}</small></article>'''


def review(row, cards, order, history, successor):
    session = row['id']
    current = select_question(order, history)
    heading = f'<h1>{escape(row["title"])} · 练习 #{session}</h1><p>已答 {len(history)} 题 · 共 {len(cards)} 个知识点</p>'
    if row['previous']:
        heading += f'<a href="/{row["previous"]}">上一轮记录</a>'
    if current:
        index, kind = current
        card = cards[index]
        panel = f'''<section><h2>{kind} · {escape(card['topic'])}</h2><p>{escape(card[kind]['question'])}</p>
            <form method="post" action="/{session}/answer"><input type="hidden" name="turn" value="{session}:{len(history)}">
            <label>短答（忽略大小写与首尾空白）<input name="answer" required maxlength="300" autocomplete="off"></label>
            <button>提交答案</button></form></section>'''
    else:
        names = '、'.join(escape(cards[index]['topic']) for index in sorted(weak_points(history)))
        link = (f'<a href="/{successor[0]}">打开下一轮</a>' if successor else
                f'<form method="post" action="/{session}/again"><button>再练一轮，未解决点优先</button></form>')
        panel = f'<section><h2>本轮结束</h2><p>未解决知识点　{names or "无"}</p>{link}</section>'
    log = [feedback(cards, event, position) for position, event in enumerate(history, 1)]
    last = log.pop() if log else ''
    return heading + last + panel + (f'<details><summary>查看之前的 {len(log)} 次作答</summary>{"".join(log)}</details>' if log else '')


def route(database, path, form):
    if form is None and path == '/':
        return home(database)
    if form is not None and path == '/start':
        cards = parse_cards(field(form, 'cards'))
        deck = database.execute('INSERT INTO deck(title,cards) VALUES (?,?)',
                                (field(form, 'title', 120), json.dumps(cards, ensure_ascii=False))).lastrowid
        return new_round(database, deck, cards)
    session = number(path.split('/')[1])
    row = database.execute('''SELECT session.*,deck.title,deck.cards FROM session
                              JOIN deck ON deck.id=session.deck WHERE session.id=?''', (session,)).fetchone()
    if not row:
        raise LookupError
    cards, order = json.loads(row['cards']), json.loads(row['ordering'])
    history = [json.loads(attempt[0]) for attempt in database.execute(
        'SELECT event FROM attempt WHERE session=? ORDER BY position', (session,))]
    successor = database.execute('SELECT id FROM session WHERE previous=?', (session,)).fetchone()
    if form is None and path == f'/{session}':
        return review(row, cards, order, history, successor)
    if form is not None and path == f'/{session}/answer':
        if field(form, 'turn') != f'{session}:{len(history)}':
            raise ValueError('题目已变化，请重新打开当前练习')
        event = assess(cards, order, history, field(form, 'answer', 300))
        database.execute('INSERT INTO attempt(session,position,event) VALUES (?,?,?)',
                         (session, len(history), json.dumps(event, ensure_ascii=False)))
        return f'/{session}'
    if form is not None and path == f'/{session}/again':
        if select_question(order, history) is not None:
            raise ValueError('请先完成本轮')
        if successor:
            return f'/{successor[0]}'
        return new_round(database, row['deck'], cards, session, history)
    raise LookupError


def create_app(path):
    return application(path, '个人笔记复习与薄弱点追问', SCHEMA, route)


if __name__ == '__main__':
    serve(create_app, 8706)
