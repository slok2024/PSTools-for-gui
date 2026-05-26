import os
import sys
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD

class PSToolsUltimateConsole:
    def __init__(self, root):
        self.root = root
        self.root.title("PSTools 运维控制台 v26.5.26")
        self.root.geometry("1280x900")
        self.root.configure(bg="#f8fafc")
        
        # 1. 动态自适应系统架构检测
        self.is_64bit = (
            sys.platform == 'win32' and 
            (os.environ.get('PROCESSOR_ARCHITECTURE') == 'AMD64' or 
             os.environ.get('PROCESSOR_ARCHITEW6432') == 'AMD64')
        )
        
        self.init_layout()

    def find_kernel(self, tool_base_name):
        """通用内核自适应路径查找机制"""
        suffix = "64.exe" if self.is_64bit else ".exe"
        names = [f"{tool_base_name}{suffix}", f"{tool_base_name}.exe", f"{tool_base_name.lower()}{suffix}", f"{tool_base_name.lower()}.exe"]
        search_dirs = [os.path.dirname(os.path.abspath(__file__)), os.getcwd()]
        if hasattr(sys, '_MEIPASS'):
            search_dirs.insert(0, sys._MEIPASS)

        for d in search_dirs:
            for name in names:
                fp = os.path.join(d, name)
                if os.path.exists(fp):
                    return os.path.abspath(fp)
        return None

    def init_layout(self):
        # ==================== 顶部全局状态条 ====================
        top_bar = tk.Frame(self.root, bg="#0f172a", height=55)
        top_bar.pack(fill=tk.X, side=tk.TOP)
        top_bar.pack_propagate(False)
        
        arch_str = "64位 原生系统内核" if self.is_64bit else "32位 兼容模式内核"
        tk.Label(top_bar, text=f"⚡ PSTools 调度控制台 | 当前架构环境: {arch_str}", fg="#38bdf8", bg="#0f172a", font=("Microsoft YaHei", 11, "bold")).pack(side=tk.LEFT, padx=20, pady=15)

        # ==================== 全局样式调校 ====================
        style = ttk.Style()
        style.theme_use('default')
        # 【核心修复】：全局禁用不透明实时刷新（opaque=False），彻底消除任何拖拽造成的残影重影
        style.configure("TSash", sashthickness=6, background="#cbd5e1", opaque=False)
        
        # ==================== 左右主分割面板 ====================
        self.main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        self.main_pane.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # 左侧导航外包容器
        self.left_container = tk.Frame(self.main_pane, bg="#1e293b")
        # 右侧工作流外包容器（里面不直接码放组件，而是再塞一个上下分栏的 PanedWindow）
        self.right_container = tk.Frame(self.main_pane, bg="#f1f5f9")

        self.main_pane.add(self.left_container, weight=1)
        self.main_pane.add(self.right_container, weight=5)

        # ==================== 左侧导航动态菜单区域 ====================
        canvas = tk.Canvas(self.left_container, bg="#1e293b", bd=0, highlightthickness=0, width=180)
        scrollbar = tk.Scrollbar(self.left_container, orient="vertical", command=canvas.yview)
        self.scroll_menu = tk.Frame(canvas, bg="#1e293b")
        
        self.scroll_menu.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.scroll_menu, anchor="nw", width=180)
        canvas.configure(yscrollcommand=scrollbar.set)
        
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        tk.Label(self.scroll_menu, text=" 🎛️ Core Matrix ", fg="#94a3b8", bg="#1e293b", font=("Microsoft YaHei", 10, "bold")).pack(anchor=tk.W, padx=15, pady=10)

        self.menu_items = {
            "🚀  PsExec": self.panel_psexec,
            "🌐  PsPing": self.panel_psping,
            "🔥  PsKill": self.panel_pskill,
            "🛑  PsSuspend": self.panel_pssuspend,
            "📋  PsList": self.panel_pslist,
            "📂  PsFile": self.panel_psfile,
            "👥  PsLoggedOn": self.panel_psloggedon,
            "🆔  PsGetSid": self.panel_psgetsid,
            "🔧  PsService": self.panel_psservice, 
            "📊  PsInfo": self.panel_psinfo,
            "🔑  PsPasswd": self.panel_pspasswd,
            "📝  PsLogList": self.panel_psloglist,
            "🔌  PsShutdown": self.panel_psshutdown
        }

        for title, func in self.menu_items.items():
            btn = tk.Button(self.scroll_menu, text=title, font=("Consolas", 11), fg="#f8fafc", bg="#1e293b", bd=0, activebackground="#334155", activeforeground="white", anchor=tk.W, padx=18, pady=8, command=func)
            btn.pack(fill=tk.X)

        # ==================== 【关键改进】右侧二次上下动态分割面板 ====================
        self.right_splitter = ttk.PanedWindow(self.right_container, orient=tk.VERTICAL)
        self.right_splitter.pack(fill=tk.BOTH, expand=True)

        # 右上：工具卡片展示槽位
        self.stage_wrapper = tk.Frame(self.right_splitter, bg="#f1f5f9")
        # 右下：回显终端流槽位
        self.log_wrapper = tk.Frame(self.right_splitter, bg="#f1f5f9")

        # 将它们加入右侧的分裂器中，weight 比例保证初始状态下终端和面板各占舒适的一半左右
        self.right_splitter.add(self.stage_wrapper, weight=4)
        self.right_splitter.add(self.log_wrapper, weight=5)

        # 重新装载万能回显终端流
        log_zone = tk.LabelFrame(self.log_wrapper, text=" 🖥️ 统一底层内核高带宽控制台回显流 (可按住上方分割线任意拖动扩大此窗口) ", font=("Microsoft YaHei", 10, "bold"), bg="#f1f5f9", fg="#334155")
        log_zone.pack(fill=tk.BOTH, expand=True, pady=5, padx=10)
        
        self.log_text = tk.Text(log_zone, bg="#0f172a", fg="#f8fafc", font=("Consolas", 10), bd=0)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.current_panel = None
        self.panel_psexec() # 默认首选加载PsExec

    def switch_stage(self):
        """清洗上一个展示的功能卡片，并注入到右上方的独立槽位中"""
        if self.current_panel:
            self.current_panel.destroy()
        self.current_panel = tk.Frame(self.stage_wrapper, bg="#f1f5f9")
        self.current_panel.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

    def append_log(self, text):
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)

    def execute_core_async(self, cmd_args):
        """万能多线程底层进程流控制"""
        self.log_text.delete("1.0", tk.END)
        self.append_log(f"▶️ 发送底层极客指令: {' '.join(cmd_args)}\n" + "-"*80)
        
        def run():
            try:
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                res = subprocess.run(cmd_args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, startupinfo=startupinfo, timeout=300)
                if res.stdout:
                    self.root.after(0, self.append_log, f"[内核标准回显流]:\n{res.stdout.strip()}")
                if res.stderr:
                    self.root.after(0, self.append_log, f"[标准异常/提示流]:\n{res.stderr.strip()}")
                self.root.after(0, self.append_log, f"\n⏱️ 底层引擎任务正常退出，状态码: {res.returncode}")
            except Exception as e:
                self.root.after(0, self.append_log, f"❌ 运行遭遇严重异常中断: {str(e)}")
                
        threading.Thread(target=run, daemon=True).start()

    def build_universal_remote_box(self, parent):
        """全系列工具高兼容性的通用远程调用凭据子框架"""
        fr = tk.LabelFrame(parent, text=" 🌐 远程集群目标与凭据认证配置 (留空默认直接作用于本地) ", bg="#f1f5f9", font=("Microsoft YaHei", 9, "bold"))
        fr.pack(fill=tk.X, pady=4)
        
        tk.Label(fr, text="目标(\\计算机名,IP或@文件):", bg="#f1f5f9").grid(row=0, column=0, padx=4, pady=2, sticky=tk.W)
        ent_c = tk.Entry(fr, width=22, font=("Consolas", 10))
        ent_c.grid(row=0, column=1, padx=4, pady=2)
        ent_c.drop_target_register(DND_FILES)
        ent_c.dnd_bind('<<Drop>>', lambda e: [ent_c.delete(0, tk.END), ent_c.insert(0, self.root.tk.splitlist(e.data)[0])])

        tk.Label(fr, text="用户名[-u]:", bg="#f1f5f9").grid(row=0, column=2, padx=4, pady=2)
        ent_u = tk.Entry(fr, width=14, font=("Consolas", 10))
        ent_u.grid(row=0, column=3, padx=4, pady=2)

        tk.Label(fr, text="密码[-p]:", bg="#f1f5f9").grid(row=0, column=4, padx=4, pady=2)
        ent_p = tk.Entry(fr, width=14, show="*", font=("Consolas", 10))
        ent_p.grid(row=0, column=5, padx=4, pady=2)
        return ent_c, ent_u, ent_p

    def get_remote_args(self, c, u, p):
        args = []
        comp = c.get().strip()
        user = u.get().strip()
        pwd = p.get().strip()
        if comp: 
            if comp.startswith("@") or comp.startswith("\\"):
                args.append(comp)
            else:
                args.append(f"\\\\{comp}")
        if user: args.extend(["-u", user])
        if pwd: args.extend(["-p", pwd])
        return args

    # ==================== 1. PsExec ====================
    def panel_psexec(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🚀 PsExec 远程/本地高性能程序提权与沙箱令牌分流调用", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9", fg="#0f172a").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" ⚙️ 微软白皮书全级高级参数解禁面板 ", bg="#f1f5f9")
        opts.pack(fill=tk.BOTH, expand=True, pady=4)
        
        v_s = tk.BooleanVar(value=True); tk.Checkbutton(opts, text="[-s] SYSTEM最高权限", variable=v_s, bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        v_h = tk.BooleanVar(); tk.Checkbutton(opts, text="[-h] 提升的管理员账户令牌(Bypass UAC)", variable=v_h, bg="#f1f5f9").grid(row=0, column=1, sticky=tk.W)
        v_l = tk.BooleanVar(); tk.Checkbutton(opts, text="[-l] 限制性受攻击面令牌(作为标准用户运行)", variable=v_l, bg="#f1f5f9").grid(row=0, column=2, sticky=tk.W)
        v_x = tk.BooleanVar(); tk.Checkbutton(opts, text="[-x] 独占型混淆混合同步用户桌面", variable=v_x, bg="#f1f5f9").grid(row=0, column=3, sticky=tk.W)
        
        v_d = tk.BooleanVar(); tk.Checkbutton(opts, text="[-d] 后台挂起模式(不等待应用退出)", variable=v_d, bg="#f1f5f9").grid(row=1, column=0, sticky=tk.W)
        v_i = tk.BooleanVar(value=True); tk.Checkbutton(opts, text="[-i] 交互式运行(允许目标屏幕显窗)", variable=v_i, bg="#f1f5f9").grid(row=1, column=1, sticky=tk.W)
        v_f = tk.BooleanVar(); tk.Checkbutton(opts, text="[-f] 强制将本地执行体复制到远程宿主机", variable=v_f, bg="#f1f5f9").grid(row=1, column=2, sticky=tk.W)
        v_v = tk.BooleanVar(); tk.Checkbutton(opts, text="[-v] 仅在远程版本更新或更高时复制", variable=v_v, bg="#f1f5f9").grid(row=1, column=3, sticky=tk.W)
        
        tk.Label(opts, text="[-a] 绑定特定处理器CPU亲和性(如 0,2):", bg="#f1f5f9").grid(row=2, column=0, sticky=tk.W, pady=2)
        ent_a = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_a.grid(row=2, column=1, sticky=tk.W)
        
        tk.Label(opts, text="[-n] 远程连接超时断开限制(秒):", bg="#f1f5f9").grid(row=2, column=2, sticky=tk.W)
        ent_n = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_n.grid(row=2, column=3, sticky=tk.W)
        
        tk.Label(opts, text="[-w] 指定远端程序的工作起始目录路径:", bg="#f1f5f9").grid(row=3, column=0, sticky=tk.W, pady=2)
        ent_w = tk.Entry(opts, width=28, font=("Consolas", 10)); ent_w.grid(row=3, column=1, columnspan=3, sticky=tk.W)
        
        tk.Label(opts, text="🔥 输入待执行程序及完整长命令参数组合:", bg="#f1f5f9", font=("Microsoft YaHei", 9, "bold")).grid(row=4, column=0, sticky=tk.W, pady=8)
        ent_cmd = tk.Entry(opts, width=65, font=("Consolas", 10)); ent_cmd.insert(0, "cmd.exe"); ent_cmd.grid(row=4, column=1, columnspan=3, sticky=tk.W)

        def run():
            k = self.find_kernel("psexec")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_s.get(): cmd.append("-s")
            if v_h.get(): cmd.append("-h")
            if v_l.get(): cmd.append("-l")
            if v_x.get(): cmd.append("-x")
            if v_d.get(): cmd.append("-d")
            if v_i.get(): cmd.append("-i")
            if v_f.get(): cmd.append("-f")
            if v_v.get(): cmd.append("-v")
            if ent_a.get().strip(): cmd.extend(["-a", ent_a.get().strip()])
            if ent_n.get().strip(): cmd.extend(["-n", ent_n.get().strip()])
            if ent_w.get().strip(): cmd.extend(["-w", ent_w.get().strip()])
            
            raw = ent_cmd.get().strip()
            if raw: cmd.extend(raw.split(" "))
            self.execute_core_async(cmd)

        tk.Button(panel, text="🚀 发射 PsExec 高级内核调度", bg="#3b82f6", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=20, pady=4, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 2. PsPing ====================
    def panel_psping(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🌐 PsPing 高级网络端口/延迟/防火墙穿透/ICMP及带宽吞吐量全测端", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 📊 探测维度与细化参数规整 ", bg="#f1f5f9")
        opts.pack(fill=tk.BOTH, expand=True, pady=4)
        
        v_type = tk.StringVar(value="ping")
        tk.Radiobutton(opts, text="常规端口探测/ICMP", variable=v_type, value="ping", bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        tk.Radiobutton(opts, text="[-t] 持续无限流发包测试", variable=v_type, value="t", bg="#f1f5f9").grid(row=0, column=1, sticky=tk.W)
        tk.Radiobutton(opts, text="[-b] 带宽及吞吐量极限测算", variable=v_type, value="b", bg="#f1f5f9").grid(row=0, column=2, sticky=tk.W)
        tk.Radiobutton(opts, text="[-r] 连续延迟柱状图分析模式", variable=v_type, value="r", bg="#f1f5f9").grid(row=0, column=3, sticky=tk.W)
        
        v_proto = tk.StringVar(value="tcp")
        tk.Radiobutton(opts, text="TCP 握手协议", variable=v_proto, value="tcp", bg="#f1f5f9").grid(row=1, column=0, sticky=tk.W)
        tk.Radiobutton(opts, text="[-i] ICMP协议流", variable=v_proto, value="i", bg="#f1f5f9").grid(row=1, column=1, sticky=tk.W)
        tk.Radiobutton(opts, text="[-u] UDP协议发包", variable=v_proto, value="u", bg="#f1f5f9").grid(row=1, column=2, sticky=tk.W)
        
        tk.Label(opts, text="目标端口(TCP/UDP有效):", bg="#f1f5f9").grid(row=2, column=0, sticky=tk.W, pady=2)
        ent_port = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_port.grid(row=2, column=1, sticky=tk.W)
        
        tk.Label(opts, text="[-n] 发送数据包轮数数量:", bg="#f1f5f9").grid(row=2, column=2, sticky=tk.W)
        ent_n = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_n.insert(0, "4"); ent_n.grid(row=2, column=3, sticky=tk.W)
        
        tk.Label(opts, text="[-w] 热身发包轮数(不计入统计):", bg="#f1f5f9").grid(row=3, column=0, sticky=tk.W, pady=2)
        ent_w = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_w.insert(0, "1"); ent_w.grid(row=3, column=1, sticky=tk.W)
        
        tk.Label(opts, text="[-l] 负载数据包大小(字节):", bg="#f1f5f9").grid(row=3, column=2, sticky=tk.W)
        ent_l = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_l.grid(row=3, column=3, sticky=tk.W)

        v_q = tk.BooleanVar(); tk.Checkbutton(opts, text="[-q] 静默抑噪模式：隐藏中间每轮打印，直接看总测试表", variable=v_q, bg="#f1f5f9").grid(row=4, column=0, columnspan=2, sticky=tk.W)

        def run():
            k = self.find_kernel("psping")
            if not k: return
            cmd = [k, "-accepteula"]
            if v_type.get() != "ping": cmd.append(f"-{v_type.get()}")
            if v_proto.get() != "tcp": cmd.append(f"-{v_proto.get()}")
            if v_q.get(): cmd.append("-q")
            if ent_n.get().strip(): cmd.extend(["-n", ent_n.get().strip()])
            if ent_w.get().strip(): cmd.extend(["-w", ent_w.get().strip()])
            if ent_l.get().strip(): cmd.extend(["-l", ent_l.get().strip()])
            
            dest = c.get().strip() if c.get().strip() else "127.0.0.1"
            port = ent_port.get().strip()
            cmd.append(f"{dest}:{port}" if port and v_proto.get() != "i" else dest)
            self.execute_core_async(cmd)

        tk.Button(panel, text="⚡ 投递全量网络性能度量流", bg="#10b981", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 3. PsKill ====================
    def panel_pskill(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🔥 PsKill 本地及大规模分布式集群进程秒杀粉碎端", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.Frame(panel, bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=10)
        tk.Label(opts, text="请输入精确的进程名称 (如 explorer.exe) 或 PID 映像编号:", bg="#f1f5f9").pack(anchor=tk.W)
        ent_t = tk.Entry(opts, width=45, font=("Consolas", 10)); ent_t.pack(anchor=tk.W, pady=5)
        
        v_t = tk.BooleanVar(); tk.Checkbutton(opts, text="[-t] 深度树状强杀：不仅结束该进程，同时清洗由此引发的全部子进程遗传树", variable=v_t, bg="#f1f5f9", fg="#dc2626").pack(anchor=tk.W)

        def run():
            k = self.find_kernel("pskill")
            if not k: return
            target = ent_t.get().strip()
            if not target: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_t.get(): cmd.append("-t")
            cmd.append(target)
            self.execute_core_async(cmd)

        tk.Button(panel, text="🚨 下发强杀终止原语", bg="#ef4444", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 4. PsSuspend ====================
    def panel_pssuspend(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🛑 PsSuspend 恶意软件应急对抗：冻结挂起与解冻恢复", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.Frame(panel, bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=10)
        tk.Label(opts, text="请输入映像目标进程名 / PID:", bg="#f1f5f9").pack(anchor=tk.W)
        ent_t = tk.Entry(opts, width=35, font=("Consolas", 10)); ent_t.pack(anchor=tk.W, pady=5)
        
        v_r = tk.BooleanVar(); tk.Checkbutton(opts, text="[-r] 执行解冻唤醒指令 (留空则默认无条件将其完全冻结挂起)", variable=v_r, bg="#f1f5f9", fg="#2563eb").pack(anchor=tk.W)

        def run():
            k = self.find_kernel("pssuspend")
            if not k: return
            target = ent_t.get().strip()
            if not target: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_r.get(): cmd.append("-r")
            cmd.append(target)
            self.execute_core_async(cmd)

        tk.Button(panel, text="⚙️ 施加进程状态控制", bg="#8b5cf6", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 5. PsList ====================
    def panel_pslist(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="📋 PsList 全局进程快照与多线程树、内存空间占用透视", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 🔍 微软白皮书全级视图切换开关 ", bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=5)
        
        v_t = tk.BooleanVar(); tk.Checkbutton(opts, text="[-t] 关系树模式：展现父子演变关系链图", variable=v_t, bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        v_m = tk.BooleanVar(); tk.Checkbutton(opts, text="[-m] 内存模式：审计虚拟工作集与页表池故障映射", variable=v_m, bg="#f1f5f9").grid(row=0, column=1, sticky=tk.W)
        v_x = tk.BooleanVar(); tk.Checkbutton(opts, text="[-x] 线程模式：精确抓取各线程底层起止地址及状态", variable=v_x, bg="#f1f5f9").grid(row=0, column=2, sticky=tk.W)
        v_d = tk.BooleanVar(); tk.Checkbutton(opts, text="[-d] 时间模式：详细分解出内核态与用户态的执行时长占空比", variable=v_d, bg="#f1f5f9").grid(row=0, column=3, sticky=tk.W)
        
        tk.Label(opts, text="模糊匹配过滤器(输入进程名/PID，留空抓取全量):", bg="#f1f5f9").grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=5)
        ent_match = tk.Entry(opts, width=22, font=("Consolas", 10)); ent_match.grid(row=1, column=2, sticky=tk.W)

        def run():
            k = self.find_kernel("pslist")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_t.get(): cmd.append("-t")
            if v_m.get(): cmd.append("-m")
            if v_x.get(): cmd.append("-x")
            if v_d.get(): cmd.append("-d")
            if ent_match.get().strip(): cmd.append(ent_match.get().strip())
            self.execute_core_async(cmd)

        tk.Button(panel, text="🔍 获取任务列表审计视图", bg="#475569", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 6. PsFile ====================
    def panel_psfile(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="📂 PsFile 共享会话死锁检索及强制文件占用切断端", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 过滤匹配与强力断开参数 ", bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=5)
        
        tk.Label(opts, text="指定网络共享路径前缀过滤器 (如 E:\\SharedDir):", bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        ent_path = tk.Entry(opts, width=40, font=("Consolas", 10)); ent_path.grid(row=0, column=1, pady=5, sticky=tk.W)
        ent_path.drop_target_register(DND_FILES)
        ent_path.dnd_bind('<<Drop>>', lambda e: [ent_path.delete(0, tk.END), ent_path.insert(0, self.root.tk.splitlist(e.data)[0])])

        tk.Label(opts, text="锁定文件句柄 ID 标识符 (用于强行解锁切断):", bg="#f1f5f9").grid(row=1, column=0, sticky=tk.W)
        ent_id = tk.Entry(opts, width=15, font=("Consolas", 10)); ent_id.grid(row=1, column=1, pady=5, sticky=tk.W)
        
        v_c = tk.BooleanVar(); tk.Checkbutton(opts, text="[-c] 强行切断清除：断开当前选定网络句柄的文件锁定状态", variable=v_c, bg="#f1f5f9", fg="#ef4444").grid(row=2, column=0, columnspan=2, sticky=tk.W)

        def run():
            k = self.find_kernel("psfile")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_c.get() and ent_id.get().strip():
                cmd.extend([ent_id.get().strip(), "-c"])
            elif ent_path.get().strip():
                cmd.append(ent_path.get().strip())
            self.execute_core_async(cmd)

        tk.Button(panel, text="📂 探测网络共享锁死流", bg="#0284c7", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 7. PsLoggedOn ====================
    def panel_psloggedon(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="👥 PsLoggedOn 取证审计：交互式登录会话与资源共享连接发现", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        v_l = tk.BooleanVar(); tk.Checkbutton(panel, text="[-l] 紧凑扫描：仅审计本地交互式登录痕迹 (隐藏网络连接资源开销)", variable=v_l, bg="#f1f5f9").pack(anchor=tk.W, pady=3)
        v_x = tk.BooleanVar(); tk.Checkbutton(panel, text="[-x] 忽略解析登录时间（极大提升大规模局域网下的检索效率）", variable=v_x, bg="#f1f5f9").pack(anchor=tk.W, pady=3)

        def run():
            k = self.find_kernel("psloggedon")
            if not k: return
            cmd = [k, "-accepteula"]
            if v_l.get(): cmd.append("-l")
            if v_x.get(): cmd.append("-x")
            comp = c.get().strip()
            if comp: cmd.append(comp if comp.startswith("\\") else f"\\\\{comp}")
            self.execute_core_async(cmd)

        tk.Button(panel, text="🔎 启动登录拓扑审计流", bg="#0d9488", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 8. PsGetSid ====================
    def panel_psgetsid(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🆔 PsGetSid 账户与底层安全实体标识符 SID 互转工具", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        tk.Label(panel, text="输入待解析的本地/域账户名，或者输入需要逆向转换的 SID 安全字符串 (如 S-1-5-21-...):", bg="#f1f5f9").pack(anchor=tk.W, pady=5)
        ent_acc = tk.Entry(panel, width=55, font=("Consolas", 10)); ent_acc.pack(anchor=tk.W, pady=2)

        def run():
            k = self.find_kernel("psgetsid")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if ent_acc.get().strip(): cmd.append(ent_acc.get().strip())
            self.execute_core_async(cmd)

        tk.Button(panel, text="🔑 翻译安全标识符 SID 条目", bg="#4f46e5", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 9. PsService ====================
    def panel_psservice(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="⚙️ PsService NT 底层服务管家与依赖关系链审计面板", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 变参动作动词选择（完全解禁） ", bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=5)
        
        v_act = tk.StringVar(value="query")
        actions = [
            ("获取所有服务状态 [query]", "query"), ("查询服务细节参数及安全性 [config]", "config"),
            ("查看服务关联依赖链 [depend]", "depend"), ("启动服务进程 [start]", "start"),
            ("下发强行拦截关闭信号 [stop]", "stop"), ("暂停挂起服务 [pause]", "pause"),
            ("恢复服务执行 [continue]", "continue"), ("重启目标服务 [restart]", "restart")
        ]
        for idx, (text, val) in enumerate(actions):
            tk.Radiobutton(opts, text=text, variable=v_act, value=val, bg="#f1f5f9").grid(row=idx//2, column=idx%2, sticky=tk.W, padx=15, pady=3)

        tk.Label(panel, text="请输入精确的服务内部系统服务名称 (除了 query 动作外必填):", bg="#f1f5f9").pack(anchor=tk.W, pady=4)
        ent_srv = tk.Entry(panel, width=35, font=("Consolas", 10)); ent_srv.pack(anchor=tk.W, pady=2)

        def run():
            k = self.find_kernel("psservice")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            cmd.append(v_act.get())
            if ent_srv.get().strip(): cmd.append(ent_srv.get().strip())
            self.execute_core_async(cmd)

        tk.Button(panel, text="📡 发送系统服务控制原语", bg="#2563eb", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 10. PsInfo ====================
    def panel_psinfo(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="📊 PsInfo 软硬件全景资产、内核缺陷与安全补丁扫描探针", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 取证广度调节参数（微软全功能支持） ", bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=5)
        
        v_h = tk.BooleanVar(); tk.Checkbutton(opts, text="[-h] 列出系统已安装的全部历史缺陷修复包 (Hotfixes)", variable=v_h, bg="#f1f5f9").pack(anchor=tk.W, pady=2)
        v_s = tk.BooleanVar(); tk.Checkbutton(opts, text="[-s] 全量列出所有已部署的第三方及软件应用清单", variable=v_s, bg="#f1f5f9").pack(anchor=tk.W, pady=2)
        v_d = tk.BooleanVar(); tk.Checkbutton(opts, text="[-d] 额外度量透视磁盘物理存储的分区余量特征", variable=v_d, bg="#f1f5f9").pack(anchor=tk.W, pady=2)
        v_c = tk.BooleanVar(); tk.Checkbutton(opts, text="[-c] 规范化输出：采用逗号分隔的 CSV 格式呈现数据", variable=v_c, bg="#f1f5f9").pack(anchor=tk.W, pady=2)

        def run():
            k = self.find_kernel("psinfo")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_h.get(): cmd.append("-h")
            if v_s.get(): cmd.append("-s")
            if v_d.get(): cmd.append("-d")
            if v_c.get(): cmd.append("-c")
            self.execute_core_async(cmd)

        tk.Button(panel, text="📊 触发软硬件资产深向探针", bg="#db2777", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 11. PsPasswd ====================
    def panel_pspasswd(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🔑 PsPasswd 企业级大规模网络节点账户凭据覆盖及强更改密", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 重置凭据细则（支持批量目标） ", bg="#f1f5f9")
        opts.pack(fill=tk.X, pady=5)
        
        tk.Label(opts, text="目标用户名(如 Administrator):", bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        ent_tuser = tk.Entry(opts, width=20, font=("Consolas", 10)); ent_tuser.grid(row=0, column=1, sticky=tk.W, pady=4)
        
        tk.Label(opts, text="指定全新高强度密码:", bg="#f1f5f9").grid(row=1, column=0, sticky=tk.W)
        ent_tpwd = tk.Entry(opts, width=20, show="*", font=("Consolas", 10)); ent_tpwd.grid(row=1, column=1, sticky=tk.W, pady=4)

        def run():
            k = self.find_kernel("pspasswd")
            if not k: return
            tu = ent_tuser.get().strip()
            if not tu: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p) + [tu, ent_tpwd.get()]
            
            if messagebox.askyesno("合规高危操作警示", "您正在发起分布式凭据覆盖强推，确定要执行此操作吗？", default=messagebox.NO):
                self.execute_core_async(cmd)

        tk.Button(panel, text="🔒 强制同步并刷新账户凭据", bg="#ea580c", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 12. PsLogList ====================
    def panel_psloglist(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="📝 PsLogList 全功能事件查看器：高精度事件筛选与日志全字段转储", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 微软白皮书全级日志过滤参数矩阵 ", bg="#f1f5f9")
        opts.pack(fill=tk.BOTH, expand=True, pady=4)
        
        tk.Label(opts, text="日志类别名称 (如 System, Security, Application):", bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        ent_name = tk.Entry(opts, width=15, font=("Consolas", 10)); ent_name.insert(0, "System"); ent_name.grid(row=0, column=1, sticky=tk.W, pady=2)
        
        tk.Label(opts, text="[-n] 倒序限制最近条数:", bg="#f1f5f9").grid(row=0, column=2, sticky=tk.W)
        ent_recent = tk.Entry(opts, width=10, font=("Consolas", 10)); ent_recent.insert(0, "30"); ent_recent.grid(row=0, column=3, sticky=tk.W)
        
        tk.Label(opts, text="[-i] 限定特定事件 ID (如 4624):", bg="#f1f5f9").grid(row=1, column=0, sticky=tk.W, pady=2)
        ent_id = tk.Entry(opts, width=15, font=("Consolas", 10)); ent_id.grid(row=1, column=1, sticky=tk.W)
        
        tk.Label(opts, text="[-source] 限定特定事件源筛选:", bg="#f1f5f9").grid(row=1, column=2, sticky=tk.W)
        ent_src = tk.Entry(opts, width=15, font=("Consolas", 10)); ent_src.grid(row=1, column=3, sticky=tk.W)
        
        tk.Label(opts, text="[-h] 过滤提取几小时前的日志 (如 2):", bg="#f1f5f9").grid(row=2, column=0, sticky=tk.W, pady=2)
        ent_h = tk.Entry(opts, width=15, font=("Consolas", 10)); ent_h.grid(row=2, column=1, sticky=tk.W)

        v_e = tk.BooleanVar(); tk.Checkbutton(opts, text="[-e] 仅看错误(Errors)", variable=v_e, bg="#f1f5f9").grid(row=3, column=0, sticky=tk.W)
        v_w = tk.BooleanVar(); tk.Checkbutton(opts, text="[-w] 仅看警告(Warnings)", variable=v_w, bg="#f1f5f9").grid(row=3, column=1, sticky=tk.W)
        v_x = tk.BooleanVar(); tk.Checkbutton(opts, text="[-x] 转储包含Extended完整细分底层代码块", variable=v_x, bg="#f1f5f9").grid(row=3, column=2, sticky=tk.W)
        v_s = tk.BooleanVar(); tk.Checkbutton(opts, text="[-s] 以 CSV 紧凑结构分隔文本导出", variable=v_s, bg="#f1f5f9").grid(row=3, column=3, sticky=tk.W)

        def run():
            k = self.find_kernel("psloglist")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            if v_e.get(): cmd.append("-e")
            if v_w.get(): cmd.append("-w")
            if v_x.get(): cmd.append("-x")
            if v_s.get(): cmd.append("-s")
            if ent_recent.get().strip(): cmd.extend(["-n", ent_recent.get().strip()])
            if ent_id.get().strip(): cmd.extend(["-i", ent_id.get().strip()])
            if ent_src.get().strip(): cmd.extend(["-source", ent_src.get().strip()])
            if ent_h.get().strip(): cmd.extend(["-h", ent_h.get().strip()])
            cmd.append(ent_name.get().strip())
            self.execute_core_async(cmd)

        tk.Button(panel, text="📝 获取高维过滤审计链", bg="#0284c7", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

    # ==================== 13. PsShutdown ====================
    def panel_psshutdown(self):
        self.switch_stage()
        panel = self.current_panel
        tk.Label(panel, text="🔌 PsShutdown 分布式宿主机应急电源控制（含拦截挂起、强制宰杀）", font=("Microsoft YaHei", 12, "bold"), bg="#f1f5f9").pack(anchor=tk.W)
        c, u, p = self.build_universal_remote_box(panel)
        
        opts = tk.LabelFrame(panel, text=" 电源操作语意与强力拦截配置矩阵 ", bg="#f1f5f9")
        opts.pack(fill=tk.BOTH, expand=True, pady=4)
        
        v_act = tk.StringVar(value="-k")
        tk.Radiobutton(opts, text="[-k] 断电式关闭系统 (Power Off)", variable=v_act, value="-k", bg="#f1f5f9").grid(row=0, column=0, sticky=tk.W)
        tk.Radiobutton(opts, text="[-r] 全新底层冷启动重启 (Reboot)", variable=v_act, value="-r", bg="#f1f5f9").grid(row=0, column=1, sticky=tk.W)
        tk.Radiobutton(opts, text="[-l] 强制锁定当前会话屏幕 (Lock)", variable=v_act, value="-l", bg="#f1f5f9").grid(row=0, column=2, sticky=tk.W)
        tk.Radiobutton(opts, text="[-h] 进入系统硬件休眠转储 (Hibernate)", variable=v_act, value="-h", bg="#f1f5f9").grid(row=0, column=3, sticky=tk.W)
        tk.Radiobutton(opts, text="[-a] 紧急中止撤销已处于倒计时的电源计划", variable=v_act, value="-a", bg="#f1f5f9", fg="#16a34a").grid(row=1, column=0, sticky=tk.W)
        
        tk.Label(opts, text="[-t] 动作延迟安全倒计时限制(秒):", bg="#f1f5f9").grid(row=2, column=0, sticky=tk.W, pady=2)
        ent_time = tk.Entry(opts, width=8, font=("Consolas", 10)); ent_time.insert(0, "20"); ent_time.grid(row=2, column=1, sticky=tk.W)
        
        tk.Label(opts, text="[-m] 会话桌面全局全屏广播警告提示词:", bg="#f1f5f9").grid(row=3, column=0, sticky=tk.W, pady=2)
        ent_msg = tk.Entry(opts, width=55, font=("Microsoft YaHei", 9)); ent_msg.insert(0, "警告：底层大控制台发起了断电电源重置指令，请立刻保存数据！"); ent_msg.grid(row=3, column=1, columnspan=3, sticky=tk.W)
        
        v_f = tk.BooleanVar(value=True); tk.Checkbutton(opts, text="[-f] 强制清理：无视并强制杀掉任何处于未保存/阻塞挂起状态的应用程序", variable=v_f, bg="#f1f5f9", fg="#dc2626").grid(row=4, column=0, columnspan=4, sticky=tk.W)

        def run():
            k = self.find_kernel("psshutdown")
            if not k: return
            cmd = [k, "-accepteula"] + self.get_remote_args(c, u, p)
            cmd.append(v_act.get())
            if v_act.get() != "-a":
                if v_f.get(): cmd.append("-f")
                if ent_time.get().strip(): cmd.extend(["-t", ent_time.get().strip()])
                if ent_msg.get().strip(): cmd.extend(["-m", ent_msg.get().strip()])
            
            if v_act.get() == "-a" or messagebox.askyesno("❗ 高危分布式电源原语确认 ❗", "一旦下发，对应节点的计算机将直接断电机，是否继续？", default=messagebox.NO):
                self.execute_core_async(cmd)

        tk.Button(panel, text="🔌 投递底层电源阻断原语", bg="#dc2626", fg="white", font=("Microsoft YaHei", 10, "bold"), padx=15, command=run).pack(anchor=tk.W, pady=5)

if __name__ == "__main__":
    root = TkinterDnD.Tk()
    app = PSToolsUltimateConsole(root)
    root.mainloop()