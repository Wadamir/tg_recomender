"""Small Telegram long-polling worker. No incoming network ports."""
import hmac
import logging
import os
import re
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from .core import APIError, Groq, api_hint, post_json, validate_input
from .store import Store

LOG = logging.getLogger("ayla")

@dataclass(frozen=True)
class Config:
    telegram_token: str
    groq_key: str
    invite: str
    model: str
    max_testers: int
    daily_user: int
    daily_total: int
    db: str

    @classmethod
    def from_env(cls, env=None):
        e=os.environ if env is None else env
        token=e.get("TELEGRAM_BOT_TOKEN","").strip()
        key=e.get("GROQ_API_KEY","").strip()
        invite=e.get("PILOT_INVITE_CODE","").strip()
        if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", token):
            raise ValueError("Set TELEGRAM_BOT_TOKEN in .env")
        if not key or key.startswith("replace_") or len(key)<10:
            raise ValueError("Set GROQ_API_KEY in .env")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,48}",invite) or invite.startswith("change_me"):
            raise ValueError("Set random PILOT_INVITE_CODE (8–48 URL-safe characters)")
        model=e.get("GROQ_MODEL","openai/gpt-oss-120b")
        if model not in {"openai/gpt-oss-120b","openai/gpt-oss-20b"}:
            raise ValueError("Pilot only supports configured GPT-OSS models")
        def bounded(k,d,low,high):
            try:x=int(e.get(k,d))
            except (TypeError,ValueError):raise ValueError(f"{k} must be an integer") from None
            if not low<=x<=high:raise ValueError(f"{k} must be {low}–{high}")
            return x
        return cls(token,key,invite,model,
                   bounded("PILOT_MAX_TESTERS",6,1,10),
                   bounded("PILOT_DAILY_PER_USER",3,1,10),
                   bounded("PILOT_DAILY_TOTAL",18,1,60),
                   e.get("AYLA_DB","/data/ayla.sqlite3"))

class Telegram:
    def __init__(self, token, post=post_json):
        self.base=f"https://api.telegram.org/bot{token}/"
        self.post=post
    def call(self,method,**payload):
        response=self.post(self.base+method,payload,timeout=45)
        if not isinstance(response,dict) or not response.get("ok"):
            code=response.get("error_code",0) if isinstance(response,dict) else 0
            raise APIError(code)
        return response.get("result")
    def send(self,chat,text,keyboard=None):
        data={"chat_id":chat,"text":text,"disable_web_page_preview":True}
        if keyboard:data["reply_markup"]={"inline_keyboard":keyboard}
        return self.call("sendMessage",**data)
    def answer(self,id,text):
        return self.call("answerCallbackQuery",callback_query_id=id,text=text)
    def updates(self,offset):
        payload={"timeout":25,"allowed_updates":["message","callback_query"]}
        if offset is not None:payload["offset"]=offset
        return self.call("getUpdates",**payload)

WELCOME=("Привет! Я Айла, твоя книжная и кино-советчица. 📚🎬\n\n"
         "Назови 3–5 книг или авторов, которые произвели на тебя сильное впечатление, в свободной форме. "
         "Я подберу 4 книги и 3 фильма и объясню, почему именно они.\n\n"
         "Это закрытый тест с редакционным каталогом. Пожалуйста, не пиши личные данные, "
         "телефоны, почту и пароли. Литературный запрос отправляется в Groq для анализа. "
         "Команда /privacy — подробнее, /forget — удалить профиль.")
PRIVACY=("Закрытый тест. На сервере сохраняются Telegram ID (для допуска и лимитов), последнее сообщение "
         "с литературными предпочтениями, показанные произведения и твои оценки. "
         "Оператор сервера имеет технический доступ к SQLite. В Groq передаются только литературный запрос, "
         "названия и оценки, без Telegram ID и имени пользователя. Не вводи личные сведения. "
         "Условия Groq: https://trust.groq.com/faq. "
         "/forget удаляет профиль, рекомендации и оценки; счётчик лимита сохраняется до смены дня UTC.")
HELP="Напиши 3–5 любимых книг. /again — другая подборка с учётом оценок. /privacy — данные. /forget — удалить профиль."

def format_rec(taste, items):
    lines=["📚 Айла Рекомендует",f"Твой вкус: {taste}",""]
    keys=[]
    for n,(w,why) in enumerate(items,1):
        if n==1: lines.append("КНИГИ")
        if n==5: lines.append("ФИЛЬМЫ")
        icon="📖" if w.kind=="book" else "🎬"
        lines += [f"{n}. {icon} {w.title} | {w.creator}",w.hook,f"Почему тебе: {why}",""]
        keys.append([{"text":f"{n} 👍 Интересно","callback_data":f"v:{w.id}:like"},
                     {"text":f"{n} Уже","callback_data":f"v:{w.id}:read"},
                     {"text":f"{n} Не моё","callback_data":f"v:{w.id}:no"}])
    lines.append("Оцени интересные варианты, затем /again. Это пилот: каталог ограничен.")
    # Telegram counts UTF-16 code units; keep a generous margin.
    text="\n".join(lines)
    if len(text.encode("utf-16-le"))//2>3900:
        # Keep every work and its reason, don't truncate in the middle.
        lines=["📚 Айла Рекомендует",f"Твой вкус: {taste}",""]
        for n,(w,why) in enumerate(items,1):
            lines.extend([f"{n}. {w.title} | {w.creator}",f"Почему: {why}",""])
        text="\n".join(lines)
    if len(text.encode("utf-16-le"))//2>4000:
        raise ValueError("Recommendation too long")
    return text,keys

class Bot:
    def __init__(self,cfg,store,telegram,groq):
        self.cfg=cfg;self.store=store;self.tg=telegram;self.llm=groq
    def handle(self,update):
        if "callback_query" in update:
            cb=update["callback_query"]
            m=cb.get("message",{})
            ch=m.get("chat",{})
            uid=cb.get("from",{}).get("id")
            if ch.get("type")!="private" or uid!=ch.get("id") or not self.store.has(uid):
                return
            data=cb.get("data","")
            match=re.fullmatch(r"v:([bf]\d{2}):(read|like|no)",data)
            if match and self.store.vote(uid,*match.groups()):
                self.tg.answer(cb["id"],"Запомнила реакцию. 😼")
            else:self.tg.answer(cb["id"],"Это не твоя или устаревшая рекомендация.")
            return
        m=update.get("message",{})
        chat=m.get("chat",{})
        uid=m.get("from",{}).get("id")
        if chat.get("type")!="private" or uid is None or uid!=chat.get("id") or m.get("from",{}).get("is_bot"):
            return
        txt=m.get("text","")
        if not isinstance(txt,str) or not txt:return
        txt=txt.strip()
        cmd=txt.split(None,1)[0].split("@",1)[0] if txt.startswith("/") else ""
        if cmd=="/start":
            x=txt.split(None,1)
            if not self.store.has(uid):
                if len(x)!=2 or not hmac.compare_digest(x[1].strip().encode(),self.cfg.invite.encode()):
                    self.tg.send(uid,"Это закрытый тест. Попроси приглашение у организатора.")
                    return
                if not self.store.join(uid,self.cfg.max_testers):
                    self.tg.send(uid,"Все места закрытого теста заняты.")
                    return
            self.tg.send(uid,WELCOME);return
        if not self.store.has(uid):
            self.tg.send(uid,"Это закрытый тест. Открой приглашение от организатора.")
            return
        if cmd=="/help":self.tg.send(uid,HELP);return
        if cmd=="/privacy":self.tg.send(uid,PRIVACY);return
        if cmd=="/forget":
            self.store.forget(uid)
            self.tg.send(uid,"Профиль и оценки удалены. Для нового теста открой приглашение ещё раз.")
            return
        if cmd=="/again":
            fav=self.store.favourite(uid)
            if not fav:self.tg.send(uid,"Сначала напиши любимые книги.");return
        elif cmd:
            self.tg.send(uid,HELP);return
        else:
            try:fav=validate_input(txt)
            except ValueError as ex:self.tg.send(uid,str(ex));return
        if not self.store.reserve(uid,self.cfg.daily_user,self.cfg.daily_total):
            self.tg.send(uid,"Сегодняшний лимит пилота исчерпан. Возвращайся завтра.");return
        self.store.set_favourite(uid,fav)
        try:
            taste,items=self.llm.recommend(fav,self.store.feedback(uid))
            text,keyboard=format_rec(taste,items)
        except APIError as ex:
            if ex.status==429:message="Бесплатная квота или частота запросов временно исчерпана. Попробуй позже."
            else:message="Пока не удалось получить ответ от модели. Попробуй позже."
            LOG.warning("model_request_failed status=%s reason=%s",ex.status,api_hint(ex.status))
            self.tg.send(uid,message);return
        except ValueError:
            self.tg.send(uid,"Не удалось собрать корректную подборку. Попробуй уточнить названия или /again.")
            return
        self.store.present(uid,[w.id for w,_ in items])
        self.tg.send(uid,text,keyboard)
    def preflight(self):
        """Read-only provider checks. Never poll, send, or run inference here."""
        failed=False
        try:
            identity=self.tg.call("getMe")
            if not isinstance(identity,dict) or identity.get("is_bot") is not True:
                LOG.error("preflight telegram_identity=FAIL not_a_bot")
                failed=True
            else:
                LOG.info("preflight telegram_identity=OK")
                hook=self.tg.call("getWebhookInfo")
                if not isinstance(hook,dict) or not isinstance(hook.get("url"),str):
                    LOG.error("preflight telegram_webhook=FAIL invalid_response")
                    failed=True
                elif hook["url"]:
                    LOG.error("preflight telegram_webhook=FAIL existing_webhook")
                    failed=True
                else:LOG.info("preflight telegram_webhook=OK none")
        except APIError as ex:
            LOG.error("preflight telegram=FAIL status=%s reason=%s",ex.status,api_hint(ex.status))
            failed=True
        try:
            if self.llm.check_available():
                LOG.info("preflight groq=OK configured_model_listed")
            else:
                LOG.error("preflight groq=FAIL configured_model_not_listed")
                failed=True
        except APIError as ex:
            LOG.error("preflight groq=FAIL status=%s reason=%s",ex.status,api_hint(ex.status))
            failed=True
        if failed:raise RuntimeError("Preflight failed; bot not started")
        LOG.info("preflight=OK (provider metadata only; no inference)")

    def run(self):
        self.preflight()
        LOG.info("Bot started; private pilot mode; no incoming ports")
        running=True
        def stop(*_):
            nonlocal running
            running=False
        signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
        backoff=2
        while running:
            try:
                updates=self.tg.updates(self.store.offset()) or []
                backoff=2
                for upd in sorted(updates,key=lambda x:x["update_id"]):
                    if not running:break
                    if not self.store.claim(upd["update_id"]):continue
                    try:self.handle(upd)
                    except APIError as e:
                        # Sending may have succeeded; never retry the same update blindly.
                        LOG.warning("update_failed status=%s reason=%s",e.status,api_hint(e.status))
                    except Exception as e:
                        LOG.error("update_failed: internal_error type=%s",type(e).__name__)
            except APIError as e:
                if e.status in {401,403,409}:raise RuntimeError(f"Telegram authorization or competing worker ({e.status})") from None
                LOG.warning("poll_failed status=%s reason=%s",e.status,api_hint(e.status));time.sleep(backoff);backoff=min(backoff*2,60)
        LOG.info("Bot stopped")

def main(check=False,preflight=False):
    cfg=Config.from_env()
    # Do not log secrets or model payloads.
    Path(cfg.db).parent.mkdir(parents=True,exist_ok=True)
    s=Store(cfg.db)
    try:
        if check:
            print("Configuration and database OK (no network requests)")
            return
        LOG.info("preflight configuration=OK database=OK")
        bot=Bot(cfg,s,Telegram(cfg.telegram_token),Groq(cfg.groq_key,cfg.model))
        if preflight:bot.preflight()
        else:bot.run()
    finally:s.close()
