@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import websockets, PIL" 2>nul || (
  echo 必要なパッケージをインストールします...
  python -m pip install -r requirements.txt
)
python server\server.py --port 8000
pause
