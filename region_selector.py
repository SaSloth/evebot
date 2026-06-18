"""
区域框选坐标工具
独立于 main / worker 运行
用法：
    python region_selector.py
    打开一张图片（建议是对应 Chrome 窗口的截图），框选目标区域，
    即可获得一组相对于图片左上角的坐标 (x1, y1, x2, y2)。

坐标转换说明：
- 若你打开的是 worker 保存的单窗口截图，则获得的坐标就是相对于该窗口的坐标，
  可直接传给 worker：
      region = worker.get_region(x1, y1, x2, y2)
- 若你打开的是全屏截图，则获得的坐标就是屏幕绝对坐标，可用于 pyautogui.click。
- 在 worker 里点击时，若坐标是相对于窗口的，需要加上窗口当前位置：
      pyautogui.click(worker.window.left + x1, worker.window.top + y1)
"""

import os
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional, Tuple
from PIL import Image, ImageTk


class RegionSelector:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("区域框选坐标工具")
        self.root.geometry("1200x850")

        # 原始图片
        self.original_image: Optional[Image.Image] = None
        self.display_image: Optional[ImageTk.PhotoImage] = None
        self.scale: float = 1.0  # 显示缩放比例

        # 框选状态
        self.start_x: Optional[int] = None
        self.start_y: Optional[int] = None
        self.rect_id: Optional[int] = None
        self.selected_coords: Optional[Tuple[int, int, int, int]] = None

        self._init_ui()

    def _init_ui(self):
        # 顶部工具栏
        toolbar = ttk.Frame(self.root)
        toolbar.pack(fill=tk.X, padx=10, pady=5)

        ttk.Button(toolbar, text="打开图片", command=self._open_image).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="复制坐标", command=self._copy_coords).pack(side=tk.LEFT, padx=5)
        ttk.Button(toolbar, text="保存选中区域", command=self._save_region).pack(side=tk.LEFT, padx=5)

        # 坐标显示
        self.coord_label = ttk.Label(toolbar, text="未选择区域", foreground="gray")
        self.coord_label.pack(side=tk.LEFT, padx=20)

        # 图片画布
        canvas_frame = ttk.Frame(self.root)
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.canvas = tk.Canvas(canvas_frame, cursor="cross", bg="#333333")
        self.canvas.pack(fill=tk.BOTH, expand=True)

        # 提示文字
        hint = (
            "提示：打开图片后，按住鼠标左键拖动框选区域。"
            "坐标格式为 (x1, y1, x2, y2)，均相对于原始图片左上角。"
        )
        ttk.Label(self.root, text=hint, foreground="gray").pack(side=tk.BOTTOM, pady=5)

        # 绑定鼠标事件
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)

    def _open_image(self):
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp"), ("所有文件", "*.*")]
        )
        if not path:
            return

        try:
            self.original_image = Image.open(path)
        except Exception as e:
            messagebox.showerror("错误", f"无法打开图片: {e}")
            return

        self._fit_image_to_canvas()
        self._draw_image()
        self.coord_label.config(text="已加载图片，请框选区域", foreground="blue")

    def _fit_image_to_canvas(self):
        """将图片按比例缩放到适合画布的大小"""
        if self.original_image is None:
            return

        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()

        # 画布还没渲染时给默认尺寸
        if canvas_w < 10 or canvas_h < 10:
            canvas_w, canvas_h = 1100, 700

        img_w, img_h = self.original_image.size
        scale_w = canvas_w / img_w
        scale_h = canvas_h / img_h
        self.scale = min(scale_w, scale_h, 1.0)  # 不放大，只缩小

        new_w = int(img_w * self.scale)
        new_h = int(img_h * self.scale)
        resized = self.original_image.resize((new_w, new_h), Image.Resampling.LANCZOS)
        self.display_image = ImageTk.PhotoImage(resized)

    def _draw_image(self):
        self.canvas.delete("all")
        if self.display_image is None:
            return
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.display_image)
        self.rect_id = None
        self.selected_coords = None

    def _on_mouse_down(self, event: tk.Event):
        if self.display_image is None:
            return
        self.start_x = event.x
        self.start_y = event.y
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="red", width=2
        )

    def _on_mouse_drag(self, event: tk.Event):
        if self.display_image is None or self.start_x is None:
            return
        self.canvas.coords(self.rect_id, self.start_x, self.start_y, event.x, event.y)
        self._update_coord_label(event.x, event.y)

    def _on_mouse_up(self, event: tk.Event):
        if self.display_image is None or self.start_x is None:
            return

        # 计算原始图片坐标
        x1 = min(self.start_x, event.x)
        y1 = min(self.start_y, event.y)
        x2 = max(self.start_x, event.x)
        y2 = max(self.start_y, event.y)

        # 防止误触产生 0 像素区域
        if abs(x2 - x1) < 2 or abs(y2 - y1) < 2:
            self.coord_label.config(text="选择区域过小，请重新框选", foreground="red")
            self.canvas.delete(self.rect_id)
            self.rect_id = None
            self.selected_coords = None
            self.start_x = None
            self.start_y = None
            return

        # 转换为原始图片坐标
        ox1 = int(x1 / self.scale)
        oy1 = int(y1 / self.scale)
        ox2 = int(x2 / self.scale)
        oy2 = int(y2 / self.scale)

        self.selected_coords = (ox1, oy1, ox2, oy2)
        self.coord_label.config(
            text=f"已选区域: ({ox1}, {oy1}, {ox2}, {oy2})  宽={ox2 - ox1} 高={oy2 - oy1}",
            foreground="green"
        )
        self.start_x = None
        self.start_y = None

    def _update_coord_label(self, cur_x: int, cur_y: int):
        if self.start_x is None:
            return
        x1 = int(min(self.start_x, cur_x) / self.scale)
        y1 = int(min(self.start_y, cur_y) / self.scale)
        x2 = int(max(self.start_x, cur_x) / self.scale)
        y2 = int(max(self.start_y, cur_y) / self.scale)
        self.coord_label.config(
            text=f"当前选择: ({x1}, {y1}, {x2}, {y2})  宽={x2 - x1} 高={y2 - y1}",
            foreground="orange"
        )

    def _copy_coords(self):
        if self.selected_coords is None:
            messagebox.showinfo("提示", "还没有选择区域")
            return
        x1, y1, x2, y2 = self.selected_coords
        text = f"{x1}, {y1}, {x2}, {y2}"
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.coord_label.config(text=f"已复制: {text}", foreground="green")

    def _save_region(self):
        if self.selected_coords is None or self.original_image is None:
            messagebox.showinfo("提示", "还没有选择区域")
            return

        path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("所有文件", "*.*")]
        )
        if not path:
            return

        try:
            region = self.original_image.crop(self.selected_coords)
            region.save(path)
            self.coord_label.config(text=f"已保存区域: {path}", foreground="green")
        except Exception as e:
            messagebox.showerror("错误", f"保存失败: {e}")


def main():
    root = tk.Tk()
    app = RegionSelector(root)
    root.mainloop()


if __name__ == "__main__":
    main()
