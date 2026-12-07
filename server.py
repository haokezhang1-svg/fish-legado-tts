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

# 多音色：URL 里用 voice= 指定音色，可以是完整 reference_id，也可以是下面的短名字。
#   ?text=...&voice=男主        用男主音色
#   ?text=...&voice=8ce34d...   直接用 reference_id
VOICE_ALIASES = {
    "旁白": "8ce34d386ff2497f805003aeb4104b9c",   # 极品少御 · 林梓曦（女）
    "林梓曦": "8ce34d386ff2497f805003aeb4104b9c",
    "男主": "b4bdf5dc66004241a21ff2df165bf442",   # 影视解说（男，中年，口语化）
    "男声": "b4bdf5dc66004241a21ff2df165bf442",
    "女主": "7f92f8afb8ec43bf81429cc1c9199cb1",   # AD学姐（女，年轻御姐）
    "女声": "7f92f8afb8ec43bf81429cc1c9199cb1",
    "女配": "5c353fdb312f4888836a9a5680099ef0",   # 女大学生（女，年轻）
    "御姐": "6ce7ea8ada884bf3889fa7c7fb206691",   # 御女茉莉（女）
}


def resolve_voice(value):
    """把 voice 参数解析成 reference_id；空或未知就用默认音色。"""
    if not value:
        return REFERENCE_ID
    value = str(value).strip()
    return VOICE_ALIASES.get(value, value)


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



def extract_text_from_path(path: str) -> str:
    """从 path 里取 Legado 可能拼在 URL 后的正文，例如 /tts,{"text":"..."}。"""
    if "," not in path:
        return ""
    # URL 里的中文会被百分号编码（%E8%BF%99...），不先解码，
    # Fish 会把 "%E8%BF%99" 当成字面字符逐个读出来，一段 9 个字的正文能读 20 秒。
    from urllib.parse import unquote
    tail = unquote(path.split(",", 1)[1])
    return extract_text(tail.encode("utf-8", errors="ignore"), "application/json")


import time
LAST_REQUESTS = []

def _record(method, path, headers, body=b""):
    try:
        LAST_REQUESTS.append({
            "time": time.strftime("%H:%M:%S", time.localtime()),
            "method": method,
            "path": path[:500],
            "content_type": headers.get("Content-Type") or "",
            "has_auth": bool(headers.get("Authorization")),
            "body": body[:300].decode("utf-8", errors="ignore"),
        })
        del LAST_REQUESTS[:-20]
    except Exception:
        pass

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
        if self.path == "/debug" or self.path.startswith("/debug?"):
            if BRIDGE_TOKEN:
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {BRIDGE_TOKEN}":
                    self._send_json(401, {"error": "需要正确的 BRIDGE_TOKEN"})
                    return
            self._send_json(200, {"requests": LAST_REQUESTS})
            return
        if self.path in ("/", "/health"):
            self._send_json(200, {
                "service": "fish-audio-legado-bridge",
                "ok": True,
                "tts_endpoint": "POST /tts",
                "model": MODEL,
                "reference_id": REFERENCE_ID,
                "api_key_configured": bool(API_KEY),
            })
        elif self.path == "/tts" or self.path.startswith("/tts?") or self.path.startswith("/tts,"):
            # Legado 音色页的试听按钮会用 GET 请求 /tts（不带正文）。
            # 没有文本就合成一句默认试听，别再返回 404。
            # 口令照样要校验，否则任何人都能用 GET 绕过口令花你的额度。
            if BRIDGE_TOKEN:
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {BRIDGE_TOKEN}":
                    self._send_json(401, {"error": "需要正确的 BRIDGE_TOKEN"})
                    return
            _record("GET", self.path, self.headers, b"")
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            text = (q.get("text") or q.get("speakText") or [""])[0]
            if not text:
                text = extract_text_from_path(self.path)
            if not text:
                # Legado 有的版本朗读时用 GET 发请求，正文放在 GET 的 body 里。
                # 之前 do_GET 根本不读 body，拿不到正文就只能 fallback 成试听句，
                # 所以朗读一直在重复“这是一个测试”。
                length = int(self.headers.get("Content-Length") or 0)
                if length > 0:
                    body = self.rfile.read(length)
                    text = extract_text(body, self.headers.get("Content-Type") or "")
            if not text:
                text = "这是一个测试"
            voice = (q.get("voice") or q.get("reference_id") or [""])[0]
            self._synthesize(text, resolve_voice(voice))
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        _peek_len = int(self.headers.get("Content-Length") or 0)
        _record("POST", self.path, self.headers, b"")
        if self.path == "/v1/audio/speech":
            # OpenAI 兼容接口：Legado“云引擎”走这个格式。
            # 请求：{"model": ..., "input": "...", "voice": ...}
            # 认证用 BRIDGE_TOKEN，model/voice 不校验，统一用环境变量里的音色。
            if BRIDGE_TOKEN:
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {BRIDGE_TOKEN}":
                    self._send_json(401, {"error": "需要正确的 BRIDGE_TOKEN"})
                    return
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length > 0 else b""
            try:
                data = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            except json.JSONDecodeError:
                data = {}
            text = str(data.get("input") or data.get("text") or "")
            if not text:
                self._send_json(400, {"error": "没有收到要朗读的文本"})
                return
            self._synthesize(text, resolve_voice(str(data.get("voice") or "")))
            return
        if self.path != "/tts" and not self.path.startswith("/tts?") and not self.path.startswith("/tts,"):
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
            text = extract_text_from_path(self.path)
        if not text:
            self._send_json(400, {"error": "没有收到要朗读的文本"})
            return
        if len(text) > 5000:
            text = text[:5000]
        voice = ""
        try:
            _d = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            if isinstance(_d, dict):
                voice = str(_d.get("voice") or _d.get("reference_id") or "")
        except json.JSONDecodeError:
            pass
        self._synthesize(text, resolve_voice(voice))
        return

    def _synthesize(self, text, reference_id=None):
        reference_id = reference_id or REFERENCE_ID
        try:
            LAST_REQUESTS.append({
                "time": time.strftime("%H:%M:%S", time.localtime()),
                "synthesized_text": text[:120],
                "text_len": len(text),
                "voice": reference_id,
            })
            del LAST_REQUESTS[:-20]
        except Exception:
            pass
        if not API_KEY:
            self._send_json(500, {"error": "服务器没有设置 FISH_AUDIO_API_KEY 环境变量"})
            return
        if len(text) > 5000:
            text = text[:5000]

        payload = json.dumps({
            "text": text,
            "reference_id": reference_id,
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
