#!/usr/bin/env python3
"""MechDiagBot 源码启动器（uv 工作流唯一入口）。

    uv run python run.py              # CLI 对话
    uv run python run.py ui [...]     # 调试 Web UI
    uv run python run.py voice [...]  # 实时语音对话

所有剩余参数原样传给对应入口，例如：

    uv run python run.py ui --scenario coolant-overheat --phase 2
    uv run python run.py voice --list-devices

请在项目根目录执行，配置默认读取 runtime/runtime-config.json。
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_COMMANDS = ("cli", "ui", "voice")
_HELP = """\
用法：uv run python run.py [cli|ui|voice] [参数...]

  cli    终端对话（默认）
  ui     本地调试 Web UI，默认 http://127.0.0.1:8765/
  voice  实时语音对话，需要 uv sync --extra voice

示例：
  uv run python run.py
  uv run python run.py ui --scenario hydraulic-pressure-drift
  uv run python run.py voice --list-devices
"""


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] in {"-h", "--help"}:
        print(_HELP, end="")
        return 0

    if argv and argv[0] in _COMMANDS:
        command, rest = argv[0], argv[1:]
    else:
        command, rest = "cli", argv
    sys.argv = [sys.argv[0], *rest]

    if command == "ui":
        from mechdiagbot.debug_ui import main as entry
    elif command == "voice":
        from mechdiagbot.voice.__main__ import main as entry
    else:
        from mechdiagbot.__main__ import main as entry

    result = entry()
    return 0 if result is None else int(result)


if __name__ == "__main__":
    raise SystemExit(main())
