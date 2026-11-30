import datetime
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

LINKS_FILE = "links.txt"
TIMEOUT = 15
PREVIEW_LEN = 200
THIN_MIN_CHARS = 300
THIN_TEMPLATE_MAX_CHARS = 800
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}
REMOVE_TAGS = ["script", "style", "nav", "footer"]
# 正文优先取这两类 meta：顺序即优先级
DESCRIPTION_META = (
    {"name": re.compile(r"^description$", re.IGNORECASE)},
    {"property": re.compile(r"^og:description$", re.IGNORECASE)},
)

REPORT_FILE = "report.md"
REPORT_TITLE = "# 网页抓取与摘要报告"
REPORT_TABLE_HEAD = [
    "| 序号 | 标题 | 一句话摘要 | 3 个要点 | 状态 |",
    "| --- | --- | --- | --- | --- |",
]
CIRCLED = "①②③"

# 从粘贴的分享文字里抠链接：只认 URL 允许的 ASCII 字符，中文和空格自然成为结束符
URL_PATTERN = re.compile(
    r"https?://[\w\-.~:/?#\[\]@!$&'()*+,;=%]+", re.IGNORECASE | re.ASCII
)
URL_TRAILING_CHARS = ".,;:!?'\"`"  # 粘在链接后面、永远不属于链接的标点
URL_CLOSERS = {")": "(", "]": "[", "}": "{"}  # 分享文字常把链接包在括号里

API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
MAX_BODY_CHARS = 3000
SUMMARY_PROMPT = (
    "你是网页摘要助手。阅读下面的网页正文，只返回 JSON，不要任何多余文字、解释或代码块标记。\n"
    '格式：{"summary": "一句话摘要", "points": ["要点1", "要点2", "要点3"]}\n'
    "要求：\n"
    "1. 摘要不超过 40 字；points 最多 3 个，每个不超过 20 字。\n"
    "2. 只提取正文本身的观点、事实和信息，不要复述标题、导航或页面结构。\n"
    "3. 禁止把播放量、点赞数、视频时长、UP主名字、发布时间、评论数这类元数据当要点。\n"
    "4. 只有当正文确实是导航/列表/空壳时才返回空要点；正常文章必须有 3 个要点。"
)


def load_links(path):
    """读 links.txt，每行一个网址，跳过空行。"""
    if not Path(path).exists():
        raise FileNotFoundError(f"找不到 {path}，请先创建并写入网址")

    links = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            url = line.strip()
            if url:
                links.append(url)
    return links


def clean_text(text):
    """把多行文本压成一行，去掉多余空白。"""
    lines = [line.strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line)


def extract_url(line):
    """从一行文本里提取第一个 http/https 链接；提取不到返回 None。

    用户常把“标题 + 链接 + 一句话”整段粘进来，所以先按 URL 允许的字符整段取出
    （中文、空格、全角标点都会自然终结匹配），再去掉粘贴文字常带的收尾标点；
    右括号只在没有配对时才去掉，避免砍掉维基类链接自带的 “(...)”。
    """
    match = URL_PATTERN.search(line or "")
    if not match:
        return None

    url = match.group(0).rstrip(URL_TRAILING_CHARS)
    while url and url[-1] in URL_CLOSERS:
        if url.count(url[-1]) <= url.count(URL_CLOSERS[url[-1]]):
            break
        url = url[:-1].rstrip(URL_TRAILING_CHARS)
    return url


def extract_description(soup):
    """取 <meta name="description"> 或 <meta property="og:description"> 的内容；都没有返回空串。"""
    for attrs in DESCRIPTION_META:
        tag = soup.find("meta", attrs=attrs)
        if tag:
            content = clean_text(tag.get("content") or "")
            if content:
                return content
    return ""


def extract_page(html):
    """从 HTML 里提取标题和正文纯文本。

    正文照旧取整页文本（先去掉 script/style/nav/footer）；只有当整页文本短于
    THIN_MIN_CHARS 时，才把 meta description / og:description 补在正文前面——
    这种页面多是正文靠 JS 渲染，站点自己写的概述比一段残缺文本更有信息。
    正文够长时完全忽略 meta description，避免它把真实正文挤掉。
    """
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(REMOVE_TAGS):
        tag.decompose()

    title = clean_text(soup.title.get_text()) if soup.title else ""
    if not title:
        title = "(无标题)"

    body = clean_text(soup.get_text(separator="\n"))
    if len(body) >= THIN_MIN_CHARS:
        return title, body

    description = extract_description(soup)
    if not description:
        return title, body
    return title, f"{description}\n{body}" if body else description


def fetch_one(url):
    """抓取一个网址，返回 (标题, 正文)。出错时抛异常。"""
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding
    return extract_page(resp.text)


def detect_thin(body):
    """只看正文本身的信号，判断是否"内容过少"：返回原因字符串，正常时返回空串。

    两档判定，互不叠加：
    - 字数 < 300：直接 THIN（工具页/登录墙/JS 渲染都长这样）；
    - 300 ≤ 字数 < 800 且含 "{{" / "}}"：THIN（模板残留通常没被渲染成正文）。
    字数 ≥ 800 时不再看模板符号，避免误伤正文里本来就带模板语法的长页面。
    """
    if len(body) < THIN_MIN_CHARS:
        return f"正文仅 {len(body)} 字，可能是工具页/需登录/JS 渲染之一"
    if len(body) < THIN_TEMPLATE_MAX_CHARS and ("{{" in body or "}}" in body):
        return "疑似前端模板残留"
    return ""


def summarize(title, body):
    """让模型给正文做摘要 + 3 个要点，返回 (摘要, 要点列表)。"""
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("没读到 DEEPSEEK_API_KEY（检查 .env）")

    text = body[:MAX_BODY_CHARS]  # 太长就截断，避免超出上下文
    body_payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SUMMARY_PROMPT},
            {"role": "user", "content": f"标题：{title}\n\n正文：{text}"},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=body_payload,
        timeout=60,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        print(f"    原始返回：{content}")
        raise ValueError("模型返回的不是合法 JSON")

    summary = str(data.get("summary", "")).strip()
    raw_points = data.get("points") or []
    if isinstance(raw_points, str):
        raw_points = [raw_points]
    points = [str(p).strip() for p in raw_points if str(p).strip()]
    if not summary:
        print(f"    原始返回：{content}")
        raise ValueError("JSON 里缺 summary")
    return summary, points[:3]


def escape_cell(text):
    """表格单元格里的竖线和换行会撑坏 Markdown 表格。"""
    return text.replace("|", "／").replace("\n", " ").replace("\r", " ").strip()


def format_points(points):
    """把要点连成一行：①… ②… ③…"""
    return " ".join(f"{CIRCLED[i]}{point}" for i, point in enumerate(points[:len(CIRCLED)]))


def process_link(index, line):
    """处理一条输入：提取链接 → 抓取 → 内容过少检测 → 摘要，返回一条结构化结果。

    单条出错不抛异常，只把原因写进 status（与 report.md 的约定一致）：
    输入里提取不到链接、或提取到的不是 http(s) 链接时，status 记
    "FAILED 没有识别到有效链接"，绝不把用户原文当 URL 传给 requests；
    抓取失败时 title 填链接，摘要失败时 title 保留页面标题；模型没给要点时
    status 记 "OK 无要点"，摘要照常保留。
    返回 dict：index / url / title / summary / points / status，
    另附 body_len、preview、thin_reason 供命令行打印日志。
    """
    url = extract_url(line)
    result = {
        "index": index,
        "url": url or "",
        "title": url or line,
        "summary": "",
        "points": [],
        "status": "OK",
        "body_len": 0,
        "preview": "",
        "thin_reason": "",
    }

    if not url or not url.lower().startswith(("http://", "https://")):
        # 提取不到链接、或不是 http(s)：只标这一行失败，其他行照常处理。
        # 这里绝不能把原文（可能全是中文）当 URL 传下去，否则 requests 会抛
        # UnicodeEncodeError: 'latin-1' codec can't encode ...
        result["status"] = "FAILED 没有识别到有效链接"
        return result

    # 非 ASCII 字符（中文/空格等）先做百分号编码，requests 只接受 ASCII 的 URL
    safe_url = quote(url, safe=":/?&=#%")
    try:
        title, body = fetch_one(safe_url)
    except Exception as exc:
        result["status"] = f"FAILED {type(exc).__name__}: {exc}"
        return result

    result.update(title=title, body_len=len(body), preview=body[:PREVIEW_LEN])
    result["thin_reason"] = detect_thin(body)

    if not body.strip():
        # 正文为空时摘要没有输入，直接记录信号，不去调用模型
        result["status"] = f"THIN {result['thin_reason']}"
        return result

    try:
        result["summary"], result["points"] = summarize(title, body)
    except Exception as exc:
        result["status"] = f"FAILED {type(exc).__name__}: {exc}"
        return result

    if result["thin_reason"]:
        result["status"] = f"THIN {result['thin_reason']}"
    # 模型给了摘要却没给要点：不算失败，标出来即可
    if not result["points"]:
        result["status"] = "OK 无要点"
    return result


def render_report(rows, generated_at=None):
    """把结果行渲染成 Markdown 文本（格式与 report.md 一致），不落盘。"""
    now = generated_at or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [REPORT_TITLE, "", f"生成时间：{now}", ""] + REPORT_TABLE_HEAD

    for row in rows:
        lines.append(
            f"| {row['index']} | {escape_cell(row['title'])} | {escape_cell(row['summary'])} "
            f"| {escape_cell(format_points(row['points']))} | {escape_cell(row['status'])} |"
        )

    return "\n".join(lines) + "\n"


def write_report(rows):
    """把结果写成 report.md（Markdown 表格）。"""
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(render_report(rows))
    print(f"\n已写入 {REPORT_FILE}")


def main():
    links = load_links(LINKS_FILE)
    if not links:
        print("links.txt 里没有可用的网址")
        return

    rows = []

    for index, url in enumerate(links, start=1):
        result = process_link(index, url)
        rows.append(result)

        if result["body_len"]:
            print(f"{index} | {result['title']} | {result['body_len']} 字 | {result['preview']}")
        if result["thin_reason"]:
            print(f"    THIN：{result['thin_reason']}")

        if result["summary"]:
            print(f"    摘要：{result['summary']}")
            for n, point in enumerate(result["points"], start=1):
                print(f"    要点{n}：{point}")
        elif result["status"].startswith("FAILED"):
            failed_at = "摘要生成" if result["body_len"] else url
            reason = result["status"].split(" ", 1)[1]
            print(f"{index} | FAILED | {failed_at} | {reason}")
        else:
            print("    跳过摘要：正文为空")

    write_report(rows)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
