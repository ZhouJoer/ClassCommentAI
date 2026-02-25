# 学生评语生成项目文档

## 一、项目概览

本项目基于 LangChain + LangGraph + DeepSeek，自动从多份 Excel / Word 文件中读取学生信息和评价模板，批量或按姓名生成期末评语，并通过 FastAPI + SQLite + 静态前端提供可视化控制台。

- 数据来源：
   - 班级排行榜（成长银行积分）：`班级排行榜导出20260107.xlsx`
   - 期中成绩表：`期中成绩new.xlsx`
   - 日常评价记录：`评价记录导出20260106.xlsx`
   - 评语模板：`评语模板.docx`
- 生成结果：
   - `评价结果导出20260108.xlsx`：每位学生的评语与统计摘要（Excel 导出）
   - `data.db`：SQLite 数据库，持久化保存所有生成过的评语记录

核心代码文件：

- `graph.py`：读取 Excel / Word + LangGraph 多 Agent 评语生成主流程
- `preprocess.py`：数据预处理与上下文构造（BatchEnvironment / StudentContext）
- `llm_client.py`：LLM 客户端封装（DeepSeek 调用）
- `app/generator.py`：应用层 API 封装，对外暴露统一的生成函数
- `app/db.py`：SQLite 数据访问层（创建表、保存/查询评语）
- `server.py`：FastAPI 后端，封装 HTTP 接口并托管前端
- `static/index.html`：前端可视化面板（浏览器界面）

---

## 二、环境准备

1. Python 版本：建议 3.10+
2. 安装依赖（示例）：

```bash
pip install -r requirements.txt
```

或按需安装：

```bash
pip install fastapi "uvicorn[standard]" pandas openpyxl python-docx \
                  langchain langgraph langchain-openai
```

根据自己环境还可安装：

- `langchain-text-splitters`
- `langchain-community`
- `langchain-huggingface`

以及 DeepSeek 对应 SDK / 依赖（当前使用 `langchain_openai.ChatOpenAI` 方式调用 DeepSeek 接口）。

3. 将以下文件放在项目根目录（与 `server.py` 同级）：

- `班级排行榜导出20260107.xlsx`
- `期中成绩new.xlsx`
- `评价记录导出20260106.xlsx`
- `评语模板.docx`

4. 通过环境变量配置 DeepSeek API Key（建议复制 `config.example.env` 为 `.env` 并填写）：

- `DEEPSEEK_API_KEY`：必填
- `DEEPSEEK_BASE_URL`：可选，默认 `https://api.deepseek.com/v1`
- `DEEPSEEK_MODEL`：可选，默认 `deepseek-chat`

---

## 三、核心代码与目录结构

- `preprocess.py`
   - 负责读取 Excel / Word 并构建批量环境与单个学生的上下文：
      - `prepare_batch_environment(...) -> BatchEnvironment`
         - 读取成长银行、期中成绩、日常评价、模板等文件，统一封装为 `BatchEnvironment`。
      - `build_student_context_batch(env: BatchEnvironment, rank_row: pd.Series) -> StudentContext`
         - 基于某一行成长银行记录，拼装该学生的各种摘要文本和统计信息（成长银行概览、期中概览、各科明细、日常评价文本等）。
- `graph.py`
   - 在 `preprocess.py` 的基础上定义 LangGraph 流程，并对外暴露两个生成函数：
      - `generate_student_comments(...) -> list[dict]`
         - 批量生成全班评语，支持：
            - `should_stop()`：在每位学生开始前检查是否需要停止；
            - `on_progress(done, total, name)`：上报批量进度；
            - `on_row(row)`：每生成一条记录就立即回调（用于写库）。
         - 内部会调用 `export_results_to_excel` 生成 `评价结果导出20260108.xlsx`，并返回每一行对应的字典列表。
      - `generate_student_comment_by_name(student_name: str, class_name: str | None = None, teacher_comment: str | None = None, ...) -> dict | None`
         - 按姓名（可选班级）生成单个学生的评语和统计摘要，返回一个字典；
         - 如未在成长银行表中找到该生，则返回 `None`；
         - 支持附带 `teacher_comment` 教师人工评价，参与 LLM 生成并单独落库。
   - 核心内部结构：
      - `StudentState`：LangGraph 状态 TypedDict，包含输入信息（姓名/班级、各类摘要）、中间分析结果以及最终评语文本；
      - `_build_student_workflow(...)`
         - 按固定顺序 `score -> daily -> overall -> comment` 定义四个 Agent 节点：
            - `score_node`：学业成绩分析；
            - `daily_node`：日常表现分析；
            - `overall_node`：综合表现分析；
            - `comment_node`：综合分析 + 模板生成最终评语；
         - 通过 `mode="batch" | "single"` 复用同一套节点：
            - 批量模式：支持 `should_stop`，使用批量专用提示词；
            - 单人模式：支持 `on_stage(stage)` 回调，并在评语阶段强调教师最新评价的权重。
      - `_run_student_for_rank_row(env, app, rank_row, include_teacher_comment, teacher_comment)`
         - 封装“针对某一个学生执行完整工作流并返回行字典”的逻辑：
            - 调用 `build_student_context_batch` 拿到 `StudentContext`；
            - 根据是否传入教师评价，在 `eval_text` 中追加“教师最新评价（供参考）…”；
            - 组装 `StudentState` 初始状态并执行 `app.invoke(initial_state)`；
            - 打印综合分析与评语，返回一行与 Excel/SQLite 字段结构兼容的字典。
- `app/db.py`
   - SQLite 数据访问层：
      - `init_db()`：创建（如不存在）并初始化 `evaluations` 表。
      - `save_evaluations(rows: list[dict])`：批量保存多名学生的评语到 `evaluations` 表。
      - `save_evaluation(row: dict)`：保存单个学生的评语；若同一学生（同一班级）已有记录，则覆盖为最新一条。
      - `list_evaluations(limit: int = 100)`：按时间倒序读取最近若干条评语记录，供前端展示“历史记录”。
      - 表结构中包含 `teacher_comment` 字段，用于保存“教师人工评价”。
- `server.py`
   - FastAPI 应用与 HTTP 接口定义：
      - 调用 `init_db()` 初始化 SQLite；
      - 通过 `app/generator.py` 间接调用 `graph.generate_student_comments` 与 `graph.generate_student_comment_by_name`；
      - 提供批量生成 / 单人生成 / 停止任务 / 查询进度 / 历史记录 / 列出可用文件 6 类接口（见下文）；
      - 使用 `StaticFiles` 将根路径 `/` 映射到 `static/index.html`。
- `static/index.html`
   - 浏览器前端单页：
      - 深色控制台 UI，包含多个按钮和输入框：
         - “批量生成评语”：调用 `/api/generate`
         - “停止批量任务”：调用 `/api/stop`
         - “按姓名生成”：输入姓名（可选班级），调用 `/api/generate_one`
         - “刷新历史记录”：调用 `/api/history`
      - 下方表格展示历史或最新生成的评语记录。

---

## 四、评语生成流程（LangGraph）

在 `graph.py` 中的 `generate_student_comments()` 主要完成：

1. 读取三份 Excel + 模板 Word：
    - 成长银行积分表 -> `rank_df`
    - 期中成绩表 -> `mid_df`
    - 日常评价记录 -> `eval_df`
    - 模板 Word -> 纯文本模板 `template_text`
2. 计算：
    - 成长银行积分的班级统计（人数、平均分、最高分）
    - 期中总分与班内名次、与平均 / 最高分差距
3. 构建 LangGraph 状态 `StudentState`（TypedDict）：
    - 输入：姓名、班级、期中摘要、各科明细、日常记录文本、成长银行摘要
    - 中间字段：
       - `student_score_analysis`：学业成绩分析
       - `student_daily_analysis`：日常表现分析
       - `student_analysis`：综合表现分析
    - 输出字段：
       - `comment_text`：最终评语文本
4. 通过 `_build_student_workflow` 定义 4 个节点（Agent）：
    - `score_node`：学业成绩分析
    - `daily_node`：日常表现分析
    - `overall_node`：综合表现分析
    - `comment_node`：根据综合分析 + 模板生成最终评语
5. 使用 `StateGraph(StudentState)` 串联为：

    `score -> daily -> overall -> comment -> END`

6. 对成长银行表中的每个学生：
   - 在循环开始处，如果传入了 `should_stop` 且返回 `True`，则优雅停止批量任务；
   - 调用 `_run_student_for_rank_row(env, app, rank_row, ...)`：
      - 先用 `build_student_context_batch` 构造 `StudentContext`；
      - 再构造 `StudentState` 并执行 `app.invoke(initial_state)`；
      - 将综合分析与评语打印到控制台，并返回一行结果字典；
   - 收集所有行后，调用 `export_results_to_excel` 写入 `评价结果导出20260108.xlsx`，同时上层（server）可选地写入 SQLite。

`generate_student_comment_by_name` 与批量流程共用同一套 `_build_student_workflow` 和 `_run_student_for_rank_row`：

- 在成长银行表中按姓名（可选班级）定位到目标 `rank_row`；
- 以 `mode="single"` 构建 workflow，并通过 `teacher_comment` 影响：
   - `comment_node` 中的提示词要求（强调“教师最新评价优先”）；
   - per-student 执行时在 `eval_text` 中追加“教师最新评价（供参考）…”；
- 仅对该学生执行一次 `_run_student_for_rank_row(...)` 并返回结果字典。

### 流程图（批量与单人）

批量生成（`generate_student_comments`）总体流程：

```text
   [前端 / CLI 调用]
            |
            v
   generate_student_comments
            |
            v
   prepare_batch_environment  ──►  BatchEnvironment
            |
            v
   _build_student_workflow(mode="batch")  ──►  app (LangGraph)
            |
            v
   for rank_row in rank_df:
        ├─ 检查 should_stop()
        ├─ _run_student_for_rank_row(env, app, rank_row,
        │        include_teacher_comment=False)
        │        │
        │        ├─ build_student_context_batch(env, rank_row)
        │        ├─ app.invoke(StudentState)
        │        └─ 返回行字典 row_dict
        ├─ on_row(row_dict)   （可选：写入 SQLite）
        └─ on_progress(...)   （可选：更新进度）

   循环结束
        |
        v
   export_results_to_excel(output_rows)
        |
        v
   返回 rows 列表给调用方
```

单人生成（`generate_student_comment_by_name`）总体流程：

```text
   [前端 / CLI 调用]
            |
            v
   generate_student_comment_by_name
            |
            v
   prepare_batch_environment  ──►  BatchEnvironment
            |
            v
   在 rank_df 中按 name / class_name 定位 rank_row
            |
            v
   _build_student_workflow(mode="single",
            teacher_comment_str=teacher_comment)
            │
            └─► app (LangGraph，带 on_stage 回调与教师评价优先提示)
            |
            v
   _run_student_for_rank_row(env, app, rank_row,
            include_teacher_comment=True,
            teacher_comment=teacher_comment)
            │
            ├─ build_student_context_batch(env, rank_row)
            ├─ 在 eval_text 中追加“教师最新评价（供参考）…”（如有）
            ├─ app.invoke(StudentState)
            └─ 返回行字典 row_dict（含“教师评价”字段）

   返回单个 row_dict 给调用方
```

---

## 五、后端 API 说明

后端所有接口都在 `server.py` 中定义，基于 FastAPI 实现。

### 1. 批量生成评语：`POST /api/generate`

- 功能：
   - 一次性跑完整个 `generate_student_comments` 批量流程。
   - 在每位学生之间检查是否收到停止信号（见 `/api/stop`）。
   - 将生成结果同时写入 `评价结果导出20260108.xlsx` 和 SQLite 数据库 `evaluations` 表。
- 典型返回字段（简化）：
   - `message`: 运行状态说明
   - `output_file`: Excel 结果文件名（固定为 `评价结果导出20260108.xlsx`）
   - `students`: 学生评语列表，每条包含姓名、班级、班级名次、评语、成长银行摘要等字段

### 2. 按姓名生成单人评语：`POST /api/generate_one`

- 请求体 JSON（部分字段可选）：

```json
{
  "name": "学生姓名",
  "class_name": "班级名称(可选)",
  "teacher_comment": "教师最新人工评价(可选)",
  "rank_file": "自定义成长银行文件(可选)",
  "midterm_file": "自定义期中成绩文件(可选)",
  "eval_file": "自定义评价记录文件(可选)",
  "template_file": "自定义模板文件(可选)"
}
```

- 功能：
   - 调用 `generate_student_comment_by_name`，仅对指定学生执行完整 LangGraph 流程；
   - 如提供 `teacher_comment`，则在 LLM 提示词中优先尊重教师判断，并在“日常评价文本”中加入该字段以辅助分析；
   - 将该学生的评语结果写入 SQLite 数据库（不会重新生成整班 Excel）。
- 返回字段（简化）：
   - `message`: 状态信息
   - `student`: 单个学生的评语与统计字段字典

### 3. 停止批量任务：`POST /api/stop`

- 功能：
   - 将服务端的全局 `stop_flag` 置为 `True`。
   - 下一位学生开始生成前，`generate_student_comments` 中的 `should_stop()` 检查会生效，从而优雅停止批量流程。
- 返回字段（简化）：
   - `message`: 提示信息（例如“已发送停止信号”或“当前没有正在运行的批量生成任务”）
   - `stopped`: 布尔值，表示本次调用是否实际发出了停止信号

### 4. 查询历史记录：`GET /api/history`

- 功能：
   - 从 SQLite `evaluations` 表读取最近若干条评语记录（按时间倒序）。
   - 供前端在页面加载或手动点击“刷新历史记录”时展示。
- 返回字段（简化）：
   - `students`: 历史评语列表，每条为一个学生的评语记录字典

---

## 六、Web 界面使用说明

### 1. 启动后端服务

在项目根目录执行：

```bash
uvicorn server:app --reload --host 127.0.0.1 --port 8000
```

说明：

- `server.py` 通过 `app/generator` 调用 `graph` 中的生成函数并访问 SQLite。
- 根路径 `/` 通过 `StaticFiles` 映射到 `static/index.html`，浏览器访问时直接打开前端界面。

### 2. 操作前端页面

1. 浏览器打开：<http://127.0.0.1:8000>
2. 确认 Excel 和模板已放在项目根目录。
3. 页面上主要操作区：
    - **批量生成评语**
       - 点击后调用 `POST /api/generate`，开始从头到尾跑整班评语流程；
       - 运行中右上角会轮询 `GET /api/progress`，展示当前处理到第几位学生；
       - 完成后表格展示本次生成的结果。
    - **停止批量任务**
       - 点击后调用 `POST /api/stop`，向后端发出停止信号。
       - 批量任务会在处理完当前学生后停止，不会中断到一半。
    - **按姓名生成**
       - 输入“姓名”（必填）和“班级”（可选），以及“教师评价”（可选），点击“按姓名生成”；
       - 调用 `POST /api/generate_one`，仅为该学生生成一条新的评语记录；
       - 结果会写入 SQLite，并在刷新历史记录时可见。
    - **刷新历史记录**
       - 点击后调用 `GET /api/history`，从 SQLite 读取最近的评语记录并渲染到表格。
4. 页面底部表格与行内操作：
    - 表格展示字段通常包括：姓名、班级、班级名次、成长银行总积分、期中总分、综合分析摘要、最终评语等（具体字段以后端返回为准）。
    - 每条记录右侧提供行级操作按钮：
       - “展开理由”：展开/收起该生的评语理由面板，内含 LLM 综合分析、期中成绩摘要、成长银行摘要和教师评价等信息。
      - “重新生成”：基于该行的姓名、班级以及保存的教师评价（如有），调用 `POST /api/generate_one` 重新生成该生的评语，并覆盖该生最新一条记录。
       - “删除”：调用 `DELETE /api/evaluations/{id}` 删除该条评语记录。

---

## 七、命令行直接使用

如果暂时不需要 Web 界面，也可以直接在命令行运行：

```bash
python scripts/run_batch.py
```

执行后：

- 控制台会打印每个学生的分析与评语。
- 项目根目录会生成 / 覆盖 `评价结果导出20260108.xlsx`。

此模式下不会写入 SQLite，仅作为一次性批量生成工具使用。

---
