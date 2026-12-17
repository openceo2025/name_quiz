"""サーバーの動作確認: ボットを何人か繋いで1ゲーム通しで遊ぶ。

    python tools/sim_players.py [--url ws://localhost:8000/ws] [--bots 3] [--solo]
"""

import argparse
import asyncio
import json
import random
import sys
import time

import websockets


async def bot(i, url, code_fut, start_ev, n, solo, lat, joiner=False):
    async with websockets.connect(url, compression=None) as ws:
        async def send(m):
            await ws.send(json.dumps(m))
        await send({'t': 'hello'})
        pid = None
        host = i == 0 and not joiner
        q_at = None
        stats = {'verdict_ms': [], 'questions': 0}
        async for raw in ws:
            m = json.loads(raw)
            t = m['t']
            if t == 'welcome':
                pid = m['pid']
                if host:
                    await send({'t': 'create', 'name': 'bot%d' % i, 'solo': solo})
                else:
                    code = await code_fut
                    await send({'t': 'join', 'code': code, 'name': 'bot%d' % i})
            elif t == 'room':
                if host and not code_fut.done():
                    code_fut.set_result(m['code'])
                if host and m['phase'] == 'lobby' and len(m['players']) == n and not start_ev.is_set():
                    start_ev.set()
                    await send({'t': 'start'})
            elif t == 'error':
                print('bot%d error:' % i, m['msg'])
            elif t == 'load':
                await send({'t': 'ready', 'gid': m['gid']})
            elif t == 'q':
                stats['questions'] += 1
                rt = random.uniform(300, 2500)
                await asyncio.sleep(rt / 1000)
                opt = random.choice(m['options'])['id']
                q_at = time.perf_counter()
                await send({'t': 'answer', 'qi': m['qi'], 'opt': opt, 'rt': rt})
                if i == 0 and not joiner:
                    p = m['prompt']
                    print('Q%d%s [%s:%s] -> %s: %s' % (m['qi'] + 1, ' BONUS' if m['bonus'] else '', p['group'],
                          p.get('text') or p.get('img'), m['choiceGroup'],
                          [o.get('text') or o.get('img')[-12:] for o in m['options']]))
            elif t == 'verdict':
                stats['verdict_ms'].append((time.perf_counter() - q_at) * 1000)
            elif t == 'reveal':
                if i == 0:
                    print('   correct=%s  %s' % (m['correct'], ', '.join(
                        '%s:%s%s+%d' % (r['name'], 'O' if r['correct'] else 'X', '' if r['rt'] is None else '(%dms)' % r['rt'], r['pts'])
                        for r in m['results'])))
                if host:
                    await asyncio.sleep(0.2)
                    await send({'t': 'next'})
            elif t == 'final':
                if i == 0:
                    print('FINAL', m['mode'], [(s['name'], s['score'], s['correct']) for s in m['standings']], 'records', m['records'])
                v = stats['verdict_ms']
                lat.extend(v)
                return stats


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='ws://localhost:8000/ws')
    ap.add_argument('--bots', type=int, default=3)
    ap.add_argument('--solo', action='store_true')
    ap.add_argument('--join', help='既存ルームにボットだけ参加させる（ホストはブラウザ）')
    a = ap.parse_args()
    n = 1 if a.solo else a.bots
    code_fut = asyncio.get_running_loop().create_future()
    start_ev = asyncio.Event()
    lat = []
    t0 = time.time()
    if a.join:
        code_fut.set_result(a.join.upper())
    res = await asyncio.wait_for(asyncio.gather(*[bot(i, a.url, code_fut, start_ev, n, a.solo, lat, bool(a.join))
                                                  for i in range(n)]), 600)
    lat.sort()
    print('questions per bot:', [r['questions'] for r in res])
    print('answer->verdict round trip ms: median %.2f  max %.2f  (n=%d)' % (lat[len(lat) // 2], lat[-1], len(lat)))
    print('total %.1fs' % (time.time() - t0))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    asyncio.run(main())
