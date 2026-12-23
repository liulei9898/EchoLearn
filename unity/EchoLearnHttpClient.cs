// EchoLearn 回声学堂 语音对话服务 —— Unity HTTP 客户端（非流式，最简接入）
//
// 用法：
//   1. 把本脚本挂到场景里任意 GameObject，Inspector 里填服务端 IP / 端口（默认 8000）。
//   2. audioSource 留空会自动创建（同一物体上）。
//   3. 调用 StartRecording() 开始录音，StopAndSend() 结束并上传，服务端返回
//      “识别文本 + 回复文本 + WAV 音频”，脚本自动播放。
//   4. 纯文本可以调 SendText("你好")。
//
// 服务端接口（对应 server/http_server.py）：
//   POST /api/v1/chat?session_id=xx&sample_rate=16000   请求体=16k 单声道 PCM16 裸流或 WAV
//   POST /api/v1/chat/text                                JSON: {"session_id":..,"text":..}
//   两者都返回 JSON：{status, transcript, reply, audio:{format:"wav", sample_rate, data_b64}}
//
// 编译要求：Unity 2019.4+（UnityWebRequest / Microphone / JsonUtility 均为内置）

using System;
using System.Collections;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

public class EchoLearnHttpClient : MonoBehaviour
{
    [Header("服务端")]
    public string host = "127.0.0.1";
    public int port = 8000;
    public string sessionId = "unity-http";

    [Header("音频")]
    public AudioSource audioSource;
    public bool enableTts = true;          // false 时只要文本，不合成语音

    [Header("麦克风")]
    public int sampleRate = 16000;         // 服务端推荐 16k 单声道
    public int maxRecordSeconds = 15;

    [Header("回调（可选）")]
    public Action<string> OnTranscript;    // 识别结果
    public Action<string> OnReply;         // 回复文本
    public Action<string> OnError;
    public Action<string, string> OnKeyword;  // 语音关键词 (id, action)，驱动游戏动作

    string BaseUrl { get { return "http://" + host + ":" + port; } }

    AudioClip _micClip;
    string _micDevice;
    bool _busy;

    void Awake()
    {
        if (audioSource == null) audioSource = gameObject.GetComponent<AudioSource>();
        if (audioSource == null) audioSource = gameObject.AddComponent<AudioSource>();
        audioSource.playOnAwake = false;
        audioSource.spatialBlend = 0f;     // 2D 声音
    }

    // ---------------------------------------------------------------- 麦克风
    public void StartRecording()
    {
        StopPlayback();
        StartCoroutine(RecordRoutine());
    }

    IEnumerator RecordRoutine()
    {
#if UNITY_ANDROID && !UNITY_EDITOR
        if (!Application.HasUserAuthorization(UserAuthorization.Microphone))
            yield return Application.RequestUserAuthorization(UserAuthorization.Microphone);
#endif
        if (Microphone.devices.Length == 0)
        {
            Fail("没有可用的麦克风设备");
            yield break;
        }
        _micDevice = Microphone.devices[0];
        _micClip = Microphone.Start(_micDevice, false, maxRecordSeconds, sampleRate);
        // 等麦克风真正开始采集，否则开头会丢样本
        float wait = 0f;
        while (wait < 1f && Microphone.GetPosition(_micDevice) <= 0)
        {
            wait += Time.unscaledDeltaTime;
            yield return null;
        }
    }

    /// <summary>结束录音并直接把语音发给服务端（内部自动播放回复）。</summary>
    public void StopAndSend()
    {
        byte[] pcm = StopRecording();
        if (pcm == null || pcm.Length < sampleRate / 4)   // 少于 0.25 秒忽略
        {
            Fail("录音太短");
            return;
        }
        StartCoroutine(AskAudio(pcm));
    }

    /// <summary>结束录音，返回 16k 单声道 PCM16（不想立刻发送时可自己处理）。</summary>
    public byte[] StopRecording()
    {
        if (_micClip == null) return null;
        int pos = Microphone.GetPosition(_micDevice);
        Microphone.End(_micDevice);

        int channels = _micClip.channels;
        int frames = Mathf.Clamp(pos, 0, _micClip.samples);
        if (frames <= 0) return null;

        float[] data = new float[frames * channels];
        _micClip.GetData(data, 0);

        byte[] pcm = new byte[frames * 2];   // 立体声降为单声道
        for (int i = 0; i < frames; i++)
        {
            float v = 0f;
            for (int c = 0; c < channels; c++) v += data[i * channels + c];
            v /= channels;
            short s = (short)Mathf.Clamp(v * 32767f, -32768f, 32767f);
            pcm[i * 2] = (byte)(s & 0xFF);
            pcm[i * 2 + 1] = (byte)((s >> 8) & 0xFF);
        }
        _micClip = null;
        return pcm;
    }

    // ---------------------------------------------------------------- HTTP
    public void SendText(string text)
    {
        if (string.IsNullOrEmpty(text)) return;
        StartCoroutine(AskText(text));
    }

    IEnumerator AskAudio(byte[] pcm16)
    {
        _busy = true;
        string url = BaseUrl + "/api/v1/chat?session_id=" + UnityWebRequest.EscapeURL(sessionId)
                     + "&sample_rate=" + sampleRate;
        using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
        {
            req.uploadHandler = new UploadHandlerRaw(pcm16);
            req.downloadHandler = new DownloadHandlerBuffer();
            req.SetRequestHeader("Content-Type", "application/octet-stream");
            req.timeout = 120;
            yield return req.SendWebRequest();
            HandleResponse(req, true);
        }
        _busy = false;
    }

    IEnumerator AskText(string text)
    {
        _busy = true;
        string url = BaseUrl + "/api/v1/chat/text";
        string body = "{\"session_id\":\"" + Escape(sessionId) + "\",\"text\":\"" + Escape(text)
                      + "\",\"tts\":" + (enableTts ? "true" : "false") + "}";
        byte[] raw = Encoding.UTF8.GetBytes(body);
        using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
        {
            req.uploadHandler = new UploadHandlerRaw(raw);
            req.downloadHandler = new DownloadHandlerBuffer();
            req.SetRequestHeader("Content-Type", "application/json");
            req.timeout = 120;
            yield return req.SendWebRequest();
            HandleResponse(req, false);
        }
        _busy = false;
    }

    void HandleResponse(UnityWebRequest req, bool hasTranscript)
    {
        if (req.responseCode < 200 || req.responseCode >= 300 || !string.IsNullOrEmpty(req.error))
        {
            Fail("请求失败: " + req.responseCode + " " + req.error);
            return;
        }
        ChatResponse resp = JsonUtility.FromJson<ChatResponse>(req.downloadHandler.text);
        if (resp == null)
        {
            Fail("响应解析失败");
            return;
        }
        if (!string.IsNullOrEmpty(resp.error))
        {
            Fail(resp.error);
            return;
        }
        if (hasTranscript && OnTranscript != null) OnTranscript(resp.transcript);
        if (OnReply != null) OnReply(resp.reply);
        if (resp.keywords != null && OnKeyword != null)
        {
            foreach (Keyword kw in resp.keywords)
            {
                if (kw == null || string.IsNullOrEmpty(kw.id)) continue;
                OnKeyword(kw.id, string.IsNullOrEmpty(kw.action) ? kw.id : kw.action);
            }
        }

        if (enableTts && resp.audio != null && !string.IsNullOrEmpty(resp.audio.data_b64))
        {
            PlayWav(Convert.FromBase64String(resp.audio.data_b64));
        }
    }

    // ---------------------------------------------------------------- 播放
    public void PlayWav(byte[] wav)
    {
        AudioClip clip = WavToClip("reply", wav);
        if (clip == null)
        {
            Fail("WAV 解析失败");
            return;
        }
        audioSource.Stop();
        audioSource.clip = clip;
        audioSource.Play();
    }

    public void StopPlayback()
    {
        if (audioSource != null) audioSource.Stop();
    }

    /// <summary>解析 16bit PCM WAV（服务端输出为单声道 24kHz）。</summary>
    public static AudioClip WavToClip(string name, byte[] wav)
    {
        if (wav == null || wav.Length < 44) return null;
        if (Encoding.ASCII.GetString(wav, 0, 4) != "RIFF") return null;

        int channels = 1, rate = 24000, bits = 16, dataOffset = -1, dataLen = 0;
        int pos = 12;
        while (pos + 8 <= wav.Length)
        {
            string id = Encoding.ASCII.GetString(wav, pos, 4);
            int size = BitConverter.ToInt32(wav, pos + 4);
            if (id == "fmt ")
            {
                channels = BitConverter.ToInt16(wav, pos + 10);
                rate = BitConverter.ToInt32(wav, pos + 12);
                bits = BitConverter.ToInt16(wav, pos + 22);
            }
            else if (id == "data")
            {
                dataOffset = pos + 8;
                dataLen = Mathf.Min(size, wav.Length - dataOffset);
                break;
            }
            pos += 8 + size + (size & 1);
        }
        if (dataOffset < 0 || bits != 16 || dataLen <= 0) return null;

        int frames = dataLen / 2 / channels;
        float[] samples = new float[frames * channels];
        for (int i = 0; i < samples.Length; i++)
        {
            short s = BitConverter.ToInt16(wav, dataOffset + i * 2);
            samples[i] = s / 32768f;
        }
        AudioClip clip = AudioClip.Create(name, frames, channels, rate, false);
        clip.SetData(samples, 0);
        return clip;
    }

    // ---------------------------------------------------------------- 工具
    void Fail(string msg)
    {
        if (OnError != null) OnError(msg); else Debug.LogError("[EchoLearn] " + msg);
    }

    static string Escape(string s)
    {
        if (string.IsNullOrEmpty(s)) return "";
        return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", " ");
    }

    public bool IsBusy { get { return _busy; } }

    [Serializable]
    public class AudioPayload
    {
        public string format;
        public int sample_rate;
        public string data_b64;
    }

    [Serializable]
    public class Keyword
    {
        public string id;
        public string action;
        public string name;
        public string source;
    }

    [Serializable]
    public class ChatResponse
    {
        public string status;
        public string session_id;
        public string transcript;
        public string reply;
        public string error;
        public Keyword[] keywords;
        public AudioPayload audio;
    }
}