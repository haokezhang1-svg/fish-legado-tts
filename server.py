#!/usr/bin/env python3
"""
Fish Audio -> Legado 阅读 中转服务（只用 Python 标准库，不用装任何依赖）
=============================================================================
Legado（阅读）不支持直接调 Fish Audio，因为 Fish Audio 的接口是：
  POST https://api.fish.audio/v1/tts
  Authorization: Bearer <你的 API Key>
  model: s3-pro-free        <- 放在 HTTP Header 里，不是 body 里
  Body: {"text": "...", "reference_id": "...", "format": "mp3"}

而 Legado 的自定义在线朗读只会向一个你指定的 URL 发 POST，
body 是你在配置里写好的模板。所以需要这个中转服务：
  Legado --POST /tts--> 本服务 --POST /v1/tts--> Fish Audio --MP3--> Legado

用法
----
1. 去 https://fish.audio 申请一个 API Key（fish.audio/app/api-keys）。
   千万不要把 Key 写进 Legado 的配置里，Key 只放在这台服务器的环境变量里。
2. 启动（电脑 / 服务器都行，Python 3.8 以上，不用装任何包）：
     Windows cmd:
       set FISH_AUDIO_API_KEY=你的Key
       set FISH_AUDIO_REFERENCE_ID=8ce34d386ff2497f805003aeb4104b9c
       python server.py
     Linux / Mac:
       export FISH_AUDIO_API_KEY=你的Key
       python3 server.py
3. 记下本机局域网 IP，例如 192.168.1.5，服务地址就是：
     http://192.168.1.5:5000/tts
   手机和电脑必须在同一个 WiFi 下才能访问。
   想在外面也能用，就把这个服务部署到 Railway / Render 等公网平台，
   环境变量同样在平台后台设置，不要写进代码里。
4. 在 Legado 里导入配置（见 make_legado_config.py 生成的 JSON，
   或按 README 手动填）。

环境变量
--------
FISH_AUDIO_API_KEY       必填，Fish Audio 的 API Key
FISH_AUDIO_REFERENCE_ID  选填，音色 ID，默认是 极品少御·林梓曦
                         8ce34d386ff2497f805003aeb4104b9c
FISH_AUDIO_MODEL         选填，默认 s3-pro-free（免费档）
                         付费档用 s3-pro
BRIDGE_TOKEN             选填，部署到公网时强烈建议设置，例如一串随机字符。
                         设置后 Legado 每次请求必须带上
                         Authorization: Bearer <BRIDGE_TOKEN>，
                         否则返回 401。这样即使别人知道了你的中转地址，
                         没有这个 Token 也用不了你的 Fish Audio 额度。
                         本地局域网使用可以不设。
PORT                     选填，默认 5000
"""
import json
import os
import re
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FISH_API_URL = "https://api.fish.audio/v1/tts"
API_KEY = os.environ.get("FISH_AUDIO_API_KEY", "")
REFERENCE_ID = os.environ.get(
    "FISH_AUDIO_REFERENCE_ID", "8ce34d386ff2497f805003aeb4104b9c"
)
MODEL = os.environ.get("FISH_AUDIO_MODEL", "s3-pro-free")
BRIDGE_TOKEN = os.environ.get("BRIDGE_TOKEN", "")


def extract_text(body: bytes, content_type: str) -> str:
    """Legado 发来的 body 可能是 JSON，也可能是纯文本，都兼容。"""
    text = body.decode("utf-8", errors="ignore").strip()
    if not text:
        return ""
    if "application/json" in content_type or text.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                for key in ("text", "speakText", "content"):
                    if data.get(key):
                        return str(data[key])
        except json.JSONDecodeError:
            pass
    # 纯文本 / SSML：去掉简单的 SSML 标签后直接用
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{self.address_string()}] {fmt % args}")

    def _send_json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/health"):
            self._send_json(200, {
                "service": "fish-audio-legado-bridge",
                "ok": True,
                "tts_endpoint": "POST /tts",
                "model": MODEL,
                "reference_id": REFERENCE_ID,
                "api_key_configured": bool(API_KEY),
            })
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/tts":
            self._send_json(404, {"error": "not found, use POST /tts"})
            return
        if BRIDGE_TOKEN:
            auth = self.headers.get("Authorization") or ""
            if auth != f"Bearer {BRIDGE_TOKEN}":
                self._send_json(401, {"error": "需要正确的 BRIDGE_TOKEN"})
                return
        if not API_KEY:
            self._send_json(500, {"error": "服务器没有设置 FISH_AUDIO_API_KEY 环境变量"})
            return

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length > 0 else b""
        text = extract_text(body, self.headers.get("Content-Type") or "")
        if not text:
            self._send_json(400, {"error": "没有收到要朗读的文本"})
            return
        if len(text) > 5000:
            # Fish Audio 单次不宜太长，Legado 本来就是分段发的，
            # 超长直接截断，避免超时和扣费失控。
            text = text[:5000]

        payload = json.dumps({
            "text": text,
            "reference_id": REFERENCE_ID,
            "format": "mp3",
        }, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            FISH_API_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json",
                "model": MODEL,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                audio = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")[:500]
            self._send_json(502, {"error": f"Fish Audio 返回 {e.code}: {detail}"})
            return
        except Exception as e:  # 网络超时、DNS 等
            self._send_json(502, {"error": f"请求 Fish Audio 失败: {e}"})
            return

        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Fish Audio 中转服务启动：http://0.0.0.0:{port}/tts")
    print(f"音色 reference_id: {REFERENCE_ID}")
    print(f"模型: {MODEL}，API Key 已设置: {bool(API_KEY)}")
    print("按 Ctrl+C 停止")
    server.serve_forever()
