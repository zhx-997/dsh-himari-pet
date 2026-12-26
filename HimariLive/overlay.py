import sys
import threading
import time

SIDE = 384
SCALES = (50, 75, 100, 125, 150)
SIDES = {SIDE * scale // 100 for scale in SCALES}


def fit_position(x, y, side, area):
    left, top, right, bottom = area
    return (max(left, min(x, right-side)), max(top, min(y, bottom-side)))


def resize_position(position, old_side, side, area):
    if position is None:
        return fit_position(area[2]-side, area[3]-side, side, area)
    # 缩放时保留角色底边中心。拖到屏幕边缘时仍让窗口留在工作区内。
    x, y = position
    return fit_position(x+(old_side-side)//2, y+old_side-side, side, area)


class Overlay:
    def __init__(self):
        self.enabled = sys.platform == 'win32'
        self.failed = False
        self.lock = threading.Lock()
        self.frame = b''
        self.side = SIDE
        self.skin = 'chibi'
        self.session = ''
        self.dismissed = ''
        self.command = None
        self.corner = False
        self.app_action = None
        self.title = 'Himari Live'
        self.hwnd = None
        self.stamp = 0
        self.thread = None
        self.wake = threading.Event()
        self.exit = threading.Event()

    def submit(self, frame, side, skin, session, corner=False):
        if side not in SIDES or (frame and len(frame) != side*side*4):
            raise ValueError("Invalid overlay size")
        with self.lock:
            if session == self.dismissed:
                return 'close'
            if not frame and session != self.session:
                return None
            if session != self.session:
                self.command = None
            self.session, self.side, self.skin = session, side, skin
            self.corner |= corner
            self.frame, self.stamp = frame, time.monotonic()
            command, self.command = self.command, None
            if frame and self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
        self.wake.set()
        return command

    def dismiss(self):
        with self.lock:
            self.dismissed = self.session
            self.frame = b''
        self.wake.set()

    def close(self):
        self.exit.set()
        self.wake.set()
        if self.thread:
            if self.hwnd:
                import ctypes as c
                c.windll.user32.PostMessageW(c.c_void_p(self.hwnd),0x1F,0,0)
            self.thread.join(1)

    def _run(self):
        try:
            self._windows()
        except Exception:
            self.failed = True
            self.enabled = False
            raise

    def _windows(self):
        import ctypes as c
        from ctypes import wintypes as w
        u = c.WinDLL('user32', use_last_error=True)
        g = c.WinDLL('gdi32', use_last_error=True)
        P,I,D,H,B = c.c_void_p,c.c_int,w.DWORD,w.HANDLE,w.BOOL
        def proc(lib, name, out, *args):
            fn = getattr(lib,name)
            fn.restype, fn.argtypes = out, list(args)
            return fn
        def checked(result):
            if not result:
                raise c.WinError(c.get_last_error())
            return result
        checked(proc(u,'SetThreadDpiAwarenessContext',H,H)(H(-4)))
        create = proc(u,'CreateWindowExW',H,D,w.LPCWSTR,w.LPCWSTR,D,I,I,I,I,H,H,H,P)
        show = proc(u,'ShowWindow',B,H,I)
        destroy = proc(u,'DestroyWindow',B,H)
        update = proc(u,'UpdateLayeredWindow',B,H,H,P,P,H,P,D,P,D)
        work = proc(u,'SystemParametersInfoW',B,w.UINT,w.UINT,P,w.UINT)
        peek = proc(u,'PeekMessageW',B,P,H,w.UINT,w.UINT,w.UINT)
        dispatch = proc(u,'DispatchMessageW',c.c_ssize_t,P)
        to_screen = proc(u,'ClientToScreen',B,H,P)
        capture = proc(u,'SetCapture',H,H)
        release = proc(u,'ReleaseCapture',B)
        foreground = proc(u,'SetForegroundWindow',B,H)
        move = proc(u,'SetWindowPos',B,H,H,I,I,I,I,w.UINT)
        monitor_at = proc(u,'MonitorFromPoint',H,w.POINT,D)
        monitor_info = proc(u,'GetMonitorInfoW',B,H,P)
        popup = proc(u,'CreatePopupMenu',H)
        append = proc(u,'AppendMenuW',B,H,w.UINT,c.c_size_t,w.LPCWSTR)
        track = proc(u,'TrackPopupMenuEx',w.UINT,H,w.UINT,I,I,H,P)
        destroy_menu = proc(u,'DestroyMenu',B,H)
        makedc = proc(g,'CreateCompatibleDC',H,H)
        freedc = proc(g,'DeleteDC',B,H)
        dib = proc(g,'CreateDIBSection',H,H,P,w.UINT,c.POINTER(P),H,D)
        select = proc(g,'SelectObject',H,H,H)
        free = proc(g,'DeleteObject',B,H)
        class Header(c.Structure):
            _fields_ = [('size',D),('width',w.LONG),('height',w.LONG),
                        ('planes',w.WORD),('depth',w.WORD),('compression',D),('bytes',D),
                        ('x',w.LONG),('y',w.LONG),('colors',D),('important',D)]
        class Monitor(c.Structure):
            _fields_ = [('size',D),('rect',w.RECT),('work',w.RECT),('flags',D)]

        def work_area(point=None):
            if point is None:
                rect = w.RECT()
                checked(work(48,0,c.byref(rect),0))
            else:
                info = Monitor(c.sizeof(Monitor))
                checked(monitor_info(monitor_at(w.POINT(*point),2),c.byref(info)))
                rect = info.work
            return rect.left, rect.top, rect.right, rect.bottom

        def context_menu(point):
            menu = checked(popup())
            try:
                if self.app_action:
                    checked(append(menu,0,1,'打开主窗口'))
                    checked(append(menu,0x800,0,None))
                sizes = checked(popup())
                checked(append(menu,0x10,sizes,'调整大小'))
                for scale in SCALES:
                    checked(append(sizes,8 if SIDE*scale//100 == side else 0,scale,f'{scale}%'))
                models = checked(popup())
                checked(append(menu,0x10,models,'切换模型'))
                for key, name, code in [('chibi','小日鞠',2),('portrait','大日鞠',3)]:
                    checked(append(models,8 if self.skin == key else 0,code,name))
                checked(append(menu,0,4,'回到右下角'))
                checked(append(menu,0x800,0,None))
                checked(append(menu,0,5,'关闭面捕和悬浮窗'))
                if self.app_action:
                    checked(append(menu,0,6,'退出应用'))
                foreground(hwnd)
                return track(menu,0x102,point.x,point.y,hwnd,None)
            finally:
                destroy_menu(menu)

        # WS_EX_LAYERED 让完全透明的像素穿透。SS_NOTIFY 让角色部分接收鼠标。
        style = 0x00000008|0x00000080|0x00080000
        hwnd = dc = bitmap = before = None
        try:
            hwnd = checked(create(style, 'STATIC', self.title,0x80000100,0,0,SIDE,SIDE,
                                  None,None,None,None))
            self.hwnd = hwnd
            dc = checked(makedc(None))
            bits=P()
            side = 0
            position = drag = None
            docked = True
            src = w.POINT(0,0)
            blend = (c.c_ubyte*4)(0,0,255,1)
            msg = w.MSG()
            visible = False
            seen = -1
            while not self.exit.is_set():
                self.wake.wait(.008 if visible else .1)
                self.wake.clear()
                while peek(c.byref(msg),None,0,0,1):
                    if msg.message == 0x12:
                        return
                    if msg.hWnd == hwnd and visible and msg.message in (0x200,0x201,0x202,0x205):
                        x = c.c_short(msg.lParam & 0xffff).value
                        y = c.c_short((msg.lParam >> 16) & 0xffff).value
                        point = w.POINT(x,y)
                        checked(to_screen(hwnd,c.byref(point)))
                        if msg.message == 0x201:  # WM_LBUTTONDOWN
                            drag = x,y
                            capture(hwnd)
                            continue
                        if msg.message == 0x200 and drag is not None:
                            if msg.wParam & 1:
                                docked = False
                                position = fit_position(point.x-drag[0], point.y-drag[1], side,
                                                        work_area((point.x,point.y)))
                                checked(move(hwnd,None,*position,0,0,0x15))
                                continue
                            drag = None
                            release()
                        if msg.message == 0x202:
                            drag = None
                            release()
                            continue
                        if msg.message == 0x205:  # WM_RBUTTONUP
                            selection = context_menu(point)
                            if selection in (1,6):
                                self.app_action('panel' if selection == 1 else 'quit')
                            elif selection == 5:
                                self.dismiss()
                                if self.app_action:
                                    self.app_action('close')
                            elif selection == 4:
                                docked = True
                                seen = -1
                            elif selection:
                                with self.lock:
                                    self.command = {2:'chibi',3:'portrait'}.get(selection,selection)
                            continue
                    dispatch(c.byref(msg))
                with self.lock:
                    stamp, frame = self.stamp, self.frame
                    new_side = self.side
                    if self.corner:
                        docked = True
                        self.corner = False
                if not frame or time.monotonic()-stamp>2.0:
                    if visible:
                        show(hwnd,0)
                        visible=False
                        if drag is not None:
                            release()
                            drag = None
                    continue
                if seen == stamp:
                    continue
                seen = stamp
                if docked:
                    position = None
                center = None if position is None else (position[0]+side//2,position[1]+side//2)
                position = resize_position(position,side,new_side,work_area(center))
                if new_side != side:
                    side = new_side
                    size = w.SIZE(side,side)
                    info = Header(c.sizeof(Header),side,-side,1,32)
                    replacement = checked(dib(dc,c.byref(info),0,c.byref(bits),None,0))
                    previous = checked(select(dc,replacement))
                    if bitmap:
                        checked(free(bitmap))
                    else:
                        before = previous
                    bitmap = replacement
                dest = w.POINT(*position)
                c.memmove(bits,frame, len(frame))
                checked(update(hwnd,None,c.byref(dest),c.byref(size),dc,c.byref(src),0,c.byref(blend),2))
                if not visible:
                    show(hwnd,4)
                    visible=True
        finally:
            self.hwnd = None
            if before and dc:
                select(dc,before)
            if bitmap:
                free(bitmap)
            if dc:
                freedc(dc)
            if hwnd:
                destroy(hwnd)
