"""動作確認用のサンプル問題セットを作る（Windows の絵文字フォントで描画）。

    python tools/make_sample.py

本番では実写・イラスト・足跡などの画像を sets/<セット名>/<グループ名>/ に置き換えてください。
"""

import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = r'C:\Windows\Fonts\seguiemj.ttf'
SIZE = 512

SETS = {
    'サンプル_動物': {
        'title': 'どうぶつ（サンプル）',
        'description': '絵文字で作った動作確認用のセット',
        'columns': ['名前', '分類', '英語'],
        'rows': [
            ('うさぎ', '哺乳類', 'rabbit', '\U0001F407'),
            ('キリン', '哺乳類', 'giraffe', '\U0001F992'),
            ('カメ', '爬虫類', 'turtle', '\U0001F422'),
            ('ゾウ', '哺乳類', 'elephant', '\U0001F418'),
            ('ペンギン', '鳥類', 'penguin', '\U0001F427'),
            ('ワニ', '爬虫類', 'crocodile', '\U0001F40A'),
            ('カエル', '両生類', 'frog', '\U0001F438'),
            ('ネコ', '哺乳類', 'cat', '\U0001F408'),
            ('イルカ', '哺乳類', 'dolphin', '\U0001F42C'),
            ('フクロウ', '鳥類', 'owl', '\U0001F989'),
            ('ヘビ', '爬虫類', 'snake', '\U0001F40D'),
            ('サメ', '魚類', 'shark', '\U0001F988'),
        ],
        'groups': ['イラスト', 'シルエット', 'モザイク'],
    },
    'サンプル_くだもの': {
        'title': 'くだもの（サンプル）',
        'description': '絵文字で作った動作確認用のセット',
        'columns': ['名前', '色', '英語'],
        'rows': [
            ('りんご', 'あか', 'apple', '\U0001F34E'),
            ('バナナ', 'きいろ', 'banana', '\U0001F34C'),
            ('ぶどう', 'むらさき', 'grapes', '\U0001F347'),
            ('みかん', 'オレンジ', 'mandarin', '\U0001F34A'),
            ('いちご', 'あか', 'strawberry', '\U0001F353'),
            ('もも', 'ピンク', 'peach', '\U0001F351'),
            ('すいか', 'みどり', 'watermelon', '\U0001F349'),
            ('レモン', 'きいろ', 'lemon', '\U0001F34B'),
            ('パイナップル', 'きいろ', 'pineapple', '\U0001F34D'),
            ('さくらんぼ', 'あか', 'cherries', '\U0001F352'),
        ],
        'groups': ['イラスト', 'シルエット'],
    },
}


def render(ch):
    font = ImageFont.truetype(FONT, int(SIZE * 0.72))
    im = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((SIZE / 2, SIZE / 2), ch, font=font, embedded_color=True, anchor='mm')
    bbox = im.getbbox()
    if bbox:   # 余白を詰めて中央に置き直す
        c = im.crop(bbox)
        im = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
        s = min((SIZE * 0.86) / c.width, (SIZE * 0.86) / c.height)
        c = c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS)
        im.alpha_composite(c, ((SIZE - c.width) // 2, (SIZE - c.height) // 2))
    return im


def silhouette(im):
    a = im.getchannel('A')
    out = Image.new('RGBA', im.size, (30, 34, 52, 0))
    out.putalpha(a.point(lambda v: 255 if v > 90 else 0))
    return out


def mosaic(im, cells=11):
    bg = Image.new('RGBA', im.size, (244, 246, 251, 255))
    bg.alpha_composite(im)
    small = bg.convert('RGB').resize((cells, cells), Image.BILINEAR)
    return small.resize(im.size, Image.NEAREST)


def main():
    for folder, spec in SETS.items():
        base = os.path.join(ROOT, 'sets', folder)
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, 'set.json'), 'w', encoding='utf-8') as f:
            f.write('{\n  "title": "%s",\n  "description": "%s"\n}\n' % (spec['title'], spec['description']))
        with open(os.path.join(base, '文字.csv'), 'w', encoding='utf-8-sig', newline='') as f:
            f.write(','.join(spec['columns']) + '\r\n')
            for r in spec['rows']:
                f.write(','.join(r[:-1]) + '\r\n')
        for g in spec['groups']:
            os.makedirs(os.path.join(base, g), exist_ok=True)
        for r in spec['rows']:
            name, ch = r[0], r[-1]
            im = render(ch)
            for g in spec['groups']:
                out = {'イラスト': im, 'シルエット': silhouette(im), 'モザイク': mosaic(im)}[g]
                out.save(os.path.join(base, g, name + '.png'))
        print('作成:', base)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    main()
