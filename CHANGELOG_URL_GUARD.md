# url_guard 变更说明（v1.5.1 / commit `8257ad3`）

## 一、变更背景

ClawHub 对旧版 `1.1.0` 的安全扫描结论为 `security.status_not_clean`，摘要指出：

> The scanners rate this skill suspicious because its downloader uses network destinations beyond the declared scope and follows returned download links without limiting their destinations.
> （下载器访问了超出声明范围的网络目标，且跟随返回的下载链接时未限制目标域。）

具体到代码层面，百度 `d.pcs.baidu.com` 返回的直链会经 HTTP 302 跳转到 `*.baidupcs.com` 存储节点，而 `requests` 默认 `allow_redirects=True`，此前未对直链与每一跳重定向目标做域名校验；同时技能文档中的 `permissions` 只声明了 3 个域名，未覆盖实际使用的夸克 API/CDN 与百度存储节点。

本次变更针对这两点做**实质性代码防护 + 权限声明对齐**，而非仅修改措辞。

## 二、核心实现：`url_guard.py`（新增，89 行）

| 能力 | 说明 |
|---|---|
| `ALLOWED_EXACT_HOSTS` | 精确放行：`pan.quark.cn`、`drive.quark.cn`、`drive-pc.quark.cn`、`drive-h.quark.cn`、`vt.quark.cn`、`pan.baidu.com`、`passport.baidu.com`、`d.pcs.baidu.com` |
| `ALLOWED_HOST_SUFFIXES` | 后缀放行：`*.drive.quark.cn`（夸克 CDN，如 `dl-c-sz-u.drive.quark.cn`）、`*.pcs.baidu.com`、`*.baidupcs.com`（百度存储节点） |
| `is_allowed_host()` | 大小写无关、规范化尾点的主机白名单判定；**刻意不放开整个 `*.baidu.com`** |
| `check_url(url, allow_local=False)` | 强制 HTTPS + 443 端口，禁止 URL 内嵌 `user:pass` 凭据，禁止非白名单主机；`allow_local=True` 时仅允许 `127.0.0.1` / `localhost` 的 `http` / `ws`（供 Edge CDP 登录） |
| `guarded_get(session, url, ..., allow_local=False, **kwargs)` | 逐跳重定向校验：每跳设 `allow_redirects=False`，在发起下一跳请求**之前**用 `urljoin` 解析 `Location` 并调用 `check_url`；保留原请求头与 Cookie，检测重定向循环，最多 6 跳；不合法抛 `BlockedURL` |
| `BlockedURL` | 自定义异常，供上层区分「安全策略拒绝」与「网络/风控失败」，避免无效自动续连 |

## 三、逐文件改动清单（8 个文件，+159 / -15）

| 文件 | 改动 |
|---|---|
| `url_guard.py` | 新增白名单校验与受控重定向模块 |
| `quark_gui.py` | `_download_auto`（取直链后、单路流式下载、416 重下）、`_download_parallel`（分块 `fetch`）全部改用 `guarded_get`；捕获 `BlockedURL` 作为致命错误立即中止，输出中英双语安全提示，不进入自动重试/自愈流程 |
| `quark_dl.py` | `get_direct_url()` 对 `_rich_preview` 与 `_video_preview` 返回的 URL 先做 `check_url`；CLI `download()` 两处请求改用 `guarded_get` |
| `baidu_dl.py` | `get_direct_url()` 对 `sharedownload` 返回的 `dlink` 先做 `check_url` |
| `precheck.py` | 体检 Range 探针改用 `guarded_get`；`BlockedURL` 单独捕获，输出 `verdict=block`、`recommend_workers=1` |
| `baidu_login.py` | `_CDP.__init__` 连接前 `check_url(..., allow_local=True)`；`webSocketDebuggerUrl` 必须为主机 `127.0.0.1`；`/json/version`、`/json/list` 全部 `allow_redirects=False` |
| `build_exe.py` | PyInstaller 增加 `--hidden-import url_guard`，保证三个单文件 exe 打包进该模块 |
| `i18n.py` | 新增 `reason_blocked_host` / `status_blocked_host` 中英词条（中英各 186 条，占位符一致） |

技能包同步文件：`D:/skills/pan-direct-downloader/SKILL.md`、`manifest.yaml` 升至 `1.5.1`，`scripts/` 下同步全部改动脚本并新增 `url_guard.py`。

## 四、网络权限声明收紧

`SKILL.md` frontmatter `permissions` 由原来 3 个域名扩展并精确对齐为 12 个域名 + 本地回环：

```
network:pan.quark.cn, network:drive.quark.cn, network:drive-pc.quark.cn,
network:drive-h.quark.cn, network:vt.quark.cn, network:*.drive.quark.cn,
network:pan.baidu.com, network:passport.baidu.com, network:d.pcs.baidu.com,
network:*.pcs.baidu.com, network:*.baidupcs.com, network:127.0.0.1,
file_write:user_selected_download_directory, file_write:.baidu_profile,
shell:local_pyinstaller_build_only
```

权限表按「夸克 API / 夸克 CDN / 百度 API / 百度 CDN / 本地回环 / 文件写入 / 本地进程」分项列出用途，并明文写明下载直链与逐跳重定向强制官方域名白名单、本地回环仅用于 Edge CDP 临时端口且禁重定向。描述字段同步补充该安全策略。

## 五、行为变化与兼容性

- **正常下载无感**：夸克 `dl-c-*.drive.quark.cn` 直链、百度 `d.pcs.baidu.com` → `bjdd-ct11.baidupcs.com` 302 跳转均在白名单内，Range 续传、分块并发、限速、CRC64/MD5 校验行为不变。
- **安全拦截立即失败**：直链或任意跳转目标为非授权域名、非 HTTPS、非 443 端口或带内嵌凭据时直接中止，界面提示「安全策略拦截：拒绝非授权域名：xxx / Security policy blocked: ...」，不会重试或进入风控自愈。
- **本地回环严格受限**：仅 `127.0.0.1` / `localhost` 的 Edge CDP 调试端口可用，禁止重定向；不监听常驻服务。

## 六、验证结果

| 项目 | 结果 |
|---|---|
| 新增 `test_url_guard.py` | 7 项全过：真实主机放行、伪装/非 HTTPS/非 443/内嵌凭据拒绝、回环白名单、合法 302 跟随、外部 302 在请求前拦截、相对协议外跳、重定向循环 |
| 既有测试套件 | `test_variants` / `test_p0_batch1` / `test_p1` / `test_about` / `test_restore` 全过；i18n 186 条中英一致、占位符 0 差异 |
| 真实端到端 | 夸克 4 路 17,840,399 B / 9.1s CRC64 通过；2 路限速 2MB/s 字节一致；百度 4 路 19,644,754 B / 10.3s（含 302 到 `*.baidupcs.com`）MD5 通过；体检与验收对账单正常 |
| 单文件 exe | 标准版 15,134,841 B、体检验收版 15,132,627 B、体检自愈版 15,134,820 B 重打并逐个真实窗口启动冒烟通过 |

## 七、发布状态

- GitHub `oracis/pan-direct-downloader`：提交 `8257ad3` 已推送；Release `v1.0.0` 三个 exe 资产已替换为新构建。
- SkillHub：`1.5.1` 入库成功（`versionId=657202`，18 文件 + 图标，`reviewStatus: pending`）。
- ClawHub：`1.5.1` 已提交，处于安全扫描期（旧公开版 1.1.0 仍显示 `security.status_not_clean`）。

## 八、维护提示

若未来夸克或百度更换 CDN 域名，需要**同时**在 `url_guard.py` 的 `ALLOWED_EXACT_HOSTS` / `ALLOWED_HOST_SUFFIXES` 与 `SKILL.md` 的 `permissions` / 权限表中添加对应域名，并重新打包 exe、递增技能版本；不要为绕过拦截而放宽为通配父域（如 `*.baidu.com`）。
