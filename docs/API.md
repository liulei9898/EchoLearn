# EchoLearn 接口调用文档

离线语音数字人服务：**语音识别（STT）→ 大模型对话 → 语音合成（TTS）**，同时提供**纯文本转语音导出**。
同一套能力开放三种接入方式：HTTP、TCP、UDP；多轮对话按 `session_id` 隔离上下文。

- 默认端口：HTTP `8000`、TCP `8001`、UDP `8002`
- 音频格式：输入 16kHz 单声道 PCM16（或 WAV 文件）；输出 24kHz 单声道 PCM16 / WAV
- 文本编码：全部 UTF-8
- 人声：零样本克隆，可用清单见「5. 人声列表」，所有合成接口都支持 `voice` 参数

---

## 1. 通用约定

### 1.1 人声参数 `voice`

| 取值 | 说明 |
|---|---|
| 不传 / 空串 | 用服务端默认人声（服务端界面「默认人声」下拉决定） |
| `kid_safety` | 童趣女声（默认） |
| `female_default` / `female_young` / `female_young_soft` | 自然女声 / 清亮女声 / 温柔女声 |
| `male_calm` / `male_young` | 温和男声 / 低沉男声 |

> 人声清单在服务端 `assets/voices/voices.yaml`：放一段 5~20 秒参考音频（wav）+ 对应文字即可新增，重启服务生效。

### 1.2 流式帧格式（HTTP `?stream=1` 与 TCP 共用）

```
[4 字节大端 meta 长度][UTF-8 JSON meta][payload]
```

`meta.payload_len` 指明紧随其后的 payload 字节数（无 payload 时省略或为 0）。

| `type` | payload | 说明 |
|---|---|---|
| `transcript` | 无 | 识别出的文字（纯文本对话时就是入参文本） |
| `reply` | 无 | 整段回复文字 + `sample_rate` + `timings` |
| `sentence` | 无 | **逐句文字**：`text` / `index`（从 0 开始）/ `total`，紧跟该句的 `audio`，可边播边上屏 |
| `audio` | PCM16 | 音频分片，`seq` 递增，`sample_rate` |
| `end` | 无 | 结束，含 `timings` / `audio_chunks` / `reply` |
| `error` | 无 | `error` 字段为错误信息 |

正常顺序：`transcript → reply → (sentence → audio)* → end`。

### 1.3 错误返回

HTTP 统一返回 `{"status":"error","error":"错误描述"}`，配合 HTTP 状态码（400 参数错误 / 500 服务端异常）。
TCP/UDP 错误帧为 `{"type":"error","status":"error","error":"..."}`。

### 1.4 切换模型（对话模型 / 语音模型）

**对话大模型**是 GGUF 格式，放在服务端 `models/` 目录即可离线运行；推荐清单见 `assets/models.yaml`。
**语音模型**指 TTS 引擎：`cosyvoice2`（自然女声）或 `piper`（轻量）。

四种切换方式（效果等价）：

- 服务端界面：窗口 →「对话模型」下拉 →「模型管理」下载并选用；「语音模型」下拉可直接切 CosyVoice2 / Piper，服务运行中即时热切换，未启动时记录到 `settings.json`。
- 命令行：`python -m server.main --model qwen2.5-3b-instruct-q4km`（清单 id）或 `--model-path D:/models/xxx.gguf`（任意 GGUF）。
- HTTP：`GET /api/v1/models` 查看可选项，`POST /api/v1/models/llm` / `POST /api/v1/models/tts` 切换（见 2.11）。
- 客户端：连接成功后「对话模型」「语音模型」下拉直接切换，便于对比测试。

选择结果记录在 `settings.json`（`llm_model_id` / `llm_model_path` / `tts_engine`），服务端界面下次启动沿用。
运行期切换会重新载入模型（对话模型约几秒，CosyVoice2 约 10 秒），期间请求会排队等待；`/health` 的 `llm.model` / `tts.engine` 会显示当前实际生效的模型。

### 1.5 语音指令关键词（驱动 Unity / 游戏）

服务端在识别文本（以及可选的模型回复）里做关键词匹配，命中结果随对话一起返回，
Unity 拿到 `keywords` 就能触发开灯、跳舞、放音乐等动作。词表在 `assets/keywords.yaml`
（`id` / `action` / `name` / `aliases`，可中英混写，忽略大小写与空格），改完重启服务生效；
`/health` 里的 `info.keywords` 会显示开关与词条数量。

返回结构（数组，按配置顺序，用户说的排在回复前）：

| 字段 | 说明 |
|---|---|
| `id` | 关键词唯一标识 |
| `action` | 动作名（缺省等于 `id`），Unity 侧映射动画/事件 |
| `name` | 中文显示名（客户端提示用） |
| `word` | 实际命中的词 |
| `source` | `user`=用户说的；`reply`=模型回复里出现的 |
| `start` / `end` | 在归一化文本中的位置（全半角、大小写、空格已归一） |

出现位置：

- 一次性 JSON：顶层 `keywords`；`binary=1` 时放在响应头 `X-Keywords`（JSON 字符串）。
- 流式帧：`transcript` 帧带用户侧命中，`reply` 帧带回复侧命中，`end` 帧带全部（已去重）。
- TCP / UDP 同理（UDP 在 META 帧里）。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"u1","text":"帮我把灯打开，然后跳一下","tts":false}'
```

```json
{"status": "ok", "reply": "好的，灯已经打开啦……",
 "keywords": [
   {"id": "light_on", "action": "light_on", "name": "开灯", "word": "把灯打开",
    "source": "user", "start": 3, "end": 7},
   {"id": "jump", "action": "jump", "name": "跳一下", "word": "跳一下",
    "source": "user", "start": 8, "end": 11}
 ]}
```

Unity 用法（`unity/EchoLearnTcpClient.cs` 已内置解析）：

```csharp
client.OnKeyword += (id, action) => {
    switch (action) {
        case "light_on":  lamp.SetActive(true);  break;
        case "jump":      animator.SetTrigger("Jump"); break;
        case "dance":     animator.SetTrigger("Dance"); break;
    }
};
```

### 1.6 敏感词过滤（输入 + 输出双向）

配置在 `assets/sensitive_words.yaml`：

| 字段 | 说明 |
|---|---|
| `enabled` | 总开关 |
| `mode` | `mask`=命中词替换为 `replacement`（默认 `*`）后继续对话；`refuse`=用户输入命中直接返回 `refuse_reply`，**不调用大模型** |
| `scan` | `user`=识别文本/打字，`reply`=模型回复（默认两者都过滤） |
| `refuse_reply` | refuse 模式下的固定回复（也会合成语音） |
| `words` | 敏感词表，中英均可；匹配忽略大小写、空格与标点（“傻 逼”“f.u.c.k”也能命中） |

返回 `moderation` 字段：

```json
{"input": ["傻逼"], "output": []}
```

- 一次性 JSON：顶层 `moderation`；`chat/text` 的 `transcript` 是**过滤后**的文本（mask 模式可见 `*`）
- 流式：`reply`、`end` 帧带 `moderation`；TCP / UDP 同理（UDP 在 META 帧）
- `/health` 的 `info.moderation` 显示 `enabled / mode / count / scan`

```bash
# mask 模式：脏话变 *，模型正常回答；moderation.input 记录命中原词
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"m1","text":"你个傻逼，走开","tts":false}'
```

```json
{"status": "ok", "transcript": "你个*，走开", "reply": "哎呀，别这样哦，我们一起好好说话～",
 "moderation": {"input": ["傻逼"], "output": []}, "timings": {"llm": 0.62, "total": 0.62}}
```

> 词表只带少量示例词，正式上线请按当地合规要求扩充（色情、暴力、政治敏感等），
> 英文词为子串匹配（`porn` 会命中 `pornography`）。

---

## 2. HTTP 接口

### 2.1 健康检查

```bash
curl http://127.0.0.1:8000/health
```

```json
{"status": "ok", "llm": {...}, "stt": {...}, "tts": {...}, "voices": [...], "sessions": 0}
```

### 2.2 服务信息

```bash
curl http://127.0.0.1:8000/api/v1/info
```

返回 `{"status":"ok","info":{llm,stt,tts,voices,sessions}}`。

### 2.3 语音对话

```
POST /api/v1/chat?session_id=u1&sample_rate=16000[&stream=1][&binary=1][&voice=male_calm]
Content-Type: application/octet-stream     # 或 multipart/form-data 的 audio 字段
```

请求体：16kHz 单声道 PCM16 裸流，或完整 WAV 文件。

```bash
# 一次性返回 JSON（含 base64 WAV）
curl -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo" \
     -H "Content-Type: application/octet-stream" \
     --data-binary "@question.wav"

# 直接返回 WAV 音频（识别文本、回复文本放在响应头 X-Transcript-B64 / X-Reply-B64）
curl -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&binary=1" \
     --data-binary "@question.wav" -o answer.wav

# 流式帧（边收边播）
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

JSON 响应：

```json
{
  "status": "ok",
  "session_id": "demo",
  "reply": "同学们好呀，我是小千……",
  "timings": {"stt": 0.31, "llm": 1.02, "tts": 2.4, "total": 3.8},
  "audio": {"format": "wav", "sample_rate": 24000, "data_b64": "UklGR..."}
}
```

### 2.4 文本对话

```
POST /api/v1/chat/text[?stream=1][&voice=male_calm]
Content-Type: application/json
```

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/chat/text?stream=1" \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"你好，介绍一下你自己","tts":true,"voice":"female_young"}'
```

- `tts=false` 时只返回文字（`audio` 字段缺省）
- `?stream=1` 返回 1.2 节的流式帧
- `voice` 可写在 JSON 里，也可写在查询串

### 2.5 文本转语音导出（不进大模型）

```
POST /api/v1/tts[?stream=1][&binary=1][&voice=male_calm]
Content-Type: application/json | text/plain
```

请求体：`{"text":"要合成的文字","voice":"kid_safety"}`，或纯文本，或用 `?text=` 查询串。

```bash
# 直接下载 WAV 文件
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"同学们，过马路一定要走斑马线。","voice":"male_calm"}' -o tts.wav

# 返回 JSON（含 base64 音频与耗时）
curl -X POST "http://127.0.0.1:8000/api/v1/tts" \
     -H "Content-Type: application/json" \
     -d '{"text":"同学们好","voice":"kid_safety"}'

# 流式帧：audio* → end
curl -N -X POST "http://127.0.0.1:8000/api/v1/tts?stream=1" \
     -H "Content-Type: text/plain" --data-binary "同学们好" -o frames.bin
```

`?binary=1` 响应头：`X-Audio-Sample-Rate`、`X-Timings`、`Content-Disposition: attachment; filename="tts.wav"`。

### 2.6 流式文本（SSE，仅文字）

```bash
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat/stream" \
     -H "Content-Type: application/json" -d '{"text":"你好"}'
```

返回 `text/event-stream`：`data: {"delta":"..."}`，最后一帧 `data: {"done":true}`。

### 2.7 重置会话

```bash
curl -X POST http://127.0.0.1:8000/api/v1/session/demo/reset
```

### 2.8 人声列表

```bash
curl http://127.0.0.1:8000/api/v1/voices
```

```json
{"status": "ok", "default": "kid_safety",
 "voices": [{"id": "kid_safety", "name": "童趣女声（默认）", "default": true}]}
```

### 2.9 Unity / C# 示例

```csharp
using UnityEngine;
using UnityEngine.Networking;
using System.Collections;

IEnumerator Speak(string text) {
    var json = JsonUtility.ToJson(new TtsReq { text = text, voice = "male_calm" });
    using (var req = new UnityWebRequest("http://127.0.0.1:8000/api/v1/tts?binary=1", "POST")) {
        req.uploadHandler = new UploadHandlerRaw(System.Text.Encoding.UTF8.GetBytes(json));
        req.downloadHandler = new DownloadHandlerBuffer();
        req.SetRequestHeader("Content-Type", "application/json");
        yield return req.SendWebRequest();
        if (req.result == UnityWebRequest.Result.Success) {
            System.IO.File.WriteAllBytes("tts.wav", req.downloadHandler.data);  // 也可交给 AudioClip 播放
        }
    }
}
[System.Serializable] class TtsReq { public string text; public string voice; }
```

完整的音频对话（流式帧解析）见仓库 `unity/EchoLearnHttpClient.cs`。

### 2.10 JavaScript（浏览器 / Node）

```js
const res = await fetch("http://127.0.0.1:8000/api/v1/tts?binary=1", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text: "同学们好", voice: "kid_safety" }),
});
const blob = await res.blob();
new Audio(URL.createObjectURL(blob)).play();
```

### 2.11 模型清单与切换

```bash
# 清单：llm = 对话模型（GGUF），tts = 语音模型（CosyVoice2 / Piper）
curl http://127.0.0.1:8000/api/v1/models
```

```json
{"status": "ok",
 "llm": [{"id": "qwen3-4b-instruct-q4km", "name": "Qwen3-4B-Instruct-2507 · Q4_K_M",
          "path": "…/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf", "params": "4B",
          "quant": "Q4_K_M", "size_gb": 2.33, "ready": true, "active": true}],
 "tts": [{"id": "cosyvoice2", "name": "CosyVoice2-0.5B", "ready": true, "active": true},
         {"id": "piper", "name": "Piper", "ready": true, "active": false}]}
```

```bash
# 切换对话大模型（传清单 id，或 {"path":"D:/models/xxx.gguf"}）
curl -X POST http://127.0.0.1:8000/api/v1/models/llm \
     -H "Content-Type: application/json" -d '{"id":"qwen2.5-3b-instruct-q4km"}'

# 切换语音模型（cosyvoice2 = 自然女声，piper = 轻量）
curl -X POST http://127.0.0.1:8000/api/v1/models/tts \
     -H "Content-Type: application/json" -d '{"id":"piper"}'
```

- 成功返回 `{"status":"ok","info":{...}}`，`info` 与 `/health` 中对应段一致。
- 切换是**运行期重载**：对话模型约几秒、CosyVoice2 约 10 秒，期间其他请求排队；失败会回滚到原模型并返回 400/500。
- 语音模型切换后，`/api/v1/voices` 的人声清单会随引擎变化（Piper 只有 1 个内置音色）。
- 切换结果同时写入 `settings.json`，服务端界面下次启动沿用。

---

## 3. TCP 协议

### 3.1 帧格式

```
[4 字节大端 meta 长度][UTF-8 JSON meta][payload]
```

`meta.payload_len` 指明 payload 长度。**一个连接可连续发多次请求，按顺序返回。**

| 请求字段 | 说明 |
|---|---|
| `cmd` | `ping` 心跳 / `voices` 人声列表 / `tts` 文本转语音 / `models` 模型清单 / `apply_model` 切换模型；不填=对话 |
| `session_id` | 会话 id，缺省用对端地址 |
| `mode` | `text` 文本对话；不填=语音对话（payload 为 PCM16） |
| `text` | 文本内容（`mode=text` 或 `cmd=tts`） |
| `sample_rate` | 音频采样率，默认 16000 |
| `stream` | `true` 返回流式帧；缺省返回单帧 |
| `voice` | 人声 id，缺省用服务端默认 |

### 3.2 请求示例

```json
{"cmd":"ping"}
{"cmd":"voices"}
{"session_id":"u1","mode":"text","text":"你好","stream":true,"voice":"female_young"}
{"session_id":"u1","sample_rate":16000,"stream":true}
{"cmd":"tts","text":"同学们好","voice":"male_calm"}
{"cmd":"tts","text":"同学们好","stream":true}
{"cmd":"models"}
{"cmd":"apply_model","kind":"llm","id":"qwen2.5-3b-instruct-q4km"}
{"cmd":"apply_model","kind":"tts","id":"piper"}
```

- `ping` → `{"status":"ok","cmd":"pong","info":{...}}`
- `voices` → `{"status":"ok","cmd":"voices","default":"kid_safety","voices":[...]}`
- `models` → `{"status":"ok","cmd":"models","llm":[...],"tts":[...]}`（字段同 2.11）
- `apply_model` → `{"status":"ok","cmd":"apply_model","kind":"llm","info":{...}}`；失败返回 `{"status":"error","error":"..."}`（模型重载需数秒，客户端超时应放宽到 180 秒）
- `cmd=tts` 非流式 → 单帧 `{"status":"ok","cmd":"tts","audio_format":"wav","audio_sample_rate":24000,"audio_bytes":N,"timings":{...}}`，payload 为 WAV 字节
- 对话/流式 TTS → 1.2 节帧序列

### 3.3 Python 示例

```python
import socket, json, struct

sock = socket.create_connection(("127.0.0.1", 8001))

def send(meta, payload=b""):
    meta = dict(meta, payload_len=len(payload))
    raw = json.dumps(meta, ensure_ascii=False).encode()
    sock.sendall(struct.pack(">I", len(raw)) + raw + payload)

def recv():
    n = struct.unpack(">I", read_exact(4))[0]
    meta = json.loads(read_exact(n))
    return meta, read_exact(meta.pop("payload_len", 0))

def read_exact(n):
    buf = b""
    while len(buf) < n:
        buf += sock.recv(n - len(buf))
    return buf

# 文本转语音导出：一次拿整段 WAV
send({"cmd": "tts", "text": "同学们，过马路要走斑马线。", "voice": "male_calm"})
meta, wav = recv()
open("tts.wav", "wb").write(wav)

# 文本对话（流式，逐句上屏）
send({"session_id": "u1", "mode": "text", "text": "你好", "stream": True})
while True:
    meta, pcm = recv()
    t = meta.get("type")
    if t == "sentence":
        print("字幕:", meta["text"])
    elif t == "audio":
        pass        # pcm 可直接喂给播放器
    elif t in ("end", "error"):
        break
```

> 也可以直接用仓库里的客户端封装：`client/transports.py` 的 `TcpTransport`（已处理分帧、粘包、流式聚合）。

### 3.4 C# / Unity

见 `unity/EchoLearnTcpClient.cs`（异步流式解析 `sentence` / `audio` / `end` 帧）。

---

## 4. UDP 协议

### 4.1 包格式

```
magic(4B "QVC1") + type(1B) + txid(2B 大端) + 业务字段
```

同一请求的所有响应包使用相同 `txid`，客户端按 `txid` 过滤。

| type | 方向 | 业务字段 |
|---|---|---|
| 1 `START` | 请求 | JSON meta（`session_id` / `sample_rate` / `stream` / `voice`） |
| 2 `CHUNK` | 请求 | `seq(2B BE)` + 音频分片 |
| 3 `END` | 请求 | 无（表示音频发送完毕） |
| 4 `META` | 响应 | `meta_len(2B BE)` + JSON（`type`: transcript/reply/sentence/end） |
| 5 `AUDIO` | 响应 | `seq(2B BE)` + ≤1100B PCM16 分片 |
| 6 `END` | 响应 | 无（结束标记） |
| 7 `ERROR` | 响应 | JSON 错误信息 |
| 8 `TEXT` | 请求 | `text_len(2B BE)` + UTF-8 文本 [+ `voice_len(2B)` + 人声 id] |
| 9 `TTS` | 请求 | 同 8，纯文本转语音导出 |
| 10 `VOICES` | 请求 | 无（查询人声列表） |
| 11 `MODELS` | 请求 | 无（查询模型清单：对话模型 + 语音模型） |
| 12 `APPLY` | 请求 | `kind_len(2B BE)` + `kind`（`llm` / `tts`）+ `value_len(2B BE)` + 值 |

- 语音对话：`START`（带 meta）→ 若干 `CHUNK`（每片 ≤1100B）→ `END`
- 文本对话 / TTS：单包 8 / 9 即可
- 响应：`META`（reply/sentence）→ 多个 `AUDIO` → `END`
- UDP 不保证顺序与到达，脚本调用建议直接用 `UdpTransport`（已实现分片、按序拼接、超时重发）

### 4.2 Python 示例

```python
import socket, struct, json

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.settimeout(5)

def pack(ptype, txid, body=b"", seq=0):
    head = b"QVC1" + struct.pack(">BH", ptype, txid)
    return head + (struct.pack(">H", seq) + body if ptype == 2 else body)

# 文本转语音导出（type=9）
text = "同学们，过马路要走斑马线。".encode()
voice = b"male_calm"
body = struct.pack(">H", len(text)) + text + struct.pack(">H", len(voice)) + voice
sock.sendto(pack(9, 1, body), ("127.0.0.1", 8002))

wav = b""
while True:
    data, _ = sock.recvfrom(65535)
    ptype = data[4]
    if ptype == 4:                       # META
        n = struct.unpack(">H", data[7:9])[0]
        print(json.loads(data[9:9 + n]))
    elif ptype == 5:                     # AUDIO 分片
        wav += data[9:]
    elif ptype == 6:                     # END
        break
open("tts.wav", "wb").write(wav)
```

---

## 5. 常见问题

| 现象 | 排查 |
|---|---|
| 连接失败 / 无响应 | 服务端是否启动；监听地址是否为 `0.0.0.0`（跨机器）；防火墙是否放行 8000-8002 |
| 首次请求很慢 | 模型预热与首句合成，正常 1.5~3 秒出声 |
| 声音断断续续 | 网络抖动导致分片到达不匀，客户端应先预缓冲约 0.8 秒再播放 |
| 音色不对 / 报错 | `voice` 必须是 `/api/v1/voices` 返回的 `id`，不传则用服务端默认 |

多语言界面：客户端与服务端均支持简体中文、繁體中文、English、日本語、한국어、Español、Français、Deutsch，可在界面右上角/「服务设置」里切换。