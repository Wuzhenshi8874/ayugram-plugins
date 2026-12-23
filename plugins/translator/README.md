# 🌐 AI 翻译增强插件 (`Translator.plugin`)

> 当前版本：**`v1.8.1`** · 适用客户端：**AyuGram / exteraGram (`>= 11.12.0`)**  
> 本插件是基于原作者 **`@luvztroy`** 的 `Translator` 插件进行的二次修改与稳定性优化（Fork），完整保留原作者署名。

保留 Telegram / AyuGram **原生翻译白光动画与交互手感**，支持 **Google 翻译（双接口容灾）、自定义 OpenAI 兼容 AI、DeepL、Yandex 与 Telegram 原生翻译**，把整段翻译、单条翻译、双语对照与 AI 模型切换都做得稳、快、简单！✨

* 📥 **一键下载插件**：[`Translator.plugin`](https://github.com/Wuzhenshi8874/ayugram-plugins/raw/translator-v1.8.1/plugins/translator/Translator.plugin) · [查看 Release 发布页](https://github.com/Wuzhenshi8874/ayugram-plugins/releases/tag/translator-v1.8.1)
* 📖 **完整介绍、上手教程与常见问题**：请查看仓库根目录的 [项目主说明 README](../../README.md)
* 🧪 **自动化测试**：[`tests/test_translator.py`](../../tests/test_translator.py)

## ✨ 核心亮点速览

* 🔄 **五大引擎随心切**：Google 翻译（免费免配置 + 双接口自动容灾）、自定义 AI（内置 **DeepSeek / OpenAI / Gemini / 硅基流动 / OpenRouter / Groq / 本地 Ollama** 7 套稳定官方地址，配合 `/v1/models` 动态拉取模型）、DeepL（自动识别免费版 `:fx` / 专业版）、Yandex、Telegram 原生翻译。
* 🌗 **双语对照秒切换**：支持「仅译文 / 原文在上 / 译文在上」三种显示模式；缓存只存纯译文，切换双语模式**零额外请求、秒级刷新**。
* 🛡️ **稳如老狗的基础加固**：AI `429/5xx` 自动退避与共享冷却、超长消息自动分段翻译、自动清理思考模型 `<think>/<thought>` 标签与多余代码块、自动适配禁用 `temperature` 的推理模型、AI / DeepL 故障无缝回退 Google（且不污染 AI 缓存）。
* 🧠 **懂中英混排，不乱翻译**：默认跳过中文消息，且能识别中文句子里夹带 1~2 个英文词/品牌词（如 `"去 Starbucks 喝咖啡"`）不浪费额度；长按手动点「翻译消息」则始终跟随当前引擎、绝不误拦。
* ⚡ **极简设置 + 零卡顿**：主屏只保留最常用选项，其余折叠进 3 个清爽子页面；日志后台线程异步写入插件私有目录，滑屏零掉帧且自动脱敏所有 API Key。

## 💬 聊天框快捷指令（发送不会真发出去）

| 指令 | 作用 |
| :--- | :--- |
| `!trbi` | 一键循环切换显示模式（仅译文 → 原文在上 → 译文在上） |
| `!trgoogle` / `!trai` / `!trdeepl` / `!tryandex` / `!trtg` | 秒切对应翻译引擎 |
| `!trclear` | 立即清空本地翻译缓存 |
| `!debug` | 开关详细调试日志 |
