#!/bin/zsh
set -e
cd "$(dirname "$0")"
python3 - <<'PY'
from mvp import server, QWEN
import webbrowser
try:
    app = server(8055, None, QWEN, True)
except OSError:
    app = server(0, None, QWEN, True)
url = f"http://127.0.0.1:{app.server_port}/?case=C3"
print("Откройте", url, "\nОставьте это окно открытым. Для остановки нажмите Ctrl+C.", flush=True)
with app:
    webbrowser.open(url)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
PY
