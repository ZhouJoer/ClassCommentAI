"""应用层 API：为外部代码提供统一的评语生成接口。

当前实现直接复用 llm.py 中的实现，后续如果要进一步拆分逻辑，
优先在本模块中新增/重构，再通过 app.__init__ 对外暴露。
"""

from graph import generate_student_comments, generate_student_comment_by_name

__all__ = [
    "generate_student_comments",
    "generate_student_comment_by_name",
]
