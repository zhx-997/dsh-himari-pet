import argparse
import json
import math
from pathlib import Path
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

if __package__:
    from .overlay import Overlay, SIDE, SIDES
    from .desk_input import DeskInput
else:
    from overlay import Overlay, SIDE, SIDES
    from desk_input import DeskInput

ROOT = Path(__file__).resolve().parent
HOST, PORT = '127.0.0.1', 19483
ADDR = f'{HOST}:{PORT}'
HOME = 'http://' + ADDR
SOURCES = {'/': ROOT/'index.html', '/obs': ROOT/'obs.html'}
SOURCES['/assets/Himari.glb'] = ROOT/'assets'/'Himari.glb'
for folder in ('assets', 'models'):
    for f in (ROOT/folder).iterdir():
        if f.is_file() and f.suffix in {'.png', '.js', '.css', '.mjs', '.wasm', '.task'}:
            SOURCES['/'+folder+'/'+f.name] = f
MIME = {'.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8',
        '.css':'text/css; charset=utf-8', '.png':'image/png',
        '.mjs':'text/javascript; charset=utf-8', '.wasm':'application/wasm',
        '.task':'application/octet-stream', '.glb':'model/gltf-binary'}
NONNEGATIVE = set('l r mouth focus chin stretch nap relax'.split())
FIELDS = NONNEGATIVE | set('yaw pitch roll x y width smile brow gx gy lean'.split())
FRAME_SIZES = {side*side*4:side for side in SIDES}
FRAME_SIZES[0] = SIDE
overlay = Overlay()
change = threading.Condition()
clients = 0
current = None
updated = 0.0
sequence = 0
desk_input = None

def number(x, lo, hi):
    return type(x) in (int, float) and lo <= x <= hi and math.isfinite(x)

def validate(buf):
    packet = json.loads(buf)
    if type(packet) is not dict or set(packet) != {'pose','zoom','skin','desk','demoStart'}:
        raise ValueError('Invalid packet')
    if not number(packet['demoStart'],0,10**11) or (packet['desk']=='demo') != (packet['demoStart']>0):
        raise ValueError('Invalid rehearsal start time')
    if packet['desk'] not in ('idle','demo','follow'):
        raise ValueError('Invalid desk mode')
    if packet['desk']=='follow' and (sys.platform!='win32' or packet['skin']!='chibi'):
        raise ValueError('Desktop input unavailable')
    if packet['skin'] not in ('chibi','portrait'):
        raise ValueError('Invalid skin')
    p = packet['pose']
    if type(p) is not dict or set(p) != FIELDS or not number(packet['zoom'], 1, 1.4):
        raise ValueError('Invalid pose')
    if any(not number(v, 0 if k in NONNEGATIVE else -1, 1) for k,v in p.items()):
        raise ValueError('Invalid channel')
    return packet

class LiveServer(ThreadingHTTPServer):
    def service_actions(self):
        # 控制页断开后注销设备通知。短暂中断仍保留上次手的位置。
        with change:
            if desk_input is not None and time.monotonic() - updated > 3:
                desk_input.stop()

    def server_close(self):
        global desk_input
        super().server_close()
        with change:
            if desk_input is not None:
                desk_input.stop()
                desk_input = None


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'HimariLive/1.0'
    sys_version = ''
    timeout = 15
    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):
            pass

    def headers_for(self, code, kind, capture=False):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Permissions-Policy','microphone=(), camera=' + ('(self)' if capture else '()'))
        # 模型、渲染脚本与工作线程均从本机加载。
        self.send_header('Content-Security-Policy',
            "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self' blob:; "
            "img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; "
            "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")

    def reply(self, code=200, body=b'', mime='text/plain', capture=False):
        self.headers_for(code, mime, capture)
        if code >= 400:
            self.close_connection = True
            self.send_header('Connection','close')
        if code != 204:
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def allowed(self):
        return (self.headers.get('Host') == ADDR and
                self.headers.get('Sec-Fetch-Site','none') in ('none','same-origin') and
                self.headers.get('Origin',HOME) == HOME)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403)
        name = urlsplit(self.path).path
        if name in SOURCES:
            f = SOURCES[name]
            try:
                data = f.read_bytes()
            except OSError:
                return self.reply(404)
            return self.reply(200, data, MIME[f.suffix], capture=name=='/')
        if name == '/events':
            return self.stream()
        if name == '/status':
            with change:
                n = clients
                rendering = current is not None and time.monotonic()-updated < 2
            state = {'sources':n, 'desktop':overlay.enabled, 'overlayError':overlay.failed,
                     'rendering':rendering,
                     'app':'himari-live-v1', 'skins':['chibi','portrait'], 'desk':sys.platform=='win32'}
            return self.reply(200,json.dumps(state).encode(), 'application/json')
        self.reply(404)

    def stream(self):
        global clients
        self.headers_for(200, 'text/event-stream')
        self.send_header('Connection','close')
        self.close_connection=True
        self.end_headers()
        with change:
            clients += 1
        try:
            self.wfile.write(b'retry: 1100\n: connected\n\n')
            self.wfile.flush()
            last = -1
            while True:
                with change:
                    change.wait_for(lambda: last != sequence, timeout=1.8)
                    if last != sequence and current and time.monotonic()-updated < 0.8:
                        event = b'data: '+current+b'\n\n'
                    else:
                        event = b': keepalive\n\n'
                    last = sequence
                self.wfile.write(event)
                self.wfile.flush()
        finally:
            with change:
                clients -= 1

    def do_POST(self):
        global sequence, current, updated, desk_input
        if not self.allowed() or self.headers.get('Origin') != HOME or 'Transfer-Encoding' in self.headers:
            return self.reply(403)
        try:
            n = int(self.headers.get('Content-Length', '-1'))
        except ValueError:
            return self.reply(400)
        kind = self.headers.get_content_type()
        if self.path=='/pose' and kind=='application/json' and 0<n<=3072:
            try:
                packet = validate(self.rfile.read(n))
            except (ValueError, TypeError, RecursionError):
                return self.reply(400)
            with change:
                if packet['desk']=='follow':
                    if desk_input is None:
                        desk_input = DeskInput()
                    packet['desk'] = desk_input.sample()
                elif desk_input is not None:
                    desk_input.stop()
                    desk_input = None
                current = json.dumps(packet, allow_nan=False, separators=(',', ':')).encode('ascii')
                updated = time.monotonic()
                sequence += 1
                change.notify_all()
            return self.reply(200,json.dumps(packet['desk']).encode(), 'application/json')
        if (self.path=='/overlay' and self.headers.get('X-Himari-Scene')=='desk'
                and self.headers.get('X-Himari-Skin') in ('chibi','portrait')
                and kind=='application/octet-stream' and n in FRAME_SIZES
                and overlay.enabled):
            session = self.headers.get('X-Himari-Session','default')
            if not session or len(session)>48:
                return self.reply(400)
            frame = self.rfile.read(n)
            if len(frame) != n:
                return self.reply(400)
            command = overlay.submit(frame, FRAME_SIZES[n], self.headers['X-Himari-Skin'],
                                     session, self.headers.get('X-Himari-Corner')=='1')
            if command is None:
                return self.reply(204)
            return self.reply(200,json.dumps(command).encode(), 'application/json')
        self.reply(400)

def main():
    parser = argparse.ArgumentParser(description='Himari Live')
    parser.add_argument('--no-open',action='store_true')
    args = parser.parse_args()
    for name in ('index.html','obs.html','assets/Himari.png','assets/Himari.glb',
                 'assets/three.js','assets/chibi.js','assets/desk.js','assets/vision_bundle.mjs',
                 'assets/vision_wasm_internal.js','assets/vision_wasm_internal.wasm','models/face_landmarker.task'):
        if not (ROOT/name).is_file():
            print('Missing',name,'. Extract the full zip first.')
            return 1
    try:
        server = LiveServer((HOST,PORT), Handler)
    except OSError as exc:
        print('Port',PORT,'is occupied. If Himari Live is already open, visit', HOME, '\n',exc)
        return 1
    with server:
        print('HIMARI LIVE\nController  ', HOME+'/\nOBS source  ', HOME+'/obs')
        print('Keep this window open. Close the controller tab when finished. Press Ctrl+C to exit.')
        if not args.no_open:
            try:
                webbrowser.open(HOME+'/?preview=1')
            except webbrowser.Error:
                pass
        try:
            server.serve_forever(poll_interval=.3)
        except KeyboardInterrupt:
            pass
        finally:
            overlay.close()
    return 0

if __name__ == '__main__':
    sys.exit(main())
