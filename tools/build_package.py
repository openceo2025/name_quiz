"""配布用パッケージ（Python 不要の exe 版 zip）を作る。

    python tools/build_package.py

build/venv に専用の仮想環境を作り、PyInstaller で server/server.py を exe にして、
public/ sets/ と使い方.txt を並べた dist/HayaoshiMatch/ と dist/HayaoshiMatch-日付.zip を作る。
sets/ と public/ は exe の外に置くので、配布先でも画像の追加・差し替えができる。
"""

import os
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'build')
VENV = os.path.join(BUILD, 'venv')
DIST = os.path.join(ROOT, 'dist')
NAME = 'HayaoshiMatch'
PY = os.path.join(VENV, 'Scripts', 'python.exe')


def run(*cmd):
    print('>', ' '.join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)


def main():
    if not os.path.isfile(PY):
        run(sys.executable, '-m', 'venv', VENV)
    run(PY, '-m', 'pip', 'install', '--quiet', '--upgrade', 'pip')
    run(PY, '-m', 'pip', 'install', '--quiet', '-r', 'requirements.txt', 'pyinstaller')

    out = os.path.join(DIST, NAME)
    if os.path.isdir(out):
        shutil.rmtree(out)
    run(PY, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--console',
        '--name', NAME,
        '--paths', 'server',
        '--distpath', DIST,
        '--workpath', os.path.join(BUILD, 'pyinstaller'),
        '--specpath', BUILD,
        '--exclude-module', 'tkinter',
        '--exclude-module', 'unittest',
        '--exclude-module', 'pydoc',
        'server/server.py')

    # exe の隣に置く（配布先で編集できるもの）
    shutil.copytree(os.path.join(ROOT, 'public'), os.path.join(out, 'public'))
    shutil.copytree(os.path.join(ROOT, 'sets'), os.path.join(out, 'sets'))
    shutil.copy(os.path.join(ROOT, 'tools', 'dist_readme.txt'), os.path.join(out, '使い方.txt'))

    stamp = time.strftime('%Y%m%d')
    zpath = os.path.join(DIST, '%s-%s.zip' % (NAME, stamp))
    if os.path.exists(zpath):
        os.remove(zpath)
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, _, files in os.walk(out):
            for fn in files:
                fp = os.path.join(base, fn)
                z.write(fp, os.path.relpath(fp, DIST))
    size = os.path.getsize(zpath) / 1024 / 1024
    print('\n完成: %s (%.1f MB)' % (zpath, size))


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    main()
