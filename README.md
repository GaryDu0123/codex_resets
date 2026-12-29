# codex_resets

适用于 [HoshinoBot](https://github.com/Ice9Coffee/HoshinoBot) 的 Codex 额度重置提醒插件：监视 [codex-resets.com](https://codex-resets.com)，在 Codex 额度重置或官方预告重置时，推送图片或文字到 QQ 群。

## 效果预览

![推送图片总览](preview/overview.jpg)

从左到右：常规重置、备用重置、官方预告、AI 预测、当前状态。后两张是关闭源推文的效果，AI 预测的概率和时间为示例数据。

<details>
<summary>文字推送</summary>

```
【Codex】额度已重置
常规重置，用量自动恢复，无需操作

公布时间：12月27日 周日 09:20（北京时间，太平洋时间为 12月26日 17:20）
下次预告：12月28日 周一 08:00 前（北京时间，约 1 小时内，常规重置）
累计重置 80 次，距上一次 1.1 天，平均间隔 5.9 天，最长等待 67.7 天

源推文 @thsottiaux
@YvonneL_YL Was stuck, got through
译文：@YvonneL_YL 卡住了，通过了
https://x.com/thsottiaux/status/2136995593327456383
```

</details>

## 功能

- 额度重置后自动推送，官方预告重置时提前提醒
- 图片包含重置类型、时间、下次预告、统计和近 90 天记录，也可以改为文字推送
- 可以显示源推文的原文、中文翻译和链接
- 随时查询当前状态和最近的重置记录
- 每个群单独订阅和设置

## 安装

1. 在 HoshinoBot 的根目录下载本插件：

   ```
   git clone https://github.com/GaryDu0123/codex_resets.git hoshino/modules/codex_resets
   ```

2. 在 HoshinoBot 的 Python 环境里安装依赖：

   ```
   pip install -r hoshino/modules/codex_resets/requirements.txt
   ```

3. 在 `hoshino/config/__bot__.py` 的 `MODULES_ON` 中加入：

   ```python
   'codex_resets',
   ```

4. 重启 HoshinoBot，在需要推送的群里发送 `订阅codex重置`。

### 环境要求

- Python 3.8+
- 能够访问 `https://codex-resets.com`，无法直连时在配置中填写代理。不需要 API key

## 指令

指令仅在群聊中有效。

### 查询

| 指令 | 说明 |
|---|---|
| `codex重置` | 查看当前状态，也可以发送 `codex重置了吗` |
| `codex重置记录` | 查看最近 10 次重置 |
| `codex重置设置` | 查看本群设置 |

### 订阅与设置

需要群管理员权限。

| 指令 | 说明 | 默认 |
|---|---|---|
| `订阅codex重置` | 开始推送到本群 | |
| `取消订阅codex重置` | 停止推送 | |
| `codex重置设置 图片/文字` | 推送形式 | 图片 |
| `codex重置设置 推文 开/关` | 是否显示源推文 | 开 |
| `codex重置设置 预告 开/关` | 是否推送官方预告 | 开 |
| `codex重置设置 预测 开/关` | 是否推送 AI 预测 | 关 |
| `codex重置测试` | 用最近一次重置演示推送效果 | |

多项设置可以一起修改，如 `codex重置设置 文字 预测开`。

## 推送类型

| 类型 | 说明 |
|---|---|
| 常规重置 | 用量自动恢复 |
| 备用重置 | 即 banked reset，获得一次可用的重置，需在过期前到 Codex 中手动使用 |
| 官方预告 | 官方公布了下一次重置；预计时间变动 30 分钟以上时会再次推送 |
| AI 预测 | 网站用 AI 分析推文得出，不一定准确 |

## 配置

修改 `settings.py`，重启后生效：

```python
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
```

## 说明

- 服务名为 `codex-resets`，默认开启，可用 HoshinoBot 的服务管理功能按群开关。开启后仍需订阅才会推送。
- 订阅、设置和推送记录都保存在插件目录的 `data` 文件夹。更新或重装插件前请先备份。
- bot 离线期间的重置会在重新连接后补推，公布超过 24 小时的除外。
- 图片发送失败时会改发文字。
- 源推文只有文字，没有配图和引用，因为 X 不允许未登录的程序读取推文。
- 中文翻译来自 codex-resets.com。新推文还没有翻译时，会多等约一分钟再推送。
- 背景图由 `tools/make_scenes.py` 生成，想更换时可以修改并运行它。

## 鸣谢

- [Codex Resets](https://codex-resets.com)：重置数据和推文翻译
- [HoshinoBot](https://github.com/Ice9Coffee/HoshinoBot)

## 字体许可

内置字体 Noto Sans SC 和 JetBrains Mono 使用 [SIL Open Font License 1.1](https://openfontlicense.org)，只保留了部分字符。
