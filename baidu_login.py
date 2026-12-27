#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""百度网盘一键登录：弹出系统 Edge 登录窗口，登录后自动取回 Cookie 并持久化登录态。

登录资料只保存在本机 PROFILE_DIR，不上传、不写入下载器代码。
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baidu_dl

PROFILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".baidu_profile")
LOGIN_URL = "https://pan.baidu.com/disk/main"
BAIDU_DOMAINS = ["https://pan.baidu.com", "https://passport.baidu.com", "https://.baidu.com"]


def cookies_to_header(cookies) -> str:
    """把 playwright 的 cookie 列表转成可直接粘贴的 Cookie 请求头。"""
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies if c.get("name"))


def saved_cookie_header() -> str:
    """读取本机已保存的百度登录态 Cookie。

    通过无界面的 Edge（headless）打开本地 PROFILE_DIR 持久化上下文并读取其 Cookie：
    会启动一个后台 Edge 进程，但不弹出可见窗口、不访问其他浏览器配置、不自动抓取新凭据。
    若没有已保存的登录态则返回空串；需要新登录时请由用户调用 launch_login() 本人扫码。
    """
    if not os.path.isdir(PROFILE_DIR):
        return ""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                PROFILE_DIR, channel="msedge", headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            try:
                return cookies_to_header(ctx.cookies(BAIDU_DOMAINS))
            finally:
                ctx.close()
    except Exception:
        return ""


def launch_login(timeout: float = 300, on_status=None) -> tuple:
    """弹出可见的 Edge 窗口让用户扫码/账密登录百度。

    返回 (cookie_header, 用户名)；失败或取消返回 (None, 原因)。
    登录态保存在 PROFILE_DIR，下次调用一般无需重新扫码。
    """
    try:
        from playwright.sync_api import sync_playwright, Error as PlaywrightError
    except ImportError:
        return None, "缺少 playwright 依赖，请运行：py -3.15 -m pip install playwright"

    def notify(msg):
        if on_status:
            on_status(msg)

    os.makedirs(PROFILE_DIR, exist_ok=True)
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                PROFILE_DIR,
                channel="msedge",
                headless=False,
                viewport=None,
                ignore_default_args=["--enable-automation"],
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            notify("已打开百度登录窗口，请扫码或输入账号密码登录…")

            # 若本地已保存登录态，先直接校验，避免等待页面加载
            pre = {c["name"]: c["value"] for c in ctx.cookies(BAIDU_DOMAINS)}
            if not pre.get("BDUSS"):
                try:
                    page.goto(LOGIN_URL, wait_until="commit", timeout=12000)
                except Exception:
                    pass  # 登录页可能跳转或加载慢，不影响 Cookie 检测

            deadline = time.time() + timeout
            checked = 0
            while time.time() < deadline:
                time.sleep(1.5)
                try:
                    cookies = ctx.cookies(BAIDU_DOMAINS)
                    closed = not ctx.pages or all(pg.is_closed() for pg in ctx.pages)
                except PlaywrightError as e:
                    if "closed" in str(e).lower():
                        return None, "已关闭登录窗口，未取得登录态"
                    return None, f"登录窗口异常：{str(e)[:100]}"
                except Exception as e:
                    return None, f"登录窗口异常：{str(e)[:100]}"

                if closed:
                    return None, "已关闭登录窗口，未取得登录态"

                ck = {c["name"]: c["value"] for c in cookies}
                if ck.get("BDUSS"):
                    checked += 1
                    if checked == 1:
                        notify("检测到登录成功，正在校验账号…")
                    header = cookies_to_header(cookies)
                    ok, name = baidu_dl.BaiduShare(
                        "https://pan.baidu.com/s/1placeholder", header
                    ).check_login()
                    if ok:
                        notify(f"百度登录成功：{name}")
                        time.sleep(0.8)
                        try:
                            ctx.close()
                        except Exception:
                            pass
                        return header, name
                else:
                    checked = 0
                    if int(time.time()) % 15 == 0:
                        notify("等待登录：请在弹出的浏览器窗口扫码或输入账号密码…")

            try:
                ctx.close()
            except Exception:
                pass
            return None, f"等待登录超时（{int(timeout)} 秒）"
    except Exception as e:
        return None, f"启动登录窗口失败：{str(e)[:160]}"


if __name__ == "__main__":
    ck, who = launch_login()
    if ck:
        print("LOGIN_OK", who, "cookie_len", len(ck))
    else:
        print("LOGIN_FAIL", who)
