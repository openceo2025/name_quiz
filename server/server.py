"""HAYAOSHI MATCH — LAN 用サーバー（HTTP 配信 + WebSocket、1ポート）。

サーバーが審判役: 出題・締め切り・採点・順位付けはすべてここで行い、
ブラウザは表示と「問題が表示されてから押すまでの時間（反応時間）」の計測だけを担う。

    pip install websockets pillow
    python server/server.py [--port 8000]
"""

import argparse
import asyncio
import json
import logging
import mimetypes
import os
import random
import secrets
import socket
import sys
import time
import webbrowser
from http import HTTPStatus
from urllib.parse import urlsplit, parse_qs, unquote

from websockets.asyncio.server import serve, broadcast
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response

import game
from content import Library

MAX_PLAYERS = 20
INTRO_SEC = 1.6
BONUS_INTRO_SEC = 3.0
ANSWER_GRACE_SEC = 0.6      # 端末側10秒の締め切り後、遅れて届く回答を待つ時間
REVEAL_AUTO_SEC = 9.0       # 結果画面から自動で次へ進むまで
LOAD_TIMEOUT_SEC = 15.0
RECONNECT_GRACE_SEC = 12.0
LATENCY_ALLOW_MS = 400      # 自己申告の反応時間を「サーバー経過時間 - これ」より短くは認めない
ROOM_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
LB_KEEP = 100
LB_SHOW = 10               # 「ハイスコアランキング入り」とみなす順位

log = logging.getLogger('hayaoshi')


def now():
    return asyncio.get_running_loop().time()


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


# ====================================================================== ranking
class Leaderboard:
    """セットごと・モード（solo / multi）ごとのハイスコア。"""

    def __init__(self, path):
        self.path = path
        self.data = {}
        if os.path.isfile(path):
            try:
                self.data = json.load(open(path, encoding='utf-8'))
            except Exception as e:
                print('[ranking] 読み込み失敗:', e)

    @staticmethod
    def _key(e):
        return (-e['score'], -e['correct'], e['avgRt'], e['at'])

    def add(self, set_id, mode, entry):
        lst = self.data.setdefault(set_id, {}).setdefault(mode, [])
        lst.append(entry)
        lst.sort(key=self._key)
        del lst[LB_KEEP:]
        return lst.index(entry) + 1 if entry in lst else None

    def top(self, set_id, n=LB_SHOW):
        d = self.data.get(set_id, {})
        return {'solo': d.get('solo', [])[:n], 'multi': d.get('multi', [])[:n]}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


# ====================================================================== model
class Player:
    def __init__(self, pid, token):
        self.pid = pid
        self.token = token
        self.name = ''
        self.ws = None
        self.room = None
        self.drop_handle = None
        self.reset_score()

    def reset_score(self):
        self.score = 0
        self.correct = 0
        self.rt_sum = 0.0

    def send(self, msg):
        if self.ws is not None:
            broadcast([self.ws], msg if isinstance(msg, str) else dumps(msg))


class Game:
    def __init__(self, cs, questions, multi):
        self.gid = secrets.token_hex(4)
        self.cs = cs
        self.questions = questions
        self.multi = multi
        self.qi = -1
        self.stage = 'loading'      # loading / intro / question / reveal / final
        self.sent_at = 0.0
        self.review_answers = {}    # pid -> {finished question index: (opt, rt, late, pts)}; game lifetime only
        self.answers = {}           # pid -> dict
        self.participants = set()
        self.ready = set()
        self.ev_ready = asyncio.Event()
        self.ev_all = asyncio.Event()
        self.ev_next = asyncio.Event()
        self.final_stage = None
        self.last = {}              # 再接続用: 'load' / 'q' / 'reveal' / 'final' の最新メッセージ
        urls = set()
        for q in questions:
            if q['prompt'].get('img'):
                urls.add(q['prompt']['img'])
            for o in q['options']:
                if o.get('img'):
                    urls.add(o['img'])
        self.images = sorted(urls)
        random.shuffle(self.images)


class Room:
    def __init__(self, code, solo):
        self.code = code
        self.solo = solo
        self.host = None
        self.players = {}           # pid -> Player（参加順）
        self.set_id = None
        self.phase = 'lobby'        # lobby / playing / final
        self.game = None
        self.task = None

    def connected(self):
        return [p for p in self.players.values() if p.ws is not None]

    def bcast(self, msg):
        conns = [p.ws for p in self.players.values() if p.ws is not None]
        if conns:
            broadcast(conns, msg if isinstance(msg, str) else dumps(msg))


# ====================================================================== hub
class Hub:
    def __init__(self, lib, lb, lan_urls):
        self.lib = lib
        self.lb = lb
        self.lan_urls = lan_urls
        self.players = {}
        self.rooms = {}
        self.rng = random.Random()
        self.scanning = False

    # ---------------------------------------------------------------- utils
    def set_summaries(self):
        return [cs.summary() for cs in self.lib.sets.values()]

    def default_set(self):
        for cs in self.lib.sets.values():
            if cs.playable:
                return cs.id
        return None

    def room_state(self, room):
        return {
            't': 'room',
            'code': room.code,
            'solo': room.solo,
            'host': room.host,
            'phase': room.phase,
            'setId': room.set_id,
            'players': [{'pid': p.pid, 'name': p.name, 'score': p.score,
                         'connected': p.ws is not None} for p in room.players.values()],
        }

    def push_room(self, room):
        room.bcast(self.room_state(room))

    def standings(self, room):
        ps = sorted(room.players.values(), key=lambda p: (-p.score, -p.correct, p.rt_sum))
        return [{'pid': p.pid, 'name': p.name, 'score': p.score, 'correct': p.correct,
                 'rtSum': round(p.rt_sum)} for p in ps]

    # ---------------------------------------------------------------- connection
    def hello(self, ws, msg):
        p = self.players.get(str(msg.get('pid') or ''))
        if p is not None and secrets.compare_digest(p.token, str(msg.get('token') or '')):
            if p.drop_handle:
                p.drop_handle.cancel()
                p.drop_handle = None
            old, p.ws = p.ws, ws
            if old is not None and old is not ws:
                asyncio.ensure_future(old.close())
        else:
            p = Player(secrets.token_hex(6), secrets.token_hex(12))
            self.players[p.pid] = p
            p.ws = ws
        p.send({'t': 'welcome', 'pid': p.pid, 'token': p.token, 'name': p.name,
                'sets': self.set_summaries(), 'lan': self.lan_urls,
                'room': p.room.code if p.room else None})
        if p.room:
            self.push_room(p.room)
            self.resync(p)
        return p

    def resync(self, p):
        g = p.room.game
        if not g:
            return
        if p.room.phase == 'final' and 'final' in g.last:
            p.send(dict(g.last['final'], stage=g.final_stage, instant=True))
            self.send_review(p, g)
            return
        if 'load' in g.last:
            p.send(g.last['load'])
        if g.stage == 'question' and 'q' in g.last:
            q = dict(g.last['q'])
            q['elapsed'] = int((now() - g.sent_at) * 1000)
            a = g.answers.get(p.pid)
            if a:
                q['yours'] = {'opt': a['opt'], 'correct': a['correct']}
            q['answered'] = [{'pid': k, 'correct': v['correct']} for k, v in g.answers.items()]
            p.send(q)
        elif g.stage == 'reveal' and 'reveal' in g.last:
            p.send(g.last['q'])
            p.send(g.last['reveal'])

    def dropped(self, p, ws):
        if p.ws is not ws:
            return
        p.ws = None
        room = p.room
        if room:
            self.push_room(room)
            self.check_all_answered(room)
        loop = asyncio.get_running_loop()
        p.drop_handle = loop.call_later(RECONNECT_GRACE_SEC, self.expire, p)

    def expire(self, p):
        p.drop_handle = None
        if p.ws is not None:
            return
        if p.room:
            self.leave(p)
        self.players.pop(p.pid, None)

    # ---------------------------------------------------------------- rooms
    def new_code(self):
        while True:
            code = ''.join(self.rng.choice(ROOM_CHARS) for _ in range(4))
            if code not in self.rooms:
                return code

    def set_name(self, p, name):
        name = ' '.join(str(name or '').split())[:12]
        p.name = name or 'ななし'

    def create(self, p, msg):
        if p.room:
            self.leave(p)
        self.set_name(p, msg.get('name'))
        room = Room(self.new_code(), bool(msg.get('solo')))
        room.set_id = self.default_set()
        self.rooms[room.code] = room
        self.add_to_room(p, room)
        room.host = p.pid
        self.push_room(room)
        self.send_lb(p, room.set_id)

    def join(self, p, msg):
        code = str(msg.get('code') or '').strip().upper()
        room = self.rooms.get(code)
        if room is None or room.solo:
            return p.send({'t': 'error', 'msg': 'ルーム「%s」は見つかりません' % code})
        if p.room is room:
            return self.push_room(room)
        if len(room.players) >= MAX_PLAYERS:
            return p.send({'t': 'error', 'msg': 'このルームは満員です（最大%d人）' % MAX_PLAYERS})
        if p.room:
            self.leave(p)
        self.set_name(p, msg.get('name'))
        self.add_to_room(p, room)
        self.push_room(room)
        self.send_lb(p, room.set_id)
        self.resync(p)

    def add_to_room(self, p, room):
        p.room = room
        p.reset_score()
        room.players[p.pid] = p

    def leave(self, p):
        room = p.room
        if not room:
            return
        p.room = None
        room.players.pop(p.pid, None)
        if not room.players:
            if room.task:
                room.task.cancel()
            self.rooms.pop(room.code, None)
            return
        if room.host == p.pid:
            nxt = room.connected() or list(room.players.values())
            room.host = nxt[0].pid
        self.push_room(room)
        if room.game:
            room.game.ready.discard(p.pid)
            self.check_ready(room)
            self.check_all_answered(room)

    # ---------------------------------------------------------------- dispatch
    def dispatch(self, p, msg):
        t = msg.get('t')
        room = p.room
        is_host = room is not None and room.host == p.pid
        if t == 'create':
            self.create(p, msg)
        elif t == 'join':
            self.join(p, msg)
        elif t == 'leave':
            self.leave(p)
            p.send({'t': 'left'})
        elif t == 'lb':
            self.send_lb(p, msg.get('setId'))
        elif t == 'answer' and room:
            self.answer(p, room, msg)
        elif t == 'ready' and room and room.game and msg.get('gid') == room.game.gid:
            room.game.ready.add(p.pid)
            room.bcast({'t': 'loadProgress', 'ready': len(room.game.ready & set(room.players)),
                        'total': len(room.connected())})
            self.check_ready(room)
        elif not is_host:
            return
        elif t == 'set' and room.phase != 'playing':
            sid = msg.get('setId')
            if sid in self.lib.sets:
                room.set_id = sid
                if room.phase == 'final':
                    room.phase = 'lobby'
                self.push_room(room)
                room.bcast({'t': 'lb', 'setId': sid, **self.lb.top(sid)})
        elif t == 'start' and room.phase != 'playing':
            self.start(p, room)
        elif t == 'next' and room.game and room.game.stage == 'reveal':
            room.game.ev_next.set()
        elif t == 'next' and room.phase == 'final' and room.game:
            g = room.game
            if g.final_stage == 'podium' and g.last['final']['records']:
                g.final_stage = 'ranking'
                room.bcast({'t': 'finalStage', 'stage': 'ranking'})
            else:
                self.to_lobby(room)
        elif t == 'lobby' and room.phase != 'lobby':
            self.to_lobby(room)
        elif t == 'rescan' and room.phase != 'playing' and not self.scanning:
            asyncio.ensure_future(self.rescan())

    def send_lb(self, p, set_id):
        if set_id:
            p.send({'t': 'lb', 'setId': set_id, **self.lb.top(set_id)})

    async def rescan(self):
        self.scanning = True
        try:
            await asyncio.get_running_loop().run_in_executor(None, self.lib.scan)
        finally:
            self.scanning = False
        msg = dumps({'t': 'sets', 'sets': self.set_summaries()})
        conns = [p.ws for p in self.players.values() if p.ws is not None]
        broadcast(conns, msg)
        for room in self.rooms.values():
            if room.set_id not in self.lib.sets:
                room.set_id = self.default_set()
                self.push_room(room)

    # ---------------------------------------------------------------- game
    def start(self, p, room):
        cs = self.lib.sets.get(room.set_id)
        if not cs or not cs.playable:
            return p.send({'t': 'error', 'msg': 'この問題セットはまだ遊べません（素材チェックを見てください）'})
        qs = game.plan_game(cs, self.rng)
        if not qs:
            return p.send({'t': 'error', 'msg': '問題を作れませんでした'})
        for pl in room.players.values():
            pl.reset_score()
        room.game = Game(cs, qs, multi=len(room.connected()) >= 2)
        room.phase = 'playing'
        self.push_room(room)
        room.task = asyncio.ensure_future(self.run_game(room, room.game))

    def to_lobby(self, room):
        if room.task:
            room.task.cancel()
            room.task = None
        room.game = None
        room.phase = 'lobby'
        self.push_room(room)

    def check_ready(self, room):
        g = room.game
        if g and not g.ev_ready.is_set():
            need = {p.pid for p in room.connected()}
            if need <= g.ready:
                g.ev_ready.set()

    def check_all_answered(self, room):
        g = room.game
        if g and g.stage == 'question':
            live = {pid for pid in g.participants if pid in room.players and room.players[pid].ws is not None}
            if live <= set(g.answers):
                g.ev_all.set()

    def answer(self, p, room, msg):
        g = room.game
        if not g or g.stage != 'question' or msg.get('qi') != g.qi or p.pid in g.answers:
            return
        q = g.questions[g.qi]
        opt = str(msg.get('opt') or '')
        if opt not in {o['id'] for o in q['options']}:
            return
        elapsed = (now() - g.sent_at) * 1000
        try:
            rt = float(msg.get('rt'))
            if rt != rt or rt < 0:
                raise ValueError
        except (TypeError, ValueError):
            rt = elapsed
        # 端末計測の反応時間を採用しつつ、サーバー側の経過時間と矛盾する値は丸める
        rt = max(0.0, min(max(rt, elapsed - LATENCY_ALLOW_MS), elapsed + 50))
        late = rt > game.LIMIT_MS
        correct = (opt in q['correct']) and not late
        g.answers[p.pid] = {'opt': opt, 'rt': rt, 'correct': correct, 'late': late}
        p.send({'t': 'verdict', 'qi': g.qi, 'opt': opt, 'correct': correct, 'late': late})
        room.bcast({'t': 'answered', 'qi': g.qi, 'pid': p.pid, 'correct': correct})
        self.check_all_answered(room)

    async def run_game(self, room, g):
        try:
            g.last['load'] = dumps({'t': 'load', 'gid': g.gid, 'images': g.images,
                                    'total': len(g.questions), 'setTitle': g.cs.title, 'multi': g.multi})
            room.bcast(g.last['load'])
            self.check_ready(room)
            try:
                await asyncio.wait_for(g.ev_ready.wait(), LOAD_TIMEOUT_SEC)
            except asyncio.TimeoutError:
                pass
            for qi, q in enumerate(g.questions):
                g.qi = qi
                g.answers = {}
                g.stage = 'intro'
                room.bcast({'t': 'intro', 'qi': qi, 'total': len(g.questions), 'bonus': q['bonus']})
                await asyncio.sleep(BONUS_INTRO_SEC if q['bonus'] else INTRO_SEC)

                g.participants = {pl.pid for pl in room.connected()}
                g.ev_all.clear()
                g.last['q'] = {'t': 'q', 'qi': qi, 'total': len(g.questions), 'bonus': q['bonus'],
                               'prompt': q['prompt'], 'choiceGroup': q['choiceGroup'],
                               'choiceKind': q['choiceKind'], 'options': q['options'],
                               'limit': game.LIMIT_MS, 'elapsed': 0}
                g.stage = 'question'
                g.sent_at = now()
                room.bcast(g.last['q'])
                try:
                    await asyncio.wait_for(g.ev_all.wait(), game.LIMIT_MS / 1000 + ANSWER_GRACE_SEC)
                except asyncio.TimeoutError:
                    pass

                g.stage = 'reveal'
                g.last['reveal'] = dumps(self.score_question(room, g, q, qi))
                room.bcast(g.last['reveal'])
                g.ev_next.clear()
                try:
                    await asyncio.wait_for(g.ev_next.wait(), REVEAL_AUTO_SEC)
                except asyncio.TimeoutError:
                    pass
            self.finish(room, g)
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception('game loop failed')
            self.to_lobby(room)

    def score_question(self, room, g, q, qi):
        ok = sorted(((a['rt'], pid) for pid, a in g.answers.items() if a['correct']))
        results = []
        rank_of = {pid: i for i, (_, pid) in enumerate(ok)}
        for pid, pl in room.players.items():
            a = g.answers.get(pid)
            r = {'pid': pid, 'name': pl.name, 'opt': None, 'correct': False, 'rt': None,
                 'rank': None, 'pts': 0}
            if a:
                r.update(opt=a['opt'], rt=round(a['rt']), late=a['late'])
                if a['correct']:
                    rank = rank_of[pid]
                    pts = game.points(a['rt'], rank, g.multi, q['bonus'])
                    r.update(correct=True, rank=rank + 1, pts=pts)
                    pl.score += pts
                    pl.correct += 1
                    pl.rt_sum += a['rt']
            g.review_answers.setdefault(pid, {})[qi] = (r['opt'], r['rt'], r.get('late', False), r['pts'])
            results.append(r)
        results.sort(key=lambda r: (r['rank'] is None, r['rank'] or 0, r['opt'] is None, r['rt'] or 0))
        return {'t': 'reveal', 'qi': qi, 'total': len(g.questions), 'bonus': q['bonus'],
                'correct': q['correct'], 'labels': q['labels'], 'promptLabel': q['promptLabel'],
                'results': results, 'standings': self.standings(room),
                'last': qi == len(g.questions) - 1, 'auto': int(REVEAL_AUTO_SEC * 1000)}

    def finish(self, room, g):
        g.stage = 'final'
        mode = 'multi' if g.multi else 'solo'
        at = time.strftime('%Y-%m-%d %H:%M')
        records = {}
        for pl in room.players.values():
            if pl.score <= 0:           # 0点はランキングに載せない
                continue
            entry = {'name': pl.name, 'score': pl.score, 'correct': pl.correct,
                     'avgRt': round(pl.rt_sum / pl.correct) if pl.correct else 99999,
                     'at': at, 'id': secrets.token_hex(4)}
            rank = self.lb.add(g.cs.id, mode, entry)
            if rank and rank <= LB_SHOW:
                records[pl.pid] = {'rank': rank, 'id': entry['id']}
        try:
            self.lb.save()
        except Exception as e:
            print('[ranking] 保存失敗:', e)
        room.phase = 'final'
        g.final_stage = 'podium'     # podium（今回の順位）→ ranking（ハイスコア入りがいれば）→ ロビー
        g.last['final'] = {'t': 'final', 'standings': self.standings(room), 'mode': mode,
                           'records': records, 'setId': g.cs.id, 'setTitle': g.cs.title,
                           'lb': self.lb.top(g.cs.id), 'stage': 'podium'}
        room.task = None
        self.push_room(room)
        room.bcast(g.last['final'])
        for pl in room.connected():
            self.send_review(pl, g)

    @staticmethod
    def send_review(player, g):
        # Never send solutions during play, other players' answers, or a future deck.
        if g.stage != 'final':
            return
        answers = g.review_answers.get(player.pid, {})
        cards = []
        for qi, q in enumerate(g.questions):
            opt, rt, late, pts = answers.get(qi, (None, None, False, 0))
            cards.append({k: q[k] for k in ('prompt', 'choiceGroup', 'options', 'correct', 'labels', 'promptLabel', 'bonus')})
            cards[-1].update(pick=opt, rt=rt, late=late, pts=pts)
        player.send({'t': 'review', 'gid': g.gid, 'setTitle': g.cs.title, 'cards': cards})


# ====================================================================== http
class Web:
    def __init__(self, public_dir, lib, hub):
        self.public = os.path.abspath(public_dir)
        self.lib = lib
        self.hub = hub

    @staticmethod
    def resp(code, body, ctype, cache='no-store'):
        if isinstance(body, str):
            body = body.encode('utf-8')
        h = Headers()
        h['Content-Type'] = ctype
        h['Content-Length'] = str(len(body))
        h['Cache-Control'] = cache
        h['Connection'] = 'close'
        st = HTTPStatus(code)
        return Response(st.value, st.phrase, h, body)

    async def process_request(self, connection, request):
        u = urlsplit(request.path)
        path = unquote(u.path)
        if path == '/ws':
            return None
        if path == '/api/sets':
            if 'rescan' in parse_qs(u.query) and not self.hub.scanning:
                await self.hub.rescan()
            body = dumps({'sets': [cs.detail() for cs in self.lib.sets.values()]})
            return self.resp(200, body, 'application/json; charset=utf-8')
        if path.startswith('/img/'):
            key = path[5:].rsplit('.', 1)[0]
            fp = self.lib.files.get(key)
            if fp and os.path.isfile(fp):
                return self.resp(200, open(fp, 'rb').read(), 'image/webp',
                                 'public, max-age=31536000, immutable')
            return self.resp(404, 'not found', 'text/plain; charset=utf-8')
        if path in ('/', ''):
            path = '/index.html'
        elif path == '/check':
            path = '/check.html'
        fp = os.path.abspath(os.path.join(self.public, path.lstrip('/')))
        if not fp.startswith(self.public + os.sep) or not os.path.isfile(fp):
            return self.resp(404, 'not found', 'text/plain; charset=utf-8')
        ctype = mimetypes.guess_type(fp)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript',):
            ctype += '; charset=utf-8'
        return self.resp(200, open(fp, 'rb').read(), ctype)


# ====================================================================== main
def lan_addresses(port):
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))          # 実際には送信しない。既定経路のIPを知るため
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith('127.') and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ['http://%s:%d/' % (ip, port) for ip in ips]


def app_root():
    """public/ sets/ があるフォルダ。exe 版では exe の隣。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def amain(args):
    root = app_root()
    lib = Library(os.path.join(root, 'sets'), os.path.join(root, 'cache'))
    t0 = time.time()
    print('素材を読み込み中...')
    await asyncio.get_running_loop().run_in_executor(None, lib.scan)
    lb = Leaderboard(os.path.join(root, 'data', 'leaderboard.json'))
    lan = lan_addresses(args.port)
    hub = Hub(lib, lb, lan)
    web = Web(os.path.join(root, 'public'), lib, hub)

    async def handler(ws):
        player = None
        try:
            async for raw in ws:
                if not isinstance(raw, str):
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                t = msg.get('t')
                if t == 'ping':
                    broadcast([ws], dumps({'t': 'pong', 'c': msg.get('c')}))
                elif t == 'hello':
                    player = hub.hello(ws, msg)
                elif player is not None and player.ws is ws:
                    try:
                        hub.dispatch(player, msg)
                    except Exception:
                        log.exception('dispatch failed: %r', msg)
        except ConnectionClosed:
            pass
        finally:
            if player is not None:
                hub.dropped(player, ws)

    async with serve(handler, args.host, args.port, process_request=web.process_request,
                     compression=None, max_size=2 ** 16, ping_interval=15, ping_timeout=20):
        print('=' * 56)
        print(' HAYAOSHI MATCH  -  LAN サーバー起動')
        print('=' * 56)
        print(' このPC        : http://localhost:%d/' % args.port)
        for i, u in enumerate(lan):
            if i == 0:
                print(' 同じWi-Fiから : %s   ← これを全員に伝える' % u)
            else:
                print('   (ほかの候補 : %s  つながらないときに)' % u)
        print(' 素材チェック  : http://localhost:%d/check' % args.port)
        for cs in lib.sets.values():
            print('   [%s] %s  アイテム%d  文字%s 画像%s%s' % (
                '○' if cs.playable else '×', cs.title, len(cs.items),
                cs.text_groups, cs.image_groups, '' if cs.playable else '  ← ' + ' / '.join(cs.errors)))
        print(' (読み込み %.1f 秒)  止めるには Ctrl+C かこの画面を閉じる' % (time.time() - t0))
        print('=' * 56)
        if not args.no_browser:
            webbrowser.open('http://localhost:%d/' % args.port)
        await asyncio.Future()


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser(description='HAYAOSHI MATCH LAN server')
    ap.add_argument('--host', default='0.0.0.0')
    ap.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8000)))
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--no-browser', action='store_true', help='起動時にブラウザを開かない')
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s')
    if not args.verbose:
        logging.getLogger('websockets').setLevel(logging.ERROR)
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        print('\nstopping...')
    except OSError as e:
        if getattr(e, 'winerror', None) == 10048 or e.errno in (48, 98, 10048):
            print('\n[エラー] ポート %d はすでに使われています。' % args.port)
            print('  サーバーがもう起動していないか確認してください（別のポートなら --port 8001）')
        else:
            print('\n[エラー]', e)
        pause_if_frozen()
    except Exception:
        import traceback
        traceback.print_exc()
        pause_if_frozen()


def pause_if_frozen():
    """exe をダブルクリックで起動したとき、エラーを読めるように窓を閉じずに待つ。"""
    if getattr(sys, 'frozen', False):
        try:
            input('\nEnter キーで閉じます...')
        except Exception:
            pass


if __name__ == '__main__':
    main()
