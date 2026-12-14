#!/usr/bin/env python3
"""Run the MechDiagBot's OneBot v11 QQ webhook bridge.

Environment:
  ONEBOT_API_URL   OneBot HTTP API base, default http://127.0.0.1:5700
  ONEBOT_TOKEN     Optional OneBot access token
  MECHDIAGBOT_MACHINE_ID   Telemetry machine id, default cat-306-demo
  MECHDIAGBOT_CONFIG_PATH  Optional runtime config JSON
  MECHDIAGBOT_WEBHOOK_HOST Host to bind, default 127.0.0.1
  MECHDIAGBOT_WEBHOOK_PORT Port to bind, default 8088
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# 源码布局：允许 `uv run python scripts/qq-channel.py` 直接运行，无需安装。
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from mechdiagbot.bootstrap import build_demo_app
from mechdiagbot.channels import ChannelBridge, OneBotV11Channel, WebhookServer


async def main() -> None:
    config = os.getenv("MECHDIAGBOT_CONFIG_PATH")
    app = build_demo_app(config_path=Path(config) if config else None)
    channel = OneBotV11Channel(
        os.getenv("ONEBOT_API_URL", "http://127.0.0.1:5700"),
        access_token=os.getenv("ONEBOT_TOKEN"),
    )
    server = WebhookServer(ChannelBridge(app, machine_id=os.getenv("MECHDIAGBOT_MACHINE_ID", "cat-306-demo")))
    server.route("/qq", channel)
    await server.start(os.getenv("MECHDIAGBOT_WEBHOOK_HOST", "127.0.0.1"), int(os.getenv("MECHDIAGBOT_WEBHOOK_PORT", "8088")))
    print("QQ webhook listening on /qq")
    try:
        await server.serve_forever()
    finally:
        await server.close()
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
