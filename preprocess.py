import os
from typing import TypedDict

import pandas as pd
from docx import Document


# 默认文件名配置
RANK_FILE = "班级排行榜导出20260107.xlsx"  # 成长银行积分排行榜（反映日常表现）
MIDTERM_FILE = "期中成绩new.xlsx"              # 本期考试成绩与排名（例如本期的期中或期末）
EVAL_FILE = "评价记录导出20260106.xlsx"     # 本期评价记录
TEMPLATE_FILE = "评语模板.docx"

# 本期评价表中“学生姓名”所在的列名
NAME_COL_EVAL = "姓名"      # 如与你的 Excel 不同，请改成实际列名

# 本期评价表中，用于描述具体加分事项的两列（目前逻辑已自适应，保留作参考）
ITEM_NAME_COL = "细项名称"
ITEM_DESC_COL = "说明"
EVAL_SCORE_COL = "积分"

# 期中考试中需要重点分析的科目及其对应的年级排名列名
MIDTERM_SUBJECT_COLS = [
    "语文",
    "数学",
    "英语",
    "历史",
    "道法",
    "生物",
    "地理",
    "体育",
]

MIDTERM_SUBJECT_RANK_COLS = {
    "语文": "语排",
    "数学": "数排",
    "英语": "英排",
    "历史": "历排",
    "道法": "道法排",
    "生物": "生物排",
    "地理": "地排",
    "体育": "体排",
}

# 各科满分配置：语文/数学/英语 100 分，历史/道法/生物/地理 50 分，体育 24 分
MIDTERM_SUBJECT_FULL_SCORE = {
    "语文": 100,
    "数学": 100,
    "英语": 100,
    "历史": 70,
    "道法": 50,
    "生物": 50,
    "地理": 50,
    "体育": 24,
}


def load_template(path: str) -> str:
    doc = Document(path)
    return "\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())


def load_rank_dataframe(path: str) -> pd.DataFrame:
    """读取成长银行积分排行榜 Excel，并规范化为包含 名次/学号/姓名/班级名称/总分 的 DataFrame。"""

    rank_raw = pd.read_excel(path, header=None)
    rank_raw = rank_raw.dropna(how="all")

    if rank_raw.shape[0] < 3 or rank_raw.shape[1] < 5:
        raise ValueError(
            "班级排行榜表结构异常，请确认导出的 Excel 至少有三行且包含名次/学号/姓名/班级名称/得分 5 列。"
        )

    # 通常第 0 行是文件标题（例如“班级排行榜导出20260107”），从第 1 行起是真正表头和数据
    df = rank_raw.iloc[1:].reset_index(drop=True)

    # 只保留前 5 列：名次/学号/姓名/班级名称/总分
    df = df.iloc[:, :5].copy()
    df.columns = ["名次", "学号", "姓名", "班级名称", "总分"]

    # 去掉表头行（姓名 == "姓名" 等）以及姓名为空的行
    df = df[df["姓名"].notna()]
    df = df[df["姓名"].astype(str).str.strip() != "姓名"]

    # 转成数值，便于后续做横向对比
    df["名次"] = pd.to_numeric(df["名次"], errors="coerce")
    df["总分"] = pd.to_numeric(df["总分"], errors="coerce")

    # 丢掉名次或总分无法解析的异常行
    df = df.dropna(subset=["名次", "总分"])

    return df


def load_midterm_dataframe(path: str) -> pd.DataFrame:
    """读取本期成绩表，并抽取班级/姓名/总分，顺便计算班级统计信息和名次。"""

    mid_raw = pd.read_excel(path)
    mid_raw = mid_raw.dropna(how="all")

    cols = list(mid_raw.columns)
    if len(cols) < 12:
        raise ValueError(
            "本期成绩表结构异常，预期至少 12 列（班级/姓名/学号/若干科目/总分等）。"
        )

    class_col = cols[0]
    name_col = cols[1]
    total_col = cols[11]

    df = mid_raw.copy()
    df["班级名称"] = df[class_col]
    df["姓名"] = df[name_col]
    df["期中总分"] = pd.to_numeric(df[total_col], errors="coerce")

    df = df.dropna(subset=["姓名", "期中总分"])

    # 计算每个班的统计信息和班内名次（基于本期总分）
    df["期中班级人数"] = df.groupby("班级名称")["姓名"].transform("count")
    df["期中班级平均分"] = df.groupby("班级名称")["期中总分"].transform("mean")
    df["期中班级最高分"] = df.groupby("班级名称")["期中总分"].transform("max")
    df["期中班级名次"] = df.groupby("班级名称")["期中总分"].rank(ascending=False, method="min")

    return df


class BatchEnvironment(TypedDict):
    eval_df: pd.DataFrame
    eval_feature_cols: list[str]
    rank_df: pd.DataFrame
    class_stats: pd.DataFrame
    mid_df: pd.DataFrame
    extra_midterm_paths: list[str]
    extra_mid_dfs: list[pd.DataFrame]
    template_text: str
    rank_path: str
    midterm_path: str
    eval_path: str


class StudentContext(TypedDict, total=False):
    name: str
    class_name: str
    rank_summary: str
    midterm_summary: str
    mid_subject_detail: str
    eval_text: str
    total_score: float | None
    rank_in_class: int | None
    mid_total_score: float | None


def prepare_batch_environment(
    *,
    rank_file: str | None = None,
    midterm_file: str | None = None,
    eval_file: str | None = None,
    template_file: str | None = None,
    extra_midterm_files: list[str] | None = None,
    extra_eval_files: list[str] | None = None,
) -> BatchEnvironment:
    """读取并整理批量生成所需的所有 DataFrame 与模板内容。"""

    rank_path = rank_file or RANK_FILE
    midterm_path = midterm_file or MIDTERM_FILE
    eval_path = eval_file or EVAL_FILE
    template_path = template_file or TEMPLATE_FILE

    # 1. 读取本期评价表（支持附加往期评价表纵向合并）
    eval_df = pd.read_excel(eval_path)

    if extra_eval_files:
        extra_frames: list[pd.DataFrame] = []
        for p in extra_eval_files:
            if not p:
                continue
            if not os.path.exists(p):
                print(f"警告：额外评价记录表文件不存在，已跳过: {p}")
                continue
            df_extra = pd.read_excel(p)
            extra_frames.append(df_extra)
        if extra_frames:
            eval_df = pd.concat([eval_df] + extra_frames, ignore_index=True, sort=False)

    print("本期评价表列名:", list(eval_df.columns))

    if NAME_COL_EVAL not in eval_df.columns:
        raise ValueError(
            f"在本期评价表中找不到姓名列 '{NAME_COL_EVAL}'，请根据上面打印的列名修改 NAME_COL_EVAL。"
        )

    eval_df["_姓名标准"] = eval_df[NAME_COL_EVAL].astype(str).str.strip()
    if "班级" in eval_df.columns:
        eval_df["_班级标准"] = eval_df["班级"].astype(str).str.strip()
    else:
        eval_df["_班级标准"] = ""

    eval_feature_cols = [
        c for c in eval_df.columns if c not in (NAME_COL_EVAL, "_姓名标准", "_班级标准")
    ]

    # 2. 成长银行积分排行榜
    rank_df = load_rank_dataframe(rank_path)
    print("班级排行榜列名:", list(rank_df.columns))

    # 3. 本期成绩表 + 额外历次成绩单
    mid_df = load_midterm_dataframe(midterm_path)
    print("本期成绩表（抽取后的）列名:", list(mid_df.columns))

    extra_midterm_paths = extra_midterm_files or []
    extra_mid_dfs: list[pd.DataFrame] = []
    for p in extra_midterm_paths:
        if not p:
            continue
        if not os.path.exists(p):
            print(f"警告：额外成绩单文件不存在，已跳过: {p}")
            continue
        df_extra = load_midterm_dataframe(p)
        extra_mid_dfs.append(df_extra)

    template_text = load_template(template_path)

    # 4. 成长银行积分的班级维度统计，用于日常表现的横向对比
    class_stats = (
        rank_df.groupby("班级名称")
        .agg(
            班级人数=("姓名", "count"),
            班级平均分=("总分", "mean"),
            班级最高分=("总分", "max"),
        )
    )

    return BatchEnvironment(
        eval_df=eval_df,
        eval_feature_cols=eval_feature_cols,
        rank_df=rank_df,
        class_stats=class_stats,
        mid_df=mid_df,
        extra_midterm_paths=list(extra_midterm_paths),
        extra_mid_dfs=extra_mid_dfs,
        template_text=template_text,
        rank_path=rank_path,
        midterm_path=midterm_path,
        eval_path=eval_path,
    )


def build_student_context_batch(env: BatchEnvironment, rank_row: pd.Series) -> StudentContext:
    """基于环境与单行排行榜记录，构造该学生的上下文信息。"""

    eval_df = env["eval_df"]
    eval_feature_cols = env["eval_feature_cols"]
    rank_df = env["rank_df"]
    class_stats = env["class_stats"]
    mid_df = env["mid_df"]
    extra_midterm_paths = env["extra_midterm_paths"]
    extra_mid_dfs = env["extra_mid_dfs"]

    name = rank_row["姓名"]
    class_name = rank_row["班级名称"]
    total_score = rank_row["总分"]
    rank_in_class = int(rank_row["名次"]) if not pd.isna(rank_row["名次"]) else None

    # 成长银行积分：班级横向对比描述
    if class_name in class_stats.index:
        stats_row = class_stats.loc[class_name]
        class_size = int(stats_row["班级人数"])
        class_avg = float(stats_row["班级平均分"])
        class_max = float(stats_row["班级最高分"])
    else:
        class_size = None
        class_avg = None
        class_max = None

    if class_size and rank_in_class:
        percentile = rank_in_class / class_size
    else:
        percentile = None

    if class_avg is not None and not pd.isna(total_score):
        diff_from_avg = float(total_score) - class_avg
    else:
        diff_from_avg = None

    rank_desc_parts: list[str] = []
    if class_name:
        rank_desc_parts.append(f"所在班级：{class_name}")
    if class_size:
        rank_desc_parts.append(f"班级人数：{class_size}人")
    if rank_in_class:
        rank_desc_parts.append(f"班级名次：第{rank_in_class}名")
    if not pd.isna(total_score):
        rank_desc_parts.append(f"成长银行积分总分：{total_score}分")
    if percentile is not None:
        if percentile <= 0.1:
            rank_desc_parts.append("成长银行积分大致位于班级前10%，总体处于领先水平")
        elif percentile <= 0.5:
            rank_desc_parts.append("成长银行积分大致位于班级中上游")
        elif percentile <= 0.8:
            rank_desc_parts.append("成长银行积分大致位于班级中下游")
        else:
            rank_desc_parts.append("成长银行积分大致位于班级后20%，在日常表现方面仍有较大提升空间")
    if diff_from_avg is not None:
        if diff_from_avg >= 0:
            rank_desc_parts.append(f"成长银行积分高于班级平均分约{diff_from_avg:.1f}分")
        else:
            rank_desc_parts.append(f"成长银行积分低于班级平均分约{abs(diff_from_avg):.1f}分")
    if class_max is not None and not pd.isna(total_score):
        diff_from_top = class_max - float(total_score)
        if diff_from_top > 0:
            rank_desc_parts.append(f"距离班级最高积分约{diff_from_top:.1f}分")

    rank_summary = "；".join(rank_desc_parts) if rank_desc_parts else "(未能获取该生在成长银行积分上的班级排名信息)"

    # 本期成绩：班级横向对比描述 + 历次考试纵向比较
    mid_rows = mid_df[mid_df["姓名"] == name]
    midterm_summary = "(未能在本期成绩表中找到该生记录)"
    mid_total_score = None
    mid_subject_detail = "(无本期各科成绩数据)"

    if not mid_rows.empty:
        if class_name in mid_rows["班级名称"].values:
            mid_row = mid_rows[mid_rows["班级名称"] == class_name].iloc[0]
        else:
            mid_row = mid_rows.iloc[0]

        mid_total_score = float(mid_row["期中总分"])
        mid_class_size = int(mid_row["期中班级人数"])
        mid_class_avg = float(mid_row["期中班级平均分"])
        mid_class_max = float(mid_row["期中班级最高分"])
        mid_rank_in_class = int(mid_row["期中班级名次"])

        mid_percentile = mid_rank_in_class / mid_class_size if mid_class_size else None
        mid_diff_from_avg = mid_total_score - mid_class_avg
        mid_diff_from_top = mid_class_max - mid_total_score

        mid_desc_parts: list[str] = []
        mid_desc_parts.append(f"本次考试总分：{mid_total_score}分")
        mid_desc_parts.append(f"本次考试班级名次：第{mid_rank_in_class}名（共{mid_class_size}人）")

        if mid_percentile is not None:
            if mid_percentile <= 0.1:
                mid_desc_parts.append("本次总分大致位于班级前10%，学业水平处于领先状态")
            elif mid_percentile <= 0.5:
                mid_desc_parts.append("本次总分大致位于班级中上游，成绩较为稳定")
            elif mid_percentile <= 0.8:
                mid_desc_parts.append("本次总分大致位于班级中下游，有一定提升空间")
            else:
                mid_desc_parts.append("本次总分大致位于班级后20%，需要在学业上投入更多努力")

        if mid_diff_from_avg >= 0:
            mid_desc_parts.append(f"高于班级平均分约{mid_diff_from_avg:.1f}分")
        else:
            mid_desc_parts.append(f"低于班级平均分约{abs(mid_diff_from_avg):.1f}分")

        if mid_diff_from_top > 0:
            mid_desc_parts.append(f"距离班级最高分约{mid_diff_from_top:.1f}分")

        midterm_summary = "；".join(mid_desc_parts)

        subject_items: list[str] = []
        for subj in MIDTERM_SUBJECT_COLS:
            if subj not in mid_row.index:
                continue
            score_val = mid_row[subj]
            if pd.isna(score_val):
                continue

            rank_col = MIDTERM_SUBJECT_RANK_COLS.get(subj)
            rank_text = ""
            if rank_col and rank_col in mid_row.index and not pd.isna(mid_row[rank_col]):
                rank_val = int(mid_row[rank_col])
                rank_text = f"，年级第{rank_val}名"

            full_score = MIDTERM_SUBJECT_FULL_SCORE.get(subj)
            if full_score:
                subject_items.append(f"{subj}: {score_val}分（满分{full_score}分）{rank_text}")
            else:
                subject_items.append(f"{subj}: {score_val}分{rank_text}")

        if subject_items:
            mid_subject_detail = "\n".join(subject_items)

    # 额外历次成绩单：纵向比较
    longitudinal_parts: list[str] = []
    if extra_mid_dfs:
        for path_extra, df_extra in zip(extra_midterm_paths, extra_mid_dfs):
            rows_prev = df_extra[df_extra["姓名"] == name]
            if rows_prev.empty:
                continue
            if class_name in rows_prev["班级名称"].values:
                prev_row = rows_prev[rows_prev["班级名称"] == class_name].iloc[0]
            else:
                prev_row = rows_prev.iloc[0]

            prev_total = float(prev_row["期中总分"])
            prev_class_size = int(prev_row["期中班级人数"])
            prev_rank = int(prev_row["期中班级名次"])
            label = os.path.basename(path_extra)
            longitudinal_parts.append(
                f"{label}: 总分{prev_total}分，班级第{prev_rank}名（共{prev_class_size}人）"
            )

    if longitudinal_parts:
        if midterm_summary == "(未能在本期成绩表中找到该生记录)":
            midterm_summary = "历次考试情况：" + "；".join(longitudinal_parts)
        else:
            midterm_summary = midterm_summary + "；\n历次考试情况：" + "；".join(longitudinal_parts)

    # 日常评价记录
    name_std = str(name).strip()
    class_std = str(class_name).strip() if class_name is not None else ""
    group = eval_df[(eval_df["_姓名标准"] == name_std) & (eval_df["_班级标准"] == class_std)]

    eval_items: list[str] = []
    if not group.empty:
        for _, row in group.iterrows():
            row_pieces: list[str] = []
            for col in eval_feature_cols:
                value = row[col]
                if pd.isna(value):
                    continue
                text = str(value).strip()
                if not text:
                    continue
                if any(k in str(col) for k in ["积分", "分"]):
                    try:
                        num = float(text)
                        row_pieces.append(f"{col}: +{num:g}分")
                        continue
                    except ValueError:
                        pass
                row_pieces.append(f"{col}: {text}")
            if row_pieces:
                eval_items.append("；".join(row_pieces))

    dedup_eval_items = list(dict.fromkeys(eval_items))
    eval_text = "\n".join(dedup_eval_items)

    return StudentContext(
        name=name,
        class_name=class_name,
        rank_summary=rank_summary,
        midterm_summary=midterm_summary,
        mid_subject_detail=mid_subject_detail,
        eval_text=eval_text,
        total_score=float(total_score) if not pd.isna(total_score) else None,
        rank_in_class=rank_in_class,
        mid_total_score=mid_total_score,
    )


def export_results_to_excel(output_rows: list[dict], out_file: str = "评价结果导出20260108.xlsx") -> None:
    """将批量生成的评语结果导出为 Excel 文件。"""

    if not output_rows:
        return

    out_df = pd.DataFrame(output_rows)
    out_df.to_excel(out_file, index=False)
    print(f"所有学生评语已导出到文件：{out_file}")
