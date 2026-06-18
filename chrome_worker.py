"""
Chrome 窗口工作进程 - 简化版
使用 pyautogui 截图（窗口需要可见）
每秒截图一次并保存
"""

import sys
import time
import threading
import pygetwindow as gw
import pyautogui
from datetime import datetime
import traceback
import os
from typing import Optional, Tuple
from PIL import Image

# 设置编码
os.environ['PYTHONIOENCODING'] = 'utf-8'

# 截图后自动执行 OCR 的区域（left, top, right, bottom）
OCR_REGION = (159, 48, 831, 80)

# OCR 识别到该文字后，点击下方区域中心
CLICK_TARGET_TEXT = "cn.bing.com"
CLICK_REGION = (287, 7, 315, 33)  # (left, top, right, bottom)


class ChromeWorker:
    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.window = None
        self.running = True
        self.screenshot_count = 0
        self.error_count = 0

        # 最近一次截图（PIL Image），线程安全访问
        self._lock = threading.Lock()
        self.latest_screenshot: Optional[Image.Image] = None
        
        # 创建截图保存目录
        self.screenshot_dir = f"screenshots_{hwnd}"
        os.makedirs(self.screenshot_dir, exist_ok=True)
        print(f"[INFO] 截图保存目录: {self.screenshot_dir}")
        
        # 查找窗口
        self._find_window()
    
    def _find_window(self):
        """根据句柄查找窗口"""
        try:
            # 通过 pygetwindow 查找窗口
            windows = gw.getWindowsWithTitle("Chrome")
            for win in windows:
                if win._hWnd == self.hwnd:
                    self.window = win
                    print(f"[OK] 找到窗口: {win.title[:50]}...")
                    print(f"[INFO] 窗口句柄: {self.hwnd}")
                    print(f"[INFO] 窗口位置: ({win.left}, {win.top})")
                    print(f"[INFO] 窗口大小: {win.width}x{win.height}")
                    return
            
            print(f"[ERROR] 未找到句柄 {self.hwnd} 对应的窗口")
            self.running = False
            
        except Exception as e:
            print(f"查找窗口失败: {e}")
            self.running = False
    
    def run(self):
        """主循环"""
        if not self.window:
            print("窗口未初始化，退出")
            return
        
        print(f"[START] 工作进程启动，开始每秒截图...")
        print(f"[INFO] 使用 PyAutoGUI 截图（窗口必须可见）")
        print(f"[INFO] 按 Ctrl+C 停止")
        
        start_time = time.time()
        last_log_time = start_time
        
        while self.running:
            try:
                # 检查窗口是否还存在
                if not self._check_window_exists():
                    print("[WARN] 窗口已关闭，退出")
                    break
                
                # 执行截图
                self._take_screenshot()
                
                # 每10秒打印一次状态
                current_time = time.time()
                if current_time - last_log_time >= 10:
                    elapsed = current_time - start_time
                    print(f"[STATUS] 运行 {elapsed:.0f}秒, 已截图 {self.screenshot_count} 张, "
                          f"失败 {self.error_count} 次")
                    last_log_time = current_time
                
                time.sleep(1)
                
            except KeyboardInterrupt:
                print("\n[STOP] 收到中断信号，退出")
                break
            except Exception as e:
                print(f"[ERROR] 运行错误: {e}")
                traceback.print_exc()
                time.sleep(1)
        
        print(f"[DONE] 工作进程已退出，共截图 {self.screenshot_count} 张")
    
    def _check_window_exists(self) -> bool:
        """检查窗口是否还存在"""
        try:
            windows = gw.getWindowsWithTitle("Chrome")
            for win in windows:
                if win._hWnd == self.hwnd:
                    # 更新窗口信息（位置可能变化）
                    self.window = win
                    return True
            return False
        except:
            return False
    
    def _take_screenshot(self):
        """截图并保存"""
        try:
            # 确保窗口有效
            if not self.window:
                print("[ERROR] 窗口对象无效")
                self.error_count += 1
                return
            
            # 获取窗口位置和大小
            left = self.window.left
            top = self.window.top
            width = self.window.width
            height = self.window.height
            
            # 检查窗口尺寸是否有效
            if width <= 0 or height <= 0:
                print(f"[WARN] 窗口尺寸异常: {width}x{height}")
                self.error_count += 1
                return
            
            # 使用 pyautogui 截图
            screenshot = pyautogui.screenshot(
                region=(
                    left,
                    top,
                    width,
                    height
                )
            )
            
            if screenshot is None:
                print("[ERROR] 截图失败，返回 None")
                self.error_count += 1
                return
            
            # 保存截图
            self.screenshot_count += 1
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            filename = f"screenshot_{timestamp}_{self.screenshot_count:05d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            screenshot.save(filepath)

            # 保存最近一次截图到内存，便于随时做区域识别
            with self._lock:
                self.latest_screenshot = screenshot

            # 对指定区域做 OCR 并打印结果
            self._ocr_and_log(OCR_REGION)
            
            # 每100张打印一次
            if self.screenshot_count % 100 == 0:
                print(f"[SCREENSHOT] 已保存第 {self.screenshot_count} 张截图")
            
        except Exception as e:
            print(f"[ERROR] 截图失败: {e}")
            self.error_count += 1

    def get_latest_screenshot(self) -> Optional[Image.Image]:
        """获取最近一次完整截图的副本"""
        with self._lock:
            if self.latest_screenshot is None:
                return None
            return self.latest_screenshot.copy()

    def get_region(self, left: int, top: int, right: int, bottom: int) -> Optional[Image.Image]:
        """获取最近一次截图中指定区域的图片（左、上、右、下）"""
        img = self.get_latest_screenshot()
        if img is None:
            return None
        try:
            return img.crop((left, top, right, bottom))
        except Exception as e:
            print(f"[ERROR] 裁剪区域失败: {e}")
            return None

    def get_region_array(self, left: int, top: int, right: int, bottom: int):
        """获取指定区域的 numpy 数组（RGB），便于 OpenCV 处理"""
        region = self.get_region(left, top, right, bottom)
        if region is None:
            return None
        try:
            import numpy as np
            return np.array(region)
        except ImportError:
            print("[ERROR] 使用 get_region_array 需要安装 numpy: pip install numpy")
            return None

    def _ocr_and_log(self, bbox: Tuple[int, int, int, int]):
        """对指定区域进行 OCR 识别并打印结果"""
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError:
            print("[OCR] 缺少依赖 rapidocr_onnxruntime，请安装：pip install rapidocr-onnxruntime")
            return

        try:
            img = self.get_latest_screenshot()
            if img is None:
                print("[OCR] 没有可用截图，跳过识别")
                return

            w, h = img.size
            x1, y1, x2, y2 = bbox
            if x1 < 0 or y1 < 0 or x2 > w or y2 > h:
                print(f"[OCR] 区域 {bbox} 超出截图范围 ({w}x{h})，请调整 OCR_REGION")
                return

            region = img.crop(bbox)
            print(f"[OCR] 开始识别区域 {bbox}，区域图片尺寸 {region.size}")

            if not hasattr(self, '_ocr_engine'):
                print("[OCR] 正在初始化 OCR 引擎（首次较慢）...")
                self._ocr_engine = RapidOCR()

            import numpy as np
            arr = np.array(region)
            result, elapse = self._ocr_engine(arr)

            if not result:
                print(f"[OCR] 区域 {bbox} 未识别到文字")
                return

            texts = [line[1] for line in result if line[1].strip()]
            text = " | ".join(texts)
            print(f"[OCR] 区域 {bbox} 识别结果: {text} (耗时 {elapse})")

            # 命中目标文字则点击指定区域中心
            if CLICK_TARGET_TEXT and CLICK_TARGET_TEXT in text.lower().replace(" ", ""):
                self._click_region_center(CLICK_REGION)
        except Exception as e:
            print(f"[OCR] 识别失败: {e}")
            traceback.print_exc()

    def _click_region_center(self, bbox: Tuple[int, int, int, int]):
        """点击窗口内指定区域的中心位置（坐标相对于窗口）"""
        if not self.window:
            print("[CLICK] 窗口对象无效，无法点击")
            return
        try:
            x1, y1, x2, y2 = bbox
            cx = (x1 + x2) // 2
            cy = (y1 + y2) // 2
            screen_x = self.window.left + cx
            screen_y = self.window.top + cy
            print(f"[CLICK] 识别到 '{CLICK_TARGET_TEXT}'，点击区域 {bbox} 中心: ({screen_x}, {screen_y})")
            pyautogui.click(screen_x, screen_y)
        except Exception as e:
            print(f"[CLICK] 点击失败: {e}")


def main():
    """主函数"""
    if len(sys.argv) < 2:
        print("用法: python chrome_worker.py <窗口句柄>")
        print("示例: python chrome_worker.py 123456")
        sys.exit(1)
    
    try:
        hwnd = int(sys.argv[1])
    except ValueError:
        print(f"错误: 窗口句柄必须是整数，收到: {sys.argv[1]}")
        sys.exit(1)
    
    # 创建工作进程
    worker = ChromeWorker(hwnd)
    
    try:
        worker.run()
    except KeyboardInterrupt:
        print("工作进程被用户中断")
    except Exception as e:
        print(f"工作进程异常: {e}")
        traceback.print_exc()


if __name__ == "__main__":
    main()