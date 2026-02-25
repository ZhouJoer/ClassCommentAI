"""LangGraph 评语生成流程及对外 API。

本模块对外暴露两个主入口：

- generate_student_comments: 批量为整班学生生成评语；
- generate_student_comment_by_name: 按姓名（可选班级）为单个学生生成/重生成评语。

二者内部共用同一套 LangGraph 工作流（_build_student_workflow）和
单人执行逻辑（_run_student_for_rank_row），只在调用方式、进度回调
与教师评价处理等方面略有差异。
"""

from typing import TypedDict, Callable, Literal
import pandas as pd

from langgraph.graph import StateGraph, END
from llm_client import llm
from prompts import (
    SCORE_AGENT_SYSTEM_PROMPT,
    DAILY_AGENT_SYSTEM_PROMPT,
    OVERALL_AGENT_SYSTEM_PROMPT,
    COMMENT_AGENT_SYSTEM_PROMPT_BATCH,
    COMMENT_AGENT_SYSTEM_PROMPT_SINGLE,
)
from preprocess import (
    RANK_FILE,
    MIDTERM_FILE,
    EVAL_FILE,
    TEMPLATE_FILE,
    BatchEnvironment,
    StudentContext,
    prepare_batch_environment,
    build_student_context_batch,
    export_results_to_excel,
)


class StudentState(TypedDict, total=False):
    """LangGraph 中单个学生一次完整生成流程的状态结构。

    此结构既用于批量模式，也用于单人模式：上游负责填充“输入信息”，
    中间的 Agent 依次写入“分析结果”，最后由 comment 节点输出评语。"""

    # 输入信息
    name: str
    class_name: str
    rank_summary: str
    midterm_summary: str
    mid_subject_detail: str
    eval_text: str

    # 中间分析结果
    student_score_analysis: str
    student_daily_analysis: str
    student_analysis: str

    # 最终输出
    comment_text: str


def _build_student_workflow(
    *,
    mode: Literal["batch", "single"],
    template_text: str,
    rank_path: str,
    midterm_path: str,
    eval_path: str,
    should_stop: Callable[[], bool] | None = None,
    on_stage: Callable[[str], None] | None = None,
    teacher_comment_str: str = "",
):
    """构建单个学生的 LangGraph 工作流（不关心具体是哪位学生）。

    该函数只定义“处理步骤”和提示词，不做任何 DataFrame 访问：

    - 批量模式（mode="batch"）
        * 支持 should_stop 回调，在进入每个 Agent 前检查是否需要整体停止；
        * 使用批量专用的评语 system prompt；
    - 单人模式（mode="single"）
        * 支持 on_stage 回调，在进入每个 Agent 前上报当前阶段；
        * 支持教师评价优先策略（teacher_comment_str），主要体现在
            最终评语阶段的说明文案上。

    真正的“把某个学生的数据喂给 workflow 并拿到结果”则由
    _run_student_for_rank_row 负责。"""

    def _before_node(stage: str) -> None:
        # 批量场景下：允许外部发出停止信号
        if should_stop is not None and should_stop():
            raise RuntimeError("stopped_by_user")

        # 单人场景下：上报当前阶段进度
        if on_stage is not None:
            try:
                on_stage(stage)
            except Exception as e:
                print(f"on_stage({stage}) 回调出错: {e}")

    def score_node(state: StudentState) -> StudentState:
        """Agent 1：生成学业成绩分析。"""

        _before_node("score")

        score_human_prompt = f"""学生姓名：{state['name']}

    本期考试总分及班级横向对比信息（来自 {midterm_path}，反映本次考试的整体学科成绩）：
{state['midterm_summary']}

    本次各科成绩与各科排名明细：
    {state['mid_subject_detail']}

    请根据上述信息，输出一份对该学生的‘学业成绩分析’，
    用较为详细的文字描述其整体学业水平、学科优势与短板以及后续学习建议，
    可以分条，也可以分段，
    并结合其在班级中的名次与各科年级排名进行适度的横向比较，
    但不要评价日常行为表现，也不要写期末评语正文。"""

        score_response = llm.invoke(
            [
                ("system", SCORE_AGENT_SYSTEM_PROMPT),
                ("human", score_human_prompt),
            ]
        )
        return {"student_score_analysis": score_response.content}

    def daily_node(state: StudentState) -> StudentState:
        """Agent 2：生成日常表现分析。"""

        _before_node("daily")

        daily_human_prompt = f"""学生姓名：{state['name']}

    学生日常评价记录（来自 {eval_path}）：
{state['eval_text']}

    成长银行积分及班级横向对比信息（来自 {rank_path}，反映日常表现）：
{state['rank_summary']}

    请根据上述信息，输出一份对该学生的‘日常表现分析’，
    用较为详细的文字描述其在行为习惯、学习态度、课堂表现、作业完成、人际交往等方面的优点、不足和改进建议，
    可以分条，也可以分段，
    并结合其在班级中的成长银行积分名次进行适度的横向比较，
    但不要评价考试成绩，也不要写期末评语正文。"""

        daily_response = llm.invoke(
            [
                ("system", DAILY_AGENT_SYSTEM_PROMPT),
                ("human", daily_human_prompt),
            ]
        )
        return {"student_daily_analysis": daily_response.content}

    def overall_node(state: StudentState) -> StudentState:
        """Agent 3：综合学业与日常表现分析。"""

        _before_node("overall")

        overall_human_prompt = f"""学生姓名：{state['name']}

以下是针对该学生的两份独立分析：

【学业成绩分析】
{state['student_score_analysis']}

【日常表现分析】
{state['student_daily_analysis']}

请在充分理解以上两部分分析内容的基础上，撰写一份‘学生综合表现分析’，
要求：
1. 先整体评价该生的综合表现，可以简要概括其总体状态；
2. 梳理出该生最突出的优点和需要重点改进的几个方面；
3. 提出若干条兼顾学习与行为习惯的综合性改进建议；
4. 保持分析风格，暂时不要写成期末评语口吻。"""

        overall_response = llm.invoke(
            [
                ("system", OVERALL_AGENT_SYSTEM_PROMPT),
                ("human", overall_human_prompt),
            ]
        )
        return {"student_analysis": overall_response.content}

    def comment_node(state: StudentState) -> StudentState:
        """Agent 4：根据综合分析与模板生成最终评语。"""

        _before_node("comment")

        teacher_block = ""
        if mode == "single" and teacher_comment_str:
            teacher_block = (
                f"\n\n【教师最新人工评价（请优先参考）】\n{teacher_comment_str}\n\n"
                "在生成期末评语时，请以以上教师评价为主要依据，可以在此基础上进行结构化、润色和适度扩展，\n"
                "当教师评价与前述综合分析存在不一致时，以教师评价的核心判断为准。"
            )

        if mode == "single":
            system_prompt = COMMENT_AGENT_SYSTEM_PROMPT_SINGLE
            requirements = (
                "要求：\n"
                "1. 评语用中文书写，语气真诚、积极向上；\n"
                "2. 在结构和语言风格上尽量贴近模板；\n"
                "3. 在整体基调上优先尊重教师的最新人工评价，并结合“学生表现分析”中的要点进行具体评价；\n"
                "4. 只输出最终的评语正文，不要包含分析过程说明。"
            )
        else:
            system_prompt = COMMENT_AGENT_SYSTEM_PROMPT_BATCH
            requirements = (
                "要求：\n"
                "1. 评语用中文书写，语气真诚、积极向上；\n"
                "2. 在结构和语言风格上尽量贴近模板；\n"
                "3. 结合“学生表现分析”中的要点进行具体评价；\n"
                "4. 只输出最终的评语正文，不要包含分析过程说明。"
            )

        comment_human_prompt = f"""学生姓名：{state['name']}

以下是针对该学生的‘学生综合表现分析’（来自前面多个分析 agent 的输出）：
{state['student_analysis']}{teacher_block}

下方是评语模板全文，请严格参考其格式和风格，为该学生生成一段期末评语：
{template_text}

{requirements}"""

        comment_response = llm.invoke(
            [
                ("system", system_prompt),
                ("human", comment_human_prompt),
            ]
        )
        return {"comment_text": comment_response.content}

    # 构建 LangGraph：顺序执行 4 个 Agent
    workflow = StateGraph(StudentState)
    workflow.add_node("score", score_node)
    workflow.add_node("daily", daily_node)
    workflow.add_node("overall", overall_node)
    workflow.add_node("comment", comment_node)

    workflow.set_entry_point("score")
    workflow.add_edge("score", "daily")
    workflow.add_edge("daily", "overall")
    workflow.add_edge("overall", "comment")
    workflow.add_edge("comment", END)

    return workflow.compile()


def _run_student_for_rank_row(
    *,
    env: BatchEnvironment,
    app,
    rank_row: pd.Series,
    include_teacher_comment: bool,
    teacher_comment: str | None = None,
) -> dict:
    """基于统一工作流，针对单个学生执行完整评语生成，并返回 Excel 行结构。

    - env: 预处理后的批量环境（包含各类 DataFrame 和统计信息）。
    - app: _build_student_workflow 返回的已编译 LangGraph 应用。
    - rank_row: 成长银行积分表中的某一行，代表一个学生。
    - include_teacher_comment: 是否在返回结果中包含“教师评价”字段（单人生成需要，批量生成保持原状）。
    - teacher_comment: 原始教师评价文本，仅在单人生成时传入；
        用于日常评价阶段附加到 eval_text 中，并在最终结果中原样返回。
    """

    # 利用通用预处理逻辑构造该学生的上下文
    ctx: StudentContext = build_student_context_batch(env, rank_row)

    name = ctx["name"]
    class_name = ctx["class_name"]
    rank_summary = ctx["rank_summary"]
    midterm_summary = ctx["midterm_summary"]
    mid_subject_detail = ctx["mid_subject_detail"]
    mid_total_score = ctx.get("mid_total_score")
    total_score = ctx.get("total_score")
    rank_in_class = ctx.get("rank_in_class")

    eval_text = ctx["eval_text"]

    # 规范化教师最新人工评价文本，既用于日常分析，也用于最终评语生成
    teacher_comment_str = str(teacher_comment).strip() if teacher_comment is not None else ""

    # 在日常评价文本中附加教师评价，帮助日常表现分析阶段理解老师观点（仅单人模式会实际传入）
    if teacher_comment_str:
        if eval_text:
            eval_text = eval_text + "\n\n教师最新评价（供参考）：" + teacher_comment_str
        else:
            eval_text = "教师最新评价（供参考）：" + teacher_comment_str

    initial_state: StudentState = {
        "name": name,
        "class_name": class_name,
        "rank_summary": rank_summary,
        "midterm_summary": midterm_summary,
        "mid_subject_detail": mid_subject_detail,
        "eval_text": eval_text,
    }

    result_state = app.invoke(initial_state)
    student_analysis = result_state.get("student_analysis", "")
    comment_text = result_state.get("comment_text", "")

    print(f"学生综合表现分析:{student_analysis}")
    print(f"【{name}】评语：")
    print(comment_text)
    print("-" * 40)

    row_dict: dict = {
        "姓名": name,
        "班级名称": class_name,
        "班级名次": rank_in_class,
        "成长银行总积分": total_score,
        "成长银行横向对比摘要": rank_summary,
        "期中总分": mid_total_score,
        "期中横向对比摘要": midterm_summary,
        "评语": comment_text,
        "评语理由": student_analysis,
    }

    # 保持对外行为：
    # - 批量场景原本不包含“教师评价”字段，这里通过 include_teacher_comment 控制；
    # - 单人场景原本总是有“教师评价”字段（即使为空字符串），此处同样保证。
    if include_teacher_comment:
        row_dict["教师评价"] = teacher_comment_str

    return row_dict


def generate_student_comments(
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_row: Callable[[dict], None] | None = None,
    *,
    rank_file: str | None = None,
    midterm_file: str | None = None,
    eval_file: str | None = None,
    template_file: str | None = None,
    extra_midterm_files: list[str] | None = None,
    extra_eval_files: list[str] | None = None,
) -> list[dict]:
    """批量为全班生成评语。

    默认读取模块顶部定义的 RANK_FILE/MIDTERM_FILE/EVAL_FILE/TEMPLATE_FILE，
    也可以通过参数传入自定义路径（便于前端指定要分析的文件）。
    """

    env: BatchEnvironment = prepare_batch_environment(
        rank_file=rank_file,
        midterm_file=midterm_file,
        eval_file=eval_file,
        template_file=template_file,
        extra_midterm_files=extra_midterm_files,
        extra_eval_files=extra_eval_files,
    )

    rank_df = env["rank_df"]
    template_text = env["template_text"]
    rank_path = env["rank_path"]
    midterm_path = env["midterm_path"]
    eval_path = env["eval_path"]

    # ===== LangGraph：复用统一的多 Agent 图结构 =====
    app = _build_student_workflow(
        mode="batch",
        template_text=template_text,
        rank_path=rank_path,
        midterm_path=midterm_path,
        eval_path=eval_path,
        should_stop=should_stop,
    )

    # 遍历所有学生，保证每个学生都有评语
    output_rows: list[dict] = []
    total_students = len(rank_df)
    for _, rank_row in rank_df.iterrows():
        if should_stop is not None and should_stop():
            print("收到停止信号，终止后续学生评语生成。")
            break
        # 这里直接从排行榜行中获取姓名，用于日志与进度回调，
        # 实际上下文仍由 _run_student_for_rank_row 内部统一构建。
        name = str(rank_row["姓名"])

        print(f"正在生成学生【{name}】的评语...")

        try:
            row_dict = _run_student_for_rank_row(
                env=env,
                app=app,
                rank_row=rank_row,
                include_teacher_comment=False,
                teacher_comment=None,
            )
        except Exception as e:
            # 若是外部停止信号导致的中断，则结束批量循环，不再处理后续学生
            if should_stop is not None and should_stop():
                print(f"收到停止信号，中断当前学生【{name}】的生成：{e}")
                break
            # 其它异常继续抛出，方便排查真实错误
            raise

        output_rows.append(row_dict)

        # 行级回调：便于调用方在每生成一个学生后立即落库或做其他处理
        if on_row is not None:
            try:
                on_row(row_dict)
            except Exception as e:
                print(f"行级回调出错: {e}")

        # 进度回调：告知已完成的学生数量与总数，便于前端显示进度条
        if on_progress is not None:
            try:
                on_progress(len(output_rows), total_students, str(name))
            except Exception as e:
                # 避免进度回调异常中断主流程
                print(f"进度回调出错: {e}")

    # 5. 将所有学生评语写入输出文件
    export_results_to_excel(output_rows)

    return output_rows


def generate_student_comment_by_name(
    student_name: str,
    class_name: str | None = None,
    teacher_comment: str | None = None,
    on_stage: Callable[[str], None] | None = None,
    *,
    rank_file: str | None = None,
    midterm_file: str | None = None,
    eval_file: str | None = None,
    template_file: str | None = None,
    extra_midterm_files: list[str] | None = None,
    extra_eval_files: list[str] | None = None,
) -> dict | None:
    """按姓名（可选班级）为单个学生生成/重新生成一条评语。

    teacher_comment: 教师最新人工评价文本，在生成评语时作为额外参考信息。
    返回值为与 Excel 行结构一致的 dict，若未在成长银行表中找到该生则返回 None。
    """

    env: BatchEnvironment = prepare_batch_environment(
        rank_file=rank_file,
        midterm_file=midterm_file,
        eval_file=eval_file,
        template_file=template_file,
        extra_midterm_files=extra_midterm_files,
        extra_eval_files=extra_eval_files,
    )

    rank_df = env["rank_df"]
    template_text = env["template_text"]
    rank_path = env["rank_path"]
    midterm_path = env["midterm_path"]
    eval_path = env["eval_path"]

    # 复用与批量生成相同的 LangGraph 工作流（单人模式 + 阶段回调 + 教师评价权重）
    teacher_comment_str = str(teacher_comment).strip() if teacher_comment is not None else ""
    app = _build_student_workflow(
        mode="single",
        template_text=template_text,
        rank_path=rank_path,
        midterm_path=midterm_path,
        eval_path=eval_path,
        should_stop=None,
        on_stage=on_stage,
        teacher_comment_str=teacher_comment_str,
    )

    # 在成长银行表中查找目标学生
    name_std = student_name.strip()
    candidates = rank_df[rank_df["姓名"].astype(str).str.strip() == name_std]
    if class_name:
        candidates = candidates[candidates["班级名称"].astype(str).str.strip() == class_name.strip()]

    if candidates.empty:
        print(f"未在成长银行积分表中找到学生【{student_name}】的记录。")
        return None

    rank_row = candidates.iloc[0]

    # 通过统一的 per-student 执行逻辑生成结果行
    row_dict = _run_student_for_rank_row(
        env=env,
        app=app,
        rank_row=rank_row,
        include_teacher_comment=True,
        teacher_comment=teacher_comment,
    )

    return row_dict


if __name__ == "__main__":
    generate_student_comments()