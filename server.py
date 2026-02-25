from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse, Response, FileResponse
from pydantic import BaseModel
import os
import pandas as pd
from pathlib import Path
from datetime import datetime

# 项目根目录（server.py 所在目录），用于解析 static 等路径，避免启动目录不同导致 404
BASE_DIR = Path(__file__).resolve().parent

from graph import generate_student_comments, generate_student_comment_by_name
from app.db import init_db, save_evaluation, list_evaluations, delete_evaluation_by_id, append_evaluation

app = FastAPI(title="学生评语生成助手")

# 允许本地前端访问（如有需要可收紧域名）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class GenerateResponse(BaseModel):
    message: str
    output_file: str | None = None
    students: list[dict] = []


class GenerateRequest(BaseModel):
    """可选的文件路径配置，由前端传入覆盖默认 Excel/模板文件名。"""

    rank_file: str | None = None
    midterm_file: str | None = None
    eval_file: str | None = None
    template_file: str | None = None
    extra_midterm_files: list[str] | None = None
    extra_eval_files: list[str] | None = None


class GenerateOneRequest(BaseModel):
    name: str
    class_name: str | None = None
    teacher_comment: str | None = None
    rank_file: str | None = None
    midterm_file: str | None = None
    eval_file: str | None = None
    template_file: str | None = None
    extra_midterm_files: list[str] | None = None
    extra_eval_files: list[str] | None = None


class GenerateOneResponse(BaseModel):
    message: str
    student: dict | None = None


class StopResponse(BaseModel):
    message: str
    stopped: bool


class HistoryResponse(BaseModel):
    students: list[dict]


class DeleteResponse(BaseModel):
    success: bool
    message: str


class ProgressResponse(BaseModel):
    mode: str  # idle / batch / single
    total: int
    done: int
    current_name: str | None = None
    stage: str | None = None


class FilesResponse(BaseModel):
    """列出后端当前可用的数据文件，供前端选择，避免输入不存在的文件名。"""

    excel: list[str] = []  # Excel/CSV 等表格类文件
    docx: list[str] = []   # Word 模板文件


# 简单的全局状态，用于“停止生成”与防止并发批量生成
is_generating: bool = False
stop_flag: bool = False

# 进度状态：供 /api/progress 查询
progress_mode: str | None = None  # idle / batch / single
progress_total: int = 0
progress_done: int = 0
progress_current_name: str | None = None
progress_stage: str | None = None


@app.post("/api/generate", response_model=GenerateResponse)
def api_generate(req: GenerateRequest | None = None) -> GenerateResponse:
    """触发一次批量评语生成，并返回结果概要。"""
    global is_generating, stop_flag, progress_mode, progress_total, progress_done, progress_current_name, progress_stage

    if is_generating:
        raise HTTPException(status_code=409, detail="已有批量生成任务在运行中")

    is_generating = True
    stop_flag = False

    # 初始化进度
    progress_mode = "batch"
    progress_total = 0
    progress_done = 0
    progress_current_name = None
    progress_stage = None

    def should_stop() -> bool:
        return stop_flag

    def on_progress(done: int, total: int, name: str) -> None:
        """批量生成时的进度回调，由 rag.generate_student_comments 调用。"""

        global progress_mode, progress_total, progress_done, progress_current_name, progress_stage
        progress_mode = "batch"
        progress_total = int(total)
        progress_done = int(done)
        progress_current_name = name
        progress_stage = None

    def on_row(row: dict) -> None:
        """每生成一名学生的评语就立即写库，覆盖该生旧记录，便于前端及时刷新结果。"""

        try:
            # 与单人生成保持一致：同一学生（同一班级）仅保留最新一条记录
            save_evaluation(row)
        except Exception as e:
            # 避免数据库写入异常中断主流程，只在控制台打印
            print(f"保存评语记录出错: {e}")

    rows = generate_student_comments(
        should_stop=should_stop,
        on_progress=on_progress,
        on_row=on_row,
        rank_file=req.rank_file if req and req.rank_file else None,
        midterm_file=req.midterm_file if req and req.midterm_file else None,
        eval_file=req.eval_file if req and req.eval_file else None,
        template_file=req.template_file if req and req.template_file else None,
        extra_midterm_files=req.extra_midterm_files if req and req.extra_midterm_files else None,
        extra_eval_files=req.extra_eval_files if req and req.extra_eval_files else None,
    )

    is_generating = False

    # 批量任务结束，重置进度状态
    progress_mode = "idle"
    progress_total = 0
    progress_done = 0
    progress_current_name = None
    progress_stage = None

    out_file = "评价结果导出20260108.xlsx"
    students: list[dict] = []
    if os.path.exists(out_file):
        df = pd.read_excel(out_file)
        students = df.to_dict(orient="records")

    return GenerateResponse(
        message="生成完成",
        output_file=out_file if os.path.exists(out_file) else None,
        students=students,
    )


@app.post("/api/generate_one", response_model=GenerateOneResponse)
def api_generate_one(req: GenerateOneRequest) -> GenerateOneResponse:
    """按姓名（可选班级）生成或重新生成单个学生评价。"""
    global progress_mode, progress_total, progress_done, progress_current_name, progress_stage

    # 单个生成拆分为四个阶段：score/daily/overall/comment
    progress_mode = "single"
    progress_total = 4
    progress_done = 0
    progress_current_name = req.name
    progress_stage = None

    stage_order = ["score", "daily", "overall", "comment"]

    def on_stage(stage: str) -> None:
        """记录单人生成当前执行到的 Agent 阶段。"""

        global progress_mode, progress_total, progress_done, progress_current_name, progress_stage
        progress_mode = "single"
        progress_current_name = req.name
        progress_stage = stage
        if stage in stage_order:
            progress_done = stage_order.index(stage) + 1

    row = generate_student_comment_by_name(
        req.name,
        req.class_name,
        req.teacher_comment,
        on_stage=on_stage,
        rank_file=req.rank_file if req.rank_file else None,
        midterm_file=req.midterm_file if req.midterm_file else None,
        eval_file=req.eval_file if req.eval_file else None,
        template_file=req.template_file if req.template_file else None,
        extra_midterm_files=req.extra_midterm_files if req.extra_midterm_files else None,
        extra_eval_files=req.extra_eval_files if req.extra_eval_files else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未在成长银行积分表中找到该学生")

    save_evaluation(row)
    progress_mode = "idle"
    progress_stage = None
    return GenerateOneResponse(message="单个学生评语生成完成", student=row)


@app.post("/api/stop", response_model=StopResponse)
def api_stop() -> StopResponse:
    """请求停止当前批量生成任务。"""

    global stop_flag, is_generating

    if not is_generating:
        return StopResponse(message="当前没有正在运行的批量生成任务", stopped=False)

    stop_flag = True
    return StopResponse(message="已发送停止信号，将在下一个学生生成前生效", stopped=True)


@app.get("/api/history", response_model=HistoryResponse)
def api_history(limit: int = 200) -> HistoryResponse:
    """读取最近若干条历史评语记录。"""

    students = list_evaluations(limit=limit)
    return HistoryResponse(students=students)


@app.get("/api/progress", response_model=ProgressResponse)
def api_progress() -> ProgressResponse:
    """查询当前生成进度（批量/单个）。"""

    mode = progress_mode or "idle"
    return ProgressResponse(
        mode=mode,
        total=progress_total,
        done=progress_done,
        current_name=progress_current_name,
        stage=progress_stage,
    )


@app.get("/api/export")
def api_export(limit: int = 5000):
    """将历史评语导出为 CSV 文件供前端下载。"""

    students = list_evaluations(limit=limit)
    df = pd.DataFrame(students)

    # 先生成 UTF-8 文本，再手动添加 BOM（\ufeff），方便 Windows Excel 识别为 UTF-8
    csv_body = df.to_csv(index=False)
    csv_str = "\ufeff" + csv_body

    # 注意：HTTP 头必须是 latin-1，可读文件名中不要出现中文
    filename = f"export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    headers = {"Content-Disposition": f"attachment; filename={filename}"}

    return Response(content=csv_str, media_type="text/csv; charset=utf-8", headers=headers)


@app.delete("/api/evaluations/{eval_id}", response_model=DeleteResponse)
def api_delete(eval_id: int) -> DeleteResponse:
    """根据 ID 删除一条历史评语记录。"""

    deleted = delete_evaluation_by_id(eval_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="未找到对应的评语记录")

    return DeleteResponse(success=True, message="记录已删除")


@app.get("/api/files", response_model=FilesResponse)
def api_files() -> FilesResponse:
    """列出当前工作目录下可用的 Excel/CSV 和 Docx 文件。

    前端通过该接口渲染下拉列表，避免手动输入可能不存在的文件名。
    """

    try:
        all_files = os.listdir(".")
    except Exception:
        all_files = []

    excel_exts = (".xlsx", ".xls", ".csv")
    excel_files = [f for f in all_files if f.lower().endswith(excel_exts)]
    docx_files = [f for f in all_files if f.lower().endswith(".docx")]

    return FilesResponse(excel=sorted(excel_files), docx=sorted(docx_files))


# 初始化数据库并挂载静态前端（使用绝对路径，不依赖当前工作目录）
init_db()
static_dir = BASE_DIR / "static"
index_html = static_dir / "index.html"


@app.get("/")
def _serve_index():
    """根路径返回前端页面，避免 mount 根路径时 404。"""
    if index_html.is_file():
        return FileResponse(str(index_html), media_type="text/html")
    raise HTTPException(status_code=404, detail="static/index.html 不存在")


# 挂载静态目录，用于将来可能存在的其他静态资源（如 /favicon.ico 等）
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
