"""一次性验证脚本（跑完即删）：URL 编码 + 非 http(s) 兜底，中文分享文字不再报编码错。

T1 真联网真调模型跑一次带中文的分享文字；T2~T5 用 mock 精确检查传给 requests 的 URL。
结果写到 _check_v6_result.log。
"""

import requests
from urllib.parse import quote

import fetch

LOG = "_check_v6_result.log"
lines = []
failed = []


def log(msg=""):
    lines.append(str(msg))


def ok(cond, msg):
    log(("[PASS] " if cond else "[FAIL] ") + msg)
    if not cond:
        failed.append(msg)
    return cond


orig_extract = fetch.extract_url
orig_fetch_one = fetch.fetch_one
orig_summarize = fetch.summarize

# --- T0) 复现云端报错的根因：非 ASCII URL 直接进 requests 会炸 -------------------------
chinese_url = "https://zh.wikipedia.org/wiki/中文目录"
try:
    requests.Request("GET", chinese_url).prepare()
    prepare_note = "本机 requests 会自动百分号编码，未报错（云端是否报错取决于部署环境的 requests/urllib3 版本）"
except Exception as exc:
    prepare_note = f"本机同样报错：{type(exc).__name__}: {exc}"
log(f"  对照：原始中文 URL 直接 prepare → {prepare_note}")

safe_url = quote(chinese_url, safe=":/?&=#%")
prepared = False
try:
    requests.Request("GET", safe_url).prepare()
    prepared = True
except Exception as exc:
    log(f"  编码后仍然失败：{type(exc).__name__}: {exc}")
ok(prepared, f"quote 之后可以正常 prepare：{safe_url}")

# --- T2) 含中文的 URL：传给 fetch_one 的必须是百分号编码过的纯 ASCII ---------------------
seen = {}


def fake_fetch_one(url):
    seen["url"] = url
    return "页面标题", "正文" * 400


fetch.extract_url = lambda line: chinese_url
fetch.fetch_one = fake_fetch_one
fetch.summarize = lambda title, body: ("一句话摘要", ["要点一", "要点二", "要点三"])

row = fetch.process_link(1, "看这个 " + chinese_url)
sent = seen.get("url", "")
ok(sent == quote(chinese_url, safe=":/?&=#%"), f"传给 fetch_one 的是编码后的 URL：{sent!r}")
ok(sent.isascii(), f"发给 requests 的 URL 是纯 ASCII：{sent.isascii()}")
ok(row["status"] == "OK", f"中文 URL 这一行状态为 {row['status']!r}（没有编码错）")

# --- T3) 没有链接的纯中文：不发请求，状态为“没有识别到有效链接” -------------------------
calls = {"n": 0}


def counting_fetch_one(url):
    calls["n"] += 1
    return "页面标题", "正文" * 400


fetch.extract_url = orig_extract
fetch.fetch_one = counting_fetch_one

row = fetch.process_link(2, "这是一段没有链接的中文分享文字")
ok(row["status"] == "FAILED 没有识别到有效链接", f"纯中文无链接行的状态：{row['status']!r}")
ok(calls["n"] == 0, f"纯中文无链接行没有发起抓取（fetch_one 调用 {calls['n']} 次）")
ok(row["url"] == "", f"无链接行的 url 字段为空，不塞原文：{row['url']!r}")

# --- T4) 提取结果不是 http(s)：同样拒绝，不传下去 --------------------------------------
fetch.extract_url = lambda line: "www.example.com/page"
row = fetch.process_link(3, "example.com/page")
ok(row["status"] == "FAILED 没有识别到有效链接", f"非 http(s) 链接的状态：{row['status']!r}")
ok(calls["n"] == 0, f"非 http(s) 链接没有发起抓取（fetch_one 调用 {calls['n']} 次）")

# --- T5) 契约没变：正常 ASCII 链接照旧编码、照旧处理 -----------------------------------
fetch.extract_url = orig_extract
sent_ascii = {}


def fake_fetch_ascii(url):
    sent_ascii["url"] = url
    return "页面标题", "正文" * 400


fetch.fetch_one = fake_fetch_ascii
row = fetch.process_link(4, "https://example.com/a_b?x=1#f")
ok(sent_ascii.get("url") == "https://example.com/a_b?x=1#f", f"纯 ASCII 链接原样传递：{sent_ascii.get('url')!r}")
ok(row["status"] == "OK", f"纯 ASCII 链接状态：{row['status']!r}")

# --- T1) 真联网 + 真模型：带中文的分享文字 ----------------------------------------------
fetch.extract_url = orig_extract
fetch.fetch_one = orig_fetch_one
fetch.summarize = orig_summarize

share_text = "【分享】Python 官网 https://www.python.org/about/ 这个页面把语言特性讲得很清楚，值得一看"
row = fetch.process_link(5, share_text)
log()
log(f"  输入：{share_text}")
log(f"  url={row['url']!r}")
log(f"  title={row['title']!r}")
log(f"  body_len={row['body_len']}  status={row['status']!r}")
log(f"  summary={row['summary']!r}")
log(f"  points={row['points']!r}")
ok(row["status"] == "OK", f"中文分享文字真跑一次，状态为 {row['status']!r}")
ok("UnicodeEncodeError" not in row["status"] and "latin-1" not in row["status"], "状态里没有出现编码错误")
ok(bool(row["summary"]) and len(row["points"]) == 3, "摘要与 3 个要点正常返回")

log("")
log(f"RESULT: {'ALL PASS' if not failed else 'FAILED ' + str(len(failed)) + ' 项'}")
for item in failed:
    log(f"  - {item}")

with open(LOG, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")

raise SystemExit(0 if not failed else 1)
