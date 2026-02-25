"""简单的 SQLite 持久层，用于存储和读取评语历史记录。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable, Dict, Any, List

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """初始化数据库和表结构。"""

    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                class_name TEXT,
                class_rank INTEGER,
                bank_total REAL,
                bank_summary TEXT,
                midterm_total REAL,
                midterm_summary TEXT,
                comment TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime'))
            )
            """
        )
        conn.commit()

        # 尝试为已有表补充教师评价和 LLM 理由字段（重复执行时忽略错误）
        try:
            conn.execute("ALTER TABLE evaluations ADD COLUMN teacher_comment TEXT")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE evaluations ADD COLUMN llm_reason TEXT")
        except sqlite3.OperationalError:
            pass

        conn.commit()


def save_evaluations(rows: Iterable[Dict[str, Any]]) -> None:
    """批量写入评语记录。rows 结构应与 graph/generator 返回的行结构兼容。"""

    with _get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO evaluations (
                name, class_name, class_rank,
                bank_total, bank_summary,
                midterm_total, midterm_summary,
                comment, teacher_comment, llm_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r.get("姓名"),
                    r.get("班级名称"),
                    r.get("班级名次"),
                    r.get("成长银行总积分"),
                    r.get("成长银行横向对比摘要"),
                    r.get("期中总分"),
                    r.get("期中横向对比摘要"),
                    r.get("评语"),
                    r.get("教师评价"),
                    r.get("评语理由"),
                )
                for r in rows
            ],
        )
        conn.commit()


def save_evaluation(row: Dict[str, Any]) -> None:
    """写入单条评语记录，若该学生已有记录则覆盖最新一条。"""

    name = row.get("姓名")
    class_name = row.get("班级名称")

    with _get_conn() as conn:
        # 先删除该学生在该班级下的历史记录，再插入新记录
        conn.execute(
            "DELETE FROM evaluations WHERE name = ? AND (class_name IS ? OR class_name = ?)",
            (name, class_name, class_name),
        )
        conn.execute(
            """
            INSERT INTO evaluations (
                name, class_name, class_rank,
                bank_total, bank_summary,
                midterm_total, midterm_summary,
                comment, teacher_comment, llm_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("姓名"),
                row.get("班级名称"),
                row.get("班级名次"),
                row.get("成长银行总积分"),
                row.get("成长银行横向对比摘要"),
                row.get("期中总分"),
                row.get("期中横向对比摘要"),
                row.get("评语"),
                row.get("教师评价"),
                row.get("评语理由"),
            ),
        )
        conn.commit()


def append_evaluation(row: Dict[str, Any]) -> None:
    """追加写入单条评语记录，不删除历史记录。

    用于批量生成场景，每次生成一个学生的评语就立即插入一行，
    以便前端可以通过 /api/history 及时看到最新结果。
    """

    with _get_conn() as conn:
        conn.execute(
            """
            INSERT INTO evaluations (
                name, class_name, class_rank,
                bank_total, bank_summary,
                midterm_total, midterm_summary,
                comment, teacher_comment, llm_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("姓名"),
                row.get("班级名称"),
                row.get("班级名次"),
                row.get("成长银行总积分"),
                row.get("成长银行横向对比摘要"),
                row.get("期中总分"),
                row.get("期中横向对比摘要"),
                row.get("评语"),
                row.get("教师评价"),
                row.get("评语理由"),
            ),
        )
        conn.commit()


def list_evaluations(limit: int = 200) -> List[Dict[str, Any]]:
    """按时间倒序读取最近若干条评语记录。"""

    with _get_conn() as conn:
        cur = conn.execute(
            """
            SELECT
                id,
                name AS 姓名,
                class_name AS 班级名称,
                class_rank AS 班级名次,
                bank_total AS 成长银行总积分,
                bank_summary AS 成长银行横向对比摘要,
                midterm_total AS 期中总分,
                midterm_summary AS 期中横向对比摘要,
                comment AS 评语,
                teacher_comment AS 教师评价,
                llm_reason AS 评语理由,
                created_at
            FROM evaluations
            ORDER BY datetime(created_at) DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cur.fetchall()

    return [dict(r) for r in rows]


def delete_evaluation_by_id(eval_id: int) -> bool:
    """根据主键 ID 删除一条评语记录，返回是否实际删除了记录。"""

    with _get_conn() as conn:
        cur = conn.execute("DELETE FROM evaluations WHERE id = ?", (eval_id,))
        conn.commit()
        return cur.rowcount > 0
