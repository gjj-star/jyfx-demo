# -*- coding: utf-8 -*-
"""经营透视智能体 v4 — 一键启动器"""
import os
import sys
import threading
import webbrowser
from pathlib import Path


def main():
    base = Path(__file__).resolve().parent
    os.chdir(str(base))
    sys.path.insert(0, str(base))

    # 加载 .env
    env_path = base / ".env"
    if env_path.exists():
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

    port = 8765

    def open_browser():
        import time
        time.sleep(1.5)
        webbrowser.open(f"http://127.0.0.1:{port}")

    threading.Thread(target=open_browser, daemon=True).start()

    from agent.server import app, serve_webapp
    print(f"""
╔══════════════════════════════════════════╗
║       经营透视智能体 v4                  ║
║       数据导入 → 智能分析 → 看板展示       ║
║                                          ║
║  浏览器访问: http://127.0.0.1:{port}       ║
║  按 Ctrl+C 退出                          ║
╚══════════════════════════════════════════╝
""")
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
