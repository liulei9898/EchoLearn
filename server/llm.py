"""对话大模型（GGUF / llama.cpp）封装，默认加载 Qwen3-4B-Instruct-2507。"""
from __future__ import annotations

import sys
import time
from typing import Dict, Iterator, List

from .config import LLMConfig


class ChatLLM:
    def __init__(self, cfg: LLMConfig):
        from llama_cpp import Llama

        self.cfg = cfg
        self._t0 = time.time()
        self.model = Llama(
            model_path=cfg.model_path,
            n_gpu_layers=cfg.n_gpu_layers,
            n_ctx=cfg.n_ctx,
            n_batch=cfg.n_batch,
            n_threads=cfg.n_threads,
            verbose=False,
        )
        self.load_seconds = time.time() - self._t0
        import llama_cpp

        self.gpu_offload = bool(llama_cpp.llama_supports_gpu_offload())
        print(f"[llm] 加载完成 {self.load_seconds:.1f}s，GPU 卸载: {self.gpu_offload}", file=sys.stderr)

    # ------------------------------------------------------------------
    def _messages(self, history: List[Dict[str, str]], user_text: str) -> List[Dict[str, str]]:
        msgs = [{"role": "system", "content": self.cfg.system_prompt}]
        msgs.extend(history)
        msgs.append({"role": "user", "content": user_text})
        return msgs

    def complete(self, history: List[Dict[str, str]], user_text: str) -> str:
        """非流式生成（供普通对话使用）。"""
        resp = self.model.create_chat_completion(
            messages=self._messages(history, user_text),
            temperature=self.cfg.temperature,
            top_p=self.cfg.top_p,
            top_k=self.cfg.top_k,
            min_p=self.cfg.min_p,
            repeat_penalty=self.cfg.repeat_penalty,
            max_tokens=self.cfg.max_tokens,
        )
        return (resp["choices"][0]["message"]["content"] or "").strip()

    def stream(self, history: List[Dict[str, str]], user_text: str) -> Iterator[str]:
        """流式生成，逐 token 返回文本片段（HTTP 流式接口用）。"""
        stream = self.model.create_chat_completion(
            messages=self._messages(history, user_text),
            temperature=self.cfg.temperature,
            top_p=self.cfg.top_p,
            top_k=self.cfg.top_k,
            min_p=self.cfg.min_p,
            repeat_penalty=self.cfg.repeat_penalty,
            max_tokens=self.cfg.max_tokens,
            stream=True,
        )
        for chunk in stream:
            delta = chunk["choices"][0].get("delta", {})
            piece = delta.get("content")
            if piece:
                yield piece

    def warmup(self) -> None:
        """预热一次短生成，避免首个请求支付 CUDA 内核初始化时间。"""
        self.model.create_chat_completion(
            messages=[
                {"role": "system", "content": self.cfg.system_prompt},
                {"role": "user", "content": "你好，简单介绍一下你自己。"},
            ],
            max_tokens=16,
            temperature=0.0,
        )

    def info(self) -> Dict[str, object]:
        return {
            "model": self.cfg.model_path.split("\\")[-1].split("/")[-1],
            "n_gpu_layers": self.cfg.n_gpu_layers,
            "gpu_offload": self.gpu_offload,
            "n_ctx": self.cfg.n_ctx,
        }