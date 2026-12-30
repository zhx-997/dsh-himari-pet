import base64
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import time

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bapet.config import APP_DISPLAY_NAME, Settings, config_dir
from bapet.renderer import Renderer
from bapet.studio import DesktopController, configure_desktop, live, show_running_window


user = c.WinDLL("user32", use_last_error=True)
user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.IsWindowVisible.argtypes = [w.HWND]
user.WindowFromPoint.argtypes = [w.POINT]
user.WindowFromPoint.restype = w.HWND
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
user.FindWindowExW.restype = w.HWND
user.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user.SendMessageW.restype = c.c_ssize_t
user.GetMenuItemCount.argtypes = [w.HMENU]
user.GetMenuState.argtypes = [w.HMENU, w.UINT, w.UINT]
user.GetMenuItemID.argtypes = [w.HMENU, c.c_int]


def until(condition, timeout=12):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= end:
            raise TimeoutError(f"等待条件超时，测试行 {condition.__code__.co_firstlineno}")
        QApplication.processEvents()
        time.sleep(.01)


def rect(hwnd):
    bounds = w.RECT()
    if not user.GetWindowRect(hwnd, c.byref(bounds)):
        raise c.WinError(c.get_last_error())
    return bounds.left, bounds.top, bounds.right, bounds.bottom


def post(hwnd, msg, key, x=0, y=0):
    if not user.PostMessageW(hwnd, msg, key, (x & 65535) | ((y & 65535) << 16)):
        raise c.WinError(c.get_last_error())


def menus(hwnd):
    thread = user.GetWindowThreadProcessId(hwnd, None)
    result = []
    menu = None
    while menu := user.FindWindowExW(None, menu, "#32768", None):
        if user.GetWindowThreadProcessId(menu, None) == thread and user.IsWindowVisible(menu):
            result.append(menu)
    return result


def select_menu(hwnd, down, sub=None):
    post(hwnd, 0x204, 2, 120, 120)
    post(hwnd, 0x205, 0, 120, 120)
    until(lambda: len(menus(hwnd)) == 1)
    owner = menus(hwnd)[0]
    handle = user.SendMessageW(owner, 0x1E1, 0, 0)
    assert user.GetMenuItemCount(handle) == 8
    def navigate(window, index):
        menu = user.SendMessageW(window, 0x1E1, 0, 0)
        items = [i for i in range(user.GetMenuItemCount(menu)) if not user.GetMenuState(menu,i,0x400) & 0x800]
        for _ in range(len(items)+2):
            QTest.qWait(65)
            if user.GetMenuState(menu, items[index], 0x400) & 0x80:
                return user.GetMenuItemID(menu, items[index])
            post(window, 0x100, 0x28)
        raise AssertionError("无法选中指定菜单项")
    selected = navigate(owner, down)
    if sub is not None:
        post(owner, 0x100, 0x27)
        until(lambda: len(menus(hwnd)) == 2)
        owner = next(window for window in menus(hwnd) if window != owner)
        selected = navigate(owner, sub)
    assert selected == {(2,1):3, (1,1):75, (3,None):4, (4,None):5, (5,None):6}[down,sub]
    post(owner, 0x100, 0x0D)
    until(lambda: not menus(hwnd))


def exercise(controller):
    panel = controller.panel
    assert panel.view is None
    panel.launch.click()

    def js(script):
        result = []
        panel.page.runJavaScript(script, 0, result.append)
        until(lambda: result)
        return result[0]

    until(lambda: panel.page.title().startswith("日鞠"), 20)
    until(lambda: js("document.getElementById('test')?.disabled === false"), 30)
    assert panel.windowTitle() == APP_DISPLAY_NAME
    assert js("document.getElementById('camera').srcObject === null")
    assert not js("document.getElementById('overlay').checked")
    assert controller.pet is not None and panel.pet_button.isChecked() and live.overlay.thread is None
    print("启动", panel.windowTitle(), js("document.getElementById('message').textContent"))
    assert js("window.isSecureContext && typeof navigator.mediaDevices.getUserMedia==='function'")
    if "HIMARI_TEST_FACE" in os.environ:
        photo = Path(os.environ["HIMARI_TEST_FACE"]).read_bytes()
        url = "data:image/jpeg;base64," + base64.b64encode(photo).decode("ascii")
        js("""
            window.inferenceResult = '';
            (async () => {
                const detector=new Tracking.Detector(), driver=new Motion.Driver();
                try {
                    const photo=new Image();
                    photo.src='%s';
                    await Promise.all([photo.decode(), detector.ready()]);
                    for(let i=0;i<10;i++){
                        const bitmap=await createImageBitmap(photo);
                        const face=await detector.request({bitmap, stamp:performance.now()},[bitmap]);
                        if(!face || !Object.values(face).every(Number.isFinite))throw Error('人脸识别失败');
                        driver.push(face,performance.now()/1000);
                    }
                    if(!driver.neutral)throw Error('校准未完成');
                    window.inferenceResult='ok';
                } finally { detector.close() }
            })().catch(error=>{window.inferenceResult=error.message});
        """ % url)
        until(lambda: js("window.inferenceResult"), 35)
        assert js("window.inferenceResult") == "ok", js("window.inferenceResult")
        print("MediaPipe 离线识别和正脸校准成功")
    js("document.querySelector('[data-skin=chibi]').click()")
    js("document.getElementById('windowSize').value='100';document.getElementById('windowSize').onchange()")
    until(lambda: controller.pet.lm is not None and controller.pet._image is not None)
    pet = controller.pet
    assert pet._buffer[:, :, 3].any()
    print("桌宠", pet.state.model, pet.geometry().getRect())
    js("document.getElementById('test').click()")
    until(lambda: live.overlay.hwnd and user.IsWindowVisible(live.overlay.hwnd))
    hwnd = live.overlay.hwnd
    assert live.overlay.skin == "chibi"
    area = w.RECT()
    assert user.SystemParametersInfoW(48, 0, c.byref(area), 0)
    origin = rect(hwnd)
    print("面捕窗口", origin, "工作区", area.right, area.bottom)
    assert origin[2:] == (area.right, area.bottom)
    assert user.WindowFromPoint(w.POINT(origin[0]+192, origin[1]+192)) == hwnd
    assert user.WindowFromPoint(w.POINT(origin[0]+1, origin[1]+1)) != hwnd
    post(hwnd, 0x201, 1, 192, 192)
    post(hwnd, 0x200, 1, -8, 72)
    post(hwnd, 0x202, 0, 192, 192)
    until(lambda: rect(hwnd)[0] == origin[0]-200)
    moved = rect(hwnd)
    assert moved[1] == origin[1]-120
    print("拖动", moved)
    select_menu(hwnd, 2, 1)
    until(lambda: live.overlay.skin == "portrait")
    assert js("document.querySelector('[data-skin=portrait]').ariaPressed") == "true"
    assert rect(hwnd) == moved
    print("右键切换大日鞠", rect(hwnd))
    select_menu(hwnd, 1, 1)
    until(lambda: rect(hwnd)[2]-rect(hwnd)[0] == 288)
    assert js("document.getElementById('windowSize').value") == "75"
    resized = rect(hwnd)
    assert resized[0]+144 == moved[0]+192 and resized[3] == moved[3]
    print("右键缩放", resized)
    js("document.querySelector('[data-skin=chibi]').click()")
    until(lambda: live.overlay.skin == "chibi")
    assert rect(hwnd) == resized
    select_menu(hwnd, 3)
    until(lambda: rect(hwnd)[2:] == origin[2:])
    for scale in (50,100,125,150,75):
        js(f"document.getElementById('windowSize').value='{scale}';document.getElementById('windowSize').onchange()")
        until(lambda: rect(hwnd)[2]-rect(hwnd)[0] == 384*scale//100)
        assert rect(hwnd)[2:] == origin[2:]
    print("五档大小均保持右下角对齐")
    panel.hide()
    stamp = live.overlay.stamp
    until(lambda: live.overlay.stamp > stamp + 2.2)
    assert user.IsWindowVisible(hwnd) and pet.isVisible()
    assert show_running_window(config_dir())
    until(lambda: panel.isVisible())
    print("后台显示、重新打开", rect(hwnd))
    select_menu(hwnd, 4)
    until(lambda: not user.IsWindowVisible(hwnd))
    until(lambda: js("document.getElementById('testLabel').textContent === '动作测试'"))
    assert not js("document.getElementById('overlay').checked")
    assert js("document.getElementById('camera').srcObject === null")
    assert controller.pet == pet and pet.isVisible()
    js("document.getElementById('overlay').click()")
    until(lambda: user.IsWindowVisible(hwnd))
    QTest.mouseClick(panel.pet_button, Qt.MouseButton.LeftButton)
    assert controller.pet is None and user.IsWindowVisible(hwnd)
    assert not controller.settings.pet_enabled and not pet.proactive.delivery.isActive()
    controller._action("close")
    until(lambda: not user.IsWindowVisible(hwnd))
    print("分别关闭、重开和托盘关闭成功")
    until(lambda: not js("document.getElementById('overlay').checked"))
    js("document.getElementById('test').click()")
    until(lambda: user.IsWindowVisible(hwnd))
    QTest.mouseClick(panel.pet_button, Qt.MouseButton.LeftButton)
    until(lambda: controller.pet.lm is not None)
    assert controller.pet is pet and controller.settings.pet_enabled
    QTimer.singleShot(0, lambda: select_menu(hwnd, 5))
    QTimer.singleShot(15000, lambda: controller.app.exit(2))
    assert controller.app.exec() == 0
    assert controller._closed and not user.IsWindowVisible(hwnd)
    print("面捕右键退出应用成功")


def main():
    scratch = Path(__file__).resolve().parents[2] / "work/desktop-app/check"
    scratch.mkdir(exist_ok=True, parents=True)
    os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = str(scratch)
    configure_desktop()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    controller = DesktopController(app, Settings(), Renderer())
    try:
        exercise(controller)
    finally:
        controller.shutdown()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not controller.service.is_alive() and not live.overlay.thread.is_alive()
    print("应用退出，面捕线程和服务已结束")


if __name__ == "__main__":
    main()
