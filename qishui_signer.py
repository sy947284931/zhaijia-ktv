# -*- coding: utf-8 -*-
"""汽水音乐 passport 签名页（本机 Chrome/Edge + 官方安全组件 bdms.js）。

为什么需要它：
    汽水扫码登录的 passport 接口（get_qrcode / check_qrconnect）有强风控。
    纯 HTTP 直发（哪怕参数、头、设备号都对齐）在手机扫码后会被一路
    `error_code=7 访问太频繁`，桌面端永远读不到手机确认的结果；官方 PC 客户端
    是在带官方安全组件（bdms.js）的页面里发请求，由页面自动补 `a_bogus` 签名。

    另外手机确认后服务端可能要求二次身份验证（`error_code=2046`，短信/身份验证）。
    这一步必须由官方二次验证组件在同一个浏览器会话里完成，所以浏览器窗口平时放在
    屏幕外，只有需要用户操作的二次验证时才移到屏幕中央显示，验证完再移走。

做法：
    1. 起一个只监听 127.0.0.1 的静态资源服务，托管随包附带的 qishui_sec/
       （security_host.html + react/react-dom/sdk-glue/bdms.js）；
    2. 用本机已安装的 Chrome 或 Edge 以普通窗口（先放到屏幕外）启动，开 CDP（DevTools 协议）；
    3. 每个二维码创建一个独立浏览器上下文（独立 Cookie 罐、独立 localStorage）
       并打开安全页，等 window.bdms 与 window.__qishuiRequest 就绪；
    4. 请求交给页面里的 `window.__qishuiRequest({method,url,headers,body})` 发出
       （页面内 XHR + withCredentials，Cookie 由浏览器自己管理，签名自动补齐）；
    5. 成功登录需要的 sessionid 等 Cookie 从该浏览器上下文里读出；
    6. 遇到 2046 在页面里调用 `window.__qishuiSecondVerify(decision, {generalParams})`
       渲染官方验证界面，并把窗口移到屏幕中央给用户操作，完成后由调用方带
       `biz_params` + `isResend=true` 重发确认。

本模块只依赖标准库；Chrome/Edge 缺失或启动失败时抛出 SignerError，
调用方（QishuiAdapter）会退回纯 HTTP 流程，不会让登录功能整体不可用。
"""
import base64
import functools
import http.server
import json
import os
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlparse

# 单个二维码会话空闲多久后允许回收浏览器（秒）
_SIGNER_IDLE_TIMEOUT = 20.0
_LOCK = threading.RLock()
_SIGNER = None

# 官方 PC 客户端的浏览器 UA：page 内 XHR 无法覆盖 User-Agent，只能启动时设。
# 用无头 UA 去调 passport 更容易被判成异常设备（触发二次验证/限流）。
UA_SODA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) SodaMusic/3.2.1 Chrome/136.0.7103.59 "
           "Electron/36.4.0-rs.22.release.main.1 TTElectron/36.4.0-rs.22.release.main.1 "
           "Safari/537.36")
# 平时浏览器窗口放在屏幕外（不可见但仍是正常渲染的普通窗口）
_HIDDEN_X, _HIDDEN_Y = -32000, -32000
_VERIFY_TITLE = "汽水音乐安全验证"


class SignerError(Exception):
    """签名页不可用 / 启动失败 / 页面请求失败。"""


def asset_dir():
    """qishui_sec 资源目录：PyInstaller 解包目录优先，其次源码目录。"""
    cands = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cands.append(os.path.join(base, "qishui_sec"))
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.join(here, "qishui_sec"))
    for d in cands:
        if os.path.isdir(d) and os.path.isfile(os.path.join(d, "security_host.html")):
            return d
    raise SignerError("缺少汽水签名页资源（qishui_sec）")


def find_browser():
    """找一个可用的 Chromium 内核浏览器：环境变量 → Chrome → Edge。"""
    env = (os.environ.get("QISHUI_BROWSER") or "").strip().strip('"')
    cands = [env] if env else []
    cands += [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for p in cands:
        try:
            if p and os.path.isfile(p):
                return p
        except Exception:
            continue
    for name in ("chrome", "chrome.exe", "msedge", "msedge.exe"):
        hit = shutil.which(name)
        if hit:
            return hit
    return None


# ---------------------------------------------------------------------------
# 极简 WebSocket 客户端（只用于本机 CDP，文本帧 + ping/pong）
# ---------------------------------------------------------------------------

class _WS:
    def __init__(self, url, timeout=45):
        u = urlparse(url)
        if not u.hostname or not u.port:
            raise SignerError("无效的 CDP 地址: %s" % url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + ("?" + u.query if u.query else "")
        req = (
            "GET %s HTTP/1.1\r\nHost: %s:%s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
            % (path, u.hostname, u.port, key)
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise SignerError("CDP WebSocket 握手断开")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise SignerError("CDP WebSocket 握手失败: %r" % head[:120])
        self.buf = rest
        self._frag = b""

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise SignerError("CDP 连接已关闭")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, op, data):
        hdr = bytearray([0x80 | op])
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        hdr += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(hdr) + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def recv(self):
        while True:
            h = self._read(2)
            b0, b1 = h[0], h[1]
            fin, op = b0 & 0x80, b0 & 0x0F
            masked, ln = b1 & 0x80, b1 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            mk = self._read(4) if masked else None
            payload = self._read(ln) if ln else b""
            if mk:
                payload = bytes(b ^ mk[i % 4] for i, b in enumerate(payload))
            if op == 0x9:          # ping → pong
                self._send_frame(0xA, payload)
                continue
            if op == 0xA:          # pong
                continue
            if op == 0x8:          # close
                raise SignerError("CDP 连接被关闭")
            if op in (0x1, 0x2):
                self._frag = payload
            elif op == 0x0:
                self._frag += payload
            else:
                continue
            if fin:
                return self._frag.decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class _CDP:
    """Chrome DevTools 协议的同步调用封装（flat session）。"""

    def __init__(self, ws_url):
        self.ws = _WS(ws_url)
        self.n = 0
        self.assets = {}
        self._quiet_fail = True

    def _next_id(self):
        self.n += 1
        return self.n

    def send(self, method, params=None, session=None):
        i = self._next_id()
        msg = {"id": i, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        return i

    def _on_event(self, m):
        if m.get("method") != "Fetch.requestPaused":
            return
        params = m.get("params") or {}
        req = params.get("request") or {}
        url = req.get("url") or ""
        rid = params.get("requestId")
        sid = m.get("sessionId")
        body = None
        for key, val in self.assets.items():
            if key in url:
                body = val
                break
        if body is not None:
            params_out = {
                "requestId": rid, "responseCode": 200,
                "responseHeaders": [
                    {"name": "Content-Type", "value": "text/javascript; charset=utf-8"},
                    {"name": "Access-Control-Allow-Origin", "value": "*"},
                ],
                "body": base64.b64encode(body).decode("ascii"),
            }
            method = "Fetch.fulfillRequest"
        else:
            params_out = {"requestId": rid}
            method = "Fetch.continueRequest"
        msg = {"id": self._next_id(), "method": method, "params": params_out}
        if sid:
            msg["sessionId"] = sid
        try:
            self.ws.send(json.dumps(msg))
        except Exception:
            pass

    def wait(self, i):
        while True:
            try:
                text = self.ws.recv()
            except socket.timeout as e:
                raise SignerError("CDP 响应超时") from e
            try:
                m = json.loads(text)
            except ValueError:
                continue
            if "method" in m:
                try:
                    self._on_event(m)
                except Exception:
                    pass
                continue
            if m.get("id") == i:
                if "error" in m:
                    err = m["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise SignerError("CDP 调用失败: %s" % msg)
                return m.get("result") or {}

    def call(self, method, params=None, session=None):
        return self.wait(self.send(method, params, session))


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class Signer:
    """一个无头浏览器 + 本地资源服务；可开多个隔离的二维码会话。"""

    def __init__(self):
        self.dir = asset_dir()
        self.httpd = None
        self.http_port = 0
        self.proc = None
        self.prof = None
        self.cdp = None
        self.port = 0
        self._lock = threading.RLock()
        self._start()

    def _start(self):
        browser = find_browser()
        if not browser:
            raise SignerError("未找到 Chrome / Edge，无法启动汽水签名页")
        handler = functools.partial(_QuietHandler, directory=self.dir)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.http_port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
        self.prof = tempfile.mkdtemp(prefix="qsb_")
        args = [
            browser,
            # 不用 --headless：二次验证要在同一浏览器会话里弹出官方验证界面给用户操作。
            # 平时把窗口放到屏幕外，需要验证时再移到屏幕中央（见 show_window）。
            "--window-position=%d,%d" % (_HIDDEN_X, _HIDDEN_Y),
            "--window-size=1000,780",
            "--user-agent=" + UA_SODA,
            "--test-type",
            "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--disable-background-networking", "--disable-sync",
            "--disable-default-apps", "--disable-component-update", "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
            "--disable-blink-features=AutomationControlled",
            # 安全页在本机回环地址，Passport 是跨站 XHR；关闭第三方 Cookie 隔离，
            # 否则会「扫码状态成功但 sessionid 写不进隔离浏览器会话」。
            "--disable-features=IsolateOrigins,site-per-process,BlockThirdPartyCookies,ThirdPartyStoragePartitioning",
            "--disable-third-party-cookies", "--disable-web-security", "--no-sandbox",
            "--remote-debugging-port=0",
            "--user-data-dir=" + self.prof,
            "about:blank",
        ]
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         stdin=subprocess.DEVNULL, creationflags=flags)
        except Exception as e:
            self._cleanup_proc()
            raise SignerError("启动浏览器失败: %s: %s" % (type(e).__name__, e))
        port_file = os.path.join(self.prof, "DevToolsActivePort")
        ws_path = ""
        deadline = time.time() + 20.0
        while time.time() < deadline:
            if os.path.isfile(port_file):
                try:
                    lines = open(port_file, "r", encoding="utf-8", errors="ignore").read().splitlines()
                    if len(lines) >= 2 and lines[0].strip().isdigit() and lines[1].strip():
                        self.port = int(lines[0].strip())
                        ws_path = lines[1].strip()
                        break
                except Exception:
                    pass
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        if not ws_path:
            self._cleanup_proc()
            raise SignerError("浏览器调试端口未就绪（可能被安全软件拦截）")
        try:
            self.cdp = _CDP("ws://127.0.0.1:%d%s" % (self.port, ws_path))
            for name in ("bdms.js", "security_host.html"):
                p = os.path.join(self.dir, name)
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        self.cdp.assets[name] = f.read()
        except Exception as e:
            self._cleanup_proc()
            raise SignerError("连接浏览器调试端口失败: %s: %s" % (type(e).__name__, e))

    def alive(self):
        return bool(self.proc is not None and self.proc.poll() is None and self.cdp is not None)

    # ── 二维码会话 ──
    def new_session(self, ms_token):
        """开一个隔离的浏览器上下文并加载安全页，返回会话 dict。"""
        with self._lock:
            if not self.alive():
                raise SignerError("签名页已退出")
            ctx = self.cdp.call("Target.createBrowserContext", {})["browserContextId"]
            try:
                tid = self.cdp.call("Target.createTarget", {"url": "about:blank",
                                                             "browserContextId": ctx})["targetId"]
                sid = self.cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
                self.cdp.call("Fetch.enable", {"patterns": [{"urlPattern": "*bdms.js*"}]}, sid)
                self.cdp.call("Page.enable", {}, sid)
                self.cdp.call("Runtime.enable", {}, sid)
                url = "http://127.0.0.1:%d/security_host.html" % self.http_port
                self.cdp.call("Page.navigate", {"url": url}, sid)
                page = {"ctx": ctx, "tid": tid, "sid": sid}
                if not self._wait_ready(page):
                    raise SignerError("签名页组件未就绪（bdms.js 加载失败）")
                js = ("localStorage.setItem('xmst', %s);localStorage.setItem('xmsty', %s);'ok'"
                      % (json.dumps(ms_token or ""), json.dumps(ms_token or "")))
                self.cdp.call("Runtime.evaluate", {"expression": js}, sid)
                return page
            except Exception:
                try:
                    self.cdp.call("Target.disposeBrowserContext", {"browserContextId": ctx})
                except Exception:
                    pass
                raise

    def _wait_ready(self, page, timeout=20.0):
        expr = ("JSON.stringify({bdms: typeof window.bdms, req: typeof window.__qishuiRequest,"
                " ready: document.readyState})")
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                r = self.cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True}, page["sid"])
                val = json.loads(((r.get("result") or {}).get("value")) or "{}")
                if val.get("req") == "function" and val.get("bdms") == "object" and val.get("ready") == "complete":
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def request(self, page, method, url, headers=None, body=None, timeout=20):
        """通过安全页发一个带 a_bogus 签名的请求，返回 {status, body, responseURL, headers}。"""
        spec = {"method": str(method or "GET").upper(), "url": str(url),
                "headers": dict(headers or {}), "body": body,
                "timeout": int(max(3, min(60, timeout or 20)) * 1000)}
        expr = "window.__qishuiRequest(%s)" % json.dumps(spec, ensure_ascii=False)
        with self._lock:
            if not self.alive():
                raise SignerError("签名页已退出")
            try:
                r = self.cdp.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True,
                                                       "returnByValue": True}, page.get("sid"))
            except SignerError:
                raise
            except socket.timeout as e:
                raise SignerError("签名页请求超时") from e
            except Exception as e:
                raise SignerError("签名页请求异常: %s: %s" % (type(e).__name__, e))
        if r.get("exceptionDetails"):
            det = r["exceptionDetails"]
            text = ""
            try:
                text = (det.get("exception") or {}).get("description") or det.get("text") or ""
            except Exception:
                text = str(det)
            raise SignerError("签名页请求失败: %s" % str(text)[:160])
        val = r.get("result", {}).get("value")
        if not isinstance(val, dict):
            raise SignerError("签名页返回格式异常")
        return val

    # ── 页面脚本 / 二次验证窗口 ──
    def eval_js(self, page, expression, await_promise=False):
        """在安全页里执行一段脚本（returnByValue）。"""
        with self._lock:
            if not self.alive():
                raise SignerError("签名页已退出")
            r = self.cdp.call("Runtime.evaluate",
                              {"expression": expression, "returnByValue": True,
                               "awaitPromise": bool(await_promise)}, page.get("sid"))
        if r.get("exceptionDetails"):
            det = r["exceptionDetails"]
            text = ((det.get("exception") or {}).get("description") or det.get("text") or str(det))
            raise SignerError("签名页脚本执行失败: %s" % str(text)[:160])
        return (r.get("result") or {}).get("value")

    def browser_info(self, page):
        """读取页面采集的浏览器指纹（account_sdk_source_info），失败返回空串。"""
        try:
            val = self.eval_js(page, "window.__qishuiBrowserInfo ? window.__qishuiBrowserInfo() : null",
                               await_promise=True)
        except Exception:
            return ""
        if isinstance(val, dict):
            return str(val.get("encrypted") or "")
        return ""

    def start_second_verify(self, page, decision, general_params=None):
        """在安全页里拉起官方二次验证组件（2046 决策）。

        不等待用户完成：结果写到 window.__qrMfaState，调用方用 mfa_state 轮询。
        （用户填短信验证码可能要几十秒，不能把 CDP 连接一直占着。）
        """
        dec_js = json.dumps(decision or {}, ensure_ascii=False)
        opt_js = json.dumps({"generalParams": general_params or {}}, ensure_ascii=False)
        expr = (
            "(function(){"
            "try{document.title=%s;}catch(e){}"
            "window.__qrMfaState={state:'running'};"
            "try{"
            " if(typeof window.__qishuiSecondVerify!=='function'){throw new Error('安全页缺少二次验证组件');}"
            " Promise.resolve(window.__qishuiSecondVerify(%s,%s)).then(function(r){"
            "  window.__qrMfaState={state:'done',result:r};"
            "  try{if(r&&r.status===true&&typeof setMfaStatus==='function'){setMfaStatus('验证已完成，正在完成登录…');}}catch(e){}"
            " },function(e){"
            "  window.__qrMfaState={state:'error',message:String((e&&e.message)||e)};"
            " });"
            "}catch(e){window.__qrMfaState={state:'error',message:String((e&&e.message)||e)};}"
            "return 'started';})()" % (json.dumps(_VERIFY_TITLE), dec_js, opt_js)
        )
        self.eval_js(page, expr)
        return True

    def mfa_state(self, page):
        """读取二次验证进行状态：{state: running|done|error, result/message}。"""
        raw = self.eval_js(page, "JSON.stringify(window.__qrMfaState||{state:'none'})")
        try:
            val = json.loads(raw or "{}")
        except Exception:
            val = {}
        return val if isinstance(val, dict) else {}

    def cancel_second_verify(self, page):
        try:
            self.eval_js(page, "(function(){try{window.__qishuiCancelSecondVerify&&"
                               "window.__qishuiCancelSecondVerify();}catch(e){}return 'ok';})()")
        except Exception:
            pass

    @staticmethod
    def _focus_window_by_title(title_part=_VERIFY_TITLE):
        """把验证窗口提到最前（CDP 的 bringToFront 在 Windows 上不一定能抢到焦点）。"""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            hits = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _cb(hwnd, _lparam):
                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    n = user32.GetWindowTextLengthW(hwnd)
                    if n <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    if title_part in buf.value:
                        hits.append(hwnd)
                except Exception:
                    pass
                return True

            user32.EnumWindows(_cb, 0)
            for hwnd in hits:
                user32.ShowWindow(hwnd, 9)       # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def show_window(self, page):
        """把验证窗口移到屏幕中央并置前（二次验证时调用）。"""
        with self._lock:
            if not self.alive():
                raise SignerError("签名页已退出")
            info = self.cdp.call("Browser.getWindowForTarget", {"targetId": page.get("tid")})
            wid = info.get("windowId")
            if not wid:
                raise SignerError("没找到安全验证窗口")
            sw, sh = 1366, 820
            try:
                dims = self.eval_js(page, "[window.screen.availWidth||1366, window.screen.availHeight||820]")
                if isinstance(dims, list) and len(dims) == 2:
                    sw = int(dims[0]) or sw
                    sh = int(dims[1]) or sh
            except Exception:
                pass
            w = min(1040, max(680, sw - 80))
            h = min(820, max(560, sh - 80))
            left = max(0, (sw - w) // 2)
            top = max(0, (sh - h) // 2)
            self.cdp.call("Browser.setWindowBounds",
                          {"windowId": wid, "bounds": {"windowState": "normal"}})
            self.cdp.call("Browser.setWindowBounds",
                          {"windowId": wid, "bounds": {"left": left, "top": top, "width": w, "height": h}})
            try:
                self.cdp.call("Page.bringToFront", {}, page.get("sid"))
            except Exception:
                pass
        self._focus_window_by_title()
        return True

    def hide_window(self, page):
        """把验证窗口移回屏幕外（验证结束 / 失败 / 取消时调用）。"""
        with self._lock:
            if not self.alive():
                return
            try:
                info = self.cdp.call("Browser.getWindowForTarget", {"targetId": page.get("tid")})
                wid = info.get("windowId")
                if wid:
                    b = info.get("bounds") or {}
                    w = int(b.get("width") or 1000)
                    h = int(b.get("height") or 780)
                    self.cdp.call("Browser.setWindowBounds",
                                  {"windowId": wid, "bounds": {"windowState": "normal"}})
                    self.cdp.call("Browser.setWindowBounds", {
                        "windowId": wid,
                        "bounds": {"left": _HIDDEN_X, "top": _HIDDEN_Y, "width": w, "height": h}})
            except Exception:
                pass

    def cookies(self, page):
        """读取该浏览器上下文里的 qishui 域 Cookie（name → value）。"""
        ctx = page.get("ctx")
        with self._lock:
            res = self.cdp.call("Storage.getCookies", {"browserContextId": ctx})
        out = {}
        for c in res.get("cookies") or []:
            try:
                name = str(c.get("name") or "").strip()
                val = str(c.get("value") or "")
                dom = str(c.get("domain") or "").lower()
                if not name or not val:
                    continue
                if not (dom.endswith("qishui.com") or dom.endswith("douyin.com")):
                    continue
                out[name] = val
            except Exception:
                continue
        return out

    def close_session(self, page):
        if not page:
            return
        ctx = page.get("ctx")
        if not ctx:
            return
        # 先收掉二次验证（如果正开着验证窗口），避免用户还停在验证页上
        try:
            self.cancel_second_verify(page)
        except Exception:
            pass
        try:
            self.hide_window(page)
        except Exception:
            pass
        try:
            with self._lock:
                if self.alive():
                    self.cdp.call("Target.disposeBrowserContext", {"browserContextId": ctx})
        except Exception:
            pass

    def _cleanup_proc(self):
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if self.cdp is not None:
                self.cdp.ws.close()
        except Exception:
            pass
        self.cdp = None
        try:
            if self.httpd is not None:
                self.httpd.shutdown()
                self.httpd.server_close()
        except Exception:
            pass
        self.httpd = None
        try:
            if self.prof:
                shutil.rmtree(self.prof, ignore_errors=True)
        except Exception:
            pass
        self.prof = None

    def close(self):
        with self._lock:
            self._cleanup_proc()


# ---------------------------------------------------------------------------
# 单例管理
# ---------------------------------------------------------------------------

def get_signer():
    """取当前签名页管理器（没有则启动）。失败抛 SignerError。"""
    global _SIGNER
    with _LOCK:
        if _SIGNER is not None:
            if _SIGNER.alive():
                return _SIGNER
            try:
                _SIGNER.close()
            except Exception:
                pass
            _SIGNER = None
        import atexit
        atexit.register(shutdown_signer)
        _SIGNER = Signer()
        return _SIGNER


def release_signer():
    """关闭签名页并释放浏览器（二维码登录结束/弹窗关闭后调用，不占常驻内存）。"""
    global _SIGNER
    with _LOCK:
        s = _SIGNER
        _SIGNER = None
    if s is not None:
        try:
            s.close()
        except Exception:
            pass


def shutdown_signer():
    release_signer()


if __name__ == "__main__":
    # 自检：启动签名页、开一个会话、打印页面与目标接口探测结果
    _t0 = time.time()
    sg = get_signer()
    print("signer up in %.2fs port=%s http=%s" % (time.time() - _t0, sg.port, sg.http_port))
    try:
        pg = sg.new_session("A" * 120)
        print("page ready:", pg)
        print("cookies:", sorted(sg.cookies(pg).keys()))
        r = sg.request(pg, "GET", "https://api.qishui.com/passport/web/get_qrcode/?aid=386088&next=https%3A%2F%2Fapi.qishui.com",
                       {"Accept": "application/json, text/javascript"})
        print("status:", r.get("status"), "a_bogus:", "a_bogus=" in (r.get("responseURL") or ""))
        print("body:", (r.get("body") or "")[:160])
        sg.close_session(pg)
    finally:
        release_signer()
