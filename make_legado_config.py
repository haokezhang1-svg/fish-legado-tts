#!/usr/bin/env python3
"""
生成 Legado 阅读可导入的自定义朗读配置。

用法：
    python3 make_legado_config.py http://192.168.1.5:5000/tts

输出：
    legado-fish-audio.json   <- Legado 配置文件
    屏幕上还会打印一行 legado://import/httpTTS?src=... 的导入链接，
    在手机浏览器里打开它就能直接导入 Legado（需把 JSON 文件先放到
    一个能公开访问的地址，或用下面 README 里的手动填写方法）。

配置说明（按 Legado 在线朗读的格式）：
    name:        在 Legado 里显示的名字
    contentType: audio/mpeg
    header:      {"Content-Type": "application/json"}
                 注意：Fish Audio 的 API Key 不放在这里，
                 Key 只在中转服务器上，手机上看不到 Key。
    url:         <你的中转地址>,{"text":"{{speakText}}"}
                 Legado 会把 {{speakText}} 换成当前要读的那段文字，
                 以 JSON 形式 POST 给中转服务。
"""
import json
import os
import sys
import urllib.parse

DEFAULT_NAME = "Fish Audio · 林梓曦"


def main():
    if len(sys.argv) < 2:
        print("用法: python3 make_legado_config.py http://你的服务器地址:5000/tts")
        print("例如: python3 make_legado_config.py http://192.168.1.5:5000/tts")
        sys.exit(1)

    base_url = sys.argv[1].rstrip("/")
    if base_url.endswith("/tts"):
        tts_url = base_url
    else:
        tts_url = base_url + "/tts"

    name = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_NAME

    config = {
        "name": name,
        "contentType": "audio/mpeg",
        "id": 0,
        "loginCheckJs": "",
        "loginUi": "",
        "loginUrl": "",
        "header": json.dumps({"Content-Type": "application/json"}, ensure_ascii=False),
        # Legado 格式：URL,body模板，用逗号分隔
        "url": tts_url + ',{"text":"{{speakText}}"}',
    }

    token = os.environ.get("BRIDGE_TOKEN", "")
    if token:
        # 公网部署时，Legado 请求要带上 Token，否则中转服务会返回 401
        config["header"] = json.dumps(
            {"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            ensure_ascii=False,
        )

    out = "legado-fish-audio.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    print(f"已生成 {out}：")
    print(json.dumps(config, ensure_ascii=False, indent=2))
    print()
    print("导入方法（二选一）：")
    print("1. 手动填：在 Legado 里 我的 > 朗读引擎管理 > 添加 > 在线朗读，")
    print("   按上面 JSON 里的 name / header / url 逐项填写。")
    print("2. 链接导入：把这个 JSON 文件放到一个公开可访问的 URL 上，")
    print("   再用下面的链接在手机浏览器打开导入：")
    print(f"   legado://import/httpTTS?src={urllib.parse.quote(tts_url, safe='')}")
    print("   （注意：src 指向的应是 JSON 配置文件的地址，不是 /tts 地址，")
    print("   具体以 Legado 当前版本的操作为准，手动填最稳妥。）")


if __name__ == "__main__":
    main()
