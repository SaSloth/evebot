"""
Chrome 窗口管理器 - 主控制台
功能：列出所有Chrome窗口，为每个窗口启动/停止对应的监控进程
"""

import os
import sys
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox
import pygetwindow as gw
import threading
import time
from datetime import datetime
from typing import Dict, Optional
import win32gui
import win32con
import win32job
import win32api

# 第二个脚本的路径
WORKER_SCRIPT = "chrome_worker.py"


class WindowManager:
    def __init__(self, root):
        self.root = root
        self.root.title("窗口管理器")
        self.root.geometry("900x650")
        self.root.attributes('-topmost', True)

        # 存储窗口信息
        self.window_processes: Dict[int, dict] = {}
        self.running = True
        self.widgets = {}  # 存储每行的控件

        # 设置环境变量
        os.environ['PYTHONIOENCODING'] = 'utf-8'

        self._init_ui()

        # 初始化 Job Object，用于将子进程挂载到主进程下
        # 放在 _init_ui 之后，确保 self.log_text 已创建
        self._init_job_object()

        self.refresh_windows()

        # 定时刷新
        self.auto_refresh()

    def _init_ui(self):
        """初始化UI"""
        # 顶部控制栏
        control_frame = ttk.Frame(self.root)
        control_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Button(control_frame, text="🔄 刷新", 
                   command=self.refresh_windows).pack(side=tk.LEFT, padx=5)
        ttk.Button(control_frame, text="▶ 启动所有", 
                   command=self.start_all).pack(side=tk.LEFT, padx=5)
        ttk.Button(control_frame, text="⏹ 停止所有", 
                   command=self.stop_all).pack(side=tk.LEFT, padx=5)

        self.status_label = ttk.Label(control_frame, text="就绪", foreground="green")
        self.status_label.pack(side=tk.RIGHT, padx=10)

        # 窗口列表区域（使用 Canvas + Scrollbar 实现滚动）
        list_frame = ttk.LabelFrame(self.root, text="Chrome 窗口列表", padding=5)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # 创建 Canvas 和 Scrollbar
        self.canvas = tk.Canvas(list_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)

        # 创建内部容器
        self.list_container = ttk.Frame(self.canvas)
        self.canvas_frame = self.canvas.create_window((0, 0), window=self.list_container, anchor="nw")

        # 绑定配置事件
        self.list_container.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # 鼠标滚轮支持
        self._bind_mousewheel()

        # 布局
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 日志区域
        log_frame = ttk.LabelFrame(self.root, text="📋 日志", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=False, padx=10, pady=5)

        self.log_text = tk.Text(log_frame, height=8, wrap=tk.WORD, state=tk.DISABLED)
        log_scrollbar = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scrollbar.set)

        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    def _on_frame_configure(self, event):
        """更新滚动区域"""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        """调整内容宽度"""
        self.canvas.itemconfig(self.canvas_frame, width=event.width)

    def _bind_mousewheel(self):
        """绑定鼠标滚轮"""
        def on_mousewheel(event):
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        
        def on_mousewheel_linux(event):
            if event.num == 4:
                self.canvas.yview_scroll(-1, "units")
            elif event.num == 5:
                self.canvas.yview_scroll(1, "units")

        # Windows
        self.canvas.bind_all("<MouseWheel>", on_mousewheel)
        # Linux
        self.canvas.bind_all("<Button-4>", on_mousewheel_linux)
        self.canvas.bind_all("<Button-5>", on_mousewheel_linux)

    def _init_job_object(self):
        """创建 Job Object，主进程退出或 Job 关闭时自动结束所有挂载的子进程"""
        self.job_handle = None
        try:
            self.job_handle = win32job.CreateJobObject(None, '')
            info = win32job.QueryInformationJobObject(
                self.job_handle, win32job.JobObjectExtendedLimitInformation
            )
            info['BasicLimitInformation']['LimitFlags'] = (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(
                self.job_handle, win32job.JobObjectExtendedLimitInformation, info
            )
            self.log("已创建 Job Object：子进程将挂载到主进程下，随主进程一起退出")
        except Exception as e:
            self.job_handle = None
            self.log(f"创建 Job Object 失败，子进程可能无法随主进程退出: {e}")

    def _assign_to_job(self, process: subprocess.Popen):
        """将子进程挂载到 Job Object 下"""
        if not self.job_handle:
            return
        try:
            h_process = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                False,
                process.pid
            )
            win32job.AssignProcessToJobObject(self.job_handle, h_process)
            win32api.CloseHandle(h_process)
        except Exception as e:
            self.log(f"挂载子进程 PID={process.pid} 到主进程失败: {e}")

    def log(self, message: str):
        """添加日志"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def _get_chrome_root_windows(self):
        """获取所有 Chrome 根窗口（排除子窗口和自身）"""
        chrome_windows = []
        
        # 获取自身窗口句柄
        self_hwnd = int(self.root.winfo_id())
        self.log(f"自身窗口句柄: {self_hwnd}")
        
        try:
            all_windows = gw.getWindowsWithTitle("Chrome")
            
            for win in all_windows:
                hwnd = win._hWnd
                
                # 排除自身
                if hwnd == self_hwnd:
                    self.log(f"排除自身窗口: {hwnd}")
                    continue
                
                # 检查是否是根窗口
                try:
                    parent = win32gui.GetParent(hwnd)
                    if parent == 0:
                        chrome_windows.append(win)
                    else:
                        # 如果父窗口不是 Chrome，也认为是根窗口
                        parent_title = win32gui.GetWindowText(parent)
                        if "Chrome" not in parent_title:
                            chrome_windows.append(win)
                except:
                    # 如果无法获取父窗口，默认添加
                    chrome_windows.append(win)
                        
        except Exception as e:
            self.log(f"获取窗口列表出错: {e}")
            # 备用方法：过滤掉自身
            chrome_windows = []
            all_windows = gw.getWindowsWithTitle("Chrome")
            for win in all_windows:
                if win._hWnd != self_hwnd:
                    chrome_windows.append(win)
        
        return chrome_windows

    def refresh_windows(self):
        """刷新Chrome窗口列表"""
        self.log("正在刷新窗口列表...")
        self.status_label.config(text="刷新中...", foreground="orange")
        self.root.update()

        # 清除现有控件
        for widget in self.list_container.winfo_children():
            widget.destroy()
        self.widgets.clear()

        # 获取所有Chrome根窗口
        chrome_windows = self._get_chrome_root_windows()
        
        if not chrome_windows:
            # 显示空状态
            empty_label = ttk.Label(self.list_container, text="未找到 Chrome 窗口", 
                                   font=("Arial", 12), foreground="gray")
            empty_label.pack(pady=20)
            self.log("未找到任何Chrome窗口")
            self.status_label.config(text="未找到Chrome窗口", foreground="red")
            return

        # 添加标题行
        header_frame = ttk.Frame(self.list_container)
        header_frame.pack(fill=tk.X, pady=(5, 2))
        
        ttk.Label(header_frame, text="窗口句柄", width=12, anchor=tk.CENTER, 
                 font=("Arial", 9, "bold")).pack(side=tk.LEFT, padx=5)
        ttk.Label(header_frame, text="窗口标题", width=50, anchor=tk.W, 
                 font=("Arial", 9, "bold")).pack(side=tk.LEFT, padx=5)
        ttk.Label(header_frame, text="状态", width=10, anchor=tk.CENTER, 
                 font=("Arial", 9, "bold")).pack(side=tk.LEFT, padx=5)
        ttk.Label(header_frame, text="操作", width=12, anchor=tk.CENTER, 
                 font=("Arial", 9, "bold")).pack(side=tk.LEFT, padx=5)

        # 分隔线
        ttk.Separator(self.list_container, orient='horizontal').pack(fill=tk.X, pady=2)

        # 处理现有进程
        active_hwnds = set()
        for window in chrome_windows:
            hwnd = window._hWnd
            active_hwnds.add(hwnd)
            
            if hwnd in self.window_processes:
                proc_info = self.window_processes[hwnd]
                if proc_info.get('process') and proc_info['process'].poll() is not None:
                    proc_info['process'] = None
                    proc_info['status'] = '已停止'

        # 移除已关闭的窗口
        for hwnd in list(self.window_processes.keys()):
            if hwnd not in active_hwnds:
                proc_info = self.window_processes[hwnd]
                if proc_info.get('process') and proc_info['process'].poll() is None:
                    try:
                        proc_info['process'].terminate()
                    except:
                        pass
                del self.window_processes[hwnd]

        # 为每个窗口创建行
        for window in chrome_windows:
            hwnd = window._hWnd
            title = window.title
            
            # 更新或创建进程信息
            if hwnd not in self.window_processes:
                self.window_processes[hwnd] = {
                    'title': title,
                    'process': None,
                    'status': '未启动',
                    'start_time': None
                }
            else:
                self.window_processes[hwnd]['title'] = title

            # 创建行
            self._create_window_row(hwnd, title)

        self.log(f"找到 {len(chrome_windows)} 个Chrome窗口")
        self.status_label.config(text=f"就绪 ({len(chrome_windows)} 个窗口)", foreground="green")

    def _create_window_row(self, hwnd: int, title: str):
        """为每个窗口创建一行"""
        row_frame = ttk.Frame(self.list_container)
        row_frame.pack(fill=tk.X, pady=2)
        
        # 句柄
        hwnd_label = ttk.Label(row_frame, text=str(hwnd), width=12, anchor=tk.CENTER)
        hwnd_label.pack(side=tk.LEFT, padx=5)
        
        # 标题
        title_label = ttk.Label(row_frame, text=title[:60], width=50, anchor=tk.W)
        title_label.pack(side=tk.LEFT, padx=5)
        
        # 状态
        proc_info = self.window_processes[hwnd]
        status = proc_info.get('status', '未启动')
        status_label = ttk.Label(row_frame, text=status, width=10, anchor=tk.CENTER)
        status_label.pack(side=tk.LEFT, padx=5)
        
        # 根据状态设置颜色
        if status == '运行中':
            status_label.configure(foreground='green')
        elif status == '已停止':
            status_label.configure(foreground='gray')
        else:
            status_label.configure(foreground='orange')
        
        # 操作按钮
        btn_frame = ttk.Frame(row_frame)
        btn_frame.pack(side=tk.LEFT, padx=5)
        
        if proc_info.get('process') and proc_info['process'].poll() is None:
            btn = tk.Button(btn_frame, text="⏹ 停止", 
                           command=lambda h=hwnd: self.stop_worker(h),
                           bg="#f44336", fg="white", 
                           font=("Arial", 9), width=8)
        else:
            btn = tk.Button(btn_frame, text="▶ 启动", 
                           command=lambda h=hwnd: self.start_worker(h),
                           bg="#4CAF50", fg="white", 
                           font=("Arial", 9), width=8)
        btn.pack()
        
        # 存储控件引用
        self.widgets[hwnd] = {
            'row_frame': row_frame,
            'status_label': status_label,
            'button': btn,
            'btn_frame': btn_frame
        }

    def _update_row(self, hwnd: int):
        """更新单行显示"""
        if hwnd not in self.widgets:
            return
        
        proc_info = self.window_processes.get(hwnd)
        if not proc_info:
            return
        
        widgets = self.widgets[hwnd]
        
        # 更新状态
        status = proc_info.get('status', '未启动')
        widgets['status_label'].config(text=status)
        
        if status == '运行中':
            widgets['status_label'].configure(foreground='green')
        elif status == '已停止':
            widgets['status_label'].configure(foreground='gray')
        else:
            widgets['status_label'].configure(foreground='orange')
        
        # 更新按钮
        # 清除旧按钮
        for child in widgets['btn_frame'].winfo_children():
            child.destroy()
        
        # 创建新按钮
        if proc_info.get('process') and proc_info['process'].poll() is None:
            btn = tk.Button(widgets['btn_frame'], text="⏹ 停止", 
                           command=lambda h=hwnd: self.stop_worker(h),
                           bg="#f44336", fg="white", 
                           font=("Arial", 9), width=8)
        else:
            btn = tk.Button(widgets['btn_frame'], text="▶ 启动", 
                           command=lambda h=hwnd: self.start_worker(h),
                           bg="#4CAF50", fg="white", 
                           font=("Arial", 9), width=8)
        btn.pack()
        widgets['button'] = btn

    def start_worker(self, hwnd: int):
        """启动工作进程"""
        proc_info = self.window_processes.get(hwnd)
        if not proc_info:
            self.log(f"错误：窗口句柄 {hwnd} 不存在")
            return

        if proc_info.get('process') and proc_info['process'].poll() is None:
            self.log(f"窗口 {hwnd} 已经有进程在运行")
            return

        try:
            script_path = os.path.join(os.path.dirname(__file__), WORKER_SCRIPT)
            
            if not os.path.exists(script_path):
                self.log(f"错误：找不到工作脚本 {WORKER_SCRIPT}")
                messagebox.showerror("错误", f"找不到工作脚本: {WORKER_SCRIPT}")
                return

            python_exe = sys.executable
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'
            env['PYTHONUNBUFFERED'] = '1'
            
            process = subprocess.Popen(
                [python_exe, script_path, str(hwnd)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                env=env,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )

            proc_info['process'] = process
            proc_info['status'] = '运行中'
            proc_info['start_time'] = datetime.now()

            self.log(f"✅ 启动工作进程: 窗口句柄={hwnd}, PID={process.pid}")

            # 将子进程挂载到主进程 Job Object 下
            self._assign_to_job(process)

            # 更新UI
            self._update_row(hwnd)

            # 启动监控线程
            threading.Thread(target=self._monitor_process, 
                           args=(hwnd, process), daemon=True).start()

        except Exception as e:
            self.log(f"❌ 启动失败: {e}")
            messagebox.showerror("错误", f"启动工作进程失败: {e}")

    def stop_worker(self, hwnd: int):
        """停止工作进程"""
        proc_info = self.window_processes.get(hwnd)
        if not proc_info:
            return

        process = proc_info.get('process')
        if not process or process.poll() is not None:
            proc_info['status'] = '已停止'
            self.log(f"窗口 {hwnd} 没有运行中的进程")
            self._update_row(hwnd)
            return

        try:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

            proc_info['process'] = None
            proc_info['status'] = '已停止'
            self.log(f"⏹ 停止工作进程: 窗口句柄={hwnd}")

            self._update_row(hwnd)

        except Exception as e:
            self.log(f"❌ 停止失败: {e}")

    def _monitor_process(self, hwnd: int, process: subprocess.Popen):
        """监控子进程输出"""
        try:
            for line in process.stdout:
                if line:
                    self.log(f"[窗口{hwnd}] {line.strip()}")
            
            if process.poll() is not None:
                proc_info = self.window_processes.get(hwnd)
                if proc_info:
                    proc_info['process'] = None
                    proc_info['status'] = '已停止'
                    self.log(f"工作进程已结束: 窗口句柄={hwnd}")
                    self.root.after(0, lambda: self._update_row(hwnd))

        except Exception as e:
            self.log(f"监控进程出错: {e}")

    def start_all(self):
        """启动所有窗口的工作进程"""
        count = 0
        for hwnd, proc_info in self.window_processes.items():
            if not proc_info.get('process') or proc_info['process'].poll() is not None:
                self.start_worker(hwnd)
                count += 1
                time.sleep(0.3)
        
        self.log(f"🚀 启动 {count} 个工作进程")

    def stop_all(self):
        """停止所有工作进程"""
        count = 0
        for hwnd, proc_info in self.window_processes.items():
            if proc_info.get('process') and proc_info['process'].poll() is None:
                self.stop_worker(hwnd)
                count += 1
        
        self.log(f"⏹ 停止 {count} 个工作进程")

    def auto_refresh(self):
        """自动刷新"""
        if not self.running:
            return
        self.refresh_windows()
        self.root.after(5000, self.auto_refresh)


def main():
    root = tk.Tk()
    app = WindowManager(root)
    
    def on_closing():
        app.running = False
        app.stop_all()
        # 关闭 Job Object，强制结束所有仍挂载的子进程
        if app.job_handle:
            try:
                win32api.CloseHandle(app.job_handle)
                app.job_handle = None
            except Exception:
                pass
        root.destroy()
    
    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()


if __name__ == "__main__":
    main()