"""CPU-only Windows viewer for a movable Gazebo camera in the Haining world."""

import io
import json
import math
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageTk

locations = {
    "全校": ((-110, -105, 0), 1980, -90, 50),
    "南部教学区": ((-215, -455, 12), 360, -108, 31),
    "钟楼广场": ((0, 0, 22), 105, -118, 13),
    "商业街与食堂": ((0, 0, 26), 91, -27, 8),
    "图书馆": ((-35, 38, 9), 114, -150, 11),
    "求真湖": ((-185, -27, 0), 280, -105, 26),
    "东部书院": ((202, -101, 7), 315, 16, 32),
    "北部运动场": ((38, 289, 2), 345, 72, 35),
    "西侧校园": ((-445, 240, 9), 432, 145, 32),
}


class Viewer:
    def __init__(self, win):
        self.win = win
        win.title("浙大海宁 · Gazebo 相机")
        win.configure(bg="#172430")
        self.mode = tk.StringVar(value="高斯相机")
        self.location = tk.StringVar(value="全校")
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill="x")
        for var, choices in (
            (self.location, list(locations)),
            (self.mode, ["高斯相机", "Gazebo 原生相机"]),
        ):
            box = ttk.Combobox(bar, state="readonly", textvariable=var, values=choices, width=16)
            box.pack(side="left", padx=3)
            box.bind(
                "<<ComboboxSelected>>",
                lambda e, v=var: self.goto() if v is self.location else self.request(),
            )
        ttk.Label(bar, text="拖动旋转 · 滚轮缩放 · 方向键平移").pack(side="left", padx=12)
        self.status = tk.StringVar(value="正在通过 CPU 启动 Gazebo…")
        ttk.Label(bar, textvariable=self.status).pack(side="right", padx=4)
        self.canvas = tk.Canvas(win, width=960, height=540, bg="#172430", highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self.grab)
        self.canvas.bind("<B1-Motion>", self.orbit)
        self.canvas.bind("<MouseWheel>", self.zoom)
        for key, direction in [
            ("Left", (-1, 0)),
            ("Right", (1, 0)),
            ("Up", (0, 1)),
            ("Down", (0, -1)),
        ]:
            win.bind("<" + key + ">", lambda e, d=direction: self.pan(d))
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.pending = None
        self.lock = threading.Condition()
        self.done = False
        self.responses = queue.Queue()
        self.worker = threading.Thread(target=self.run, daemon=False)
        self.worker.start()
        self.goto()
        win.after(30, self.show)

    def goto(self):
        self.target, self.radius, self.yaw, self.pitch = locations[self.location.get()]
        self.target = list(self.target)
        self.request()

    def grab(self, e):
        self.canvas.focus_set()
        self.previous = (e.x, e.y)

    def orbit(self, e):
        x, y = self.previous
        self.yaw += (x - e.x) * 0.35
        self.pitch = max(-10, min(87, self.pitch + (e.y - y) * 0.3))
        self.previous = (e.x, e.y)
        self.request()

    def zoom(self, e):
        self.radius = max(3, min(2700, self.radius * math.pow(0.86, e.delta / 120)))
        self.request()

    def pan(self, d):
        a = math.radians(self.yaw)
        step = self.radius * 0.065
        self.target[0] += step * (-math.sin(a) * d[0] - math.cos(a) * d[1])
        self.target[1] += step * (math.cos(a) * d[0] - math.sin(a) * d[1])
        self.request()

    def request(self):
        a, b = map(math.radians, (self.yaw, self.pitch))
        vector = (math.cos(b) * math.cos(a), math.cos(b) * math.sin(a), math.sin(b))
        eye = [t + self.radius * v for t, v in zip(self.target, vector, strict=True)]
        eye[2] = max(1, eye[2])
        with self.lock:
            self.pending = {
                "view": eye + self.target,
                "mode": "gaussian" if self.mode.get() == "高斯相机" else "mesh",
            }
            self.lock.notify()

    def run(self):
        script = Path(__file__).resolve().with_name("record_campus.py")
        wslpath = "/mnt/" + script.drive[0].lower() + script.as_posix()[2:]
        cmd = [
            "wsl.exe",
            "-d",
            "DroneDreamRuntime",
            "--",
            "python3",
            "-u",
            wslpath,
            "--interactive",
        ]
        proc = None
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            while True:
                with self.lock:
                    self.lock.wait_for(lambda: self.pending or self.done)
                    if self.done:
                        break
                    req, self.pending = self.pending, None
                proc.stdin.write(json.dumps(req).encode() + b"\n")
                proc.stdin.flush()
                while True:
                    head = proc.stdout.readline()
                    if not head:
                        raise RuntimeError("Gazebo 相机已退出")
                    if head.startswith(b"FRAME "):
                        break
                n = int(head.split()[1])
                data = proc.stdout.read(n)
                if len(data) != n:
                    raise RuntimeError("相机帧传输中断")
                self.responses.put(Image.open(io.BytesIO(data)).copy())
        except (OSError, ValueError, RuntimeError) as exc:
            self.responses.put(str(exc))
        finally:
            if proc:
                proc.stdin.close()
                proc.wait()

    def show(self):
        while not self.responses.empty():
            obj = self.responses.get()
            if isinstance(obj, str):
                self.status.set(obj)
            else:
                self.photo = ImageTk.PhotoImage(obj)
                self.canvas.delete("all")
                self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
                self.status.set("CPU · 960 × 540")
        self.win.after(30, self.show)

    def close(self):
        with self.lock:
            self.done = True
            self.lock.notify_all()
        self.win.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Viewer(window)
    window.mainloop()
