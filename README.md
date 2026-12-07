# 用 Fish Audio 的音色在“阅读”（Legado）里听书

## 先说结论

Legado 不能直接调 Fish Audio，必须中间搭一个中转服务：

```
Legado 手机 App
  --POST /tts, {"text": "要读的文字"}-->
中转服务（server.py，你自己电脑/服务器上跑）
  --POST https://api.fish.audio/v1/tts，带 API Key-->
Fish Audio
  --MP3 音频-->
Legado 播放
```

这个文件夹里的 `server.py` 就是这个中转服务，`make_legado_config.py` 用来生成 Legado 的导入配置。

## 准备工作

1. **Fish Audio API Key**
   去 https://fish.audio ，登录后到 API Keys 页面申请一个 Key。
   注意：这个 Key 是你自己的，和 Muse 用的 Key 不是同一个，也不要把 Muse 的 Key 告诉别人。

2. **音色 ID**
   默认用的是你现在用的音色：极品少御 · 林梓曦
   `8ce34d386ff2497f805003aeb4104b9c`
   想换别的音色，改环境变量 `FISH_AUDIO_REFERENCE_ID` 就行，音色 ID 在 Fish Audio 官网的音色页面能看到。

3. **一台能一直开着的电脑或服务器**
   最简单的就是你那台 Windows 电脑。手机和电脑要在同一个 WiFi 下。

## 第一步：在电脑上跑中转服务

安装 Python 3.8 以上即可，不用装任何依赖包，直接启动：

```cmd
set FISH_AUDIO_API_KEY=你的Fish Audio Key
set FISH_AUDIO_REFERENCE_ID=8ce34d386ff2497f805003aeb4104b9c
set FISH_AUDIO_MODEL=s3-pro-free
python server.py
```

看到 `Fish Audio 中转服务启动：http://0.0.0.0:5000/tts` 就是跑起来了。

查一下这台电脑的局域网 IP：cmd 里输入 `ipconfig`，看 IPv4 地址，比如 `192.168.1.5`。
那中转地址就是：`http://192.168.1.5:5000/tts`

先在电脑浏览器打开 `http://192.168.1.5:5000/health`，看到 `{"ok": true}` 说明服务正常。

## 第二步：生成 Legado 配置

```bash
python make_legado_config.py http://192.168.1.5:5000/tts
```

会生成 `legado-fish-audio.json`，内容大概是：

```json
{
  "name": "Fish Audio · 林梓曦",
  "contentType": "audio/mpeg",
  "header": "{\"Content-Type\": \"application/json\"}",
  "url": "http://192.168.1.5:5000/tts,{\"text\":\"{{speakText}}\"}"
}
```

## 第三步：在 Legado 里导入

最稳的是手动填：

Legado App 里：**我的 > 朗读引擎管理 > 右上角 + > 在线朗读**，按上面 JSON 逐项填：

- 名称：`Fish Audio · 林梓曦`
- URL：`http://192.168.1.5:5000/tts,{"text":"{{speakText}}"}`
- 请求头：`{"Content-Type": "application/json"}`
- 音频格式 / contentType：`audio/mpeg`

填完保存，回到书架打开一本书，点朗读，朗读引擎选这个新加的就行。

## 想在外面（不在家）也能用

局域网地址出了家就连不上。想随时用，把 `server.py` 部署到一个公网平台，比如 Railway / Render / Vercel，环境变量在平台后台设置，拿到公网地址（例如 `https://xxx.up.railway.app/tts`）后，重新生成一次 Legado 配置，把地址换成公网地址。

## 费用和速度提醒（重要）

- **费用**：现在默认用 `s3-pro-free`，免费档。Fish Audio 官方说免费到 2026 年 12 月 31 日，之后如果还用免费档可能会收费或停用。付费档 `s3-pro` 是每百万 UTF-8 字节 15 美元，中文一个字占 3 个字节，一章 1 万字大约 3 万字节，约 0.45 美元，一本 100 万字的小说全听下来要几十美元。听之前先想好，别无脑全本挂着听。
- **速度**：Fish Audio 合成一段要 1 到 3 秒，比微软 Edge 的朗读慢一点，听书时段与段之间可能会有轻微停顿，这是正常的。
- **Key 安全**：API Key 只放在服务器环境变量里，千万别写进 Legado 配置、别发到群里、别写进代码上传到网上。Key 泄露了别人能拿你的额度一直合成，账单是你付。

## 出问题先查这三处

1. 手机和电脑不在同一个 WiFi / 电脑 IP 变了 → 重新查 `ipconfig`，重新生成配置。
2. 服务没启动 / 电脑防火墙拦了 5000 端口 → 先在电脑上打开 `/health` 能不能看到 ok。
3. Fish Audio 返回 401 / 403 → API Key 错了或过期了，重新申请一个换上。
4. 返回 429 → 请求太快被限流了，等一会儿再听。
