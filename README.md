# 网页抓取与摘要报告

抓取网页正文，调用 DeepSeek 生成"一句话摘要 + 3 个要点"，输出成一张可对照的 Markdown 表格。

**在线体验：<https://link-digest.streamlit.app>** —— 打开就能用，无需安装、无需配置。

支持两种用法：
- **网页版**：粘贴链接，即时看到卡片/表格，可下载 Markdown
- **命令行版**：读 `links.txt`，生成 `report.md`

![示例输出](preview.png)

## 环境要求

- Python 3.8 及以上（已在 3.11.9 验证）
- 依赖：`requests`、`beautifulsoup4`、`python-dotenv`

```bash
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install requests beautifulsoup4 python-dotenv
```
> 若提示找不到 `python` 命令，改用 `py -m venv .venv` 创建环境。

## 配置

在项目根目录（与 `fetch.py` 同级）新建 `.env` 文件，写入一行：

```
DEEPSEEK_API_KEY=sk-你的密钥
```

- 变量名固定为 `DEEPSEEK_API_KEY`，`fetch.py` 启动时用 `load_dotenv()` 读取；直接在系统环境变量里设置同名变量同样生效。
- 密钥获取：<https://platform.deepseek.com/api_keys>（注册后创建 API Key）。
- 读不到密钥时不会崩溃，但每条都会记为 `FAILED RuntimeError: 没读到 DEEPSEEK_API_KEY（检查 .env）`。

## 使用步骤

1. 编辑 `links.txt`，**每行一个网址**，空行会被跳过（不以 `#` 支持注释，注释行会当作网址去抓取）。
2. 运行脚本：

   ```bash
   python fetch.py
   ```
   > 若提示找不到 `python`，改用 `.\.venv\Scripts\python.exe fetch.py`

3. 终端会实时打印 `序号 | 标题 | 正文字数 | 正文前 200 字` 及摘要，跑完后打开根目录的 `report.md`。

## 输出示例

`report.md` 形如（失败条目不中断脚本：抓取失败时标题列填网址，摘要失败时填页面标题，要点列留空，状态列写 `FAILED 异常类型: 原因`）：

```
# 网页抓取与摘要报告

生成时间：2026-11-29 03:48:03

| 序号 | 标题 | 一句话摘要 | 3 个要点 | 状态 |
| --- | --- | --- | --- | --- |
| 1 | About Python™ ／ Python.org | Python官网介绍其强大、快速、易学、开源等特点 | ①强大快速、跨平台、易学开源 ②提供初学者指南与丰富文档 ③PyPI海量模块支持多领域应用 | OK |
| 2 | Python3 教程 ／ 菜鸟教程 | 菜鸟教程Python3教程，涵盖基础语法到高级应用及常用模块。 | ①Python3不向下兼容Python2 ②2020年起Python2停止更新 ③教程含基础语法与高级模块 | OK |
```

## 已知限制

- 正文是整页纯文本，只移除了 `script`、`style`、`nav`、`footer`，因此导航、侧边栏、版权声明等噪声可能混入摘要，长页面的有效内容也可能被挤到截断点之后。
- 摘要只取正文前 3000 字符（`MAX_BODY_CHARS`），超长页面后半部分不参与摘要。
- 单个网址抓取超时 15 秒、摘要请求超时 60 秒；反爬、需要登录、JS 渲染的站点会失败并在表格中标记 `FAILED`，不会自动重试。
- 状态列有三种取值：`OK` / `THIN` / `FAILED`；`THIN` 表示正文过少（< 300 字）或疑似前端模板残留（< 800 字且含 `{{` / `}}`），内容可能不适合摘要（正文非空时仍照常生成摘要）。
- 抖音（`v.douyin.com`）、小红书、需要登录或强 JS 渲染的站点暂不支持，会标记为 `FAILED` / `THIN`。
- 每次运行都会完整覆盖 `report.md`，历史结果不保留。

## 网页版部署

线上版本跑在 Streamlit Community Cloud，连的是本仓库的 `main` 分支，入口文件 `app.py`。

- API Key 存在 Streamlit 的 **Secrets** 里（`DEEPSEEK_API_KEY = "sk-..."`），不进代码、不进仓库。
- 每人每天 3 次免费生成额度（按浏览器会话计，换设备/刷新会重置）。
- 代码 push 到 `main` 后云端自动重新部署；改了 Secrets 后需要在后台 Reboot 才生效。
