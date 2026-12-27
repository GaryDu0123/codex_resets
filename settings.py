# 每隔多少秒检查一次。网站接口本身缓存 60 秒, 设得更小没有意义
POLL_SECONDS = 60

# 访问 codex-resets.com 用的代理, 例如 "http://127.0.0.1:7890"; None 表示使用系统代理设置
PROXY_URL = None

# 图片和文字中显示的时区
TIMEZONE = "Asia/Shanghai"
TIMEZONE_NAME = "北京时间"

# 只推送最近多少小时内公布的重置, 避免 bot 长时间离线后补发旧消息
MAX_AGE_HOURS = 24

# 各群的默认设置, 群管理员可以用"codex重置设置"为本群单独修改
DEFAULTS = {
    "mode": "图片",     # 推送形式: "图片" 或 "文字"
    "tweet": True,      # 显示源推文(原文、中文翻译和链接)
    "scheduled": True,  # 推送官方预告
    "watch": False,     # 推送网站的 AI 预测, 不一定准确
}
