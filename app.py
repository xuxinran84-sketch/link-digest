"""链接摘要对比表：Streamlit 网页版。

抓取、内容过少检测、摘要、Markdown 渲染全部复用 fetch.py（见 process_link /
render_report）；这里只负责输入、进度展示、表格与页面内的结果缓存。
"""

import os

import streamlit as st
from dotenv import load_dotenv

from fetch import format_points, process_link, render_report

MAX_LINKS = 5
ROWS_KEY = "rows"
URLS_KEY = "urls"
MARKDOWN_KEY = "markdown"

st.set_page_config(page_title="链接摘要对比表", page_icon="🔗", layout="wide")
load_dotenv()  # fetch.py 导入时已读过一次；这里再读，方便运行中新写 .env

st.title("链接摘要对比表")

if not os.getenv("DEEPSEEK_API_KEY"):
    st.error(
        "没读到 DEEPSEEK_API_KEY：请在项目根目录的 .env 里写入 "
        "DEEPSEEK_API_KEY=sk-... ，保存后刷新页面。没有密钥时每条都会记为 FAILED。"
    )

raw = st.text_area("网址列表", placeholder="每行一个网址，最多 5 个", height=150)

urls = [line.strip() for line in raw.splitlines() if line.strip()]
if len(urls) > MAX_LINKS:
    st.warning(f"最多处理 {MAX_LINKS} 个链接，已截断后面的 {len(urls) - MAX_LINKS} 个")
    urls = urls[:MAX_LINKS]

if st.button("开始生成", type="primary", disabled=not urls):
    total, rows = len(urls), []
    bar = st.progress(0.0, text=f"准备处理 {total} 个链接…")

    for index, url in enumerate(urls, start=1):
        bar.progress((index - 1) / total, text=f"第 {index}/{total} 个：正在抓取…")
        rows.append(process_link(index, url))  # 单条失败只写进该行状态，不中断
        bar.progress(index / total, text=f"第 {index}/{total} 个：完成")

    bar.empty()

    # 结果存进 session_state：页面重跑（比如点下载）时直接复用，不再调 API
    st.session_state[ROWS_KEY] = rows
    st.session_state[URLS_KEY] = tuple(urls)
    st.session_state[MARKDOWN_KEY] = render_report(rows)  # 时间戳只取一次，重跑不抖动

rows = st.session_state.get(ROWS_KEY)
if not rows:
    st.caption("填入网址后点“开始生成”。")
    st.stop()

if tuple(urls) != st.session_state.get(URLS_KEY):
    st.info("输入已改动，点“开始生成”才会重新抓取；下面是上一次的结果。")

st.dataframe(
    [
        {
            "序号": row["index"],
            "标题": row["title"],
            "一句话摘要": row["summary"],
            "3 个要点": format_points(row["points"]),
            "状态": row["status"],
        }
        for row in rows
    ],
    hide_index=True,
    width="stretch",
)

st.download_button(
    "下载 Markdown",
    data=st.session_state.get(MARKDOWN_KEY, ""),
    file_name="report.md",
    mime="text/markdown",
)
