"""Inbound/outbound chat channel adapters.

The channel layer deliberately knows nothing about models or tools.  It only
translates platform events to :class:`Utterance` and delivers text replies.
"""

from mechdiagbot.channels.base import ChannelMessage, MessageChannel
from mechdiagbot.channels.bridge import ChannelBridge
from mechdiagbot.channels.onebot import OneBotV11Channel
from mechdiagbot.channels.wechat import WeChatWebhookChannel
from mechdiagbot.channels.server import WebhookServer
from mechdiagbot.channels.telegram import TelegramChannel
from mechdiagbot.channels.discord import DiscordChannel
from mechdiagbot.channels.slack import SlackChannel
from mechdiagbot.channels.feishu import FeishuChannel
from mechdiagbot.channels.dingtalk import DingTalkChannel

__all__ = [
    "ChannelMessage",
    "MessageChannel",
    "ChannelBridge",
    "OneBotV11Channel",
    "WeChatWebhookChannel",
    "WebhookServer",
    "TelegramChannel", "DiscordChannel", "SlackChannel", "FeishuChannel", "DingTalkChannel",
]
