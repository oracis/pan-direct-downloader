#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夸克 / 百度网盘直链下载器（GUI 版）：免客户端，夸克免登录，百度需一键登录。"""

import os
import re
import sys
import time
import queue
import threading
import requests
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quark_dl
import baidu_dl
import baidu_login
from quark_dl import QuarkShare, GUEST_UA, human_size, safe_name

# ---------------------------------------------------------------- 配色
BG = "#f4f6fa"
CARD = "#ffffff"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
TEXT = "#1f2937"
MUTED = "#6b7280"
BORDER = "#e5e7eb"
OK = "#16a34a"
ERR = "#dc2626"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("夸克 / 百度网盘直链下载器  ·  免客户端 / 支持断点续传")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = min(1180, max(900, sw - 80))
        h = min(900, max(700, sh - 80))
        self.root.geometry(f"{w}x{h}")
        self.root.minsize(900, min(700, sh - 100))
        self.root.configure(bg=BG)

        self.q = queue.Queue()
        self.entries = []          # 全部条目（含目录）
        self.checked = set()       # 选中的 path
        self.share = None
        self.mode = "quark"
        self.busy = False
        self.cancel = threading.Event()
        self.out_dir = tk.StringVar(value=os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads"))
        self.url_var = tk.StringVar()
        self.cookie_var = tk.StringVar()
        self.login_state_var = tk.StringVar(value="未登录")
        self.auto_retry_var = tk.BooleanVar(value=True)
        self.parallel_var = tk.BooleanVar(value=True)
        self.filter_var = tk.StringVar()
        self.info_var = tk.StringVar(value="请先粘贴夸克或百度分享链接，点「列出文件」")
        self.stat_var = tk.StringVar(value="未选择文件")

        self._style()
        self._build()
        self.root.after(80, self._poll)

    # ------------------------------------------------------------ 样式
    def _style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("TFrame", background=BG)
        s.configure("Card.TFrame", background=CARD, relief="flat")
        s.configure("TLabel", background=CARD, foreground=TEXT, font=("Microsoft YaHei UI", 10))
        s.configure("Header.TLabel", background=BG, foreground=TEXT, font=("Microsoft YaHei UI", 15, "bold"))
        s.configure("Sub.TLabel", background=BG, foreground=MUTED, font=("Microsoft YaHei UI", 9))
        s.configure("CardSub.TLabel", background=CARD, foreground=MUTED, font=("Microsoft YaHei UI", 9))
        s.configure("TEntry", fieldbackground="#ffffff", foreground=TEXT,
                    padding=(8, 6), bordercolor=BORDER)
        s.configure("TButton", font=("Microsoft YaHei UI", 10), padding=(10, 6))
        s.configure("Accent.TButton", background=ACCENT, foreground="#ffffff",
                    font=("Microsoft YaHei UI", 10, "bold"), padding=(14, 7), borderwidth=0)
        s.map("Accent.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#93c5fd")])
        s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                    rowheight=28, font=("Microsoft YaHei UI", 10), bordercolor=BORDER)
        s.configure("Treeview.Heading", background="#eef2f7", foreground=TEXT,
                    font=("Microsoft YaHei UI", 10, "bold"), relief="flat")
        s.map("Treeview", background=[("selected", "#dbeafe")],
              foreground=[("selected", TEXT)])
        s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#e5e7eb",
                    thickness=10, borderwidth=0)

    def _card(self, parent, side=tk.TOP):
        f = ttk.Frame(parent, style="Card.TFrame", padding=12)
        f.pack(side=side, fill=tk.X, padx=16, pady=(0, 10))
        return f

    # ------------------------------------------------------------ 布局
    def _build(self):
        head = ttk.Frame(self.root, style="TFrame")
        head.pack(fill=tk.X, padx=16, pady=(14, 8))
        ttk.Label(head, text="夸克 / 百度网盘直链下载器", style="Header.TLabel").pack(anchor="w")
        ttk.Label(head, text="夸克免登录 · 百度需一键登录 · 免装网盘客户端 · 支持大文件、断点续传、勾选批量下载",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))

        # 链接卡片
        c1 = self._card(self.root)
        ttk.Label(c1, text="分享链接").pack(anchor="w", pady=(0, 5))
        row = ttk.Frame(c1, style="Card.TFrame")
        row.pack(fill=tk.X)
        self.url_entry = ttk.Entry(row, textvariable=self.url_var)
        self.url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        self.btn_list = ttk.Button(row, text="列出文件", style="Accent.TButton", command=self.on_list)
        self.btn_list.pack(side=tk.LEFT, padx=(8, 0))
        self.url_entry.bind("<Return>", lambda e: self.on_list())
        ttk.Label(c1, text="示例：https://pan.quark.cn/s/xxxxxx?pwd=1234 或 https://pan.baidu.com/s/1xxxx?pwd=1234（提取码拼在链接后）",
                  style="CardSub.TLabel").pack(anchor="w", pady=(3, 0))

        # 百度登录行（常驻显示，方便先登录再贴链接）
        self.baidu_row = ttk.Frame(c1, style="Card.TFrame")
        lhead = ttk.Frame(self.baidu_row, style="Card.TFrame")
        lhead.pack(fill=tk.X, pady=(4, 2))
        ttk.Label(lhead, text="百度登录").pack(side=tk.LEFT)
        ttk.Label(lhead, textvariable=self.login_state_var,
                  style="CardSub.TLabel").pack(side=tk.LEFT, padx=8)
        brow = ttk.Frame(self.baidu_row, style="Card.TFrame")
        brow.pack(fill=tk.X)
        self.btn_baidu_login = ttk.Button(brow, text="百度登录", style="Accent.TButton",
                                          command=self.on_baidu_login)
        self.btn_baidu_login.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Entry(brow, textvariable=self.cookie_var).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        ttk.Button(brow, text="检测登录", command=self.on_check_cookie).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(self.baidu_row,
                  text="点「百度登录」在弹出的浏览器中扫码/账密登录，自动回填并记住登录态；也可手动粘贴 Cookie",
                  style="CardSub.TLabel").pack(anchor="w", pady=(2, 0))
        self.baidu_row.pack(fill=tk.X, pady=(2, 0))

        # 底部固定区域先 pack（side=BOTTOM），保证「开始下载」与状态栏在任何窗口尺寸下都可见
        # 操作卡片
        c3 = self._card(self.root, side=tk.BOTTOM)
        row = ttk.Frame(c3, style="Card.TFrame")
        row.pack(fill=tk.X)
        ttk.Label(row, text="保存目录").pack(side=tk.LEFT)
        ttk.Entry(row, textvariable=self.out_dir).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8), ipady=3)
        ttk.Button(row, text="浏览…", command=self.on_browse).pack(side=tk.LEFT, padx=(0, 10))
        self.btn_download = ttk.Button(row, text="开始下载", style="Accent.TButton", command=self.on_download)
        self.btn_download.pack(side=tk.LEFT)
        self.btn_cancel = ttk.Button(row, text="取消", command=self.on_cancel, state="disabled")
        self.btn_cancel.pack(side=tk.LEFT, padx=(6, 0))

        ttk.Checkbutton(c3, text="自动续连（断线 / 直链过期自动刷新并接着下）",
                        variable=self.auto_retry_var).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(c3, text="百度多线程分块加速（8 路并发 Range，突破单连接限速；账号级风控仍可能限速）",
                        variable=self.parallel_var).pack(anchor="w")
        self.prog = ttk.Progressbar(c3, orient="horizontal", mode="determinate")
        self.prog.pack(fill=tk.X, pady=(8, 4))
        ttk.Label(c3, textvariable=self.info_var, style="CardSub.TLabel").pack(anchor="w")

        # 日志
        c4 = ttk.Frame(self.root, style="Card.TFrame", padding=10)
        c4.pack(side=tk.BOTTOM, fill=tk.BOTH, padx=16, pady=(0, 14))
        self.log = tk.Text(c4, height=4, bg="#fafbfc", fg=TEXT, relief="flat",
                           font=("Consolas", 9), state="disabled", wrap="word")
        self.log.pack(fill=tk.BOTH, expand=True)

        # 文件列表卡片（最后 pack，独占剩余空间并随窗口缩放）
        c2 = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        c2.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))
        bar = ttk.Frame(c2, style="Card.TFrame")
        bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(bar, text="文件列表", style="TLabel").pack(side=tk.LEFT)
        ttk.Label(bar, textvariable=self.stat_var, style="CardSub.TLabel").pack(side=tk.LEFT, padx=12)
        ttk.Button(bar, text="全选", command=lambda: self.on_select_all(True)).pack(side=tk.RIGHT, padx=(5, 0))
        ttk.Button(bar, text="全不选", command=lambda: self.on_select_all(False)).pack(side=tk.RIGHT, padx=5)
        self.filter_entry = ttk.Entry(bar, textvariable=self.filter_var, width=18)
        self.filter_entry.pack(side=tk.RIGHT, padx=5)
        self.filter_entry.bind("<KeyRelease>", lambda e: self._refresh_tree())
        ttk.Label(bar, text="筛选:", style="CardSub.TLabel").pack(side=tk.RIGHT)

        wrap = ttk.Frame(c2, style="Card.TFrame")
        wrap.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(wrap, columns=("sel", "name", "size", "kind"),
                                 show="headings", selectmode="browse")
        self.tree.heading("sel", text="选")
        self.tree.heading("name", text="文件名 / 路径")
        self.tree.heading("size", text="大小")
        self.tree.heading("kind", text="类型")
        self.tree.column("sel", width=42, anchor=tk.CENTER, stretch=False)
        self.tree.column("name", width=620, anchor=tk.W)
        self.tree.column("size", width=100, anchor=tk.E, stretch=False)
        self.tree.column("kind", width=70, anchor=tk.CENTER, stretch=False)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.tree.bind("<Double-1>", self.on_tree_click)

    # ------------------------------------------------------------ 日志
    def _log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert(tk.END, text + "\n")
        self.log.see(tk.END)
        self.log.configure(state="disabled")

    def _post(self, kind, *args):
        self.q.put((kind, args))

    def _poll(self):
        try:
            while True:
                kind, args = self.q.get_nowait()
                if kind == "log":
                    self._log(args[0])
                elif kind == "files":
                    self._show_entries(args[0], args[1], args[2])
                    self._set_busy(False)
                elif kind == "info":
                    self.info_var.set(args[0])
                elif kind == "status":
                    self.info_var.set(args[0])
                elif kind == "progress":
                    self.prog["value"] = args[0]
                    self.info_var.set(args[1])
                elif kind == "alert":
                    self._set_busy(False)
                    messagebox.showerror("读取失败", args[0])
                elif kind == "cookie_result":
                    ok, name = args
                    if ok:
                        self.login_state_var.set("已登录：" + name)
                        messagebox.showinfo("百度登录检测", f"Cookie 有效，已登录：{name}")
                    else:
                        self.login_state_var.set("未登录")
                        messagebox.showerror("百度登录检测", name)
                elif kind == "login_status":
                    self.info_var.set(args[0])
                    self._log("[i] " + args[0])
                elif kind == "login_state":
                    self.login_state_var.set(args[0])
                elif kind == "login_result":
                    ok, name = args
                    self.btn_baidu_login.configure(state="normal")
                    if ok:
                        self.cookie_var.set(ok)
                        self.login_state_var.set("已登录：" + name)
                        self.info_var.set(f"百度已登录：{name}，可直接勾选文件下载")
                        self._log(f"[OK] 百度登录成功：{name}，登录态已自动回填并保存")
                        messagebox.showinfo("百度登录", f"登录成功：{name}\n现在可直接勾选文件并点「开始下载」。")
                    else:
                        self.info_var.set("百度登录未完成")
                        self._log(f"[ERROR] 百度登录：{name}")
                        messagebox.showwarning("百度登录", name)
                elif kind == "cookie_autofill":
                    ck, name = args
                    if ck and not self.cookie_var.get().strip():
                        self.cookie_var.set(ck)
                        self.login_state_var.set("已登录：" + name)
                        self.info_var.set(f"已自动恢复百度登录态：{name}")
                        self._log(f"[OK] 已自动恢复本地百度登录态：{name}")
                elif kind == "done":
                    self._finish(*args)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    # ------------------------------------------------------------ 列表操作
    def on_list(self):
        if self.busy:
            return
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("提示", "请先粘贴夸克或百度分享链接")
            return
        is_baidu = "pan.baidu.com" in url
        is_quark = "pan.quark.cn" in url
        if not (is_baidu or is_quark):
            messagebox.showerror("链接不对", "仅支持夸克（pan.quark.cn）和百度（pan.baidu.com）分享链接。")
            return
        self.mode = "baidu" if is_baidu else "quark"
        self._set_busy(True)
        self.info_var.set("正在获取分享文件，请稍候…")
        self._log(f"\n>>> 读取分享：{url}")
        if is_baidu:
            threading.Thread(target=self._worker_list_baidu,
                             args=(url, self.cookie_var.get().strip()), daemon=True).start()
        else:
            threading.Thread(target=self._worker_list, args=(url,), daemon=True).start()

    def on_baidu_login(self):
        """弹出浏览器完成百度登录，自动取回 Cookie 并保存登录态。"""
        self.btn_baidu_login.configure(state="disabled")
        self._log("\n>>> 打开百度登录窗口…")
        self.info_var.set("正在打开百度登录窗口，请在弹出的浏览器中扫码或输入账号密码…")
        threading.Thread(target=self._worker_baidu_login, daemon=True).start()

    def _worker_baidu_login(self):
        try:
            ck, who = baidu_login.launch_login(
                timeout=300,
                on_status=lambda msg: self._post("login_status", msg),
            )
            self._post("login_result", ck, who)
        except Exception as e:
            self._post("login_result", None, f"登录异常：{str(e)[:160]}")

    def on_check_cookie(self):
        cookie = self.cookie_var.get().strip()
        if not cookie:
            messagebox.showwarning("提示", "请先点「百度登录」或手动粘贴百度 Cookie")
            return
        self._log("\n>>> 检测百度登录状态…")
        threading.Thread(target=self._worker_check_cookie, args=(cookie,), daemon=True).start()

    def _worker_check_cookie(self, cookie):
        b = baidu_dl.BaiduShare("https://pan.baidu.com/s/1placeholder", cookie)
        ok, name = b.check_login()
        self._post("log", f"[{'OK' if ok else 'ERROR'}] 百度登录：{name}")
        self._post("cookie_result", ok, name)

    def _worker_list(self, url):
        try:
            qs = QuarkShare(url, verbose=False)
            qs.get_stoken()
            items = qs.tree()
            self.share = qs
            self._post("files", items, qs.title, qs.author)
            self._post("log", f"[OK] 分享标题：{qs.title or '(无)'}  分享者：{qs.author or '(匿名)'}  共 {len(items)} 项")
            self._post("info", f"已列出 {len(items)} 项，勾选要下载的文件后点「开始下载」")
        except Exception as e:
            self._post("log", f"[ERROR] {e}")
            self._post("info", "读取失败，请检查链接和提取码")
            self._post("alert", str(e))

    def _worker_list_baidu(self, url, cookie):
        try:
            if not cookie:
                saved = baidu_login.saved_cookie_header()
                if saved:
                    ok, name = baidu_dl.BaiduShare(
                        "https://pan.baidu.com/s/1placeholder", saved
                    ).check_login()
                    if ok:
                        cookie = saved
                        self._post("cookie_autofill", cookie, name)
            items = None
            if cookie:
                b = baidu_dl.BaiduShare(url, cookie)
                ok, name = b.check_login()
                self._post("log", f"[i] 百度登录状态：{'已登录 ' + name if ok else name}")
                if ok:
                    self._post("login_state", "已登录：" + name)
                    try:
                        items = b.tree()
                    except Exception as e:
                        self._post("log", f"[!] 登录态列目录失败（{str(e)[:100]}），改用游客态重试")
                else:
                    self._post("login_state", "未登录")
                    self._post("log", "[!] Cookie 无效或已过期，改用游客态列出文件；下载前请点「百度登录」")
            else:
                self._post("log", "[i] 未登录：可列出文件，下载前请点「百度登录」")
            if items is None:
                b = baidu_dl.BaiduShare(url, "")
                items = b.tree()
            self.share = b
            self._post("files", items, b.title, "")
            self._post("log", f"[OK] 分享标题：{b.title or '(无)'}  共 {len(items)} 项")
            self._post("info", f"已列出 {len(items)} 项，勾选要下载的文件后点「开始下载」")
        except Exception as e:
            self._post("log", f"[ERROR] {e}")
            self._post("info", "读取失败，请检查链接和提取码")
            self._post("alert", str(e))

    def _show_entries(self, items, title, author):
        self.entries = items
        self.checked = set()
        for e in items:
            if not e["is_dir"]:
                self.checked.add(e["path"])
        self._refresh_tree()

    def _refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        kw = self.filter_var.get().strip().lower()
        visible = 0
        for e in self.entries:
            if kw and kw not in e["path"].lower():
                continue
            mark = "☑" if e["path"] in self.checked else "☐"
            size = "" if e["is_dir"] else human_size(e["size"])
            kind = "文件夹" if e["is_dir"] else "文件"
            self.tree.insert("", tk.END, iid=e["path"],
                             values=(mark, e["path"], size, kind))
            visible += 1
        self._update_stat()

    def _update_stat(self):
        files = [e for e in self.entries if not e["is_dir"] and e["path"] in self.checked]
        total = sum(e["size"] for e in files)
        self.stat_var.set(f"已选 {len(files)} 个文件 / {human_size(total)}")

    def on_tree_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        col = self.tree.identify_column(event.x)
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if col == "#1" or event.type == "tk.DoubleClick":
            e = next((x for x in self.entries if x["path"] == iid), None)
            if not e or e["is_dir"]:
                return
            if iid in self.checked:
                self.checked.discard(iid)
                mark = "☐"
            else:
                self.checked.add(iid)
                mark = "☑"
            self.tree.set(iid, "sel", mark)
            self._update_stat()

    def on_select_all(self, selected: bool):
        kw = self.filter_var.get().strip().lower()
        for e in self.entries:
            if e["is_dir"]:
                continue
            if kw and kw not in e["path"].lower():
                continue
            if selected:
                self.checked.add(e["path"])
            else:
                self.checked.discard(e["path"])
        self._refresh_tree()

    def on_browse(self):
        d = filedialog.askdirectory(initialdir=self.out_dir.get() or None, title="选择保存目录")
        if d:
            self.out_dir.set(d)

    # ------------------------------------------------------------ 下载
    def _set_busy(self, busy: bool):
        self.busy = busy
        self.btn_list.configure(state="disabled" if busy else "normal")
        self.btn_download.configure(state="disabled" if busy else "normal")
        self.btn_cancel.configure(state="normal" if busy else "disabled")

    def on_cancel(self):
        self.cancel.set()
        self.info_var.set("正在取消…")

    def on_download(self):
        if self.busy:
            return
        if not self.share:
            messagebox.showwarning("提示", "请先点「列出文件」")
            return
        if self.mode == "baidu":
            ck = self.cookie_var.get().strip()
            if not ck:
                messagebox.showwarning("需要百度登录",
                                       "百度网盘下载需要登录。\n请点上方「百度登录」在弹出的浏览器中登录，成功后会自动回填，再点「开始下载」。")
                return
            if ck != getattr(self.share, "cookie_str", ""):
                self.share.cookie_str = ck
                self.share.session.cookies.update(baidu_dl.parse_cookie(ck))
        picked = [e for e in self.entries if not e["is_dir"] and e["path"] in self.checked]
        if not picked:
            messagebox.showwarning("提示", "请至少勾选一个文件")
            return
        out = self.out_dir.get().strip()
        if not out:
            messagebox.showwarning("提示", "请选择保存目录")
            return
        self.cancel.clear()
        self._set_busy(True)
        self.prog["value"] = 0
        self._log(f"\n>>> 开始下载 {len(picked)} 个文件 -> {out}")
        threading.Thread(target=self._worker_download, args=(picked, out), daemon=True).start()

    def _worker_download(self, picked, out_root):
        qs = self.share
        out_root = os.path.abspath(out_root)
        total_bytes = sum(e["size"] for e in picked)
        done_bytes = 0
        ok = fail = skip = 0
        done_map = {}

        for idx, e in enumerate(picked, 1):
            if self.cancel.is_set():
                self._post("log", "[i] 已取消")
                break
            rel = e["path"]
            dest = os.path.join(out_root, *[safe_name(p) for p in rel.split("/")])
            pct = (done_bytes / total_bytes * 100) if total_bytes else 0
            self._post("progress", pct, f"[{idx}/{len(picked)}] {rel}")
            self._post("log", f"[{idx}/{len(picked)}] {rel}")

            if os.path.exists(dest) and os.path.getsize(dest) == e["size"]:
                self._post("log", "    [跳过] 文件已存在")
                done_map[e["fid"]] = dest
                skip += 1
                done_bytes += e["size"]
                continue

            dup = self._find_dup(done_map, e, dest)
            if dup:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                import shutil
                shutil.copyfile(dup, dest)
                self._post("log", "    [复制] 复用已下同名文件")
                done_map[e["fid"]] = dest
                skip += 1
                done_bytes += e["size"]
                continue

            base_done = done_bytes
            last_stat = {"t": time.time(), "bytes": 0, "speed": 0.0}

            def on_progress(written, tag=""):
                now = time.time()
                dt = now - last_stat["t"]
                if dt >= 0.8:
                    last_stat["speed"] = max(0.0, (written - last_stat["bytes"]) / dt)
                    last_stat["t"] = now
                    last_stat["bytes"] = written
                pct = min(100.0, (base_done + written) / total_bytes * 100) if total_bytes else 0
                label = (f"[{idx}/{len(picked)}] {rel}  {human_size(base_done + written)} / {human_size(total_bytes)}"
                         f"  ·  {human_size(int(last_stat['speed']))}/s")
                if tag:
                    label += f"  ·  {tag}"
                self._post("progress", pct, label)

            success = self._download_auto(qs, e, dest, e["size"], on_progress,
                                          auto_retry=self.auto_retry_var.get(),
                                          parallel=self.parallel_var.get())
            if success:
                done_map[e["fid"]] = dest
                ok += 1
                done_bytes += e["size"]
                self._post("log", f"    [OK] {human_size(e['size'])} -> {dest}")
            else:
                fail += 1
                self._post("log", "    [失败] 下载未完成（可重新点「开始下载」续传）")

        self._post("done", ok, fail, skip, out_root)

    @staticmethod
    def _find_dup(done_map, entry, dest):
        for path in done_map.values():
            if (os.path.basename(path) == os.path.basename(dest)
                    and os.path.getsize(path) == entry["size"]):
                return path
        return None

    def _download_auto(self, qs, entry, dest, expect_size, progress_cb, auto_retry=True, parallel=True):
        """自动续连下载：每轮重新取直链，按 .part 已下字节 Range 续传；百度可多线程分块。"""
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        part = dest + ".part"
        dl = requests.Session()
        dl.headers.update({"User-Agent": GUEST_UA, "Accept": "*/*"})
        # 百度登录态直链需带账号 Cookie 与 Referer，否则可能被 403 拒绝
        if isinstance(qs, baidu_dl.BaiduShare):
            dl.headers.update({"User-Agent": baidu_dl.UA, "Referer": qs.ref})
            dl.cookies.update(qs.session.cookies)
        max_attempts = 200 if auto_retry else quark_dl.MAX_RETRY
        stalled = 0
        last_have = -1

        for attempt in range(1, max_attempts + 1):
            if self.cancel.is_set():
                return False
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if expect_size and have >= expect_size:
                os.replace(part, dest)
                return True

            # 每轮重新取直链，解决百度/夸克直链过期问题
            try:
                url = qs.get_direct_url(entry["fid"], entry["tok"])
            except Exception as ex:
                msg = str(ex)
                if any(k in msg for k in ("41006", "分享不存在", "Cookie", "未登录", "errno=-20", "验证码")):
                    self._post("log", f"    [停止] 取直链被拒绝：{msg[:160]}")
                    self._post("status", f"百度风控：{msg[:130]}")
                    return False
                url = None
                reason = f"取直链失败：{msg[:100]}"
            else:
                reason = ""
            if isinstance(qs, baidu_dl.BaiduShare):
                dl.cookies.update(qs.session.cookies)

            if url and parallel and isinstance(qs, baidu_dl.BaiduShare) and expect_size > 0:
                ok, reason, fatal = self._download_parallel(
                    dl, url, part, dest, have, expect_size, progress_cb)
                if ok:
                    return True
                have = os.path.getsize(part) if os.path.exists(part) else 0
                if fatal:
                    self._post("log", f"    [停止] {reason}：百度服务端拒绝直链下载，可能需转存到自己的网盘或开通 SVIP")
                    self._post("status", f"百度拒绝直链下载（{reason}）：需转存到网盘或开通 SVIP")
                    return False

            if url:
                start = have
                headers = {"Range": f"bytes={start}-"} if start > 0 else {}
                try:
                    with dl.get(url, headers=headers, stream=True, timeout=(15, 90)) as r:
                        if r.status_code == 416:
                            if expect_size and have >= expect_size:
                                os.replace(part, dest)
                                return True
                            with dl.get(url, stream=True, timeout=(15, 90)) as r2:
                                r2.raise_for_status()
                                if self._write_stream(r2, part, dest, 0, "wb", expect_size, progress_cb):
                                    return True
                            reason = "服务端不支持续传，改为从头下载"
                        else:
                            if r.status_code == 403:
                                body = r.text[:400]
                                m = re.search(r'error_code["\']?\s*[:=]\s*["\']?(\d+)', body)
                                code = m.group(1) if m else ""
                                reason = "HTTP 403" + (f" (error_code {code})" if code else "")
                                if isinstance(qs, baidu_dl.BaiduShare) and code in ("31360", "31361", "31064"):
                                    self._post("log", f"    [停止] {reason}：百度服务端拒绝直链下载，可能需转存到自己的网盘或开通 SVIP")
                                    self._post("status", f"百度拒绝直链下载（{reason}）：需转存到网盘或开通 SVIP")
                                    return False
                            r.raise_for_status()
                            cr = r.headers.get("Content-Range", "")
                            # 请求续传但服务端返回 200 或起始位置不符，必须覆盖/截断，避免损坏
                            if start > 0 and (r.status_code != 206 or
                                              (cr and not cr.strip().startswith(f"bytes {start}-"))):
                                m = re.match(r"bytes\s+(\d+)-", cr.strip())
                                start = int(m.group(1)) if m else 0
                                if start > 0 and start < have:
                                    with open(part, "r+b") as f:
                                        f.truncate(start)
                                mode = "wb" if start == 0 else "ab"
                            else:
                                mode = "ab" if start > 0 else "wb"
                            if self._write_stream(r, part, dest, start, mode, expect_size, progress_cb):
                                return True
                            reason = "数据流提前结束"
                except Exception as e:
                    reason = str(e)[:120]

            if not auto_retry or self.cancel.is_set():
                return False

            # 连续多轮毫无进展（如直链持续失效/Cookie 过期）则停止，避免无限空转
            if have == last_have:
                stalled += 1
            else:
                stalled = 0
            last_have = have
            if stalled >= 6:
                self._post("log", f"    [停止] 连续 {stalled} 次无进展：{reason}")
                self._post("status", "下载停滞，请更新百度 Cookie 或重新点「列出文件」后再试")
                return False

            delay = min(30, 1.5 * attempt)
            self._post("log", f"    [续连 {attempt}] 已下 {human_size(have)}，{reason}，{delay:.0f}s 后重试")
            pct = min(100.0, have / expect_size * 100) if expect_size else 0
            self._post("progress", pct,
                       f"自动续连（第 {attempt} 次）：已下 {human_size(have)} · {reason[:110]} · {delay:.0f}s 后重试")
            if self.cancel.wait(delay):
                return False
        return False

    def _download_parallel(self, dl, url, part, dest, have, expect_size, progress_cb,
                           workers=8, block_size=2 * 1024 * 1024):
        """百度 8 路 Range 分块并发写入同一 .part，返回 (完成, 原因, 是否致命)。"""
        import concurrent.futures

        # 确保 .part 存在且长度正好等于续传起点 have
        with open(part, "ab"):
            pass
        if os.path.getsize(part) != have:
            with open(part, "r+b") as f:
                f.truncate(have)
        remain = expect_size - have
        if remain <= 0:
            os.replace(part, dest)
            return True, "", False
        blocks = []
        for i in range((remain + block_size - 1) // block_size):
            st = have + i * block_size
            en = min(expect_size - 1, st + block_size - 1)
            blocks.append((st, en))

        done = set()
        lock = threading.Lock()
        written = [0]
        abort = threading.Event()
        fatal = [""]
        reason = [""]
        fallback = [False]

        class Fatal(Exception):
            pass

        def fetch(idx, st, en):
            ss = requests.Session()
            ss.headers.update(dict(dl.headers))
            ss.cookies.update(dl.cookies)
            try:
                if abort.is_set() or self.cancel.is_set():
                    return
                with ss.get(url, headers={"Range": f"bytes={st}-{en}"},
                            stream=True, timeout=(15, 90)) as r:
                    if r.status_code == 403:
                        body = r.text[:400]
                        m = re.search(r'error_code["\']?\s*[:=]\s*["\']?(\d+)', body)
                        code = m.group(1) if m else ""
                        if code in ("31360", "31361", "31064"):
                            raise Fatal(f"HTTP 403 (error_code {code})")
                        raise RuntimeError(f"HTTP 403" + (f" (error_code {code})" if code else ""))
                    if r.status_code != 206:
                        if r.status_code == 200:
                            fallback[0] = True
                        raise RuntimeError(f"分块请求返回 HTTP {r.status_code}")
                    cr = r.headers.get("Content-Range", "").strip()
                    m = re.match(r"bytes\s+(\d+)-", cr)
                    if not m or int(m.group(1)) != st:
                        raise RuntimeError("Content-Range 与请求区间不符")
                    with open(part, "r+b") as f:
                        f.seek(st)
                        for ch in r.iter_content(quark_dl.CHUNK):
                            if abort.is_set() or self.cancel.is_set():
                                return
                            if ch:
                                f.write(ch)
                                with lock:
                                    written[0] += len(ch)
                                    progress_cb(min(expect_size, have + written[0]))
            except Fatal as e:
                fatal[0] = str(e)
                abort.set()
            except Exception as e:
                with lock:
                    if not reason[0]:
                        reason[0] = str(e)[:120]
                abort.set()
            else:
                with lock:
                    done.add(idx)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(blocks))) as pool:
            futs = [pool.submit(fetch, i, st, en) for i, (st, en) in enumerate(blocks)]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    fut.result()
                except Exception:
                    abort.set()

        if fatal[0] and not fallback[0]:
            return False, fatal[0], True
        if fallback[0]:
            # 服务端忽略 Range，回到单线程路径
            return False, "FALLBACK_SINGLE", False

        # 只保留从 have 开始的连续已完成前缀，截断空洞，保证续传文件完整
        k = 0
        while k < len(blocks) and k in done:
            k += 1
        keep = have + sum(en - st + 1 for st, en in blocks[:k])
        with open(part, "r+b") as f:
            f.truncate(keep)

        if k == len(blocks) and keep == expect_size:
            os.replace(part, dest)
            return True, "", False
        return False, reason[0] or f"分块中断，已保留 {human_size(keep)}", False

    def _write_stream(self, resp, part, dest, start, mode, expect_size, progress_cb):
        written = start
        with open(part, mode) as f:
            for chunk in resp.iter_content(quark_dl.CHUNK):
                if self.cancel.is_set():
                    return False
                if chunk:
                    f.write(chunk)
                    written += len(chunk)
                    progress_cb(written)
        got = os.path.getsize(part)
        if expect_size and got != expect_size:
            # 保留 .part 供下一轮续连；超出预期则截断
            if got > expect_size:
                with open(part, "r+b") as f:
                    f.truncate(expect_size)
            return False
        os.replace(part, dest)
        return True

    def _finish(self, ok, fail, skip, out_root):
        self._set_busy(False)
        msg = f"完成：成功 {ok}，失败 {fail}，跳过 {skip}  ·  保存目录：{out_root}"
        self.info_var.set(msg)
        self._log("[DONE] " + msg)
        self.prog["value"] = 100.0 if ok or skip else 0
        messagebox.showinfo("下载完成", msg)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
