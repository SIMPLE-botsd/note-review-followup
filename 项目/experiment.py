from app import DEMO, FOLLOW, MAIN, assess, parse_cards, select_question, weak_points


CARDS = parse_cards(DEMO['cards'])
ORDER = list(range(len(CARDS)))
ANSWERS = [('  ROLLBACK() ', '不会'), ('commit', 'no-op'), ('fetchone', 'None'), ('fetchall', '[]')]
SCENARIOS = {
    'A全对': {},
    'B纠正': {(0, MAIN): 'commit'},
    'C连错': {(1, MAIN): 'rollback', (1, FOLLOW): 'error'},
    'D末题': {(3, MAIN): 'fetchmany'},
    'E表述': {(0, MAIN): 'con.rollback()'},
    'F多错': {(0, MAIN): 'close', (1, MAIN): 'close', (2, MAIN): 'fetchall'},
}


def replay(overrides, adaptive, budget):
    events = []
    for _ in range(budget):
        current = select_question(ORDER, events, adaptive)
        if current is None:
            break
        index, kind = current
        answer = overrides.get(current, ANSWERS[index][int(kind == FOLLOW)])
        events.append(assess(CARDS, ORDER, events, answer, adaptive))
    return events


def paired(events):
    outcome = {}
    for event, following in zip(events, events[1:]):
        if event['kind'] == MAIN and not event['correct']:
            outcome[event['card']] = following['card'] == event['card'] and following['kind'] == FOLLOW
    return outcome


def evaluate(adaptive, budget):
    totals = dict(answered=0, covered=0, eligible=0, immediate=0, errors=0, sources=0)
    outcomes = {}
    for name, script in SCENARIOS.items():
        events = replay(script, adaptive, budget)
        outcomes[name] = paired(events)
        covered = len({event['card'] for event in events})
        totals['answered'] += len(events)
        totals['covered'] += covered
        totals['eligible'] += len(outcomes[name])
        totals['immediate'] += sum(outcomes[name].values())
        sequence = []
        for event in events:
            index = event['card']
            if not event['correct']:
                totals['errors'] += 1
                evidence = {key: CARDS[index][key] for key in ('source', 'quote')}
                totals['sources'] += int(event['evidence'] == evidence)
            sequence.append(f"{index + 1}{event['kind']}{'✓' if event['correct'] else '×'}")
        print(name, ' '.join(sequence), '覆盖', covered)
    print(totals)
    return outcomes


if __name__ == '__main__':
    for budget in (4, 8):
        print('每组上限', budget, '固定顺序')
        baseline = evaluate(False, budget)
        print('每组上限', budget, '条件追问')
        adaptive = evaluate(True, budget)
        pairs = [(baseline[name][key], adaptive[name][key]) for name in SCENARIOS
                 for key in baseline[name].keys() & adaptive[name].keys()]
        print('共同可观察错误', len(pairs), '紧跟追问', sum(pair[0] for pair in pairs), sum(pair[1] for pair in pairs))
    for name, script in SCENARIOS.items():
        history = replay(script, True, 8)
        print(name, '本轮已结束', select_question(ORDER, history) is None, '未解决', sorted(index + 1 for index in weak_points(history)))
