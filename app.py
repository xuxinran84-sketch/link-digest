"""链接摘要对比表：Streamlit 网页版。

抓取、内容过少检测、摘要、Markdown 渲染全部复用 fetch.py（见 process_link /
render_report）；这里只负责输入、进度、卡片/表格两种视图与页面内的结果缓存。
"""

import datetime
import html
import os

import streamlit as st
from dotenv import load_dotenv

from fetch import format_points, process_link, render_report

MAX_LINKS = 5
ROWS_KEY = "rows"
URLS_KEY = "urls"
MARKDOWN_KEY = "markdown"
VIEW_CARDS = "卡片（手机友好）"
VIEW_TABLE = "表格（桌面）"
STATUS_COLORS = {"OK": "#1f883d", "THIN": "#bc4c00", "FAILED": "#cf222e"}
DAILY_LIMIT = 3
QUOTA_DATE_KEY = "quota_date"
QUOTA_USED_KEY = "quota_used"


def get_api_key():
    """读 DeepSeek 密钥：优先 Streamlit Secrets（云端），其次环境变量（本地 .env）。

    没有 secrets.toml 时访问 st.secrets 本身就会抛异常，所以整段兜住；都拿不到返回 None。
    拿到后统一写回 os.environ：fetch.summarize() 是从环境变量取 key 的，
    这样“只在 Secrets 里配 key”的云端也能正常调模型。
    """
    try:
        key = st.secrets["DEEPSEEK_API_KEY"]
    except Exception:  # 没有 secrets.toml，或文件里没有这个键
        key = None
    if not key:
        key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        return None
    os.environ["DEEPSEEK_API_KEY"] = key
    return key


def daily_used():
    """今天已经用掉的生成次数；日期变了（跨天）就重置为 0。"""
    today = datetime.date.today().isoformat()
    if st.session_state.get(QUOTA_DATE_KEY) != today:
        st.session_state[QUOTA_DATE_KEY] = today
        st.session_state[QUOTA_USED_KEY] = 0
    return st.session_state[QUOTA_USED_KEY]


def bump_daily_used():
    """真正开始一次生成时记一次账。"""
    st.session_state[QUOTA_USED_KEY] = daily_used() + 1


def show_status(status):
    """状态一行：OK 绿 / THIN 橙 / FAILED 红，失败原因跟在标签后面。"""
    kind = status.split(" ", 1)[0]
    color = STATUS_COLORS.get(kind, "#6b7280")
    badge = (
        f'<span style="background:{color};color:#fff;padding:1px 8px;'
        f'border-radius:10px;font-size:0.8rem;font-weight:600">{html.escape(kind)}</span>'
    )
    detail = html.escape(status[len(kind):].strip())
    st.markdown(f"{badge} {detail}" if detail else badge, unsafe_allow_html=True)


def show_cards(rows):
    """手机友好视图：一条链接一张卡，标题加粗可换行不截断，要点默认折叠。"""
    for row in rows:
        with st.container(border=True):
            st.markdown(f"**{row['index']}. {html.escape(row['title'])}**")
            show_status(row["status"])
            if row["summary"]:
                st.write(row["summary"])
            else:
                st.caption("（没有摘要）")
            with st.expander("3 个要点", expanded=False):
                if row["points"]:
                    for point in row["points"]:
                        st.markdown(f"- {point}")
                else:
                    st.caption("（没有要点）")


def show_table(rows):
    """桌面视图：一张 5 列表格。"""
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
        use_container_width=True,
    )

st.set_page_config(page_title="链接摘要对比表", page_icon="🔗", layout="wide")
load_dotenv()  # fetch.py 导入时已读过一次；这里再读，方便运行中新写 .env

st.title("链接摘要对比表")

# 临时诊断（查完删）：只看长度和是否纯 ASCII，绝不打印 key 内容
key = get_api_key()
if key:
    st.caption(f"key 校验：长度 {len(key)}，纯 ASCII = {key.isascii()}")

view = st.radio(
    "视图",
    [VIEW_CARDS, VIEW_TABLE],
    horizontal=True,
    label_visibility="collapsed",
)

if not get_api_key():
    st.error(
        "没读到 DEEPSEEK_API_KEY：本地请写在项目根目录的 .env，"
        "部署到 Streamlit Cloud 时配在 Secrets 里；没有密钥时每条都会记为 FAILED。"
    )

raw = st.text_area(
    "网址列表",
    placeholder="每行一个网址；也可以直接粘贴带标题的分享文字，会自动提取链接",
    height=150,
)

urls = [line.strip() for line in raw.splitlines() if line.strip()]
if len(urls) > MAX_LINKS:
    st.warning(f"最多处理 {MAX_LINKS} 个链接，已截断后面的 {len(urls) - MAX_LINKS} 个")
    urls = urls[:MAX_LINKS]

used = daily_used()
quota_left = DAILY_LIMIT - used
if quota_left <= 0:
    st.warning(f"今日 {DAILY_LIMIT} 次免费额度已用完，明天再来")

if st.button("开始生成", type="primary", disabled=not urls or quota_left <= 0):
    bump_daily_used()  # 点了按钮、真要开始处理，才扣一次额度
    total, rows = len(urls), []
    bar = st.progress(0.0, text=f"准备处理 {total} 个链接…")

    for index, line in enumerate(urls, start=1):
        bar.progress((index - 1) / total, text=f"第 {index}/{total} 个：正在抓取…")
        # 链接提取在 process_link 里做；单条失败（含没有链接）只写进该行状态，不中断
        rows.append(process_link(index, line))
        bar.progress(index / total, text=f"第 {index}/{total} 个：完成")

    bar.empty()

    # 结果存进 session_state：页面重跑（比如点下载）时直接复用，不再调 API
    st.session_state[ROWS_KEY] = rows
    st.session_state[URLS_KEY] = tuple(urls)
    st.session_state[MARKDOWN_KEY] = render_report(rows)  # 时间戳只取一次，重跑不抖动

    if st.session_state[QUOTA_USED_KEY] >= DAILY_LIMIT:
        st.rerun()  # 额度刚用完：立刻重跑，让按钮变 disabled、提示出现在按钮上方

rows = st.session_state.get(ROWS_KEY)
if not rows:
    st.caption("填入网址后点“开始生成”。")
    st.stop()

if tuple(urls) != st.session_state.get(URLS_KEY):
    st.info("输入已改动，点“开始生成”才会重新抓取；下面是上一次的结果。")

# 卡片循环只在“卡片”视图执行；表格视图下不渲染任何卡片
if view == VIEW_CARDS:
    show_cards(rows)
elif view == VIEW_TABLE:
    show_table(rows)

st.download_button(
    "下载 Markdown",
    data=st.session_state.get(MARKDOWN_KEY, ""),
    file_name="report.md",
    mime="text/markdown",
)
