# -*- coding: utf-8 -*-
"""
PSTools Ultimate Console v2.0 (pt2.py)
Sysinternals PSTools 13合1 全能图形化终端控制台 — 修复与增强版

主要修复与增强:
1. 修复 PsLogList 参数错误: -o 事件源 (原误写 -source)、-f e/w 事件类型过滤 (原误用 -e/-w)、-e 排除ID、新增 -w 实时等待事件流与 -z 列出日志。
2. 修复 PsPing 参数错误: 区分 ICMP / TCP(:port) / Latency(-l) / Bandwidth(-b) / Server(-s)，仅在延迟/带宽模式使用 -u。
3. 修复 PsExec 参数逻辑: -f/-v 仅作用于 -c 复制模式，支持 shlex 引号解析、工作目录 -w、提权 -h、不等待 -d 及独立交互控制台窗口模式。
4. 修复 PsFile / PsLoggedOn / PsShutdown / PsService 的参数映射及互斥逻辑错误。
5. 修复阻塞执行与线程安全 Bug: 使用 Popen 异步流式输出 + Queue/after 主线程安全渲染，支持一键终止任务、UTF-16LE(如 PsList)/GBK/UTF-8 自动解码。
6. 安全性与易用性增强: 日志与复制指令自动脱敏 -p 密码及新密码、全局持久化远程目标/凭据、历史记录、高分屏 DPI 适配、UAC 管理员状态检测与一键提权重启、日志搜索/导出与交互确认。
"""

import ctypes
import datetime
import os
import platform
import queue
import shlex
import shutil
import struct
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    DND_FILES = None
    TkinterDnD = None
    HAS_DND = False


APP_TITLE = "Sysinternals PSTools 全能极客终端 v2.0 (Fix & Pro)"
BASE_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)

# 13 个内核可执行文件映射: key -> (32位文件名, 64位文件名, 是否支持 -nobanner)
TOOL_KERNELS = {
    "psexec":     ("PsExec.exe",     "PsExec64.exe",     True),
    "psping":     ("psping.exe",     "psping64.exe",     False),
    "pskill":     ("pskill.exe",     "pskill64.exe",     True),
    "pssuspend":  ("pssuspend.exe",  "pssuspend64.exe",  True),
    "pslist":     ("pslist.exe",     "pslist64.exe",     True),
    "psfile":     ("psfile.exe",     "psfile64.exe",     True),
    "psloggedon": ("PsLoggedon.exe", "PsLoggedon64.exe", True),
    "psgetsid":   ("PsGetsid.exe",   "PsGetsid64.exe",   True),
    "psservice":  ("PsService.exe",  "PsService64.exe",  True),
    "psinfo":     ("PsInfo.exe",     "PsInfo64.exe",     True),
    "pspasswd":   ("pspasswd.exe",   "pspasswd64.exe",   True),
    "psloglist":  ("psloglist.exe",  "psloglist64.exe",  True),
    "psshutdown": ("psshutdown.exe", "psshutdown64.exe", True),
}

# 日志类型过滤映射 (PsLogList -f)
LOG_TYPE_MAP = [
    ("全部类型", ""),
    ("仅错误 (-f e)", "e"),
    ("仅警告 (-f w)", "w"),
    ("错误+警告 (-f we)", "we"),
    ("仅信息 (-f i)", "i"),
    ("失败审核 (-f f)", "f"),
    ("成功审核 (-f s)", "s"),
]


# ==============================================================================
# 底层纯函数辅助 (便于跨平台静态分析与单元测试)
# ==============================================================================

def enable_high_dpi():
    """启用 Windows 高 DPI 缩放感知，防止字体模糊。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def is_user_admin() -> bool:
    """检测当前进程是否具备管理员权限。"""
    if sys.platform != "win32":
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def detect_windows_arch() -> tuple[bool, str]:
    """检测操作系统是否为 64 位及其架构名称。"""
    arch_env = (
        os.environ.get("PROCESSOR_ARCHITEW6432")
        or os.environ.get("PROCESSOR_ARCHITECTURE")
        or ""
    ).upper()
    machine = (platform.machine() or "").upper()
    combined = arch_env or machine
    if any(k in combined for k in ("AMD64", "X86_64", "EM64T")):
        return True, "x64 (AMD64)"
    if "ARM64" in combined or "AARCH64" in combined:
        return True, "ARM64"
    if struct.calcsize("P") * 8 == 64:
        return True, combined or "64-bit"
    return False, combined or "x86 (32-bit)"


def resolve_kernel_path(tool_key: str, base_dir: str = BASE_DIR, prefer_64: bool | None = None) -> tuple[str | None, str]:
    """
    解析并返回指定工具的内核绝对路径与架构提示。
    prefer_64=None 时自动按系统架构优先选 64 位，缺失时回退 32 位；
    也可显式传入 True/False 强制偏好某一位数 (不存在时尝试回退)。
    """
    entry = TOOL_KERNELS.get(tool_key)
    if not entry:
        return None, f"未知工具键: {tool_key}"
    name32, name64, _ = entry
    auto_is_64, _ = detect_windows_arch()
    use_64 = auto_is_64 if prefer_64 is None else prefer_64

    candidates = [name64, name32] if use_64 else [name32, name64]
    search_dirs = [base_dir]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass and meipass not in search_dirs:
        search_dirs.append(meipass)

    for cname in candidates:
        for sdir in search_dirs:
            full = os.path.join(sdir, cname)
            if os.path.isfile(full):
                bit_tag = "64位" if cname == name64 else "32位"
                return full, bit_tag
        which_path = shutil.which(cname)
        if which_path and os.path.isfile(which_path):
            bit_tag = "64位(PATH)" if cname == name64 else "32位(PATH)"
            return which_path, bit_tag

    return None, f"缺失内核文件: {' 或 '.join(candidates)}"


def normalize_remote_target(raw_host: str) -> str:
    """规范化远程主机/批量文件目标。返回 ''、'\\\\host'、'@file' 等。"""
    host = (raw_host or "").strip()
    if not host:
        return ""
    # 剥离拖拽路径可能带有的首尾双引号
    if host.startswith('"') and host.endswith('"') and len(host) >= 2:
        host = host[1:-1].strip()
    if not host:
        return ""
    if host.startswith("@"):
        return host
    # 如果直接拖入了一个主机列表 txt 文件，自动转为 @file 语法
    if (host.lower().endswith(".txt") or (":" in host and "\\" in host and not host.startswith("\\\\"))) and os.path.isfile(host):
        return f"@{host}"
    if host.startswith("\\\\"):
        return host
    return f"\\\\{host}"


def split_windows_args(raw_args: str) -> list[str]:
    """按 Windows 命令行语义拆分附加参数，保留带空格的引号字符串内容。"""
    text = (raw_args or "").strip()
    if not text:
        return []
    try:
        tokens = shlex.split(text, posix=False)
    except ValueError:
        tokens = text.split()
    cleaned = []
    for tok in tokens:
        if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
            cleaned.append(tok[1:-1])
        else:
            cleaned.append(tok)
    return cleaned


def mask_command_args(cmd_args: list[str], mask_pspasswd_new: bool = False) -> list[str]:
    """脱敏命令列表中的密码参数 (-p <pwd> 及可选 pspasswd 新密码)。"""
    masked = list(cmd_args)
    i = 0
    while i < len(masked):
        low = masked[i].lower()
        if low in ("-p", "/p") and i + 1 < len(masked):
            masked[i + 1] = "******"
            i += 2
            continue
        i += 1
    if mask_pspasswd_new and len(masked) >= 2:
        # pspasswd 末尾位置参数 [Account] [NewPassword]
        # 若最后两个均不以 - / \\ @ 开头且前一个不是选项值，则最后一项是新密码
        last = masked[-1]
        prev = masked[-2]
        if (
            not last.startswith(("-", "/", "\\\\", "@"))
            and not prev.startswith(("-", "/"))
        ):
            masked[-1] = "******"
    return masked


def format_cmd_for_display(cmd_args: list[str], mask_pspasswd_new: bool = False) -> str:
    """将命令参数列表格式化为适合展示与复制的安全命令行字符串。"""
    safe = mask_command_args(cmd_args, mask_pspasswd_new=mask_pspasswd_new)
    return subprocess.list2cmdline(safe)


def decode_sysinternals_bytes(raw: bytes) -> str:
    """
    智能解码 Sysinternals 工具输出:
    - PsList 等部分工具可能输出 UTF-16LE (含大量 \\x00 字节或 BOM)
    - 其他工具输出 UTF-8 或系统本地编码 (Windows 中文环境为 gbk/cp936)
    """
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16", errors="replace").replace("\x00", "")
        except Exception:
            pass
    # 检测无 BOM 的 UTF-16LE (PsList 常见: 偶数字节且每2字节含一个 \x00)
    null_count = raw.count(b"\x00")
    if len(raw) >= 4 and null_count >= max(2, len(raw) // 5):
        # 偶数字节对齐处理，防止被 chunk 切断时尾部报错
        body = raw
        # 若开头是 ASCII \r\n 后面才变成 UTF-16 (PsList 实际会在头部混合 \r\n)
        if b"\x00" in body:
            try:
                even_len = len(body) - (len(body) % 2)
                candidate = body[:even_len].decode("utf-16-le", errors="ignore")
                # 验证是否真的主要是可打印字符
                ascii_clean = body.replace(b"\x00", b"")
                # 对比直接去 \x00 后按 gbk 解码，如果 candidate 出现大量生僻汉字说明偏移了1字节
                weird = sum(1 for ch in candidate if ord(ch) > 0x2E80)
                if weird <= max(2, len(candidate) // 10):
                    return candidate.replace("\x00", "")
                return ascii_clean.decode("gbk" if sys.platform == "win32" else "utf-8", errors="replace")
            except Exception:
                pass
        raw = raw.replace(b"\x00", b"")

    for enc in ("utf-8", "gbk" if sys.platform == "win32" else "utf-8", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ==============================================================================
# 命令构造器 (纯逻辑，与 GUI 解耦，便于直接测试与维护)
# ==============================================================================

def _prepend_common_flags(tool_key: str, cmd: list[str], accept_eula: bool, nobanner: bool):
    if accept_eula:
        cmd.append("-accepteula")
    supports_nobanner = TOOL_KERNELS.get(tool_key, ("", "", False))[2]
    if nobanner and supports_nobanner:
        cmd.append("-nobanner")


def _append_remote_creds(cmd: list[str], host: str, user: str, pwd: str, support_remote: bool = True, support_creds: bool = True):
    target = normalize_remote_target(host)
    if support_remote and target:
        cmd.append(target)
        if support_creds and user.strip():
            cmd.extend(["-u", user.strip()])
            if pwd:
                cmd.extend(["-p", pwd])
    elif support_creds and target and user.strip():
        cmd.extend(["-u", user.strip()])


def build_psexec_cmd(kernel: str, *, accept_eula: bool, nobanner: bool, host: str, user: str, pwd: str,
                     run_system: bool, no_profile: bool, elevated: bool, limited: bool,
                     dont_wait: bool, interactive: bool, session_id: str, winlogon: bool,
                     copy_prog: bool, force_copy: bool, copy_newer: bool,
                     work_dir: str, connect_timeout: str, priority: str, affinity: str,
                     prog: str, args_str: str) -> list[str]:
    if not prog.strip():
        raise ValueError("必须填写目标可执行程序路径或命令 (如 cmd.exe / whoami)！")
    cmd = [kernel]
    _prepend_common_flags("psexec", cmd, accept_eula, nobanner)
    _append_remote_creds(cmd, host, user, pwd)
    if connect_timeout.strip():
        cmd.extend(["-n", connect_timeout.strip()])
    if run_system:
        cmd.append("-s")
    elif no_profile:
        cmd.append("-e")
    if elevated:
        cmd.append("-h")
    if limited:
        cmd.append("-l")
    if dont_wait:
        cmd.append("-d")
    if interactive:
        cmd.append("-i")
        if session_id.strip():
            cmd.append(session_id.strip())
    if winlogon:
        cmd.append("-x")
    if copy_prog:
        cmd.append("-c")
        if force_copy:
            cmd.append("-f")
        elif copy_newer:
            cmd.append("-v")
    if work_dir.strip():
        cmd.extend(["-w", work_dir.strip()])
    if priority.strip() and priority != "normal":
        cmd.append(f"-{priority.strip()}")
    if affinity.strip():
        cmd.extend(["-a", affinity.strip()])
    cmd.append(prog.strip())
    cmd.extend(split_windows_args(args_str))
    return cmd


def build_psping_cmd(kernel: str, *, accept_eula: bool, mode: str, dest: str, port: str,
                     ip_ver: str, continuous: bool, count: str, interval: str, warmup: str,
                     req_size: str, quiet: bool, histogram: bool, hist_spec: str,
                     use_udp: bool, udp_target_bw: str, receive_mode: bool,
                     outstanding_io: str, open_firewall: bool) -> list[str]:
    """
    PsPing v2.12 精确语法:
    - ICMP:      psping [-t|-n count[s]] [-i interval] [-w count] [-q] [-h ...] [-l size[k]] [-6|-4] dest
    - TCP Ping:  psping [-t|-n count[s]] [-i interval] [-w count] [-q] [-h ...] [-6|-4] dest:port
    - Latency:   psping -l size[k|m] -n count[s] [-r] [-u] [-w count] [-f] [-h ...] [-6|-4] dest:port
    - Bandwidth: psping -b -l size[k|m] -n count[s] [-r] [-u [target]] [-i outstanding] [-w count] [-f] [-h ...] [-6|-4] dest:port
    - Server:    psping [-6|-4] [-f] -s address:port
    """
    d = (dest or "").strip()
    p = (port or "").strip()
    if not d:
        raise ValueError("请输入目标主机 / IP 地址 (服务端监听模式可填 0.0.0.0 或本机监听IP)！")

    cmd = [kernel]
    if accept_eula:
        cmd.append("-accepteula")
    if ip_ver in ("-4", "-6"):
        cmd.append(ip_ver)

    def _endpoint() -> str:
        if ":" in d and not p:
            return d
        if not p:
            raise ValueError("当前模式需要指定端口号 (例如 443 / 5000)！")
        # IPv6 地址加方括号保护
        if ":" in d and not d.startswith("["):
            return f"[{d}]:{p}"
        return f"{d}:{p}"

    if mode == "server":
        if open_firewall:
            cmd.append("-f")
        cmd.extend(["-s", _endpoint()])
        return cmd

    if mode in ("latency", "bandwidth"):
        if mode == "bandwidth":
            cmd.append("-b")
        sz = req_size.strip() or ("64k" if mode == "bandwidth" else "8k")
        cnt = count.strip() or ("10s" if mode == "bandwidth" else "100")
        cmd.extend(["-l", sz, "-n", cnt])
        if receive_mode:
            cmd.append("-r")
        if use_udp:
            cmd.append("-u")
            if mode == "bandwidth" and udp_target_bw.strip():
                cmd.append(udp_target_bw.strip())
        if mode == "bandwidth" and outstanding_io.strip():
            cmd.extend(["-i", outstanding_io.strip()])
        if warmup.strip():
            cmd.extend(["-w", warmup.strip()])
        if open_firewall:
            cmd.append("-f")
        if histogram:
            cmd.append("-h")
            if hist_spec.strip():
                cmd.append(hist_spec.strip())
        cmd.append(_endpoint())
        return cmd

    # ICMP or TCP Ping
    if continuous:
        cmd.append("-t")
    elif count.strip():
        cmd.extend(["-n", count.strip()])
    if interval.strip():
        cmd.extend(["-i", interval.strip()])
    if warmup.strip():
        cmd.extend(["-w", warmup.strip()])
    if quiet:
        cmd.append("-q")
    if histogram:
        cmd.append("-h")
        if hist_spec.strip():
            cmd.append(hist_spec.strip())
    if mode == "icmp" and req_size.strip():
        cmd.extend(["-l", req_size.strip()])

    if mode == "tcp":
        cmd.append(_endpoint())
    else:
        cmd.append(d)
    return cmd


def build_psloglist_cmd(kernel: str, *, accept_eula: bool, nobanner: bool, host: str, user: str, pwd: str,
                        log_name: str, type_filter: str, count_n: str, hours: str, days: str, minutes: str,
                        after_date: str, before_date: str, source_inc: str, source_exc: str,
                        include_ids: str, exclude_ids: str, wait_live: bool,
                        single_line: bool, delimiter: str, extended: bool, oldest_first: bool,
                        list_logs: bool) -> list[str]:
    """
    PsLogList v2.82 精确语法:
    -o source[,...] 包含来源, -q source[,...] 排除来源,
    -f filter (e/w/i/s/f), -i IDs 包含ID, -e IDs 排除ID, -w 实时等待新事件(仅本机),
    -z 列出所有已注册日志通道。
    """
    cmd = [kernel]
    _prepend_common_flags("psloglist", cmd, accept_eula, nobanner)
    _append_remote_creds(cmd, host, user, pwd)

    if list_logs:
        cmd.append("-z")
        return cmd

    if single_line:
        cmd.append("-s")
        if delimiter.strip():
            cmd.extend(["-t", delimiter.strip()])
    if wait_live:
        if normalize_remote_target(host):
            raise ValueError("-w (实时等待新事件) 仅支持本地计算机，请先清空远程目标！")
        cmd.append("-w")
    else:
        # -m / -n / -d / -h
        if minutes.strip():
            cmd.extend(["-m", minutes.strip()])
        elif hours.strip():
            cmd.extend(["-h", hours.strip()])
        elif days.strip():
            cmd.extend(["-d", days.strip()])
        elif count_n.strip():
            cmd.extend(["-n", count_n.strip()])

    if extended:
        cmd.append("-x")
    if oldest_first:
        cmd.append("-r")
    if after_date.strip():
        cmd.extend(["-a", after_date.strip()])
    if before_date.strip():
        cmd.extend(["-b", before_date.strip()])
    if type_filter.strip():
        cmd.extend(["-f", type_filter.strip()])
    if include_ids.strip():
        cmd.extend(["-i", include_ids.strip()])
    if exclude_ids.strip():
        cmd.extend(["-e", exclude_ids.strip()])
    if source_inc.strip():
        cmd.extend(["-o", source_inc.strip()])
    if source_exc.strip():
        cmd.extend(["-q", source_exc.strip()])
    if log_name.strip():
        cmd.append(log_name.strip())
    return cmd


def build_psshutdown_cmd(kernel: str, *, accept_eula: bool, nobanner: bool, host: str, user: str, pwd: str,
                         action: str, force: bool, allow_cancel: bool, delay: str,
                         msg_timeout: str, message: str, connect_timeout: str) -> list[str]:
    """
    PsShutdown v2.6 精确语法:
    动作互斥: -s|-r|-h|-d|-k|-a|-l|-o|-x
    -t/-f/-c/-m/-v 仅适用于关机/重启/断电/注销 (-s/-r/-k/-o)，对锁屏(-l)/休眠(-h)/睡眠(-d)/取消(-a) 自动忽略不合法参数。
    """
    cmd = [kernel]
    _prepend_common_flags("psshutdown", cmd, accept_eula, nobanner)
    cmd.append(action)

    supports_countdown_msg = action in ("-s", "-r", "-k", "-o")
    if supports_countdown_msg:
        if force:
            cmd.append("-f")
        if allow_cancel:
            cmd.append("-c")
        if delay.strip():
            cmd.extend(["-t", delay.strip()])
        if msg_timeout.strip():
            cmd.extend(["-v", msg_timeout.strip()])
        if message.strip():
            cmd.extend(["-m", message.strip()])

    target = normalize_remote_target(host)
    if target:
        if user.strip():
            cmd.extend(["-u", user.strip()])
            if pwd:
                cmd.extend(["-p", pwd])
        if connect_timeout.strip():
            cmd.extend(["-n", connect_timeout.strip()])
        cmd.append(target)
    return cmd


# ==============================================================================
# 主应用程序类
# ==============================================================================

class PSToolsConsoleV2:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1260x850")
        self.root.minsize(1040, 700)

        self.is_64_sys, self.arch_label = detect_windows_arch()
        self.is_admin = is_user_admin()

        # 异步进程控制
        self.ui_queue: queue.Queue = queue.Queue()
        self.active_proc: subprocess.Popen | None = None
        self.proc_lock = threading.Lock()
        self.is_running = False
        self.last_cmd_masked = ""
        self.last_cmd_mask_pspasswd = False

        # 全局持久化状态 (切换工具不丢失)
        self.var_host = tk.StringVar()
        self.var_user = tk.StringVar()
        self.var_pass = tk.StringVar()
        self.var_show_pass = tk.BooleanVar(value=False)
        self.var_accept_eula = tk.BooleanVar(value=True)
        self.var_nobanner = tk.BooleanVar(value=True)
        self.var_kernel_mode = tk.StringVar(value="auto")  # auto / 64 / 32
        self.var_autoscroll = tk.BooleanVar(value=True)
        self.var_search_log = tk.StringVar()
        self.host_history: list[str] = ["", r"\\127.0.0.1"]

        # 样式颜色表
        self.colors = {
            "sidebar_bg": "#0f172a",
            "sidebar_btn": "#1e293b",
            "sidebar_hover": "#334155",
            "sidebar_active": "#2563eb",
            "bg_main": "#f1f5f9",
            "card_bg": "#ffffff",
            "border": "#e2e8f0",
            "text_main": "#0f172a",
            "text_muted": "#64748b",
            "term_bg": "#0b1120",
            "term_fg": "#e2e8f0",
            "accent": "#2563eb",
            "danger": "#dc2626",
            "success": "#16a34a",
            "warn": "#d97706",
        }

        self.nav_buttons: dict[str, tk.Button] = {}
        self.current_tool_key = "psexec"
        self.combo_host_ref = None

        self._setup_ttk_styles()
        self._build_layout()
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        self.root.after(40, self._drain_ui_queue)
        self.switch_stage("psexec")

    def _setup_ttk_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TCombobox", padding=4)
        style.configure("TCheckbutton", background=self.colors["card_bg"], font=("Microsoft YaHei UI", 9))
        style.configure("TRadiobutton", background=self.colors["card_bg"], font=("Microsoft YaHei UI", 9))

    def _build_layout(self):
        self.root.configure(bg=self.colors["bg_main"])

        # ---------------- 左侧极客工具栏 ----------------
        sidebar = tk.Frame(self.root, bg=self.colors["sidebar_bg"], width=235)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=self.colors["sidebar_bg"], pady=14, padx=14)
        brand.pack(fill="x")
        tk.Label(
            brand, text="PSTools Console", bg=self.colors["sidebar_bg"],
            fg="#ffffff", font=("Segoe UI", 14, "bold")
        ).pack(anchor="w")
        tk.Label(
            brand, text="v2.0 · 13合1 内核控制台", bg=self.colors["sidebar_bg"],
            fg="#94a3b8", font=("Microsoft YaHei UI", 8)
        ).pack(anchor="w", pady=(2, 0))

        # 架构与权限状态卡
        env_card = tk.Frame(sidebar, bg="#1e293b", padx=10, pady=8)
        env_card.pack(fill="x", padx=12, pady=(0, 8))
        tk.Label(
            env_card,
            text=f"架构: {self.arch_label} ({'优先64位' if self.is_64_sys else '32位'})",
            bg="#1e293b", fg="#cbd5e1", font=("Microsoft YaHei UI", 8)
        ).pack(anchor="w")

        admin_row = tk.Frame(env_card, bg="#1e293b")
        admin_row.pack(fill="x", pady=(4, 0))
        admin_txt = "🛡️ 管理员权限 (已提权)" if self.is_admin else "⚠️ 标准用户 (受限)"
        admin_fg = "#4ade80" if self.is_admin else "#fbbf24"
        tk.Label(admin_row, text=admin_txt, bg="#1e293b", fg=admin_fg, font=("Microsoft YaHei UI", 8, "bold")).pack(side="left")
        if not self.is_admin and sys.platform == "win32":
            tk.Button(
                admin_row, text="提权", command=self._relaunch_as_admin,
                bg="#d97706", fg="#ffffff", bd=0, padx=6, pady=1,
                font=("Microsoft YaHei UI", 7, "bold"), cursor="hand2"
            ).pack(side="right")

        # 导航菜单滚动容器
        nav_canvas = tk.Canvas(sidebar, bg=self.colors["sidebar_bg"], highlightthickness=0)
        nav_scroll = ttk.Scrollbar(sidebar, orient="vertical", command=nav_canvas.yview)
        nav_frame = tk.Frame(nav_canvas, bg=self.colors["sidebar_bg"])
        nav_frame.bind("<Configure>", lambda e: nav_canvas.configure(scrollregion=nav_canvas.bbox("all")))
        nav_canvas.create_window((0, 0), window=nav_frame, anchor="nw", width=218)
        nav_canvas.configure(yscrollcommand=nav_scroll.set)
        nav_canvas.pack(side="left", fill="both", expand=True, padx=(8, 0))
        nav_scroll.pack(side="right", fill="y")

        categories = [
            ("🚀 远程与网络探测", [
                ("psexec", "PsExec · 远程执行进程"),
                ("psping", "PsPing · 网络延迟/带宽"),
            ]),
            ("⚙️ 进程与资源锁控", [
                ("pskill", "PsKill · 强制终结进程树"),
                ("pssuspend", "PsSuspend · 冻结与唤醒"),
                ("pslist", "PsList · 实时内存与线程"),
                ("psfile", "PsFile · 远程文件句柄"),
            ]),
            ("🔍 账户与深度诊断", [
                ("psloggedon", "PsLoggedOn · 会话登录追踪"),
                ("psgetsid", "PsGetSid · SID 互查翻译"),
                ("psservice", "PsService · 系统服务控制"),
                ("psinfo", "PsInfo · 系统与补丁软硬件"),
                ("pspasswd", "PsPasswd · 批量密改密码"),
                ("psloglist", "PsLogList · 高级事件日志"),
            ]),
            ("⚡ 电源控制 (高危)", [
                ("psshutdown", "PsShutdown · 关机/重启/锁屏"),
            ]),
        ]

        for cat_title, items in categories:
            tk.Label(
                nav_frame, text=cat_title, bg=self.colors["sidebar_bg"],
                fg="#64748b", font=("Microsoft YaHei UI", 8, "bold"), anchor="w"
            ).pack(fill="x", padx=6, pady=(10, 3))
            for key, label in items:
                k_path, _ = resolve_kernel_path(key, prefer_64=self._get_prefer_64())
                dot = "●" if k_path else "○"
                btn = tk.Button(
                    nav_frame, text=f" {dot} {label}",
                    bg=self.colors["sidebar_bg"], fg="#cbd5e1",
                    activebackground=self.colors["sidebar_hover"], activeforeground="#ffffff",
                    bd=0, anchor="w", padx=8, pady=7, font=("Microsoft YaHei UI", 9),
                    cursor="hand2", command=lambda k=key: self.switch_stage(k)
                )
                btn.pack(fill="x", pady=1)
                self.nav_buttons[key] = btn

        # ---------------- 右侧主工作区 ----------------
        right_pane = tk.Frame(self.root, bg=self.colors["bg_main"])
        right_pane.pack(side="right", fill="both", expand=True, padx=14, pady=12)

        # 顶部功能栏 (标题 + 内核位宽 + EULA/NoBanner)
        topbar = tk.Frame(right_pane, bg=self.colors["card_bg"], bd=1, relief="solid", padx=14, pady=9)
        topbar.configure(highlightbackground=self.colors["border"], highlightthickness=1, bd=0)
        topbar.pack(fill="x", pady=(0, 10))

        self.lbl_tool_title = tk.Label(
            topbar, text="", bg=self.colors["card_bg"],
            fg=self.colors["text_main"], font=("Microsoft YaHei UI", 12, "bold")
        )
        self.lbl_tool_title.pack(side="left")

        self.lbl_kernel_badge = tk.Label(
            topbar, text="", bg="#dbeafe", fg="#1d4ed8",
            font=("Microsoft YaHei UI", 8, "bold"), padx=8, pady=2
        )
        self.lbl_kernel_badge.pack(side="left", padx=10)

        # 右侧开关区
        opt_right = tk.Frame(topbar, bg=self.colors["card_bg"])
        opt_right.pack(side="right")

        tk.Label(opt_right, text="内核:", bg=self.colors["card_bg"], fg=self.colors["text_muted"],
                 font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(0, 3))
        cmb_arch = ttk.Combobox(
            opt_right, textvariable=self.var_kernel_mode,
            values=["auto", "64", "32"], width=5, state="readonly"
        )
        cmb_arch.pack(side="left", padx=(0, 10))
        cmb_arch.bind("<<ComboboxSelected>>", lambda _e: self._refresh_kernel_badge())

        ttk.Checkbutton(opt_right, text="-nobanner (精简横幅)", variable=self.var_nobanner).pack(side="left", padx=4)
        ttk.Checkbutton(opt_right, text="-accepteula", variable=self.var_accept_eula).pack(side="left", padx=4)

        # 上下可调分割面板: 上方配置表单，下方输出终端
        paned = tk.PanedWindow(right_pane, orient="vertical", bg=self.colors["bg_main"], sashwidth=6, sashrelief="flat")
        paned.pack(fill="both", expand=True)

        # 可滚动参数面板外框
        stage_outer = tk.Frame(paned, bg=self.colors["card_bg"], highlightbackground=self.colors["border"], highlightthickness=1)
        paned.add(stage_outer, minsize=280, height=380)

        self.stage_canvas = tk.Canvas(stage_outer, bg=self.colors["card_bg"], highlightthickness=0)
        stage_vscroll = ttk.Scrollbar(stage_outer, orient="vertical", command=self.stage_canvas.yview)
        self.stage_container = tk.Frame(self.stage_canvas, bg=self.colors["card_bg"], padx=16, pady=12)

        self.stage_container.bind(
            "<Configure>",
            lambda _e: self.stage_canvas.configure(scrollregion=self.stage_canvas.bbox("all"))
        )
        self._stage_win_id = self.stage_canvas.create_window((0, 0), window=self.stage_container, anchor="nw")
        self.stage_canvas.bind(
            "<Configure>",
            lambda e: self.stage_canvas.itemconfigure(self._stage_win_id, width=e.width)
        )
        self.stage_canvas.configure(yscrollcommand=stage_vscroll.set)
        self.stage_canvas.pack(side="left", fill="both", expand=True)
        stage_vscroll.pack(side="right", fill="y")

        # 鼠标滚轮支持
        self.stage_canvas.bind("<Enter>", lambda _e: self.stage_canvas.bind_all("<MouseWheel>", self._on_stage_wheel))
        self.stage_canvas.bind("<Leave>", lambda _e: self.stage_canvas.unbind_all("<MouseWheel>"))

        # 下方控制台区域
        term_panel = tk.Frame(paned, bg=self.colors["card_bg"], highlightbackground=self.colors["border"], highlightthickness=1)
        paned.add(term_panel, minsize=220)

        term_bar = tk.Frame(term_panel, bg="#1e293b", padx=10, pady=6)
        term_bar.pack(fill="x")

        self.lbl_run_status = tk.Label(
            term_bar, text="● 就绪 (空闲)", bg="#1e293b", fg="#94a3b8",
            font=("Microsoft YaHei UI", 9, "bold")
        )
        self.lbl_run_status.pack(side="left")

        self.btn_stop = tk.Button(
            term_bar, text="⏹ 停止当前任务", command=self.stop_running_task,
            bg="#dc2626", fg="#ffffff", bd=0, padx=10, pady=3,
            font=("Microsoft YaHei UI", 8, "bold"), state="disabled", cursor="hand2"
        )
        self.btn_stop.pack(side="left", padx=(12, 0))

        # 工具按钮
        tb_right = tk.Frame(term_bar, bg="#1e293b")
        tb_right.pack(side="right")

        tk.Label(tb_right, text="查找:", bg="#1e293b", fg="#94a3b8", font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(0, 4))
        ent_search = tk.Entry(
            tb_right, textvariable=self.var_search_log, width=16,
            bg="#0f172a", fg="#e2e8f0", insertbackground="#ffffff", bd=0, font=("Consolas", 9)
        )
        ent_search.pack(side="left", ipady=2)
        ent_search.bind("<Return>", lambda _e: self._search_in_log())

        for txt, cmd in [
            ("高亮", self._search_in_log),
            ("复制命令", self._copy_last_cmd),
            ("复制输出", self._copy_log),
            ("导出日志", self._export_log),
            ("清空", self._clear_log),
        ]:
            tk.Button(
                tb_right, text=txt, command=cmd, bg="#334155", fg="#e2e8f0",
                bd=0, padx=7, pady=2, font=("Microsoft YaHei UI", 8), cursor="hand2"
            ).pack(side="left", padx=3)

        tk.Checkbutton(
            tb_right, text="自动滚屏", variable=self.var_autoscroll,
            bg="#1e293b", fg="#cbd5e1", selectcolor="#0f172a",
            activebackground="#1e293b", activeforeground="#ffffff",
            font=("Microsoft YaHei UI", 8)
        ).pack(side="left", padx=(4, 0))

        self.log_text = scrolledtext.ScrolledText(
            term_panel, bg=self.colors["term_bg"], fg=self.colors["term_fg"],
            font=("Consolas", 10), insertbackground="#ffffff", bd=0, padx=10, pady=8, wrap="word"
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_config("cmd", foreground="#38bdf8", font=("Consolas", 10, "bold"))
        self.log_text.tag_config("ok", foreground="#4ade80", font=("Consolas", 10, "bold"))
        self.log_text.tag_config("err", foreground="#f87171", font=("Consolas", 10, "bold"))
        self.log_text.tag_config("warn", foreground="#fbbf24")
        self.log_text.tag_config("dim", foreground="#64748b")
        self.log_text.tag_config("highlight", background="#eab308", foreground="#000000")

        self.append_log("PSTools Ultimate Console v2.0 已就绪。流式输出 + 密码脱敏 + 架构自适应已启用。\n", "ok")

    def _on_stage_wheel(self, event):
        try:
            self.stage_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def _get_prefer_64(self) -> bool | None:
        val = self.var_kernel_mode.get()
        if val == "64":
            return True
        if val == "32":
            return False
        return None

    def _refresh_kernel_badge(self):
        kpath, tag = resolve_kernel_path(self.current_tool_key, prefer_64=self._get_prefer_64())
        if kpath:
            self.lbl_kernel_badge.config(
                text=f"✓ {os.path.basename(kpath)} [{tag}]",
                bg="#dcfce7", fg="#15803d"
            )
        else:
            self.lbl_kernel_badge.config(
                text=f"✗ {tag}",
                bg="#fee2e2", fg="#b91c1c"
            )

    def _relaunch_as_admin(self):
        if sys.platform != "win32":
            return
        script = os.path.abspath(sys.argv[0])
        params = f'"{script}"' if not getattr(sys, "frozen", False) else ""
        exe = sys.executable
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, BASE_DIR, 1)
        if rc > 32:
            self._on_closing()
        else:
            messagebox.showwarning("提权取消", f"UAC 提权未执行或被取消 (错误码 {rc})。")

    # ==========================================================================
    # 异步进程执行引擎 (Popen 流式输出 + 队列渲染 + 树杀停止)
    # ==========================================================================

    def run_command_async(self, cmd_args: list[str], *, mask_pspasswd_new: bool = False,
                          new_console: bool = False):
        if self.is_running and not new_console:
            messagebox.showwarning("任务正在运行", "当前已有命令正在执行，请先等待完成或点击「停止当前任务」。")
            return

        if not cmd_args or not os.path.isfile(cmd_args[0]):
            msg = f"未找到内核可执行文件:\n{cmd_args[0] if cmd_args else '(空)'}"
            self.append_log(f"\n[错误] {msg}\n", "err")
            messagebox.showerror("内核缺失", msg)
            return

        host_val = self.var_host.get().strip()
        if host_val and host_val not in self.host_history:
            self.host_history.insert(1, host_val)
            self.host_history = self.host_history[:15]
            if self.combo_host_ref is not None and self.combo_host_ref.winfo_exists():
                self.combo_host_ref.configure(values=self.host_history)

        safe_cmd = format_cmd_for_display(cmd_args, mask_pspasswd_new=mask_pspasswd_new)
        self.last_cmd_masked = safe_cmd
        self.last_cmd_mask_pspasswd = mask_pspasswd_new

        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.append_log(f"\n[{ts}] $ {safe_cmd}\n" + "-" * 86 + "\n", "cmd")

        if new_console and sys.platform == "win32":
            try:
                subprocess.Popen(
                    cmd_args,
                    creationflags=subprocess.CREATE_NEW_CONSOLE,
                    cwd=BASE_DIR,
                )
                self.append_log("✓ 已在独立控制台窗口启动交互进程 (请在新窗口中操作)。\n", "ok")
            except Exception as exc:
                self.append_log(f"✗ 启动独立控制台失败: {exc}\n", "err")
            return

        self.is_running = True
        self.lbl_run_status.config(text=f"● 运行中: {os.path.basename(cmd_args[0])}", fg="#38bdf8")
        self.btn_stop.config(state="normal")

        def worker():
            rc = None
            try:
                startupinfo = None
                creationflags = 0
                if sys.platform == "win32":
                    startupinfo = subprocess.STARTUPINFO()
                    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    startupinfo.wShowWindow = 0
                    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

                proc = subprocess.Popen(
                    cmd_args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                    cwd=BASE_DIR,
                )
                with self.proc_lock:
                    self.active_proc = proc

                if proc.stdout is not None:
                    while True:
                        chunk = proc.stdout.readline()
                        if not chunk:
                            # readline 返回空说明 EOF
                            if proc.poll() is not None:
                                break
                            continue
                        text = decode_sysinternals_bytes(chunk)
                        if text:
                            # 清理多余 \r 保留换行
                            text = text.replace("\r\n", "\n").replace("\r", "\n")
                            self.ui_queue.put(("line", text))
                rc = proc.wait()
            except Exception as exc:
                self.ui_queue.put(("err", f"\n[执行异常] {exc}\n"))
            finally:
                with self.proc_lock:
                    self.active_proc = None
                self.ui_queue.put(("done", rc))

        threading.Thread(target=worker, daemon=True).start()

    def stop_running_task(self):
        with self.proc_lock:
            proc = self.active_proc
        if proc is None:
            return
        self.ui_queue.put(("warn", "\n[操作] 正在终止当前任务进程树...\n"))
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=3,
                )
                return
            except Exception:
                pass
        try:
            proc.terminate()
        except Exception:
            pass

    def _drain_ui_queue(self):
        processed = 0
        try:
            while processed < 200:
                kind, payload = self.ui_queue.get_nowait()
                processed += 1
                if kind == "line":
                    low = payload.lower()
                    tag = None
                    if "error" in low or "failed" in low or "access is denied" in low or "拒绝访问" in payload:
                        tag = "err"
                    self.append_log(payload, tag)
                elif kind in ("err", "warn"):
                    self.append_log(payload, kind)
                elif kind == "done":
                    self.is_running = False
                    self.btn_stop.config(state="disabled")
                    if payload == 0:
                        self.lbl_run_status.config(text="● 完成 (exit=0)", fg="#4ade80")
                        self.append_log("\n[完成] 进程正常退出 (exit=0)\n", "ok")
                    elif payload is None:
                        self.lbl_run_status.config(text="● 已结束", fg="#fbbf24")
                    else:
                        self.lbl_run_status.config(text=f"● 已停止 (exit={payload})", fg="#fbbf24")
                        self.append_log(f"\n[结束] 进程返回码: {payload}\n", "warn")
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(40, self._drain_ui_queue)

    def append_log(self, text: str, tag: str | None = None):
        if not text:
            return
        if tag:
            self.log_text.insert(tk.END, text, tag)
        else:
            self.log_text.insert(tk.END, text)
        # 控制日志最大行数防止长时间运行内存膨胀
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 15000:
            self.log_text.delete("1.0", f"{lines - 12000}.0")
        if self.var_autoscroll.get():
            self.log_text.see(tk.END)

    def _search_in_log(self):
        self.log_text.tag_remove("highlight", "1.0", tk.END)
        kw = self.var_search_log.get().strip()
        if not kw:
            return
        start = "1.0"
        first_pos = None
        count = 0
        while True:
            pos = self.log_text.search(kw, start, stopindex=tk.END, nocase=True)
            if not pos:
                break
            end = f"{pos}+{len(kw)}c"
            self.log_text.tag_add("highlight", pos, end)
            if first_pos is None:
                first_pos = pos
            count += 1
            start = end
        if first_pos:
            self.log_text.see(first_pos)
            self.lbl_run_status.config(text=f"● 匹配到 {count} 处", fg="#fde047")
        else:
            self.lbl_run_status.config(text=f"● 未找到 '{kw}'", fg="#94a3b8")

    def _copy_last_cmd(self):
        if not self.last_cmd_masked:
            messagebox.showinfo("提示", "暂无已执行命令记录。")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.last_cmd_masked)
        self.lbl_run_status.config(text="● 已复制脱敏命令行", fg="#4ade80")

    def _copy_log(self):
        txt = self.log_text.get("1.0", tk.END)
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self.lbl_run_status.config(text="● 已复制全部输出", fg="#4ade80")

    def _export_log(self):
        path = filedialog.asksaveasfilename(
            title="导出终端日志",
            defaultextension=".txt",
            filetypes=[("文本日志", "*.txt"), ("Log 文件", "*.log"), ("所有文件", "*.*")],
            initialfile=f"pstools_log_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.log_text.get("1.0", tk.END))
        messagebox.showinfo("导出成功", f"日志已保存至:\n{path}")

    def _clear_log(self):
        self.log_text.delete("1.0", tk.END)

    def _on_closing(self):
        if self.is_running:
            self.stop_running_task()
        self.root.destroy()

    # ==========================================================================
    # UI 公共组件构建器
    # ==========================================================================

    def _bind_dnd(self, widget, target_var: tk.StringVar, add_at_for_txt: bool = False):
        if not HAS_DND or not hasattr(widget, "drop_target_register"):
            return
        try:
            widget.drop_target_register(DND_FILES)
            def _on_drop(ev):
                raw = ev.data.strip()
                if raw.startswith("{") and "}" in raw:
                    raw = raw[1:raw.index("}")]
                else:
                    raw = raw.split()[0]
                if add_at_for_txt and raw.lower().endswith(".txt"):
                    target_var.set(f"@{raw}")
                else:
                    target_var.set(raw)
            widget.dnd_bind("<<Drop>>", _on_drop)
        except Exception:
            pass

    def _build_remote_bar(self, parent, *, show_creds: bool = True, tip: str = "留空=本机；支持 IP、主机名、* 或拖入 @hosts.txt"):
        box = tk.LabelFrame(
            parent, text=" 🌐 目标与凭据 (全局共享记忆，切换面板不丢失) ",
            bg=self.colors["card_bg"], fg="#1e40af",
            font=("Microsoft YaHei UI", 9, "bold"), padx=10, pady=8
        )
        box.pack(fill="x", pady=(0, 10))

        row1 = tk.Frame(box, bg=self.colors["card_bg"])
        row1.pack(fill="x", pady=(0, 4))

        tk.Label(row1, text="目标主机 / @清单:", bg=self.colors["card_bg"], width=15, anchor="w",
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        cmb_host = ttk.Combobox(row1, textvariable=self.var_host, values=self.host_history, width=26)
        cmb_host.pack(side="left", padx=(0, 6))
        self.combo_host_ref = cmb_host
        self._bind_dnd(cmb_host, self.var_host, add_at_for_txt=True)

        tk.Button(
            row1, text="选择 @txt", bd=1, relief="solid", bg="#f8fafc",
            font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
            command=self._pick_hosts_file
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            row1, text="重置为本机", bd=1, relief="solid", bg="#f8fafc",
            font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
            command=lambda: self.var_host.set("")
        ).pack(side="left", padx=(0, 8))
        tk.Label(row1, text=tip, bg=self.colors["card_bg"], fg=self.colors["text_muted"],
                 font=("Microsoft YaHei UI", 8)).pack(side="left")

        if show_creds:
            row2 = tk.Frame(box, bg=self.colors["card_bg"])
            row2.pack(fill="x", pady=(2, 0))
            tk.Label(row2, text="登录账号 (-u):", bg=self.colors["card_bg"], width=15, anchor="w",
                     font=("Microsoft YaHei UI", 9)).pack(side="left")
            ttk.Entry(row2, textvariable=self.var_user, width=22).pack(side="left", padx=(0, 14))

            tk.Label(row2, text="密码 (-p):", bg=self.colors["card_bg"],
                     font=("Microsoft YaHei UI", 9)).pack(side="left")
            ent_pwd = ttk.Entry(row2, textvariable=self.var_pass, width=20, show="*")
            ent_pwd.pack(side="left", padx=(4, 4))

            def _toggle_pwd():
                ent_pwd.config(show="" if self.var_show_pass.get() else "*")
            ttk.Checkbutton(row2, text="显示", variable=self.var_show_pass, command=_toggle_pwd).pack(side="left", padx=(2, 6))
            tk.Button(
                row2, text="清空凭据", bd=1, relief="solid", bg="#f8fafc",
                font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
                command=lambda: (self.var_user.set(""), self.var_pass.set(""))
            ).pack(side="left")

    def _pick_hosts_file(self):
        p = filedialog.askopenfilename(title="选择批量主机列表文件", filetypes=[("文本清单", "*.txt"), ("所有文件", "*.*")])
        if p:
            self.var_host.set(f"@{p}")

    def _action_button(self, parent, text: str, command, color: str | None = None):
        bg = color or self.colors["accent"]
        btn = tk.Button(
            parent, text=text, command=command, bg=bg, fg="#ffffff",
            font=("Microsoft YaHei UI", 10, "bold"), bd=0, pady=8, padx=18, cursor="hand2"
        )
        btn.pack(side="left", padx=(0, 8))
        return btn

    def _get_kernel(self, key: str) -> str | None:
        kpath, _ = resolve_kernel_path(key, prefer_64=self._get_prefer_64())
        if not kpath:
            messagebox.showerror("内核缺失", f"未在工具目录或 PATH 中找到 {key} 对应的可执行文件！")
        return kpath

    # ==========================================================================
    # 页面切换与 13 个工具独立精调面板
    # ==========================================================================

    def switch_stage(self, key: str):
        self.current_tool_key = key
        for k, btn in self.nav_buttons.items():
            btn.config(
                bg=self.colors["sidebar_active"] if k == key else self.colors["sidebar_bg"],
                fg="#ffffff" if k == key else "#cbd5e1",
                font=("Microsoft YaHei UI", 9, "bold" if k == key else "normal"),
            )

        for w in self.stage_container.winfo_children():
            w.destroy()
        self.stage_canvas.yview_moveto(0)

        meta = {
            "psexec":     ("PsExec · 远程进程执行与提权穿透", self._panel_psexec),
            "psping":     ("PsPing · ICMP / TCP / 延迟 / 带宽全能探测", self._panel_psping),
            "pskill":     ("PsKill · 强制终结进程与关联子进程树", self._panel_pskill),
            "pssuspend":  ("PsSuspend · 进程挂起冻结与恢复唤醒", self._panel_pssuspend),
            "pslist":     ("PsList · 实时内存、线程与进程树快照", self._panel_pslist),
            "psfile":     ("PsFile · 远程共享打开文件枚举与强行断开", self._panel_psfile),
            "psloggedon": ("PsLoggedOn · 本地与网络共享会话登录审计", self._panel_psloggedon),
            "psgetsid":   ("PsGetSid · 账户名与安全标识符 SID 双向翻译", self._panel_psgetsid),
            "psservice":  ("PsService · Windows 服务全周期控制与安全审计", self._panel_psservice),
            "psinfo":     ("PsInfo · 软硬件资产、磁盘卷与补丁清单", self._panel_psinfo),
            "pspasswd":   ("PsPasswd · 本地/批量服务器密码修改", self._panel_pspasswd),
            "psloglist":  ("PsLogList · 高级事件日志过滤与实时监控 (-f / -o / -w)", self._panel_psloglist),
            "psshutdown": ("PsShutdown · 高级电源状态调度与远程锁定", self._panel_psshutdown),
        }
        title, builder = meta[key]
        self.lbl_tool_title.config(text=title)
        self._refresh_kernel_badge()
        builder()

    # ---------- 1. PsExec ----------
    def _panel_psexec(self):
        self._build_remote_bar(self.stage_container, show_creds=True)

        f1 = tk.LabelFrame(self.stage_container, text=" 目标程序与参数 ", bg=self.colors["card_bg"], padx=10, pady=8)
        f1.pack(fill="x", pady=(0, 8))

        v_prog = tk.StringVar(value="cmd.exe")
        v_args = tk.StringVar(value="/c whoami /all")
        v_workdir = tk.StringVar()

        r1 = tk.Frame(f1, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="程序路径/命令:", bg=self.colors["card_bg"], width=14, anchor="w").pack(side="left")
        e_prog = ttk.Entry(r1, textvariable=v_prog, width=40)
        e_prog.pack(side="left", padx=(0, 6))
        self._bind_dnd(e_prog, v_prog)
        tk.Button(
            r1, text="浏览...", bd=1, relief="solid", bg="#f8fafc", padx=6, cursor="hand2",
            command=lambda: v_prog.set(filedialog.askopenfilename(title="选择可执行文件") or v_prog.get())
        ).pack(side="left", padx=(0, 8))
        for preset_lbl, p_val, a_val in [
            ("whoami", "cmd.exe", "/c whoami /all"),
            ("ipconfig", "ipconfig", "/all"),
            ("交互CMD", "cmd.exe", ""),
            ("交互PS", "powershell.exe", "-NoLogo"),
        ]:
            tk.Button(
                r1, text=preset_lbl, bd=1, relief="solid", bg="#eff6ff", fg="#1d4ed8",
                font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
                command=lambda pv=p_val, av=a_val: (v_prog.set(pv), v_args.set(av))
            ).pack(side="left", padx=2)

        r2 = tk.Frame(f1, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=4)
        tk.Label(r2, text="附加参数:", bg=self.colors["card_bg"], width=14, anchor="w").pack(side="left")
        ttk.Entry(r2, textvariable=v_args, width=42).pack(side="left", padx=(0, 12))
        tk.Label(r2, text="工作目录 (-w):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_workdir, width=22).pack(side="left", padx=4)

        f2 = tk.LabelFrame(self.stage_container, text=" 权限、会话与分发策略 ", bg=self.colors["card_bg"], padx=10, pady=8)
        f2.pack(fill="x", pady=(0, 10))

        v_sys = tk.BooleanVar()
        v_noprof = tk.BooleanVar()
        v_elev = tk.BooleanVar()
        v_limit = tk.BooleanVar()
        v_nowait = tk.BooleanVar()
        v_inter = tk.BooleanVar()
        v_winlogon = tk.BooleanVar()
        v_new_win = tk.BooleanVar()
        v_copy = tk.BooleanVar()
        v_force = tk.BooleanVar()
        v_newer = tk.BooleanVar()
        v_sess = tk.StringVar()
        v_timeout = tk.StringVar()
        v_prio = tk.StringVar(value="normal")
        v_aff = tk.StringVar()

        g1 = tk.Frame(f2, bg=self.colors["card_bg"])
        g1.pack(fill="x", pady=2)
        ttk.Checkbutton(g1, text="[-s] SYSTEM 最高权限", variable=v_sys,
                        command=lambda: v_sys.get() and v_noprof.set(False)).pack(side="left", padx=6)
        ttk.Checkbutton(g1, text="[-e] 不加载配置档案", variable=v_noprof,
                        command=lambda: v_noprof.get() and v_sys.set(False)).pack(side="left", padx=6)
        ttk.Checkbutton(g1, text="[-h] 使用 UAC 提权令牌", variable=v_elev).pack(side="left", padx=6)
        ttk.Checkbutton(g1, text="[-l] 低权限受限运行", variable=v_limit).pack(side="left", padx=6)
        ttk.Checkbutton(g1, text="[-d] 后台不等待返回", variable=v_nowait).pack(side="left", padx=6)

        g2 = tk.Frame(f2, bg=self.colors["card_bg"])
        g2.pack(fill="x", pady=4)
        ttk.Checkbutton(g2, text="[-i] 交互式桌面", variable=v_inter).pack(side="left", padx=6)
        tk.Label(g2, text="会话ID:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(g2, textvariable=v_sess, width=5).pack(side="left", padx=(2, 10))
        ttk.Checkbutton(g2, text="[-x] Winlogon桌面(仅本机)", variable=v_winlogon).pack(side="left", padx=6)
        ttk.Checkbutton(g2, text="在独立控制台窗口启动 (运行cmd/ps必选)", variable=v_new_win).pack(side="left", padx=8)

        g3 = tk.Frame(f2, bg=self.colors["card_bg"])
        g3.pack(fill="x", pady=4)
        cb_f = ttk.Checkbutton(g3, text="[-f] 强制覆盖", variable=v_force, state="disabled",
                               command=lambda: v_force.get() and v_newer.set(False))
        cb_v = ttk.Checkbutton(g3, text="[-v] 仅新版覆盖", variable=v_newer, state="disabled",
                               command=lambda: v_newer.get() and v_force.set(False))

        def _toggle_copy():
            st = "normal" if v_copy.get() else "disabled"
            cb_f.config(state=st)
            cb_v.config(state=st)
            if not v_copy.get():
                v_force.set(False)
                v_newer.set(False)

        ttk.Checkbutton(g3, text="[-c] 复制本地程序到远程", variable=v_copy, command=_toggle_copy).pack(side="left", padx=6)
        cb_f.pack(side="left", padx=6)
        cb_v.pack(side="left", padx=6)

        tk.Label(g3, text="超时(-n 秒):", bg=self.colors["card_bg"]).pack(side="left", padx=(12, 2))
        ttk.Entry(g3, textvariable=v_timeout, width=5).pack(side="left")
        tk.Label(g3, text="优先级:", bg=self.colors["card_bg"]).pack(side="left", padx=(10, 2))
        ttk.Combobox(g3, textvariable=v_prio, values=["normal", "low", "belownormal", "abovenormal", "high", "realtime", "background"],
                     width=11, state="readonly").pack(side="left")
        tk.Label(g3, text="CPU亲和(-a):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(g3, textvariable=v_aff, width=8).pack(side="left")

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psexec")
            if not k:
                return
            try:
                cmd = build_psexec_cmd(
                    k, accept_eula=self.var_accept_eula.get(), nobanner=self.var_nobanner.get(),
                    host=self.var_host.get(), user=self.var_user.get(), pwd=self.var_pass.get(),
                    run_system=v_sys.get(), no_profile=v_noprof.get(), elevated=v_elev.get(),
                    limited=v_limit.get(), dont_wait=v_nowait.get(), interactive=v_inter.get(),
                    session_id=v_sess.get(), winlogon=v_winlogon.get(),
                    copy_prog=v_copy.get(), force_copy=v_force.get(), copy_newer=v_newer.get(),
                    work_dir=v_workdir.get(), connect_timeout=v_timeout.get(),
                    priority=v_prio.get(), affinity=v_aff.get(),
                    prog=v_prog.get(), args_str=v_args.get(),
                )
            except ValueError as e:
                messagebox.showwarning("参数校验", str(e))
                return
            self.run_command_async(cmd, new_console=v_new_win.get())

        self._action_button(btn_row, "🚀 执行 PsExec 指令", _launch)

    # ---------- 2. PsPing ----------
    def _panel_psping(self):
        v_mode = tk.StringVar(value="tcp")
        v_dest = tk.StringVar(value="127.0.0.1")
        v_port = tk.StringVar(value="445")
        v_ipver = tk.StringVar(value="auto")
        v_cont = tk.BooleanVar(value=False)
        v_count = tk.StringVar(value="10")
        v_interval = tk.StringVar()
        v_warmup = tk.StringVar()
        v_size = tk.StringVar()
        v_quiet = tk.BooleanVar(value=False)
        v_hist = tk.BooleanVar(value=False)
        v_hspec = tk.StringVar()
        v_udp = tk.BooleanVar(value=False)
        v_ubw = tk.StringVar()
        v_recv = tk.BooleanVar(value=False)
        v_io = tk.StringVar()
        v_fw = tk.BooleanVar(value=False)

        f1 = tk.LabelFrame(self.stage_container, text=" 测试模式与目标地址 (PsPing 无需账密) ", bg=self.colors["card_bg"], padx=10, pady=8)
        f1.pack(fill="x", pady=(0, 8))

        r_mode = tk.Frame(f1, bg=self.colors["card_bg"])
        r_mode.pack(fill="x", pady=2)
        tk.Label(r_mode, text="探测模式:", bg=self.colors["card_bg"], font=("Microsoft YaHei UI", 9, "bold")).pack(side="left", padx=(0, 8))
        for txt, mval in [
            ("ICMP Ping", "icmp"),
            ("TCP 端口 Ping", "tcp"),
            ("延迟基准 (-l)", "latency"),
            ("带宽压测 (-b)", "bandwidth"),
            ("服务端监听 (-s)", "server"),
        ]:
            ttk.Radiobutton(r_mode, text=txt, variable=v_mode, value=mval).pack(side="left", padx=6)

        r_dst = tk.Frame(f1, bg=self.colors["card_bg"])
        r_dst.pack(fill="x", pady=6)
        tk.Label(r_dst, text="目标主机/IP:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r_dst, textvariable=v_dest, width=24).pack(side="left", padx=(4, 10))
        tk.Label(r_dst, text="端口 (TCP/测速/监听):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r_dst, textvariable=v_port, width=8).pack(side="left", padx=(4, 12))
        tk.Label(r_dst, text="IP协议:", bg=self.colors["card_bg"]).pack(side="left")
        for t, iv in [("自动", "auto"), ("IPv4 (-4)", "-4"), ("IPv6 (-6)", "-6")]:
            ttk.Radiobutton(r_dst, text=t, variable=v_ipver, value=iv).pack(side="left", padx=3)

        f2 = tk.LabelFrame(self.stage_container, text=" 发包、直方图与延迟/带宽参数 ", bg=self.colors["card_bg"], padx=10, pady=8)
        f2.pack(fill="x", pady=(0, 10))

        g1 = tk.Frame(f2, bg=self.colors["card_bg"])
        g1.pack(fill="x", pady=2)
        ttk.Checkbutton(g1, text="[-t] 持续发包 (可点停止按钮)", variable=v_cont).pack(side="left", padx=4)
        tk.Label(g1, text="次数/秒 (-n 如 20 或 10s):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(g1, textvariable=v_count, width=8).pack(side="left")
        tk.Label(g1, text="间隔秒/并发IO (-i):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(g1, textvariable=v_interval, width=6).pack(side="left")
        tk.Label(g1, text="预热 (-w):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(g1, textvariable=v_warmup, width=5).pack(side="left")

        g2 = tk.Frame(f2, bg=self.colors["card_bg"])
        g2.pack(fill="x", pady=4)
        tk.Label(g2, text="包大小 (-l 如 8k / 64k / 1m):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(g2, textvariable=v_size, width=8).pack(side="left", padx=(4, 10))
        ttk.Checkbutton(g2, text="[-q] 静默过程", variable=v_quiet).pack(side="left", padx=4)
        ttk.Checkbutton(g2, text="[-h] 打印直方图", variable=v_hist).pack(side="left", padx=4)
        ttk.Entry(g2, textvariable=v_hspec, width=14).pack(side="left", padx=(2, 6))
        tk.Label(g2, text="(桶数或区间)", bg=self.colors["card_bg"], fg=self.colors["text_muted"], font=("Microsoft YaHei UI", 8)).pack(side="left")

        g3 = tk.Frame(f2, bg=self.colors["card_bg"])
        g3.pack(fill="x", pady=4)
        ttk.Checkbutton(g3, text="[-u] UDP协议 (仅延迟/带宽模式)", variable=v_udp).pack(side="left", padx=4)
        tk.Label(g3, text="UDP限速 MB/s:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(g3, textvariable=v_ubw, width=6).pack(side="left", padx=(2, 8))
        ttk.Checkbutton(g3, text="[-r] 从服务端接收", variable=v_recv).pack(side="left", padx=4)
        ttk.Checkbutton(g3, text="[-f] 临时放行防火墙", variable=v_fw).pack(side="left", padx=4)
        tk.Label(g3, text="带宽并发(-i):", bg=self.colors["card_bg"]).pack(side="left", padx=(4, 2))
        ttk.Entry(g3, textvariable=v_io, width=5).pack(side="left")

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psping")
            if not k:
                return
            try:
                cmd = build_psping_cmd(
                    k, accept_eula=self.var_accept_eula.get(),
                    mode=v_mode.get(), dest=v_dest.get(), port=v_port.get(),
                    ip_ver=v_ipver.get(), continuous=v_cont.get(), count=v_count.get(),
                    interval=v_interval.get(), warmup=v_warmup.get(), req_size=v_size.get(),
                    quiet=v_quiet.get(), histogram=v_hist.get(), hist_spec=v_hspec.get(),
                    use_udp=v_udp.get(), udp_target_bw=v_ubw.get(), receive_mode=v_recv.get(),
                    outstanding_io=v_io.get(), open_firewall=v_fw.get(),
                )
            except ValueError as e:
                messagebox.showwarning("参数校验", str(e))
                return
            self.run_command_async(cmd)

        self._action_button(btn_row, "📡 开始 PsPing 实时探测", _launch, color="#0284c7")

    # ---------- 3. PsKill ----------
    def _panel_pskill(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 进程强杀配置 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))
        v_target = tk.StringVar()
        v_tree = tk.BooleanVar(value=True)
        r = tk.Frame(f, bg=self.colors["card_bg"])
        r.pack(fill="x")
        tk.Label(r, text="进程名或 PID:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r, textvariable=v_target, width=28).pack(side="left", padx=8)
        ttk.Checkbutton(r, text="[-t] 级联终结整个子进程树", variable=v_tree).pack(side="left", padx=8)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            t = v_target.get().strip()
            if not t:
                messagebox.showwarning("提示", "请输入进程名 (如 notepad.exe) 或 PID！")
                return
            if not messagebox.askyesno("高危操作确认", f"确定要强行终结进程 '{t}' 吗？未保存数据将丢失。"):
                return
            k = self._get_kernel("pskill")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("pskill", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            if v_tree.get():
                cmd.append("-t")
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            cmd.append(t)
            self.run_command_async(cmd)

        self._action_button(btn_row, "💀 立即终结进程", _launch, color=self.colors["danger"])

    # ---------- 4. PsSuspend ----------
    def _panel_pssuspend(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 进程冻结/唤醒控制 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))
        v_target = tk.StringVar()
        v_resume = tk.BooleanVar(value=False)
        r = tk.Frame(f, bg=self.colors["card_bg"])
        r.pack(fill="x")
        tk.Label(r, text="目标进程名或 PID:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r, textvariable=v_target, width=26).pack(side="left", padx=8)
        ttk.Radiobutton(r, text="挂起冻结 (默认)", variable=v_resume, value=False).pack(side="left", padx=8)
        ttk.Radiobutton(r, text="[-r] 解除挂起恢复运行", variable=v_resume, value=True).pack(side="left", padx=8)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            t = v_target.get().strip()
            if not t:
                messagebox.showwarning("提示", "请输入进程名或 PID！")
                return
            k = self._get_kernel("pssuspend")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("pssuspend", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            if v_resume.get():
                cmd.append("-r")
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            cmd.append(t)
            self.run_command_async(cmd)

        self._action_button(btn_row, "❄️ 执行挂起 / 恢复", _launch, color="#6366f1")

    # ---------- 5. PsList ----------
    def _panel_pslist(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 进程详情与树状快照选项 (已修复 UTF-16LE 输出乱码) ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_filter = tk.StringVar()
        v_exact = tk.BooleanVar()
        v_view = tk.StringVar(value="")

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="过滤前缀或 PID:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r1, textvariable=v_filter, width=22).pack(side="left", padx=6)
        ttk.Checkbutton(r1, text="[-e] 精确匹配进程名", variable=v_exact).pack(side="left", padx=6)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="视图模式:", bg=self.colors["card_bg"]).pack(side="left")
        for lbl, flag in [
            ("基本统计", ""), ("[-d] 线程细节", "-d"), ("[-m] 内存开销", "-m"),
            ("[-x] 内存+线程全量", "-x"), ("[-t] 父子进程树", "-t")
        ]:
            ttk.Radiobutton(r2, text=lbl, variable=v_view, value=flag).pack(side="left", padx=6)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("pslist")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("pslist", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            if v_view.get():
                cmd.append(v_view.get())
            if v_exact.get():
                cmd.append("-e")
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            if v_filter.get().strip():
                cmd.append(v_filter.get().strip())
            self.run_command_async(cmd)

        self._action_button(btn_row, "📊 采集进程列表", _launch)

    # ---------- 6. PsFile ----------
    def _panel_psfile(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 远程共享文件句柄检索 / 关闭 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_id_or_path = tk.StringVar()
        v_close = tk.BooleanVar(value=False)

        r = tk.Frame(f, bg=self.colors["card_bg"])
        r.pack(fill="x")
        tk.Label(r, text="文件 ID 或路径关键字 (留空=列出全部):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r, textvariable=v_id_or_path, width=30).pack(side="left", padx=8)
        ttk.Checkbutton(r, text="[-c] 强行关闭匹配的句柄", variable=v_close).pack(side="left", padx=6)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            target_item = v_id_or_path.get().strip()
            if v_close.get() and not target_item:
                messagebox.showwarning("参数校验", "勾选 [-c] 关闭文件句柄时，请填写明确的文件 ID 或路径。")
                return
            k = self._get_kernel("psfile")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("psfile", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            if target_item:
                cmd.append(target_item)
            if v_close.get():
                cmd.append("-c")
            self.run_command_async(cmd)

        self._action_button(btn_row, "📂 检索 / 关闭远程打开文件", _launch)

    # ---------- 7. PsLoggedOn ----------
    def _panel_psloggedon(self):
        self._build_remote_bar(self.stage_container, show_creds=False,
                               tip="PsLoggedOn 不支持 -u/-p 传参；留空查本机或填 \\\\主机名")
        f = tk.LabelFrame(self.stage_container, text=" 登录会话审计参数 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_local = tk.BooleanVar()
        v_notime = tk.BooleanVar()
        v_username = tk.StringVar()

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        ttk.Checkbutton(r1, text="[-l] 仅显示本地控制台/RDP会话 (排除网络共享资源会话)", variable=v_local).pack(side="left", padx=6)
        ttk.Checkbutton(r1, text="[-x] 隐藏登录时间戳", variable=v_notime).pack(side="left", padx=12)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="可选：按用户名反查全网登录位置 (填写此项时将忽略主机名):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_username, width=22).pack(side="left", padx=8)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psloggedon")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("psloggedon", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            if v_local.get():
                cmd.append("-l")
            if v_notime.get():
                cmd.append("-x")
            uname = v_username.get().strip()
            if uname:
                cmd.append(uname)
            else:
                tgt = normalize_remote_target(self.var_host.get())
                if tgt:
                    cmd.append(tgt)
            self.run_command_async(cmd)

        self._action_button(btn_row, "👥 审计会话登录记录", _launch)

    # ---------- 8. PsGetSid ----------
    def _panel_psgetsid(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" SID 与账户互相解析 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))
        v_query = tk.StringVar()
        r = tk.Frame(f, bg=self.colors["card_bg"])
        r.pack(fill="x")
        tk.Label(r, text="账户名或 SID (留空=查询机器SID):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r, textvariable=v_query, width=34).pack(side="left", padx=8)
        for preset in ["Administrator", "SYSTEM", "S-1-5-18"]:
            tk.Button(
                r, text=preset, bd=1, relief="solid", bg="#eff6ff", fg="#1d4ed8",
                font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
                command=lambda p=preset: v_query.set(p)
            ).pack(side="left", padx=2)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psgetsid")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("psgetsid", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            if v_query.get().strip():
                cmd.append(v_query.get().strip())
            self.run_command_async(cmd)

        self._action_button(btn_row, "🆔 解析 SID / 账户名", _launch)

    # ---------- 9. PsService ----------
    def _panel_psservice(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" Windows 服务调度与配置 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_act = tk.StringVar(value="query")
        v_svc = tk.StringVar(value="Spooler")
        v_starttype = tk.StringVar(value="demand")

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="控制指令:", bg=self.colors["card_bg"]).pack(side="left")
        actions = [
            "(列出活动服务)", "query", "config", "setconfig", "start",
            "stop", "restart", "pause", "cont", "depend", "find", "security"
        ]
        ttk.Combobox(r1, textvariable=v_act, values=actions, width=16, state="readonly").pack(side="left", padx=6)

        tk.Label(r1, text="服务短名 (query可留空):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 4))
        ttk.Entry(r1, textvariable=v_svc, width=20).pack(side="left", padx=(0, 8))

        tk.Label(r1, text="setconfig 启动类型:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Combobox(r1, textvariable=v_starttype, values=["auto", "demand", "disabled", "system", "boot"],
                     width=10, state="readonly").pack(side="left", padx=4)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="常用服务快捷:", bg=self.colors["card_bg"], fg=self.colors["text_muted"]).pack(side="left")
        for sname in ["Spooler", "wuauserv", "WinDefend", "LanmanServer", "TermService", "W32Time"]:
            tk.Button(
                r2, text=sname, bd=1, relief="solid", bg="#f8fafc",
                font=("Microsoft YaHei UI", 8), padx=6, cursor="hand2",
                command=lambda sn=sname: v_svc.set(sn)
            ).pack(side="left", padx=3)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            act = v_act.get()
            svc = v_svc.get().strip()
            if act not in ("(列出活动服务)", "query") and not svc:
                messagebox.showwarning("提示", f"指令 '{act}' 必须填写目标服务名称！")
                return
            k = self._get_kernel("psservice")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("psservice", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            if act != "(列出活动服务)":
                cmd.append(act)
                if svc:
                    cmd.append(svc)
                if act == "setconfig":
                    cmd.append(v_starttype.get())
            self.run_command_async(cmd)

        self._action_button(btn_row, "🔧 执行服务指令", _launch)

    # ---------- 10. PsInfo ----------
    def _panel_psinfo(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 软硬件、磁盘卷与补丁扫描 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_disk = tk.BooleanVar(value=True)
        v_soft = tk.BooleanVar(value=False)
        v_hotfix = tk.BooleanVar(value=False)
        v_csv = tk.BooleanVar(value=False)
        v_delim = tk.StringVar()
        v_filter = tk.StringVar()

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        ttk.Checkbutton(r1, text="[-d] 磁盘卷与分区容量", variable=v_disk).pack(side="left", padx=6)
        ttk.Checkbutton(r1, text="[-s] 已安装软件列表", variable=v_soft).pack(side="left", padx=6)
        ttk.Checkbutton(r1, text="[-h] 已安装 Windows 补丁", variable=v_hotfix).pack(side="left", padx=6)
        ttk.Checkbutton(r1, text="[-c] CSV 格式输出", variable=v_csv).pack(side="left", padx=6)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=(6, 0))
        tk.Label(r2, text="字段过滤 (如 uptime / service / memory):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_filter, width=22).pack(side="left", padx=6)
        tk.Label(r2, text="CSV 分隔符 (-t):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 4))
        ttk.Entry(r2, textvariable=v_delim, width=6).pack(side="left")

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psinfo")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("psinfo", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            if v_hotfix.get():
                cmd.append("-h")
            if v_soft.get():
                cmd.append("-s")
            if v_disk.get():
                cmd.append("-d")
            if v_csv.get():
                cmd.append("-c")
                if v_delim.get().strip():
                    cmd.extend(["-t", v_delim.get().strip()])
            if v_filter.get().strip():
                cmd.append(v_filter.get().strip())
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            self.run_command_async(cmd)

        self._action_button(btn_row, "💻 扫描资产全息报告", _launch)

    # ---------- 11. PsPasswd ----------
    def _panel_pspasswd(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 密码安全重置 (执行时自动对日志中的新密码脱敏) ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_acc = tk.StringVar()
        v_npwd = tk.StringVar()
        v_show_new = tk.BooleanVar(value=False)

        r = tk.Frame(f, bg=self.colors["card_bg"])
        r.pack(fill="x")
        tk.Label(r, text="待改密账号 (如 Administrator):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r, textvariable=v_acc, width=22).pack(side="left", padx=6)
        tk.Label(r, text="新密码 (留空=设为空密码):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 4))
        ent_np = ttk.Entry(r, textvariable=v_npwd, width=20, show="*")
        ent_np.pack(side="left", padx=4)
        ttk.Checkbutton(r, text="显示新密码", variable=v_show_new,
                        command=lambda: ent_np.config(show="" if v_show_new.get() else "*")).pack(side="left", padx=4)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            acc = v_acc.get().strip()
            npw = v_npwd.get()
            if not acc:
                messagebox.showwarning("参数校验", "请填写要修改密码的用户名！")
                return
            msg = f"确定要修改账户 '{acc}' 的密码吗？" if npw else f"新密码为空！确定要将 '{acc}' 改为空密码吗？"
            if not messagebox.askyesno("敏感操作确认", msg):
                return
            k = self._get_kernel("pspasswd")
            if not k:
                return
            cmd = [k]
            _prepend_common_flags("pspasswd", cmd, self.var_accept_eula.get(), self.var_nobanner.get())
            _append_remote_creds(cmd, self.var_host.get(), self.var_user.get(), self.var_pass.get())
            cmd.append(acc)
            has_new = bool(npw)
            if has_new:
                cmd.append(npw)
            self.run_command_async(cmd, mask_pspasswd_new=has_new)

        self._action_button(btn_row, "🔑 执行密码重置", _launch, color=self.colors["warn"])

    # ---------- 12. PsLogList ----------
    def _panel_psloglist(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 事件日志精准提取 (已全面修复 -f / -o / -e / -w 真实参数) ", bg=self.colors["card_bg"], padx=10, pady=8)
        f.pack(fill="x", pady=(0, 10))

        v_log = tk.StringVar(value="System")
        v_type_lbl = tk.StringVar(value=LOG_TYPE_MAP[0][0])
        v_cnt = tk.StringVar(value="30")
        v_hours = tk.StringVar()
        v_days = tk.StringVar()
        v_mins = tk.StringVar()
        v_src_inc = tk.StringVar()
        v_src_exc = tk.StringVar()
        v_id_inc = tk.StringVar()
        v_id_exc = tk.StringVar()
        v_after = tk.StringVar()
        v_before = tk.StringVar()
        v_wait = tk.BooleanVar(value=False)
        v_single = tk.BooleanVar(value=True)
        v_delim = tk.StringVar()
        v_ext = tk.BooleanVar(value=False)
        v_oldest = tk.BooleanVar(value=False)
        v_list_logs = tk.BooleanVar(value=False)

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="日志通道:", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Combobox(r1, textvariable=v_log, values=["System", "Application", "Security", "Setup"], width=16).pack(side="left", padx=6)
        tk.Label(r1, text="级别过滤 (-f):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Combobox(r1, textvariable=v_type_lbl, values=[x[0] for x in LOG_TYPE_MAP], width=18, state="readonly").pack(side="left", padx=4)
        ttk.Checkbutton(r1, text="[-z] 仅列出全部已注册日志通道", variable=v_list_logs).pack(side="left", padx=10)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=4)
        tk.Label(r2, text="最近条数(-n):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_cnt, width=6).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="近N小时(-h):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_hours, width=5).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="近N天(-d):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_days, width=5).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="近N分(-m):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_mins, width=5).pack(side="left", padx=(2, 8))
        ttk.Checkbutton(r2, text="[-w] 实时等待新事件(仅本机)", variable=v_wait).pack(side="left", padx=6)

        r3 = tk.Frame(f, bg=self.colors["card_bg"])
        r3.pack(fill="x", pady=4)
        tk.Label(r3, text="包含来源(-o):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r3, textvariable=v_src_inc, width=16).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="排除来源(-q):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r3, textvariable=v_src_exc, width=14).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="包含ID(-i):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r3, textvariable=v_id_inc, width=12).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="排除ID(-e):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r3, textvariable=v_id_exc, width=12).pack(side="left", padx=2)

        r4 = tk.Frame(f, bg=self.colors["card_bg"])
        r4.pack(fill="x", pady=4)
        ttk.Checkbutton(r4, text="[-s] 单行紧凑格式", variable=v_single).pack(side="left", padx=4)
        tk.Label(r4, text="分隔符(-t):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r4, textvariable=v_delim, width=4).pack(side="left", padx=(2, 8))
        ttk.Checkbutton(r4, text="[-x] 输出扩展数据", variable=v_ext).pack(side="left", padx=4)
        ttk.Checkbutton(r4, text="[-r] 由旧到新正序", variable=v_oldest).pack(side="left", padx=4)
        tk.Label(r4, text="晚于(-a mm/dd/yy):", bg=self.colors["card_bg"]).pack(side="left", padx=(6, 2))
        ttk.Entry(r4, textvariable=v_after, width=9).pack(side="left")
        tk.Label(r4, text="早于(-b):", bg=self.colors["card_bg"]).pack(side="left", padx=(4, 2))
        ttk.Entry(r4, textvariable=v_before, width=9).pack(side="left")

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            k = self._get_kernel("psloglist")
            if not k:
                return
            tcode = dict(LOG_TYPE_MAP).get(v_type_lbl.get(), "")
            try:
                cmd = build_psloglist_cmd(
                    k, accept_eula=self.var_accept_eula.get(), nobanner=self.var_nobanner.get(),
                    host=self.var_host.get(), user=self.var_user.get(), pwd=self.var_pass.get(),
                    log_name=v_log.get(), type_filter=tcode,
                    count_n=v_cnt.get(), hours=v_hours.get(), days=v_days.get(), minutes=v_mins.get(),
                    after_date=v_after.get(), before_date=v_before.get(),
                    source_inc=v_src_inc.get(), source_exc=v_src_exc.get(),
                    include_ids=v_id_inc.get(), exclude_ids=v_id_exc.get(),
                    wait_live=v_wait.get(), single_line=v_single.get(), delimiter=v_delim.get(),
                    extended=v_ext.get(), oldest_first=v_oldest.get(), list_logs=v_list_logs.get(),
                )
            except ValueError as e:
                messagebox.showwarning("参数校验", str(e))
                return
            self.run_command_async(cmd)

        self._action_button(btn_row, "📜 提取 / 监控事件日志", _launch)

    # ---------- 13. PsShutdown ----------
    def _panel_psshutdown(self):
        self._build_remote_bar(self.stage_container, show_creds=True)
        f = tk.LabelFrame(self.stage_container, text=" 电源指令、倒计时与交互提示 ", bg=self.colors["card_bg"], padx=10, pady=10)
        f.pack(fill="x", pady=(0, 10))

        v_act = tk.StringVar(value="-r")
        v_delay = tk.StringVar(value="30")
        v_vtimeout = tk.StringVar()
        v_conn_to = tk.StringVar()
        v_msg = tk.StringVar(value="管理员即将维护重启系统，请及时保存文件！")
        v_force = tk.BooleanVar(value=True)
        v_cancel = tk.BooleanVar(value=True)

        r1 = tk.Frame(f, bg=self.colors["card_bg"])
        r1.pack(fill="x", pady=2)
        for lbl, flag in [
            ("[-r] 重启", "-r"), ("[-s] 关机不掉电", "-s"), ("[-k] 彻底断电", "-k"),
            ("[-h] 休眠", "-h"), ("[-d] 睡眠挂起", "-d"), ("[-l] 立即锁屏", "-l"),
            ("[-o] 注销会话", "-o"), ("[-a] 中止倒计时", "-a")
        ]:
            ttk.Radiobutton(r1, text=lbl, variable=v_act, value=flag).pack(side="left", padx=5)

        r2 = tk.Frame(f, bg=self.colors["card_bg"])
        r2.pack(fill="x", pady=6)
        tk.Label(r2, text="倒计时 (-t 秒/hh:mm):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r2, textvariable=v_delay, width=7).pack(side="left", padx=(4, 10))
        ttk.Checkbutton(r2, text="[-f] 强制关闭应用", variable=v_force).pack(side="left", padx=4)
        ttk.Checkbutton(r2, text="[-c] 允许用户取消", variable=v_cancel).pack(side="left", padx=4)
        tk.Label(r2, text="弹窗秒数(-v):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(r2, textvariable=v_vtimeout, width=5).pack(side="left")
        tk.Label(r2, text="连接超时(-n):", bg=self.colors["card_bg"]).pack(side="left", padx=(8, 2))
        ttk.Entry(r2, textvariable=v_conn_to, width=5).pack(side="left")

        r3 = tk.Frame(f, bg=self.colors["card_bg"])
        r3.pack(fill="x", pady=2)
        tk.Label(r3, text="弹窗提示 (-m):", bg=self.colors["card_bg"]).pack(side="left")
        ttk.Entry(r3, textvariable=v_msg, width=62).pack(side="left", padx=6)

        btn_row = tk.Frame(self.stage_container, bg=self.colors["card_bg"])
        btn_row.pack(fill="x", pady=4)

        def _launch():
            act = v_act.get()
            target_desc = self.var_host.get().strip() or "本地计算机 (本机)"
            if act != "-a":
                if not messagebox.askyesno(
                    "高危电源操作确认",
                    f"即将对【{target_desc}】下发动作 `{act}`，是否确认执行？",
                    icon="warning"
                ):
                    return
            k = self._get_kernel("psshutdown")
            if not k:
                return
            cmd = build_psshutdown_cmd(
                k, accept_eula=self.var_accept_eula.get(), nobanner=self.var_nobanner.get(),
                host=self.var_host.get(), user=self.var_user.get(), pwd=self.var_pass.get(),
                action=act, force=v_force.get(), allow_cancel=v_cancel.get(),
                delay=v_delay.get(), msg_timeout=v_vtimeout.get(),
                message=v_msg.get(), connect_timeout=v_conn_to.get(),
            )
            self.run_command_async(cmd)

        self._action_button(btn_row, "⚡ 下发电源管理指令", _launch, color=self.colors["danger"])


def main():
    enable_high_dpi()
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    PSToolsConsoleV2(root)
    root.mainloop()


if __name__ == "__main__":
    main()
