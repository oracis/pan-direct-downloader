#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载前可行性体检：空间、实测吞吐与预计耗时、直链与风控探针。

只做一次极小的 Range 探针（默认 <=256KB、最多 8 秒），语言中性，
返回结构化 dict 供 GUI 做中英双语展示与测试。
"""

import os
import re
import time

import requests

import baidu_dl
import quark_dl
from share_utils import free_space, remaining_bytes
import url_guard

CHUNK = 65536
PROBE_BYTES = 256 * 1024
PROBE_TIMEOUT = 8.0
SLOW_BPS = 150 * 1024  # 低于 150KB/s 给出保守提示


def _pick_probe_entry(picked):
    """优先挑一个 >=64KB 的文件测速；否则挑最大文件，避免极小文件噪声。"""
    big = [e for e in picked if e.get("size", 0) >= CHUNK]
    if big:
        return min(big, key=lambda e: e["size"])
    return max(picked, key=lambda e: e.get("size", 0))


def _risk_from_message(msg):
    m = str(msg or "")
    if any(k in m for k in ("errno=-20", "验证码", "安全验证", "CAPTCHA")):
        return "captcha", m[:140]
    if any(k in m for k in ("118", "违规", "风控", "429")):
        return "degrade", m[:140]
    return "fail", m[:140]


def _risk_from_http(status, body=""):
    if status == 403:
        m = re.search(r'error_code["\']?\s*[:=]\s*["\']?(-?\d+)', body or "")
        code = m.group(1) if m else ""
        if code in ("31360", "31361", "31064", "118"):
            return "degrade", f"HTTP 403 (error_code {code})"
        if code == "-20":
            return "captcha", "HTTP 403 (error_code -20)"
        return "fail", f"HTTP 403 (error_code {code})"
    if status in (429, 500, 502, 503, 504):
        return "degrade", f"HTTP {status}"
    if status >= 400:
        return "fail", f"HTTP {status}"
    return "ok", ""


def _probe_blocked(session, url, headers, want_bytes, cancel, deadline, probe_timeout):
    """在后台线程中执行受白名单保护的 Range 探针。

    主线程用单调时钟等待至 deadline 就返回，无论响应是否以慢速滴灌（trickle）数据，
    整个探针（连接 + 跳转 + 响应头 + 正文）都不超过 probe_timeout。
    """
    import threading

    box = {"status_code": 0, "got": 0, "range_ok": False,
           "error": "", "blocked": False, "body": ""}

    def work():
        try:
            budget = max(0.2, deadline - time.monotonic())
            with url_guard.guarded_get(
                    session, url, headers=headers, stream=True,
                    timeout=(min(4.0, budget), min(2.0, budget))) as r:
                box["status_code"] = r.status_code
                if r.status_code >= 400:
                    box["body"] = url_guard.read_prefix(r, 400)
                    return
                box["range_ok"] = (r.status_code == 206)
                got = 0
                for ch in r.iter_content(CHUNK):
                    if cancel is not None and cancel.is_set():
                        break
                    if ch:
                        got += len(ch)
                        if got >= want_bytes:
                            break
                    if time.monotonic() >= deadline:
                        break
                box["got"] = got
        except url_guard.BlockedURL as e:
            box["blocked"] = True
            box["error"] = str(e)[:140]
        except Exception as e:
            box["error"] = str(e)[:140]

    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout=max(0.05, deadline - time.monotonic()))
    return box


def run_precheck(share, picked, out_dir, max_workers=8, limit_kb=0,
                 cancel=None, probe_bytes=PROBE_BYTES, probe_timeout=PROBE_TIMEOUT):
    """执行体检，返回语言中性的结构化结果 dict。不抛异常（错误装进 result）。"""
    cap = max(1, min(16, int(max_workers or 8)))
    res = {
        "files": len(picked),
        "need": 0, "free": 0, "space_ok": True,
        "speed_bps": 0.0, "eta_sec": None, "probe_bytes": 0,
        "range_ok": True, "direct_ok": False, "status_code": 0,
        "risk_state": "ok", "risk_msg": "", "auth_note": "",
        "recommend_workers": cap, "verdict": "ok", "error": "",
        "platform": "baidu" if isinstance(share, baidu_dl.BaiduShare) else "quark",
    }
    try:
        res["need"] = remaining_bytes(picked, os.path.abspath(out_dir))
        res["free"] = free_space(out_dir)
        res["space_ok"] = res["need"] <= res["free"]
    except Exception as e:
        res["error"] = str(e)[:140]
        res["space_ok"] = False

    if res["platform"] == "baidu":
        ck = getattr(share, "cookie_str", "") or ""
        res["auth_note"] = "logged_in" if ck else "guest"
    else:
        res["auth_note"] = "guest"

    entry = _pick_probe_entry(picked) if picked else None
    if entry is None or cancel is not None and cancel.is_set():
        res["verdict"] = "block" if not res["space_ok"] else "ok"
        return res

    session = requests.Session()
    session.headers.update({"User-Agent": quark_dl.GUEST_UA, "Accept": "*/*"})
    if res["platform"] == "baidu":
        session.headers.update({"User-Agent": baidu_dl.UA, "Referer": getattr(share, "ref", "")})
        try:
            session.cookies.update(share.session.cookies)
        except Exception:
            pass

    try:
        url = share.get_direct_url(entry["fid"], entry["tok"])
        if not url:
            res["risk_state"], res["risk_msg"] = "fail", "empty direct URL"
            res["verdict"] = "block"
            res["recommend_workers"] = min(2, cap)
            return res
        res["direct_ok"] = True
    except url_guard.BlockedURL as e:
        res["risk_state"], res["risk_msg"] = "fail", str(e)[:140]
        res["verdict"] = "block"
        res["recommend_workers"] = 1
        return res
    except Exception as e:
        res["risk_state"], res["risk_msg"] = _risk_from_message(e)
        res["verdict"] = "block"
        res["recommend_workers"] = 1 if res["risk_state"] == "captcha" else min(2, cap)
        return res

    size = max(1, int(entry.get("size", 0) or 0))
    end = min(size - 1, probe_bytes - 1)
    headers = {"Range": f"bytes=0-{end}"} if end > 0 else {}
    want = end + 1 if end > 0 else probe_bytes
    t0 = time.monotonic()
    deadline = t0 + probe_timeout
    box = _probe_blocked(session, url, headers, want, cancel, deadline, probe_timeout)
    elapsed = min(probe_timeout, max(0.001, time.monotonic() - t0))
    res["status_code"] = box["status_code"]
    if box["blocked"]:
        res["risk_state"], res["risk_msg"] = "fail", box["error"]
        res["verdict"] = "block"
        res["recommend_workers"] = 1
        return res
    if box["status_code"] >= 400:
        res["risk_state"], res["risk_msg"] = _risk_from_http(box["status_code"], box["body"])
        res["verdict"] = "block"
        res["recommend_workers"] = 1 if res["risk_state"] == "captcha" else min(2, cap)
        return res
    if box["error"] and not box["status_code"]:
        res["risk_state"], res["risk_msg"] = "fail", box["error"]
        res["verdict"] = "block"
        res["recommend_workers"] = min(2, cap)
        return res
    res["range_ok"] = box["range_ok"]
    res["probe_bytes"] = box["got"]
    res["speed_bps"] = box["got"] / elapsed

    # 限速设置生效时，用更小的吞吐估算 ETA，避免体检与实测落差过大
    eff_bps = res["speed_bps"]
    if limit_kb and limit_kb > 0:
        eff_bps = min(eff_bps, limit_kb * 1024.0) if eff_bps > 0 else limit_kb * 1024.0
    if eff_bps > 0 and res["need"] > 0:
        res["eta_sec"] = res["need"] / eff_bps

    if res["risk_state"] == "ok":
        if not res["range_ok"]:
            res["risk_state"] = "degrade"
            res["risk_msg"] = "HTTP 200 (Range ignored)"
        elif res["speed_bps"] < SLOW_BPS:
            res["risk_state"] = "degrade"
            res["risk_msg"] = "low throughput"

    if res["risk_state"] == "captcha":
        res["recommend_workers"] = 1
    elif res["risk_state"] == "degrade":
        res["recommend_workers"] = min(2, cap)
    elif not res["range_ok"]:
        res["recommend_workers"] = 1
    else:
        res["recommend_workers"] = cap

    if not res["space_ok"] or res["risk_state"] in ("captcha", "fail"):
        res["verdict"] = "block"
    elif res["risk_state"] == "degrade":
        res["verdict"] = "warn"
    else:
        res["verdict"] = "ok"
    return res
