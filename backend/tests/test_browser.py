"""TEST_BROWSER=1 时，使用独立配置目录的无头 Chrome 运行真实页面。"""

import os
import re
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from isolated_mysql import isolated_mysql

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
HARNESS = """<!doctype html><meta charset="utf-8">
<output id="progress">start</output>
<iframe width="1440" height="900" src="/workbench?tab=1"></iframe>
<script type="module">
import { checkLogin } from '/tests/login.browser.js'
const report = step => document.querySelector('output').textContent += ' ' + step
try {
  await checkLogin(document.querySelector('iframe'), '123456', report)
  report('PASS')
} catch (error) {
  report(error.message)
}
</script>"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def serve(command, directory, port, env=None):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    with subprocess.Popen(command, cwd=directory, env=env) as process:
        try:
            for _ in range(100):
                if process.poll() is not None:
                    pytest.fail(f"服务启动失败，端口 {port}")
                try:
                    with socket.create_connection(("127.0.0.1", port), .2):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                pytest.fail(f"等待端口 {port} 超时")
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(15)


@pytest.mark.skipif(os.getenv("TEST_BROWSER") != "1", reason="未启用 Chrome 联调")
def test_browser_login(tmp_path):
    chrome = (os.getenv("CHROME_PATH") or shutil.which("chrome") or shutil.which("google-chrome")
              or r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    port = free_port()
    api = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)]
    vite = ["node", "tests/serve.browser.js"]
    with isolated_mysql() as settings:
        env = dict(os.environ, **{key: str(value) for key, value in settings.items()})
        with serve(api, ROOT / "backend", port, env):
            for scenario in ("refund", "shared"):
                subprocess.run([sys.executable, "-B", "scripts/simulate_events.py", "--scenario", scenario],
                               cwd=ROOT, env=dict(env, DEMO_API_PORT=str(port), DEMO_PASSWORD="123456"),
                               check=True, timeout=45)
            web = free_port()
            test_env = dict(os.environ, TEST_PAGE=HARNESS, TEST_API_PORT=str(port),
                            TEST_WEB_PORT=str(web), TEST_CACHE=str(tmp_path / "vite-cache"))
            with serve(vite, FRONTEND, web, test_env):
                result = subprocess.run([
                    chrome, "--headless", "--disable-gpu", "--no-first-run", "--disable-background-networking",
                    "--user-data-dir=" + str(tmp_path / "profile"), "--virtual-time-budget=90000",
                    "--dump-dom", f"http://127.0.0.1:{web}/check.html",
                ], capture_output=True, timeout=100, check=True)
                progress = re.search(r'<output id="progress">(.*?)</output>', result.stdout.decode("utf-8"))
                assert progress and progress.group(1).endswith(" PASS"), progress and progress.group(1)[-180:]
