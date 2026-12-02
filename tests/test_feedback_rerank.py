from captionvol.primitives import Problem
from tests import Workspace


def clip(name, seconds, opens, closes, reviewers=('transcript',)):
    return {
        'audience': ['reader', 'reviewer'],
        'body': '公益短片字幕复校，含英文听写、粤语语气与时间轴校对。',
        'closes': closes,
        'fields': {
            'credits': 1,
            'cue_bounds': [0, seconds],
            'previous_lang': 'zh',
            'reviewers': list(reviewers),
            'source_lang': 'en',
            'target_lang': 'yue',
        },
        'group': 'rerank',
        'key': name,
        'label': f'字幕复校短片 {name}',
        'market': 'caption',
        'opens': opens,
        'revision': 1,
        'tags': ['字幕', '复校'],
    }


class TestCompletionRerank(Workspace):
    # 无反馈时按字幕秒数：clip-hot(50) > clip-mid(40) > clip-cold(30)
    BASE_ORDER = ['clip-hot', 'clip-mid', 'clip-cold']
    # 平滑完校率：clip-mid 8/10≈0.714 > clip-cold 2/2≈0.667 > clip-hot 15/30=0.5
    FEEDBACK_ORDER = ['clip-mid', 'clip-cold', 'clip-hot']

    def setUp(self):
        super().setUp()
        self.sequence = 0
        opens, closes = self.at - 3600, self.at + 86400
        self.rows = [clip('clip-hot', 50, opens, closes),
                     clip('clip-mid', 40, opens, closes),
                     clip('clip-cold', 30, opens, closes),
                     clip('clip-timing', 60, opens, closes, ('timing',))]
        self.query = {'at': self.at + 20, 'limit': 6, 'query': '找 proofread',
                      'facts': {'source_lang': 'en', 'target_lang': 'yue',
                                'available': ['transcript'], 'min_seconds': 20,
                                'require_credit': True}}

    def install_clips(self):
        self.desk.stage({'batch': 'rerank-feed', 'rows': self.rows})
        return self.desk.release({'batch': 'rerank-feed', 'expected': 0,
                                  'aliases': [{'term': 'proofread', 'target': '字幕 复校', 'priority': 5}],
                                  'at': self.at})

    def emit(self, kind, target, receipt, at, revision=1, success=None):
        self.sequence += 1
        data = {'receipt': receipt}
        if kind == 'exposure':
            data.update(arm='find-cues', propensity=0.5)
        else:
            data['success'] = success
        return self.desk.update({'event': f'fb-{self.sequence}', 'kind': kind, 'target': target,
                                 'revision': revision, 'at': at, 'data': data})

    def write_feedback(self, at, revision=1):
        # clip-hot 完校数最多但率最低；clip-cold 样本最小但全中；clip-mid 率最高
        for target, shown, done in (('clip-hot', 30, 15), ('clip-mid', 10, 8), ('clip-cold', 2, 2)):
            for index in range(shown):
                self.emit('exposure', target, f'{target}-{index}', at, revision)
            for index in range(done):
                self.emit('outcome', target, f'{target}-{index}', at, revision, True)

    def bump_revision(self):
        rows = [dict(row, revision=2, label=row['label'] + '改版') for row in self.rows]
        self.desk.stage({'batch': 'rerank-revision', 'rows': rows})
        return self.desk.release({'batch': 'rerank-revision', 'expected': 1, 'at': self.at + 25})

    def keys(self, decision):
        return [row['key'] for row in decision['rows']]

    def ask(self, request, at):
        return self.desk.lookup({**self.query, 'request': request, 'at': at}, self.reader)

    def test_same_query_compares_ranks_around_feedback_and_revision(self):
        self.install_clips()
        base = self.ask('rr-base', self.at + 20)
        self.assertEqual(self.keys(base), self.BASE_ORDER)

        self.write_feedback(self.at + 10)
        ranked = self.ask('rr-feedback', self.at + 20)
        self.assertEqual(self.keys(ranked), self.FEEDBACK_ORDER)
        # clip-hot 完校数最多(15)并不占先；clip-cold 小样本全中(2/2)也未失真登顶

        self.bump_revision()
        revised = self.ask('rr-revised', self.at + 30)
        self.assertEqual(self.keys(revised), self.BASE_ORDER)

        self.write_feedback(self.at + 26, revision=2)
        refreshed = self.ask('rr-refreshed', self.at + 30)
        self.assertEqual(self.keys(refreshed), self.FEEDBACK_ORDER)
        with self.assertRaisesRegex(Problem, 'STALE_EVENT_REVISION'):
            self.emit('outcome', 'clip-mid', 'clip-mid-0', self.at + 27, revision=1, success=True)

    def test_feedback_received_after_query_moment_cannot_change_order(self):
        self.install_clips()
        self.write_feedback(self.at + 500)
        early = self.ask('rr-early', self.at + 20)
        self.assertEqual(self.keys(early), self.BASE_ORDER)
        late = self.ask('rr-late', self.at + 500)
        self.assertEqual(self.keys(late), self.FEEDBACK_ORDER)

    def test_listing_without_usable_feedback_keeps_base_order(self):
        self.install_clips()
        # 只有结果回执、没有曝光回执，不构成可用完校率
        for index in range(3):
            self.emit('outcome', 'clip-cold', f'orphan-{index}', self.at + 10, success=True)
        # 被暂扣（技能不匹配）记录的反馈不进可认领名单，不影响出单
        for index in range(5):
            self.emit('exposure', 'clip-timing', f'clip-timing-{index}', self.at + 10)
            self.emit('outcome', 'clip-timing', f'clip-timing-{index}', self.at + 10, success=True)
        decision = self.ask('rr-unusable', self.at + 20)
        self.assertEqual(self.keys(decision), self.BASE_ORDER)
        self.assertEqual(decision['filters'].get('REVIEW_SKILL_GAP'), 1)

    def test_partial_feedback_only_lifts_demonstrated_listing(self):
        self.install_clips()
        for index in range(4):
            self.emit('exposure', 'clip-cold', f'cold-{index}', self.at + 10)
            self.emit('outcome', 'clip-cold', f'cold-{index}', self.at + 10, success=True)
        decision = self.ask('rr-partial', self.at + 20)
        # clip-cold 4/4 平滑后 0.75 升至首位，其余无反馈保持原相对次序
        self.assertEqual(self.keys(decision), ['clip-cold', 'clip-hot', 'clip-mid'])

    def test_failed_completions_push_listing_down(self):
        self.install_clips()
        for index in range(6):
            self.emit('exposure', 'clip-hot', f'hot-{index}', self.at + 10)
            self.emit('outcome', 'clip-hot', f'hot-{index}', self.at + 10, success=False)
        decision = self.ask('rr-negative', self.at + 20)
        # clip-hot 0/6 平滑后 0.2 低于中性，落到队尾
        self.assertEqual(self.keys(decision), ['clip-mid', 'clip-cold', 'clip-hot'])

    def test_completion_evidence_is_reported_per_row(self):
        self.install_clips()
        before = self.ask('rr-evidence-base', self.at + 20)
        self.assertTrue(all(row['details']['completion'] is None for row in before['rows']))
        self.write_feedback(self.at + 10)
        ranked = self.ask('rr-evidence-feedback', self.at + 20)
        outlook = {row['key']: row['details']['completion'] for row in ranked['rows']}
        self.assertEqual(outlook['clip-mid'], {'exposures': 10, 'completions': 8, 'score': round(10 / 14, 6)})
        self.assertEqual(outlook['clip-cold'], {'exposures': 2, 'completions': 2, 'score': round(4 / 6, 6)})
        self.assertEqual(outlook['clip-hot'], {'exposures': 30, 'completions': 15, 'score': 0.5})
