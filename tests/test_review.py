"""Synthetic players only, no shared ranking, account or network."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from server import Hub, Leaderboard, Player
from game import points

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.a=Player('local-a','unused');self.b=Player('local-b','unused')
        self.hub=Hub(None,None,[])
        self.room=SimpleNamespace(players={p.pid:p for p in (self.a,self.b)})
        self.q={'prompt':{'kind':'text','group':'分類','text':'架空の組'},'options':[{'id':s,'img':'/img/'+s} for s in 'abc'],
                'choiceGroup':'絵','correct':['a','b'],'labels':{'a':'ア','b':'イ','c':'ウ'},'promptLabel':None,'bonus':True}
        self.g=SimpleNamespace(gid='demo',cs=SimpleNamespace(title='テスト'),stage='reveal',
            questions=[self.q],multi=True,answers={'local-a':{'opt':'b','correct':True,'late':False,'rt':1234},
            'local-b':{'opt':'c','correct':False,'late':False,'rt':1210}},review_answers={})
        self.out=[];self.a.send=self.out.append;self.b.send=self.out.append
    def test_no_answers_released_during_match(self):
        for phase in ('loading','intro','question','reveal'):
            self.g.stage=phase;self.hub.send_review(self.a,self.g)
        self.assertEqual([],self.out)
    def test_only_your_choice_and_no_identity_in_cards(self):
        self.hub.score_question(self.room,self.g,self.q,0);self.g.stage='final'
        self.hub.send_review(self.a,self.g);self.hub.send_review(self.b,self.g)
        a,b=[r['cards'][0] for r in self.out]
        self.assertEqual((a['pick'],b['pick']),('b','c'))
        self.assertEqual(a['correct'],['a','b']);self.assertEqual(a['pts'],points(1234,0,True,True));self.assertEqual(b['pts'],0)
        self.assertNotIn('local-',repr(self.out));self.assertNotIn('standings',repr(self.out))
        score=self.a.score;self.hub.send_review(self.a,self.g);self.assertEqual(self.a.score,score)
    def test_unanswered_and_late_are_not_correct(self):
        self.g.answers.pop(self.a.pid)
        self.g.answers[self.b.pid]=dict(opt='a',correct=False,late=True,rt=10070)
        self.hub.score_question(self.room,self.g,self.q,0);self.g.stage='final'
        for p in (self.a,self.b):self.hub.send_review(p,self.g)
        a,b=[r['cards'][0] for r in self.out]
        self.assertIsNone(a['pick']);self.assertIsNone(a['rt'])
        self.assertEqual((b['pick'],b['late'],b['pts']),('a',True,0))
    def test_legacy_leaderboard_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'leaderboard.json'
            path.write_text('{"pack":{"solo":[{"id":"kept","score":100,"correct":1,"avgRt":32,"at":"2026","name":"fixture"}]}}')
            lb=Leaderboard(str(path));lb.add('pack','multi',dict(score=99,correct=1,avgRt=20,at='2026',id='new',name='mock'));lb.save()
            self.assertEqual(Leaderboard(str(path)).top('pack')['solo'][0]['id'],'kept')
if __name__=='__main__':unittest.main()
