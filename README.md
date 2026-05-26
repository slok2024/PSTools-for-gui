<img width="1282" height="934" alt="image" src="https://github.com/user-attachments/assets/3fca4f9f-50d8-4eb7-a767-e0f8f55bb601" />


# PSTools Ultimate GUI Console (PSTools 终极运维与取证全参数控制台)

[![Platform](https://img.shields.io/badge/Platform-Windows-blue.svg)](https://microsoft.com)
[![Python](https://img.shields.io/badge/Python-3.10%2B-green.svg)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-orange.svg)](LICENSE)

一个为微软官方 **Sysinternals PSTools** 生产力工具集量身打造的**跨架构、现代化 GUI 终极调度矩阵**。

本工具彻底告别了传统命令行繁琐的参数记忆，将 `PsExec`、`PsPing`、`PsKill` 等 13 款骨灰级运维取证工具的数百个隐藏参数全部“显式 GUI 化”，并完美解决了大段日志流回显与受限屏幕空间的冲突，是企业级 Windows 自动化运维、蓝队应急响应及系统取证的终极利器。

---

## ✨ 核心痛点解决与项目亮点

* **🧱 突破空间限制（全新右侧二次动态分栏）：** 针对传统 GUI 工具“参数面板死扣、日志窗口狭窄”的痛点，创新性引入了 `ttk.PanedWindow` 垂直分裂器。用户可根据实际排查需求，**自由拖拽上下边界**。需要静心分析大段内核回显或长日志时，往上一拉，黑窗口终端瞬间变身全屏/大屏模式！
* **🩺 独家丝滑抗残影设计：** 针对 Tkinter 框架在大规模组件重绘时的历史遗留问题，全局注入了防重影补丁（`opaque=False`），确保在任何高分屏、任何比例下**动态拖拽分栏均纵享丝滑，无任何视觉残影**。
* **🧠 智能自适应系统架构检测：** 放弃了 Python 容易误判的内置库，直接通过读取 Windows 宿主系统的环境变量（如 `PROCESSOR_ARCHITECTURE` 等）。即使在 **64位系统上运行32位 Python 解释器** 这种极端兼容场景下，也能百分之百精准识别，并完美自动分流调用 `*64.exe` 或 `.exe` 微软原生内核。
* **🪂 全局无缝文件拖拽（DnD）：** 集成了 `TkinterDnD2` 极客级生态。远程计算机列表文件（`@file`）、动态共享路径前缀等所有输入框，均支持**鼠标直接拖拽文件录入**，免去手动复制路径的繁琐。
* **🧵 异步高带宽控制台回显流：** 底层全部采用多线程异步 `subprocess.run` 管道流拦截，高危长耗时任务绝不卡死 GUI 界面，实时反馈底层标准回显流与异常/提示流。

---

## 🛠️ 集成工具矩阵 (Matrix Tools)

本控制台 1:1 完美解禁并重构了微软官方白皮书中的 13 款核心工具面板：

1.  **🚀 PsExec** - 远程/本地高性能程序提权（SYSTEM）、Bypass UAC 令牌分流调用。
2.  **🌐 PsPing** - 高级网络端口探测、ICMP/UDP持续发包、防火墙穿透及带宽吞吐量极限测算。
3.  **🔥 PsKill** - 本地及大规模分布式集群进程秒杀粉碎端（支持 `-t` 深度树状强杀）。
4.  **🛑 PsSuspend** - 恶意软件应急对抗：一键冻结挂起进程与解冻恢复。
5.  **📋 PsList** - 全局进程快照与多线程树、虚拟工作集与页表池内存空间占用透视。
6.  **📂 PsFile** - 远程/网络共享会话死锁检索及强制文件占用句柄切断解锁。
7.  **👥 PsLoggedOn** - 数字化应急取证：交互式登录会话与局域网资源共享连接深度发现。
8.  **🆔 PsGetSid** - 本地或域账户名与底层安全实体标识符（SID）双向逆向翻译。
9.  **🔧 PsService** - NT 底层服务管家：依赖关系链审计与远程服务状态控制原语投递。
10. **📊 PsInfo** - 软硬件资产全景资产、内核缺陷与未安装安全补丁（Hotfixes）高维扫描。
11. **🔑 PsPasswd** - 企业级大规模网络节点账户凭据批量覆盖与强制改密。
12. **📝 PsLogList** - 事件查看器完美替代品：高精度事件 ID 筛选与日志全字段 CSV 紧凑转储。
13. **🔌 PsShutdown** - 分布式宿主机应急电源控制：含全屏广播、延迟倒计时、强力宰杀死锁应用。

---

## 🚀 快速开始与环境准备

1. 克隆仓库 & 安装依赖
```bash
git clone [https://github.com/您的用户名/PSTools-Ultimate-GUI-Console.git](https://github.com/您的用户名/PSTools-Ultimate-GUI-Console.git)
cd PSTools-Ultimate-GUI-Console
pip install tkinterdnd2 pyinstaller

2. 放置微软内核文件
请前往微软官网下载最新的 PSTools 套件，并将解压出来的 .exe 文件（如 psexec.exe, psexec64.exe 等）直接放置在项目根目录下（与您的 pt.py 保持同级）。

3. 运行程序
Bash
python pt.py
📦 独立单文件打包部署指南 (Standalone EXE)
如果您需要将此项目打包成一个完全不依赖 Python 环境、内嵌全部 PSTools 内核、丢到任何服务器上都能双击即用的独立 .exe 文件，请直接在项目根目录下运行以下 PyInstaller 指令：

Bash
pyinstaller --onefile --windowed --name "PSTools_Ultimate_Console" --collect-all tkinterdnd2 --add-data "*.exe;." pt.py
打包完成后，前往生成的 dist/ 文件夹中即可获取属于您的 PSTools_Ultimate_Console.exe 终极单文件程序。

⚖️ 开源协议
本项目基于 MIT License 协议开源。请注意：本控制台调用的底层 PSTools 核心组件版权归微软公司（Microsoft Sysinternals）所有，使用时需遵循微软官方的软件授权条款。
