#!/usr/bin/env python3
"""命令行批量生成评语：不启动 Web、不写 SQLite，仅生成 Excel。

在项目根目录执行：
    python scripts/run_batch.py
"""

import sys
from pathlib import Path

# 保证从项目根目录可找到 graph / app
_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from app.generator import generate_student_comments


def main() -> None:
    generate_student_comments()
    print("批量生成完成，结果已写入 评价结果导出20260108.xlsx")


if __name__ == "__main__":
    main()
