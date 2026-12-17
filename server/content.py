"""問題セット（sets/ 以下）の読み込みと、配信用の縮小画像キャッシュ。

sets/<セット名>/
    文字.csv          行=アイテム, 列=文字グループ（1列目がアイテムID）
    set.json          任意: {"title": "...", "description": "..."}
    <画像グループ名>/  フォルダ名=グループ名, ファイル名=アイテムID
        キリン.jpg
        キリン_2.jpg    同じアイテムの別バリエーション（_2, -2, (2) など）
"""

import csv
import hashlib
import io
import json
import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageOps

try:  # iPhone の HEIC を読めるようにする（任意）
    import pillow_heif  # type: ignore
    pillow_heif.register_heif_opener()
    HEIC_OK = True
except Exception:
    HEIC_OK = False

THUMB_VERSION = 1
THUMB_MAX = 800            # 長辺ピクセル
THUMB_QUALITY = 82
TEXT_FILE = '文字.csv'
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.tif', '.tiff', '.heic', '.heif'}
VARIANT_RE = re.compile(r'^(.+?)(?:\s*[_\-]\s*\d+|\s*[\(（]\s*\d+\s*[\)）])$')


def norm(s):
    return unicodedata.normalize('NFKC', str(s)).strip()


def item_id_from_filename(stem):
    stem = norm(stem)
    m = VARIANT_RE.match(stem)
    return norm(m.group(1)) if m else stem


def read_csv(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp932'):     # Excel の「CSV」は Shift_JIS、「CSV UTF-8」は BOM 付き
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('文字コードを判別できません（UTF-8 か Shift_JIS で保存してください）')
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    return rows


class ContentSet:
    def __init__(self, set_id, path):
        self.id = set_id
        self.path = path
        self.title = set_id
        self.description = ''
        self.items = []            # アイテムID（表示順）
        self.text_groups = []      # 文字グループ名
        self.image_groups = []     # 画像グループ名
        self.text = {}             # group -> {item: value}
        self.images = {}           # group -> {item: [url, ...]}
        self.errors = []
        self.warnings = []
        self.playable = False

    def summary(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'itemCount': len(self.items),
            'textGroups': self.text_groups,
            'imageGroups': self.image_groups,
            'playable': self.playable,
            'errors': self.errors,
            'warnings': self.warnings,
        }

    def detail(self):
        d = self.summary()
        d['items'] = self.items
        d['text'] = self.text
        d['images'] = self.images
        return d


class Library:
    def __init__(self, sets_dir, cache_dir):
        self.sets_dir = sets_dir
        self.cache_dir = cache_dir
        self.sets = {}             # id -> ContentSet
        self.files = {}            # thumb key -> 絶対パス（配信許可リスト）
        os.makedirs(cache_dir, exist_ok=True)

    # ---------------------------------------------------------------- scan
    def scan(self):
        """sets/ を読み直す。ブロッキング処理なので executor から呼ぶ。"""
        sets = {}
        jobs = []
        if os.path.isdir(self.sets_dir):
            for name in sorted(os.listdir(self.sets_dir)):
                p = os.path.join(self.sets_dir, name)
                if os.path.isdir(p) and not name.startswith(('.', '_')):
                    cs = ContentSet(norm(name), p)
                    self._scan_set(cs, jobs)
                    sets[cs.id] = cs
        files = {}
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2))) as ex:
            for cs, group, item, src, key, err in ex.map(self._thumb_job, jobs):
                if err:
                    cs.warnings.append('%s/%s: 画像を読めません (%s)' % (group, os.path.basename(src), err))
                    continue
                files[key] = os.path.join(self.cache_dir, key + '.webp')
                cs.images[group].setdefault(item, []).append('/img/%s.webp' % key)
        for cs in sets.values():
            self._finalize(cs)
        self.sets = sets
        self.files = files
        return sets

    def _scan_set(self, cs, jobs):
        meta = os.path.join(cs.path, 'set.json')
        if os.path.isfile(meta):
            try:
                m = json.load(open(meta, encoding='utf-8-sig'))
                cs.title = str(m.get('title') or cs.title)
                cs.description = str(m.get('description') or '')
            except Exception as e:
                cs.warnings.append('set.json を読めません: %s' % e)

        # 文字グループ
        csv_path = os.path.join(cs.path, TEXT_FILE)
        csv_items = []
        if os.path.isfile(csv_path):
            try:
                rows = read_csv(csv_path)
            except Exception as e:
                rows = []
                cs.errors.append('%s を読めません: %s' % (TEXT_FILE, e))
            if rows:
                header = [norm(h) for h in rows[0]]
                id_only = header[0].lower() == 'id'
                cols = list(range(0 if not id_only else 1, len(header)))
                cols = [c for c in cols if header[c]]
                for c in cols:
                    cs.text_groups.append(header[c])
                    cs.text[header[c]] = {}
                for r in rows[1:]:
                    iid = norm(r[0]) if r else ''
                    if not iid:
                        continue
                    if iid in csv_items:
                        cs.warnings.append('%s: 「%s」の行が重複しています' % (TEXT_FILE, iid))
                        continue
                    csv_items.append(iid)
                    for c in cols:
                        v = norm(r[c]) if c < len(r) else ''
                        if v:
                            cs.text[header[c]][iid] = v
        else:
            cs.errors.append('%s がありません（文字グループが1つ以上必要です）' % TEXT_FILE)

        # 画像グループ
        image_items = set()
        for name in sorted(os.listdir(cs.path)):
            gp = os.path.join(cs.path, name)
            if not os.path.isdir(gp) or name.startswith(('.', '_')):
                continue
            group = norm(name)
            if group in cs.text:
                cs.errors.append('「%s」が文字グループと画像グループの両方にあります' % group)
                continue
            cs.image_groups.append(group)
            cs.images[group] = {}
            for fn in sorted(os.listdir(gp)):
                fp = os.path.join(gp, fn)
                stem, ext = os.path.splitext(fn)
                if not os.path.isfile(fp) or fn.startswith('.'):
                    continue
                if ext.lower() not in IMG_EXT:
                    if fn.lower() not in ('thumbs.db', 'desktop.ini'):
                        cs.warnings.append('%s/%s: 画像以外のファイルは無視しました' % (group, fn))
                    continue
                if ext.lower() in ('.heic', '.heif') and not HEIC_OK:
                    cs.warnings.append('%s/%s: HEIC を読むには pip install pillow-heif が必要です' % (group, fn))
                    continue
                item = item_id_from_filename(stem)
                image_items.add(item)
                if csv_items and item not in csv_items:
                    cs.warnings.append('%s/%s: 「%s」は %s にないので使いません' % (group, fn, item, TEXT_FILE))
                    continue
                st = os.stat(fp)
                key = hashlib.sha1(('%d|%s|%d|%d' % (THUMB_VERSION, os.path.abspath(fp), st.st_mtime_ns, st.st_size)).encode('utf-8')).hexdigest()[:20]
                jobs.append((cs, group, item, fp, key))
        cs.items = csv_items

    def _thumb_job(self, job):
        cs, group, item, src, key = job
        out = os.path.join(self.cache_dir, key + '.webp')
        if os.path.isfile(out):
            return cs, group, item, src, key, None
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)        # スマホ写真の向きを直す
                im.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
                has_alpha = im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info)
                im = im.convert('RGBA' if has_alpha else 'RGB')
                tmp = out + '.tmp'
                im.save(tmp, 'WEBP', quality=THUMB_QUALITY, method=4)
                os.replace(tmp, out)
            return cs, group, item, src, key, None
        except Exception as e:
            return cs, group, item, src, key, str(e) or e.__class__.__name__

    def _finalize(self, cs):
        for g in cs.image_groups:
            for it in cs.images[g]:
                cs.images[g][it].sort()
        if not cs.image_groups:
            cs.errors.append('画像グループ（フォルダ）がありません')
        # アイテムごとの欠け
        for it in cs.items:
            missing = [g for g in cs.text_groups if it not in cs.text[g]] + \
                      [g for g in cs.image_groups if it not in cs.images[g]]
            if missing:
                cs.warnings.append('「%s」: %s がありません（その組み合わせでは出題されません）' % (it, '・'.join(missing)))
        # 実際に問題を作れるか
        from game import question_candidates
        if not cs.errors:
            if question_candidates(cs):
                cs.playable = True
            else:
                cs.errors.append('出題できる組み合わせがありません（アイテムが2つ以上必要です）')
