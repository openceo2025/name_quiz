"""Build an offline copy of the real game UI, restricted to the two authored sample packs.
No players, leaderboard, user-added sets, host URLs or private photos are packaged.
"""
import argparse
import base64
import json
import hashlib
import random
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
import game
from content import ContentSet, Library

def build(out):
    src = ROOT / 'public'
    html = (src / 'index.html').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as work:
        safe_root=Path(work)/'samples'
        whitelist=json.loads((ROOT/'tools/sample-assets.json').read_text(encoding='utf-8'))
        for rel,digest in whitelist.items():
            original=ROOT/'sets'/rel
            if original.resolve()!=original or not original.is_file():
                raise ValueError('同梱サンプルが見つかりません: '+rel)
            raw=original.read_bytes()
            # Windows の git (core.autocrlf) は文字ファイルを CRLF で取り出すので、改行を揃えて照合する
            check=raw.replace(b'\r\n',b'\n') if original.suffix.lower() in ('.json','.csv') else raw
            if hashlib.sha256(check).hexdigest()!=digest:
                raise ValueError('同梱サンプルが変更されているため、書き出しを中止します: '+rel)
            dest=safe_root/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
        lib=Library(str(safe_root),str(Path(work)/'thumbs'));lib.scan()
        sets, decks, images = [], {}, {}
        for key in ['サンプル_動物','サンプル_くだもの']:
            cs=lib.sets[key]
            if not cs.playable: raise ValueError('出題できないサンプル: '+key)
            # The thumbnail cache uses absolute paths/mtimes. Replace its URLs with
            # content IDs so two builds in different locations are byte-identical.
            for group in cs.images.values():
                for item, urls in group.items():
                    for i,url in enumerate(urls):
                        raw=Path(lib.files[Path(url).stem]).read_bytes()
                        id_='/sample/'+hashlib.sha256(raw).hexdigest()[:20]+'.webp'
                        images[id_]='data:image/webp;base64,'+base64.b64encode(raw).decode()
                        urls[i]=id_
            sets.append(cs.summary())
            decks[key]=[game.plan_game(cs,random.Random(seed)) for seed in range(12)]
        data=json.dumps(dict(sets=sets,decks=decks,images=images),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    html=html.replace('<link rel="stylesheet" href="/style.css">','<style>'+ (src/'style.css').read_text(encoding='utf-8')+'</style>')
    html=html.replace('<script src="/review.js"></script>','<script type="application/json" id="hm-sample">'+data+'</script>\n<script>'+(ROOT/'tools/pocket-solo.js').read_text(encoding='utf-8')+'</script>\n<script>'+(src/'review.js').read_text(encoding='utf-8')+'</script>')
    html=html.replace('<script src="/app.js"></script>','<script>'+(src/'app.js').read_text(encoding='utf-8')+'</script>').replace('href="/check"','href="#"')
    out=Path(out);out.parent.mkdir(exist_ok=True,parents=True);out.write_text(html,encoding='utf-8')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',default='dist/hayaoshi-pocket.html')
    build(parser.parse_args().out)
