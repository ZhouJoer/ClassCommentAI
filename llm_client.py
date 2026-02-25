from __future__ import annotations

"""LLM 封装模块

集中管理大模型客户端配置，供 rag/langgraph 逻辑复用。

默认使用 DeepSeek Chat 接口，可通过环境变量覆盖：
- DEEPSEEK_API_KEY
- DEEPSEEK_BASE_URL
- DEEPSEEK_MODEL
"""

import os
from langchain_openai import ChatOpenAI


DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")


llm = ChatOpenAI(
    model=DEEPSEEK_MODEL,
    temperature=1.0,
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL,
)


__all__ = ["llm"]
