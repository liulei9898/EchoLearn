// EchoLearn 回声学堂 语音对话服务 —— Unity TCP 流式客户端（低延迟，边收边播，可驱口型）
//
// 用法：
//   1. 把本脚本挂到一个带 AudioSource 的 GameObject（没有会自动创建）。
//   2. 调 SpeakText("你好") 或 SpeakVoice(pcm16) 即可：回复文本、音频分片会边到边播。
//   3. OnReply / OnTranscript / OnSpeakEnd 回调在主线程触发。
//   4. 想用音频振幅驱动口型：在 OnAudioFilterRead 里已经把数据写入播放缓冲，
//      可另写脚本用 audioSource.GetOutputData() 或在 OnAudioFilterRead 内取 RMS 驱动 BlendShape。
//
// 协议（对应 server/protocol.py）：每帧 = [4 字节大端 meta 长度][UTF-8 JSON meta][payload]
//   请求（文本）：{"session_id":"..","mode":"text","text":"..","stream":true,"payload_len":0}
//   请求（语音）：{"session_id":"..","sample_rate":16000,"stream":true,"payload_len":N} + PCM16 payload
//   响应顺序：transcript -> reply -> audio*（PCM16 分片）-> end / error
//
// 编译要求：Unity 2019.4+（System.Net.Sockets / JsonUtility / OnAudioFilterRead 均为内置）

using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using UnityEngine;

public class EchoLearnTcpClient : MonoBehaviour
{
    [Header("服务端")]
    public string host = "127.0.0.1";
    public int port = 8001;
    public string sessionId = "unity-tcp";

    [Header("播放")]
    public float volume = 1f;

    [Header("回调（主线程）")]
    public Action<string> OnTranscript;
    public Action<string> OnReply;
    public Action<string> OnError;
    public Action OnSpeakEnd;
    // 语音关键词（驱动游戏动作）：参数为 (id, action)，action 缺省等于 id
    public Action<string, string> OnKeyword;
    readonly HashSet<string> _seenKeywords = new HashSet<string>();

    AudioSource _source;
    TcpClient _client;
    NetworkStream _stream;
    readonly object _ioLock = new object();
    volatile bool _busy;

    // 音频线程消费
    readonly ConcurrentQueue<float[]> _pcm = new ConcurrentQueue<float[]>();
    float[] _cur;
    int _curPos;
    int _outRate = 48000;

    // 主线程消费（元数据帧）
    readonly ConcurrentQueue<string> _metaIn = new ConcurrentQueue<string>();

    void Awake()
    {
        _outRate = AudioSettings.outputSampleRate;
        if (_outRate <= 0) _outRate = 48000;

        _source = GetComponent<AudioSource>();
        if (_source == null) _source = gameObject.AddComponent<AudioSource>();
        _source.loop = true;
        _source.playOnAwake = true;
        _source.spatialBlend = 0f;
        _source.volume = volume;
        // 静音底噪循环，保证 OnAudioFilterRead 一直被回调，我们往里塞 TTS 数据
        _source.clip = AudioClip.Create("silence", 4800, 1, 48000, false);
        _source.Play();
    }

    void OnDestroy()
    {
        Close();
    }

    // ---------------------------------------------------------------- 对外接口
    /// <summary>文本对话（流式）：回复文本与语音分片边到边播。</summary>
    public void SpeakText(string text)
    {
        if (string.IsNullOrEmpty(text))
        {
            Fail("文本为空");
            return;
        }
        string meta = "{\"session_id\":\"" + Escape(sessionId) + "\",\"mode\":\"text\",\"text\":\""
                      + Escape(text) + "\",\"stream\":true,\"payload_len\":0}";
        _seenKeywords.Clear();
        BeginStream(meta, null);
    }

    /// <summary>语音对话（流式）：pcm16 必须是 16k 单声道 PCM16 裸流。</summary>
    public void SpeakVoice(byte[] pcm16, int sampleRate = 16000)
    {
        if (pcm16 == null || pcm16.Length == 0)
        {
            Fail("音频为空");
            return;
        }
        string meta = "{\"session_id\":\"" + Escape(sessionId) + "\",\"sample_rate\":" + sampleRate
                      + ",\"stream\":true,\"payload_len\":" + pcm16.Length + "}";
        _seenKeywords.Clear();
        BeginStream(meta, pcm16);
    }

    /// <summary>重置服务端会话上下文。</summary>
    public void ResetSession()
    {
        string meta = "{\"cmd\":\"reset\",\"session_id\":\"" + Escape(sessionId) + "\"}";
        BeginStream(meta, null, true);
    }

    public bool IsBusy { get { return _busy; } }

    // ---------------------------------------------------------------- 收发
    void BeginStream(string metaJson, byte[] payload, bool expectFrame = false)
    {
        if (_busy)
        {
            Fail("上一个请求还没结束");
            return;
        }
        _busy = true;
        _cur = null;
        _curPos = 0;

        Thread t = new Thread(delegate ()
        {
            try
            {
                lock (_ioLock)
                {
                    EnsureConnected();
                    WriteFrame(metaJson, payload);
                    if (expectFrame) ReadMeta();   // reset 等命令的应答帧直接丢掉
                    else ReadLoop();
                }
            }
            catch (Exception e)
            {
                Close();
                _metaIn.Enqueue("{\"type\":\"local_error\",\"error\":\"" + Escape(e.Message) + "\"}");
            }
            finally
            {
                _busy = false;
            }
        });
        t.IsBackground = true;
        t.Start();
    }

    void EnsureConnected()
    {
        if (_client != null && _client.Connected && _stream != null) return;
        Close();
        _client = new TcpClient();
        _client.NoDelay = true;
        _client.Connect(host, port);
        _stream = _client.GetStream();
        _stream.ReadTimeout = 180000;
        _stream.WriteTimeout = 60000;
    }

    public void Close()
    {
        try
        {
            if (_stream != null) _stream.Close();
        }
        catch (Exception) { }
        try
        {
            if (_client != null) _client.Close();
        }
        catch (Exception) { }
        _stream = null;
        _client = null;
    }

    void WriteFrame(string metaJson, byte[] payload)
    {
        byte[] meta = Encoding.UTF8.GetBytes(metaJson);
        byte[] head = new byte[4];
        head[0] = (byte)(meta.Length >> 24);
        head[1] = (byte)(meta.Length >> 16);
        head[2] = (byte)(meta.Length >> 8);
        head[3] = (byte)meta.Length;
        _stream.Write(head, 0, 4);
        _stream.Write(meta, 0, meta.Length);
        if (payload != null && payload.Length > 0) _stream.Write(payload, 0, payload.Length);
        _stream.Flush();
    }

    void ReadLoop()
    {
        while (true)
        {
            string meta = ReadMeta();
            if (meta == null) return;

            int n = JsonField.Int(meta, "payload_len");
            byte[] body = n > 0 ? ReadExact(n) : new byte[0];
            string type = JsonField.Str(meta, "type");

            if (type == "audio")
            {
                int sr = JsonField.Int(meta, "sample_rate");
                if (sr <= 0) sr = 24000;
                EnqueuePcm(body, sr);
            }
            else
            {
                _metaIn.Enqueue(meta);
            }
            if (type == "end" || type == "error") return;
        }
    }

    string ReadMeta()
    {
        byte[] head = ReadExact(4);
        if (head == null) return null;
        int len = (head[0] << 24) | (head[1] << 16) | (head[2] << 8) | head[3];
        if (len <= 0 || len > 65536) throw new InvalidDataException("帧长度异常: " + len);
        byte[] meta = ReadExact(len);
        if (meta == null) return null;
        return Encoding.UTF8.GetString(meta);
    }

    byte[] ReadExact(int n)
    {
        byte[] buf = new byte[n];
        int off = 0;
        while (off < n)
        {
            int r = _stream.Read(buf, off, n - off);
            if (r <= 0) return null;    // 服务端断开
            off += r;
        }
        return buf;
    }

    // ---------------------------------------------------------------- 音频队列
    void EnqueuePcm(byte[] pcm16, int inRate)
    {
        if (pcm16 == null || pcm16.Length < 2) return;
        int frames = pcm16.Length / 2;
        float[] src = new float[frames];
        for (int i = 0; i < frames; i++)
        {
            short s = (short)(pcm16[i * 2] | (pcm16[i * 2 + 1] << 8));
            src[i] = s / 32768f;
        }
        if (inRate == _outRate)
        {
            _pcm.Enqueue(src);
            return;
        }
        // 线性插值重采样到声卡采样率，避免变速
        int outLen = (int)((long)frames * _outRate / inRate);
        if (outLen <= 0) return;
        float[] dst = new float[outLen];
        double step = (double)inRate / _outRate;
        for (int i = 0; i < outLen; i++)
        {
            double x = i * step;
            int i0 = (int)x;
            int i1 = i0 + 1 < frames ? i0 + 1 : frames - 1;
            float frac = (float)(x - i0);
            dst[i] = src[i0] + (src[i1] - src[i0]) * frac;
        }
        _pcm.Enqueue(dst);
    }

    // 音频线程：把队列里的 PCM 灌进播放缓冲；没数据就静音
    void OnAudioFilterRead(float[] data, int channels)
    {
        int frames = data.Length / channels;
        int i = 0;
        while (i < frames)
        {
            if (_cur == null || _curPos >= _cur.Length)
            {
                if (!_pcm.TryDequeue(out _cur))
                {
                    _cur = null;
                    break;
                }
                _curPos = 0;
            }
            float s = _cur[_curPos++];
            for (int c = 0; c < channels; c++) data[i * channels + c] = s;
            i++;
        }
        for (; i < frames; i++)
            for (int c = 0; c < channels; c++) data[i * channels + c] = 0f;
    }

    // ---------------------------------------------------------------- 主线程回调
    void Update()
    {
        string meta;
        while (_metaIn.TryDequeue(out meta))
        {
            // 关键词可能出现在 transcript / reply / end 多个帧里，这里按 id 去重
            foreach (KeyValuePair<string, string> kv in KeywordIds(meta))
            {
                if (_seenKeywords.Add(kv.Key) && OnKeyword != null) OnKeyword(kv.Key, kv.Value);
            }
            string type = JsonField.Str(meta, "type");
            if (type == "transcript")
            {
                if (OnTranscript != null) OnTranscript(JsonField.Str(meta, "transcript"));
            }
            else if (type == "reply")
            {
                if (OnReply != null) OnReply(JsonField.Str(meta, "reply"));
            }
            else if (type == "end")
            {
                if (OnSpeakEnd != null) OnSpeakEnd();
            }
            else if (type == "error" || type == "local_error")
            {
                Fail(JsonField.Str(meta, "error"));
            }
        }
    }

    void Fail(string msg)
    {
        if (OnError != null) OnError(msg); else Debug.LogError("[EchoLearn] " + msg);
    }

    // ---------------------------------------------------------------- 关键词解析
    // 服务端 meta 里的 keywords 形如：
    //   "keywords":[{"id":"light_on","action":"light_on","name":"开灯",...}]
    static readonly Regex KeywordRe = new Regex(
        "\"id\"\\s*:\\s*\"([^\"]*)\"\\s*,\\s*\"action\"\\s*:\\s*\"([^\"]*)\"", RegexOptions.Compiled);

    public static List<KeyValuePair<string, string>> KeywordIds(string meta)
    {
        var list = new List<KeyValuePair<string, string>>();
        if (string.IsNullOrEmpty(meta)) return list;
        int at = meta.IndexOf("\"keywords\"", StringComparison.Ordinal);
        if (at < 0) return list;
        int start = meta.IndexOf('[', at);
        int end = start < 0 ? -1 : meta.IndexOf(']', start);
        if (start < 0 || end < 0) return list;
        foreach (Match m in KeywordRe.Matches(meta.Substring(start, end - start + 1)))
        {
            string id = m.Groups[1].Value;
            string action = m.Groups[2].Value;
            list.Add(new KeyValuePair<string, string>(id, string.IsNullOrEmpty(action) ? id : action));
        }
        return list;
    }

    static string Escape(string s)
    {
        if (string.IsNullOrEmpty(s)) return "";
        return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", " ");
    }
}

/// <summary>
/// 极简 JSON 字段提取（只处理服务端返回的扁平结构，避免占用主线程做完整反序列化）。
/// </summary>
internal static class JsonField
{
    public static string Str(string json, string key)
    {
        int p = Find(json, key);
        if (p < 0) return "";
        p = json.IndexOf(':', p) + 1;
        p = SkipSpace(json, p);
        if (p < 0 || p >= json.Length) return "";
        if (json[p] != '"') return "";
        p++;
        StringBuilder sb = new StringBuilder();
        while (p < json.Length)
        {
            char c = json[p++];
            if (c == '\\' && p < json.Length)
            {
                char e = json[p++];
                if (e == 'n') sb.Append('\n');
                else if (e == 't') sb.Append('\t');
                else if (e == 'r') sb.Append('\r');
                else if (e == 'u')
                {
                    if (p + 4 <= json.Length)
                    {
                        sb.Append((char)Convert.ToInt32(json.Substring(p, 4), 16));
                        p += 4;
                    }
                }
                else sb.Append(e);
                continue;
            }
            if (c == '"') break;
            sb.Append(c);
        }
        return sb.ToString();
    }

    public static int Int(string json, string key)
    {
        int p = Find(json, key);
        if (p < 0) return 0;
        p = json.IndexOf(':', p) + 1;
        p = SkipSpace(json, p);
        int start = p;
        while (p < json.Length && (char.IsDigit(json[p]) || json[p] == '-')) p++;
        if (p <= start) return 0;
        int v;
        return int.TryParse(json.Substring(start, p - start), out v) ? v : 0;
    }

    static int Find(string json, string key)
    {
        // 必须匹配 “键名 + 冒号”，否则 {"type":"reply","reply":"..."} 里的值会先被命中
        string pattern = "\"" + key + "\"";
        int p = 0;
        while ((p = json.IndexOf(pattern, p, StringComparison.Ordinal)) >= 0)
        {
            int q = SkipSpace(json, p + pattern.Length);
            if (q < json.Length && json[q] == ':') return p;
            p = q;
        }
        return -1;
    }

    static int SkipSpace(string json, int p)
    {
        while (p < json.Length && char.IsWhiteSpace(json[p])) p++;
        return p;
    }
}