# ClassCommentAI

基于 LangChain / LangGraph 与 DeepSeek 的班级学生期末评语自动生成与 Web 管理工具。

![概览](images/overview.png)  

## 功能概览

- **数据输入**：从 Excel（班级排行榜、期中成绩、日常评价记录）和 Word（评语模板）读取数据
- **多 Agent 流程**：成绩分析 → 日常表现分析 → 综合表现分析 → 评语生成（LangGraph）
- **Web 控制台**：批量生成、按姓名生成、历史记录、停止任务、展开理由 / 重新生成 / 删除单条
- **输出**：Excel 导出（评价结果导出） + SQLite 持久化（评语历史）

![分析与评语](images/report.png)  

## 技术栈

- Python 3.10+
- FastAPI、Uvicorn
- LangChain、LangGraph、langchain-openai（兼容 DeepSeek API）
- Pandas、openpyxl、python-docx
- SQLite

## 环境与安装

```bash
git clone <repo-url>
cd ClassCommentAI
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
```

## 配置

### 必选：DeepSeek API Key

请通过环境变量配置：

- `DEEPSEEK_API_KEY`：必填
- `DEEPSEEK_BASE_URL`：可选，默认 `https://api.deepseek.com/v1`
- `DEEPSEEK_MODEL`：可选，默认 `deepseek-chat`

可将 `config.example.env` 复制为 `.env` 并填写（`.env` 已被 .gitignore 忽略）。

### 数据文件

将以下文件放在**项目根目录**（与 `server.py` 同级）：

- 班级排行榜（成长银行积分）：如 `班级排行榜导出20260107.xlsx`
- 期中成绩表：如 `期中成绩new.xlsx`
- 日常评价记录：如 `评价记录导出20260106.xlsx`
- 评语模板：如 `评语模板.docx`

文件名可在 `preprocess.py` 顶部常量中修改，或通过 Web 界面 / API 请求体传入自定义路径。

## 运行方式

### Web 服务（推荐）

```bash
uvicorn server:app --reload --host 127.0.0.1 --port 8000
```

浏览器打开 <http://127.0.0.1:8000> 使用前端控制台。

### 命令行批量生成（不启动 Web、不写 SQLite）

```bash
python scripts/run_batch.py
```

控制台会打印每位学生的分析与评语，并在项目根目录生成/覆盖 `评价结果导出20260108.xlsx`。

## 项目结构

```
ClassCommentAI/
├── README.md
├── requirements.txt
├── config.example.env    # 环境变量示例
├── server.py             # FastAPI 入口
├── graph.py              # LangGraph 评语生成主流程
├── preprocess.py         # 数据预处理与上下文构造
├── llm_client.py         # DeepSeek LLM 封装
├── prompts.py            # 各节点提示词
├── app/
│   ├── db.py             # SQLite 数据访问
│   └── generator.py      # 应用层生成接口
├── static/
│   └── index.html        # 前端控制台
├── docs/
│   └── ARCHITECTURE.md   # 架构与 API 说明
└── scripts/
    └── run_batch.py      # 命令行批量生成
```

## 文档与许可证

- 详细设计与 API：见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 许可证：MIT，见 [LICENSE](LICENSE)
