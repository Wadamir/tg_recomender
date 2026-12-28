import unittest
import tempfile
from pathlib import Path
from ayla.core import APIError, CATALOG
from ayla.store import Store
from ayla.bot import Bot,Config,Telegram,format_rec

def cfg(env=None):
    e={"TELEGRAM_BOT_TOKEN":"123456789:abcdeFGHIJKLMNOPQRST1234567","GROQ_API_KEY":"fake-test-key-123456","PILOT_INVITE_CODE":"only_test_123","PILOT_MAX_TESTERS":"2","PILOT_DAILY_PER_USER":"2","PILOT_DAILY_TOTAL":"3","AYLA_DB":":memory:"}
    if env:e.update(env)
    return Config.from_env(e)

class MockTG:
    def __init__(self):self.sent=[];self.answers=[]
    def send(self,uid,text,keyboard=None):self.sent.append((uid,text,keyboard));return {"message_id":1}
    def answer(self,id,text):self.answers.append((id,text))
class MockGroq:
    def __init__(self,error=None):self.calls=[];self.error=error
    def recommend(self,fav,feedback):
        self.calls.append((fav,feedback))
        if self.error:raise self.error
        return "Тихий юмор",[(CATALOG[i],"Подходит по тону") for i in ("b01","b03","b04","b06","f01","f02","f03")]
def msg(uid,text,kind="private"):
    return {"message":{"chat":{"type":kind,"id":uid},"from":{"id":uid},"text":text}}
def vote(uid,work,state):
    return {"callback_query":{"id":"q","from":{"id":uid},"message":{"chat":{"type":"private","id":uid}},
        "data":f"v:{work}:{state}"}}

class TestBot(unittest.TestCase):
    def setUp(self):
        self.db=Store(":memory:");self.tg=MockTG();self.ai=MockGroq()
        self.bot=Bot(cfg(),self.db,self.tg,self.ai)
    def tearDown(self):
        self.db.close()
    def join(self,uid):
        self.bot.handle(msg(uid,"/start only_test_123"))
    def test_full_entry_point(self):
        self.join(10)
        self.bot.handle(msg(10,"Довлатов, Стоунер, Мастер и Маргарита"))
        uid,text,keyboard=self.tg.sent[-1]
        self.assertEqual(uid,10);self.assertEqual(len(keyboard),7)
        self.assertIn("КНИГИ",text);self.assertIn("ФИЛЬМЫ",text)
        self.bot.handle(vote(10,"b01","like"))
        self.bot.handle(msg(10,"/again"))
        self.assertEqual(self.ai.calls[-1][1],{"b01":"like"})
        self.assertEqual(len(self.ai.calls),2)
    def test_reject_wrong_invite(self):
        self.bot.handle(msg(11,"/start wrong-code"))
        self.assertFalse(self.db.has(11));self.assertEqual(self.ai.calls,[])
    def test_uninvited_no_model(self):
        self.bot.handle(msg(11,"Довлатов"))
        self.assertEqual(self.ai.calls,[])
    def test_closed_limit(self):
        self.join(10);self.join(11);self.join(12)
        self.assertFalse(self.db.has(12))
    def test_group_ignored(self):
        self.join(10);self.bot.handle(msg(10,"Довлатов","supergroup"))
        self.assertEqual(self.ai.calls,[])
    def test_counter(self):
        self.join(10)
        for _ in range(3):self.bot.handle(msg(10,"Довлатов"))
        self.assertEqual(len(self.ai.calls),2)
        self.join(11)
        for _ in range(2):self.bot.handle(msg(11,"Фанте"))
        self.assertEqual(len(self.ai.calls),3)
    def test_cannot_vote_unshown(self):
        self.join(10);self.bot.handle(vote(10,"b05","like"))
        self.assertEqual(self.db.feedback(10),{})
    def test_vote_isolation(self):
        self.join(10);self.join(11)
        self.bot.handle(msg(10,"Довлатов"));self.bot.handle(vote(11,"b01","like"))
        self.assertEqual(self.db.feedback(11),{})
        self.bot.handle(vote(10,"b01","like"))
        self.assertEqual(self.db.feedback(10),{"b01":"like"})
    def test_forget(self):
        self.join(10);self.bot.handle(msg(10,"Довлатов"))
        self.bot.handle(vote(10,"b01","like"));self.bot.handle(msg(10,"/forget"))
        self.assertFalse(self.db.has(10));self.assertEqual(self.db.feedback(10),{})
        self.assertEqual(self.db.favourite(10),"");self.assertFalse(self.db.vote(10,"b01","like"))
    def test_provider_429(self):
        self.join(10);self.ai.error=APIError(429)
        self.bot.handle(msg(10,"Стоунер"))
        self.assertIn("квота",self.tg.sent[-1][1])
    def test_no_contact(self):
        self.join(10);self.bot.handle(msg(10,"Довлатов test@example.com"))
        self.assertEqual(self.ai.calls,[])
    def test_missing_token(self):
        with self.assertRaises(ValueError):cfg({"TELEGRAM_BOT_TOKEN":""})
    def test_reject_placeholder_invite(self):
        with self.assertRaises(ValueError):cfg({"PILOT_INVITE_CODE":"change_me_1234"})
    def test_persistent_dedupe(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"store.sqlite3"
            a=Store(p);self.assertTrue(a.claim(101));a.close()
            b=Store(p);self.assertEqual(b.offset(),102);self.assertFalse(b.claim(101));self.assertTrue(b.claim(102));b.close()
    def test_send_called_once(self):
        calls=[]
        def post(url,data,timeout):
            calls.append(data);return {"ok":True,"result":{"message_id":1}}
        t=Telegram("fake",post=post)
        t.send(1,"Привет")
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]["chat_id"],1)
