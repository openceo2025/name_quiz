"""出題の組み立てと採点（通信やルームに依存しない純粋な部分）。

出題は必ず「文字 ↔ 画像」の組み合わせ:
  text  : 文字グループの値を見せて、画像グループの画像から選ぶ
  image : 画像グループの画像を見せて、文字グループの値から選ぶ
正解判定は「提示側の値が同じなら正解」。分類のように値が重なる場合は複数正解になり、
文字の選択肢に同じ文字が並ぶときは1つにまとめる。
"""

from collections import Counter

LIMIT_MS = 10000
MAX_CHOICES = 4
QUESTIONS = 10
BONUS_COUNT = 2

# 得点: 正解 = 基本 + スピード点 (+ 対戦時の順位ボーナス)。不正解・無回答は 0。
# 10問中2問はボーナス問題で得点2倍。ソロ満点 = (50+50) * 12 = 1200
BASE_POINTS = 50
SPEED_POINTS = 50
RANK_BONUS = (30, 20, 10)
OPT_IDS = 'abcd'


def speed_points(rt_ms):
    left = max(0.0, 1.0 - rt_ms / LIMIT_MS)
    return int(round(SPEED_POINTS * left * left))   # 速いほど急に伸びる


def points(rt_ms, rank, multi, bonus):
    p = BASE_POINTS + speed_points(rt_ms)
    if multi and rank < len(RANK_BONUS):
        p += RANK_BONUS[rank]
    return p * (2 if bonus else 1)


def question_candidates(cs):
    """(kind, 提示グループ, 選択肢グループ, ターゲット) の一覧。"""
    out = []
    for tg in cs.text_groups:
        tv = cs.text[tg]
        for ig in cs.image_groups:
            iv = cs.images[ig]
            both = [it for it in cs.items if it in tv and it in iv]
            # 文字 → 画像: 画像の選択肢に不正解が1つ以上作れること
            for it in both:
                if any(tv[o] != tv[it] for o in both):
                    out.append(('text', tg, ig, it))
            # 画像 → 文字: 別の値が1つ以上あること
            values = {tv[it] for it in cs.items if it in tv}
            for it in both:
                if len(values - {tv[it]}) >= 1:
                    out.append(('image', ig, tg, it))
    return out


def display_name(cs, it):
    """結果画面に出す名前（文字.csv の最初の文字グループ）。"""
    return cs.text[cs.text_groups[0]].get(it, it) if cs.text_groups else it


def build_question(cs, cand, rng):
    kind, pg, cg, target = cand
    if kind == 'text':
        tv, iv = cs.text[pg], cs.images[cg]
        pv = tv[target]
        pool = [it for it in cs.items if it != target and it in tv and it in iv]
        rng.shuffle(pool)
        wrong = [it for it in pool if tv[it] != pv]
        same = [it for it in pool if tv[it] == pv]
        # 不正解を優先しつつ、たまに「もう1つの正解」を混ぜる
        picks = wrong[:MAX_CHOICES - 1]
        if same and rng.random() < 0.35:
            if len(picks) >= MAX_CHOICES - 1:
                picks[-1] = same[0]
            else:
                picks.append(same[0])
        items = [target] + picks
        rng.shuffle(items)
        options, correct, labels = [], [], {}
        for oid, it in zip(OPT_IDS, items):
            options.append({'id': oid, 'img': rng.choice(iv[it])})
            labels[oid] = display_name(cs, it)
            if tv[it] == pv:
                correct.append(oid)
        prompt = {'kind': 'text', 'group': pg, 'text': pv}
        prompt_label = None
    else:
        tv, iv = cs.text[cg], cs.images[pg]
        cv = tv[target]
        values = sorted({tv[it] for it in cs.items if it in tv and tv[it] != cv})
        rng.shuffle(values)
        vals = values[:MAX_CHOICES - 1] + [cv]
        rng.shuffle(vals)
        options, correct, labels = [], [], {}
        for oid, v in zip(OPT_IDS, vals):
            options.append({'id': oid, 'text': v})
            if v == cv:
                correct.append(oid)
        prompt = {'kind': 'image', 'group': pg, 'img': rng.choice(iv[target])}
        prompt_label = display_name(cs, target)
    return {
        'kind': kind,
        'prompt': prompt,
        'choiceGroup': cg,
        'choiceKind': 'image' if kind == 'text' else 'text',
        'options': options,
        'correct': correct,
        'labels': labels,            # 結果画面で画像の下に出す名前
        'promptLabel': prompt_label,  # 画像提示のとき、その画像が何だったか
        'target': target,
    }


def plan_game(cs, rng, n=QUESTIONS):
    """同じアイテム・同じ組み合わせ・同じ向きが続かないように n 問選ぶ。"""
    cands = question_candidates(cs)
    if not cands:
        return None
    used_t, used_combo, used_prompt, used_kind = Counter(), Counter(), Counter(), Counter()
    prev = None
    qs = []
    for _ in range(n):
        def cost(c):
            kind, pg, cg, t = c
            pkey = (pg, cs.text[pg][t]) if kind == 'text' else (pg, t)
            return (used_t[t] * 10 + used_combo[(kind, pg, cg)] * 3 + used_prompt[pkey] * 6
                    + used_kind[kind] * 2 + (100 if t == prev else 0) + rng.random() * 5)
        c = min(cands, key=cost)
        kind, pg, cg, t = c
        used_t[t] += 1
        used_combo[(kind, pg, cg)] += 1
        used_prompt[(pg, cs.text[pg][t]) if kind == 'text' else (pg, t)] += 1
        used_kind[kind] += 1
        prev = t
        qs.append(build_question(cs, c, rng))
    bonus_pool = list(range(2, n)) if n > 3 else list(range(n))
    bonus = set(rng.sample(bonus_pool, min(BONUS_COUNT, len(bonus_pool))))
    for i, q in enumerate(qs):
        q['bonus'] = i in bonus
    return qs
