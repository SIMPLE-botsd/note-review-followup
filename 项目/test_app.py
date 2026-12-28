import unittest

from app import DEMO, FOLLOW, MAIN, parse_cards, select_question, weak_points
from check_web import WebCase
from experiment import ORDER, SCENARIOS, replay


class ReviewTest(WebCase):
    def answer(self, position, text, status=303, session=1):
        return self.request(f'/{session}/answer', {'turn': f'{session}:{position}', 'answer': text}, status)

    def test_wrong_answer_opens_source_then_recovers(self):
        self.assertIn('开始复习', self.request('/'))
        self.assertEqual(self.request('/start', DEMO), '/1')
        self.assertNotIn('rollback', self.request('/1'))
        self.answer(0, 'commit')
        self.reopen()
        page = self.request('/1')
        self.assertIn('追问 · 事务撤销', page)
        self.assertIn('Connection.rollback', page)
        self.assertIn('Roll back to the start', page)
        self.assertNotIn('Connection.commit', page)
        self.answer(1, '不会')
        self.assertIn('主问 · 事务提交', self.request('/1'))

    def test_round_priority_and_idempotency(self):
        self.request('/start', DEMO)
        for index, text in enumerate([' ROLLBACK() ', 'rollback', 'unknown', 'fetchone', 'fetchall']):
            self.answer(index, text)
        page = self.request('/1')
        self.assertIn('未解决知识点　事务提交', page)
        self.assertIn('已答 5 题', page)
        self.answer(5, 'late', 400)
        self.assertEqual(self.request('/1/again', {}), '/2')
        self.assertEqual(self.request('/1/again', {}), '/2')
        self.assertIn('主问 · 事务提交', self.request('/2'))
        self.assertIn('已答 5 题', self.request('/1'))
        self.request('/3', status=404)

    def test_reject_duplicate_empty_and_cross_round(self):
        self.request('/start', DEMO)
        self.request('/start', dict(DEMO, title='第二组'))
        self.answer(0, ' ', 400)
        self.answer(0, 'rollback')
        self.answer(0, 'rollback', 400)
        self.request('/1/again', {}, 400)
        self.request('/2/answer', {'turn': '1:0', 'answer': 'commit'}, 400)
        self.assertIn('已答 0 题', self.request('/2'))
        self.assertIn('已答 1 题', self.request('/1'))
        self.assertNotIn('回查原文', self.request('/1'))

    def test_validation(self):
        line = DEMO['cards'].splitlines()[0]
        for invalid in [line + '\n' + line, '缺字段', '点|出处|原文|问|答|问|答', '点|出处|原文|问|答/|再问|答']:
            self.request('/start', dict(DEMO, cards=invalid), 400)
        self.request('/1', status=404)

    def test_last_question_and_upper_bound(self):
        incorrect = {(index, kind): 'wrong' for index in ORDER for kind in (MAIN, FOLLOW)}
        events = replay(incorrect, True, 10)
        self.assertEqual(len(events), 8)
        self.assertIsNone(select_question(ORDER, events))
        self.assertEqual(weak_points(events), set(ORDER))
        self.assertEqual([event['kind'] for event in events], [MAIN, FOLLOW] * 4)
        self.assertEqual(events[-1]['action'], '结束本轮')

    def test_source_identity_and_corrected_point(self):
        cards = parse_cards(DEMO['cards'])
        events = replay(SCENARIOS['D末题'], True, 8)
        self.assertEqual(events[-2]['evidence']['quote'], cards[3]['quote'])
        self.assertIsNone(events[-1]['evidence'])
        self.assertFalse(weak_points(events))

    def test_new_user_card(self):
        self.request('/start', dict(title='自编题', cards='排序|算法笔记§1|比较相邻元素|方法名？|冒泡/冒泡排序|是否比较相邻项？|是'))
        self.answer(0, '冒泡排序')
        self.assertIn('未解决知识点　无', self.request('/1'))


if __name__ == '__main__':
    unittest.main()
