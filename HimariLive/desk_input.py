import ctypes as c
from ctypes import wintypes as w
import math
import threading
import time


WM_INPUT = 0x00FF
WM_STOP = 0x8001
RID_HEADER = 0x10000005
RIDEV_INPUTSINK, RIDEV_REMOVE = 0x100, 1
MOUSE, KEYBOARD = 0, 1


class Device(c.Structure):
    _fields_ = [('page', w.USHORT), ('usage', w.USHORT), ('flags', w.DWORD), ('window', w.HWND)]


class Header(c.Structure):
    _fields_ = [('kind', w.DWORD), ('size', w.DWORD), ('device', w.HANDLE), ('param', w.WPARAM)]


class HandActivity:
    """同一份持握状态供主窗口、悬浮窗和透明输出使用。"""
    def __init__(self):
        self.on_mouse = False
        self.beat = 0
        self.last_tap = self.last_event = -1.0

    def event(self, kind, now):
        if kind not in (MOUSE, KEYBOARD):
            return
        # 节奏限制只作用于敲击动画，每个事件都立即决定手的位置。
        if kind == KEYBOARD and (self.on_mouse or now - self.last_tap >= .104):
            self.beat = (self.beat + 1) % 256
            self.last_tap = now
        self.on_mouse = kind == MOUSE
        self.last_event = now

    def state(self, now):
        pulse = (2 if self.on_mouse else 1) if now - self.last_event < .09 else 0
        return self.beat, pulse, self.on_mouse


class DeskInput:
    def __init__(self):
        u = self.user = c.WinDLL('user32', use_last_error=True)
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                     c.c_int, c.c_int, c.c_int, c.c_int,
                                     w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]
        u.RegisterRawInputDevices.argtypes = [c.POINTER(Device), w.UINT, w.UINT]
        u.GetRawInputData.argtypes = [w.HANDLE, w.UINT, c.POINTER(Header), c.POINTER(w.UINT), w.UINT]
        u.GetMessageW.argtypes = [c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
        u.DispatchMessageW.argtypes = [c.POINTER(w.MSG)]
        u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.DestroyWindow.argtypes = [w.HWND]
        u.GetCursorPos.argtypes = [c.POINTER(w.POINT)]
        u.GetAsyncKeyState.argtypes = [c.c_int]
        u.GetAsyncKeyState.restype = c.c_short
        self.previous = None
        self.x = self.y = 0.0
        self.hand = HandActivity()
        self.lock = threading.Lock()
        self.thread = None
        self.error = None

    def _register(self, flags, hwnd):
        devices = (Device * 2)(Device(1, 2, flags, hwnd), Device(1, 6, flags, hwnd))
        if not self.user.RegisterRawInputDevices(devices, len(devices), c.sizeof(Device)):
            raise c.WinError(c.get_last_error())

    def _listen(self, ready):
        # 仅在联动时接收设备事件。只请求头部，不取键码、文字或输入数据包正文。
        u = self.user
        try:
            self.hwnd = u.CreateWindowExW(0, 'STATIC', '', 0, 0, 0, 0, 0, -3, None, None, None)
            if not self.hwnd:
                raise c.WinError(c.get_last_error())
            try:
                self._register(RIDEV_INPUTSINK, self.hwnd)
                ready.set()
                try:
                    msg, header = w.MSG(), Header()
                    size = w.UINT(c.sizeof(Header))
                    while True:
                        result = u.GetMessageW(c.byref(msg), None, 0, 0)
                        if result == -1:
                            raise c.WinError(c.get_last_error())
                        if not result or msg.message == WM_STOP:
                            return
                        if msg.message == WM_INPUT:
                            if u.GetRawInputData(msg.lParam, RID_HEADER, c.byref(header),
                                                 c.byref(size), c.sizeof(Header)) != c.sizeof(Header):
                                raise c.WinError(c.get_last_error())
                            with self.lock:
                                self.hand.event(header.kind, time.monotonic())
                        u.DispatchMessageW(c.byref(msg))
                finally:
                    self._register(RIDEV_REMOVE, None)
            finally:
                u.DestroyWindow(self.hwnd)
        except Exception as error:
            # HTTP 调用线程负责报告启动或采样错误。
            self.error = error
            ready.set()

    def stop(self):
        if self.thread is not None:
            if self.thread.is_alive() and not self.user.PostMessageW(self.hwnd, WM_STOP, 0, 0):
                raise c.WinError(c.get_last_error())
            self.thread.join()
            self.thread = self.previous = None
        if self.error:
            raise self.error

    def sample(self):
        if self.thread is None:
            ready = threading.Event()
            self.thread = threading.Thread(target=self._listen, args=(ready,), daemon=True)
            self.thread.start()
            ready.wait()
        if self.error:
            raise self.error
        with self.lock:
            now = time.monotonic()
            beat, pulse, on_mouse = self.hand.state(now)
        position = w.POINT()
        if not self.user.GetCursorPos(c.byref(position)):
            raise c.WinError(c.get_last_error())
        button = int(on_mouse and bool((self.user.GetAsyncKeyState(1) | self.user.GetAsyncKeyState(2)) & 0x8000))
        if self.previous is not None and on_mouse:
            px, py, last = self.previous
            dx, dy = position.x-px, position.y-py
            if dx or dy:
                # 暂停时保留落点，恢复移动时只按一帧的位移衔接。
                decay = math.exp(-3.1 * min(now-last, .065))
                self.x = max(-1., min(1., decay*self.x + dx/320))
                self.y = max(-1., min(1., decay*self.y + dy/260))
        self.previous = (position.x, position.y, now)
        return [round(self.x, 3), round(self.y, 3), beat, pulse, button, on_mouse]
