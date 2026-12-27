#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""歌单导入中心（v1.6 自定义版）。

三层：
1) 平台适配器：网易云音乐 / QQ音乐 / 酷狗音乐 / 汽水音乐
   - 扫码登录（二维码图片 + 轮询状态）
   - 拉取登录用户的歌单列表、歌单曲目
   - 贴歌单分享链接 / 分享口令匿名导入（不登录也能用）
2) PlaylistStore：本地 playlists.db（sqlite）
   - accounts（多用户/多平台账号）→ playlists → songs 三级结构
3) 曲库匹配：把歌单里的「歌名 + 歌手」匹配到麦动曲库，标可点播 / 未收录

接口基于各平台公开网页端/移动端接口，随时可能被官方调整；失败时只给大白话
提示并把细节写日志，不影响主程序播放。
"""
import base64
import hashlib
import json
import os
import random
import re
import sqlite3
import string
import struct
import threading
import time
import uuid
import zlib
from urllib.parse import quote, urlencode, urlparse

import requests

PLATFORMS = [
    ("netease", "网易云音乐"),
    ("qq", "QQ音乐"),
    ("kugou", "酷狗音乐"),
    ("qishui", "汽水音乐"),
]
PLATFORM_NAMES = dict(PLATFORMS)

UA_PC = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


class ImportError_(Exception):
    """歌单导入/登录过程中面向用户的大白话错误。"""


# ───────────────────────── 通用小工具 ─────────────────────────

def _new_session(ua=UA_PC, mobile=False):
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA_MOBILE if mobile else ua,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    return s


def _resp_json(r):
    """宽松解析响应 JSON：部分平台返回 text/html 头但内容是 JSON。"""
    try:
        return r.json()
    except Exception:
        pass
    text = r.content.decode("utf-8", errors="ignore").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    # 处理 JSONP / 前后有垃圾字符
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(text[i:j + 1])
        except Exception:
            pass
    raise ImportError_("平台返回的数据格式无法识别")


def _cookie_val(r, name):
    """从响应 Set-Cookie / CookieJar 里取某个 cookie 值。"""
    try:
        v = r.cookies.get(name)
        if v:
            return v
    except Exception:
        pass
    sc = r.headers.get("set-cookie") or ""
    return _cookie_from_header(sc, name)


def _cookie_from_header(sc, name):
    m = re.search(r"(?:^|[,\s;])" + re.escape(name) + r"=([^;,\s]+)", sc or "")
    return m.group(1) if m else ""


def _parse_set_cookie(sc):
    """把 Set-Cookie 头解析成 {name: value}（丢弃 Path/Domain 等属性段，空值墓碑忽略）。"""
    out = {}
    if not sc:
        return out
    for part in re.split(r",(?=\s*[^;,=\s]+=)", sc):
        first = part.split(";", 1)[0].strip()
        if "=" not in first:
            continue
        k, v = first.split("=", 1)
        k, v = k.strip(), v.strip()
        if k and v and k not in out:
            out[k] = v
    return out


def _resp_cookies(resp):
    """收集单个响应的 Cookie：Set-Cookie 头 + 响应 cookies 对象。"""
    out = {}
    if resp is None:
        return out
    try:
        hdr = resp.headers.get("set-cookie") or ""
    except Exception:
        hdr = ""
    out.update(_parse_set_cookie(hdr))
    try:
        ck = resp.cookies
        if hasattr(ck, "get_dict"):
            items = ck.get_dict().items()
        elif hasattr(ck, "items"):
            items = ck.items()
        else:
            items = []
        for k, v in items:
            if k and v:
                out[k] = v
    except Exception:
        pass
    return out


def _png_from_data_url(s):
    if not s:
        return b""
    s = s.strip()
    if s.startswith("data:") and "," in s:
        s = s.split(",", 1)[1]
    try:
        return base64.b64decode(s)
    except Exception:
        return b""


def make_qr_png(text, box_size=7, border=4):
    """纯 Python 生成二维码 PNG（只依赖 qrcode 库，不依赖 Pillow）。"""
    import qrcode

    qr = qrcode.QRCode(border=border, box_size=1)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    scale = max(1, int(box_size))
    size = n * scale
    rows = []
    for row in matrix:
        line = bytearray()
        for cell in row:
            line.extend(b"\x00" * scale if cell else b"\xff" * scale)
        rows.extend([bytes(line)] * scale)
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    return png


# ───────────────────────── 网易云音乐 ─────────────────────────

NE_HEADERS = {
    "Referer": "https://music.163.com/",
    "Origin": "https://music.163.com",
}

# 网易云 eapi 协议：2025 起旧版 /api 明文接口（type=1）扫码确认后会被风控拦下
# （8821 等），新版官方客户端/主流第三方实现都改为 eapi 加密 + type=3。
NE_EAPI_DOMAIN = "https://interfacepc.music.163.com"
NE_EAPI_KEY = b"e82ckenh8dichen8"
NE_UA_API = "NeteaseMusic 9.0.90/5038 (iPhone; iOS 16.2; zh_CN)"


def _ne_eapi_encrypt(uri, data):
    """eapi 请求体：AES-ECB(PKCS7) 加密 `uri-36cd479b6b5-json-36cd479b6b5-md5`，输出大写 hex。"""
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad

    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.md5(
        f"nobody{uri}use{text}md5forencrypt".encode("utf-8")).hexdigest()
    raw = f"{uri}-36cd479b6b5-{text}-36cd479b6b5-{digest}"
    cipher = AES.new(NE_EAPI_KEY, AES.MODE_ECB)
    return cipher.encrypt(pad(raw.encode("utf-8"), 16)).hex().upper()


def _ne_new_device_cookie():
    """模拟一份网易云 PC 桌面端设备 Cookie（eapi 接口要求带完整设备信息）。"""
    nuid = uuid.uuid4().hex
    ts = int(time.time() * 1000)
    rnd = "".join(random.choice(string.ascii_lowercase) for _ in range(6))
    return {
        "__remember_me": "true",
        "ntes_kaola_ad": "1",
        "_ntes_nuid": nuid,
        "_ntes_nnid": f"{nuid},{ts}",
        "WNMCID": f"{rnd}.{ts}.01.0",
        "WEVNSM": "1.0.0",
        "osver": "Microsoft-Windows-10-Professional-build-19045-64bit",
        "deviceId": uuid.uuid4().hex.upper(),
        "os": "pc",
        "channel": "netease",
        "appver": "3.1.17.204416",
        "NMTID": "00O" + uuid.uuid4().hex + uuid.uuid4().hex[:6],
    }


def _ne_collect_cookie(session, d):
    """登录成功(803)后汇总登录凭证：会话 CookieJar + 响应体里的 cookie 字段。"""
    pairs = {}
    try:
        for c in session.cookies:
            if c.name and c.value:
                pairs[c.name] = c.value
    except Exception:
        pass
    body_ck = (d or {}).get("cookie") or ""
    if isinstance(body_ck, str) and body_ck:
        for seg in body_ck.split(";"):
            seg = seg.strip()
            if "=" in seg:
                k, v = seg.split("=", 1)
                if k.strip():
                    pairs[k.strip()] = v.strip()
    return "; ".join(f"{k}={v}" for k, v in pairs.items())


def _ne_clean_cookie_text(text):
    """整理用户从浏览器复制的 Cookie 文本（允许带 Cookie: 前缀、换行、空格）。"""
    t = (text or "").strip()
    if not t:
        return ""
    if t.lower().startswith("cookie:"):
        t = t.split(":", 1)[1]
    t = t.replace("\r", ";").replace("\n", ";")
    parts = []
    for seg in t.split(";"):
        seg = seg.strip()
        if not seg or "=" not in seg:
            continue
        k, v = seg.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k or k.lower() == "cookie":
            continue
        parts.append(f"{k}={v}")
    return "; ".join(parts)


class NetEaseAdapter:
    key = "netease"
    name = "网易云音乐"

    def __init__(self):
        self.s = _new_session()
        self._qr_s = None
        self._qr_dev = None

    # ── 扫码登录（eapi 加密 + type=3） ──
    def _eapi_call(self, session, dev, uri, data, timeout=15):
        """按 eapi 协议发一次请求，返回 (json_dict, response)。"""
        ts = int(time.time() * 1000)
        header = {
            "osver": dev.get("osver", ""),
            "deviceId": dev.get("deviceId", ""),
            "os": dev.get("os", "pc"),
            "appver": dev.get("appver", "3.1.17.204416"),
            "versioncode": "140",
            "mobilename": "",
            "buildver": str(ts)[:10],
            "resolution": "1920x1080",
            "__csrf": dev.get("__csrf", ""),
            "channel": dev.get("channel", "netease"),
            "requestId": f"{ts}_{random.randint(0, 9999):04d}",
        }
        if dev.get("MUSIC_U"):
            header["MUSIC_U"] = dev["MUSIC_U"]
        if dev.get("NMTID"):
            header["NMTID"] = dev["NMTID"]
        payload = dict(data)
        payload["header"] = header
        params = _ne_eapi_encrypt(uri, payload)
        ck = "; ".join(
            f"{quote(str(k), safe='')}={quote(str(v), safe='')}" for k, v in header.items())
        url = NE_EAPI_DOMAIN + "/eapi/" + uri[len("/api/"):]
        r = session.post(
            url, data={"params": params},
            headers={"User-Agent": NE_UA_API, "Cookie": ck,
                     "Content-Type": "application/x-www-form-urlencoded"},
            timeout=timeout,
        )
        d = _resp_json(r)
        # 服务端可能下发新的 NMTID，回写给后续请求复用
        try:
            nmtid = session.cookies.get("NMTID")
            if nmtid:
                dev["NMTID"] = nmtid
        except Exception:
            pass
        return d, r

    def qr_start(self):
        s = _new_session()
        dev = _ne_new_device_cookie()
        d, _r = self._eapi_call(s, dev, "/api/login/qrcode/unikey", {"type": 3})
        unikey = (d or {}).get("unikey") or (((d or {}).get("data") or {}).get("unikey"))
        if not unikey:
            msg = (d or {}).get("message") or (d or {}).get("msg") or f"返回码 {(d or {}).get('code')}"
            raise ImportError_(f"获取网易云登录二维码失败（{msg}），请稍后重试")
        self._qr_s = s
        self._qr_dev = dev
        png = make_qr_png(f"https://music.163.com/login?codekey={unikey}")
        return {"png": png, "state": {"unikey": unikey},
                "hint": "请打开【网易云音乐】App → 扫一扫，扫描上方二维码并确认登录"}

    def qr_poll(self, state):
        s = self._qr_s
        if s is None:
            s = _new_session()
            self._qr_s = s
        dev = self._qr_dev or _ne_new_device_cookie()
        self._qr_dev = dev
        d, _r = self._eapi_call(s, dev, "/api/login/qrcode/client/login",
                                {"key": state.get("unikey", ""), "type": 3})
        code = (d or {}).get("code")
        msg = (d or {}).get("message") or (d or {}).get("msg") or ""
        if code == 800:
            return {"status": "expired", "message": "二维码已失效，请点击「刷新二维码」"}
        if code == 801:
            return {"status": "waiting", "message": "等待扫码…"}
        if code == 802:
            return {"status": "scanned", "message": "已扫码，请在手机上点击确认登录"}
        if code == 803:
            cookie = _ne_collect_cookie(s, d)
            if "MUSIC_U=" not in cookie:
                raise ImportError_("网易云提示登录成功，但没拿到登录凭证（MUSIC_U），请刷新二维码重试")
            try:
                prof = self._profile(cookie)
            except Exception as e:  # noqa: BLE001
                raise ImportError_(f"网易云登录成功，但读取账号信息失败：{e}")
            uid = str(prof.get("userId") or "")
            if not uid:
                raise ImportError_("网易云登录成功，但没取到用户 ID，请重试")
            return {"status": "confirmed", "account": {
                "platform": "netease", "uid": uid,
                "nickname": prof.get("nickname") or f"网易云用户{uid}",
                "token": cookie, "extra": {},
            }}
        if code in (8821, 8820, 8810, 8812):
            return {"status": "error",
                    "message": f"网易云风控拦截（{code}）：{msg or '要求切换其他登录方式'}。"
                               "请关闭本窗口后改用「Cookie 登录」：在浏览器登录 music.163.com，"
                               "从开发者工具里复制任意请求的 Cookie 粘贴登录。"}
        if code in (460, -460, "460", "-460"):
            return {"status": "error",
                    "message": f"网易云提示网络环境存在风险（{code}）：{msg}。请稍后重试，或改用「Cookie 登录」"}
        return {"status": "error",
                "message": f"网易云登录失败（{msg or '未知原因'}，返回码 {code}）"}

    def _profile(self, cookie):
        r = self.s.get("https://music.163.com/api/nuser/account/get",
                       headers={**NE_HEADERS, "Cookie": cookie}, timeout=15)
        d = _resp_json(r)
        prof = d.get("profile") or {}
        if not prof.get("userId"):
            raise ImportError_(d.get("message") or d.get("msg") or "账号信息为空（Cookie 可能已失效）")
        return prof

    # ── Cookie 登录（备用）：扫码被风控时，用浏览器登录后的 Cookie 直接导入账号 ──
    def login_cookie(self, text):
        ck = _ne_clean_cookie_text(text)
        if not ck or "MUSIC_U=" not in ck:
            raise ImportError_(
                "没在粘贴内容里找到 MUSIC_U。请先在浏览器打开 music.163.com 并登录，"
                "按 F12 → Network（网络）→ 任选一条对 music.163.com 的请求 → "
                "复制请求头 Request Headers 里的整段 Cookie（包含 MUSIC_U=...）")
        prof = self._profile(ck)
        uid = str(prof.get("userId") or "")
        if not uid:
            raise ImportError_("这个 Cookie 没有得到有效账号，可能已过期，请重新登录网页版后再复制")
        return {"platform": "netease", "uid": uid,
                "nickname": prof.get("nickname") or f"网易云用户{uid}",
                "token": ck, "extra": {}}

    def _headers(self, account=None):
        h = dict(NE_HEADERS)
        if account and account.get("token"):
            h["Cookie"] = account["token"]
        return h

    def _eapi_with_account(self, account, uri, data):
        """带账号登录态走 eapi 协议调接口（明文 /api 被风控拒绝时的兜底）。"""
        dev = _ne_new_device_cookie()
        for seg in (account.get("token") or "").split(";"):
            seg = seg.strip()
            if "=" in seg:
                k, v = seg.split("=", 1)
                if k.strip():
                    dev[k.strip()] = v.strip()
        d, _r = self._eapi_call(self.s, dev, uri, data)
        return d or {}

    # ── 歌单 ──
    def playlists(self, account):
        uid = account["uid"]
        h = self._headers(account)
        out, seen, offset = [], set(), 0
        while True:
            r = self.s.get("https://music.163.com/api/user/playlist", params={
                "uid": uid, "offset": offset, "limit": 100, "includeVideo": "true",
            }, headers=h, timeout=15)
            d = _resp_json(r)
            if d.get("code") != 200:
                # 明文接口被风控时换 eapi 再试一次
                try:
                    de = self._eapi_with_account(account, "/api/user/playlist", {
                        "uid": uid, "limit": 100, "offset": offset, "includeVideo": True,
                    })
                    if de.get("code") == 200:
                        d = de
                except Exception:
                    pass
            if d.get("code") != 200:
                raise ImportError_(d.get("message") or "读取网易云歌单列表失败，登录可能已过期，请重新扫码")
            items = d.get("playlist") or []
            for it in items:
                pid = str(it.get("id") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                out.append({
                    "pl_id": pid,
                    "name": it.get("name") or "未命名歌单",
                    "creator": ((it.get("creator") or {}).get("nickname") or ""),
                    "count": int(it.get("trackCount") or 0),
                    "cover": it.get("coverImgUrl") or "",
                })
            if len(items) < 100 or offset > 3000:
                break
            offset += 100
        return out

    def songs(self, account, pl_id):
        h = self._headers(account)
        r = self.s.get("https://music.163.com/api/v6/playlist/detail", params={
            "id": str(pl_id), "n": 1,
        }, headers=h, timeout=15)
        d = _resp_json(r)
        p = d.get("playlist") or {}
        if not p:
            try:
                de = self._eapi_with_account(account, "/api/v6/playlist/detail",
                                             {"id": str(pl_id), "n": 1})
                if de.get("playlist"):
                    d = de
                    p = de.get("playlist") or {}
            except Exception:
                pass
        if not p:
            raise ImportError_(d.get("message") or "网易云歌单不存在或无权访问")
        name = p.get("name") or ""
        creator = ((p.get("creator") or {}).get("nickname") or "")
        ids = [t.get("id") for t in (p.get("trackIds") or []) if t.get("id")]
        tracks = []
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            try:
                rr = self.s.post(
                    "https://music.163.com/api/v3/song/detail",
                    data={"c": json.dumps([{"id": x} for x in chunk])},
                    headers=h, timeout=20,
                )
                dd = _resp_json(rr)
            except Exception:
                dd = {}
            if not (dd.get("songs") or []):
                try:
                    dd = self._eapi_with_account(
                        account, "/api/v3/song/detail",
                        {"c": json.dumps([{"id": x} for x in chunk])})
                except Exception:
                    dd = dd or {}
            for sd in dd.get("songs") or []:
                tracks.append({
                    "title": sd.get("name") or "",
                    "singer": "/".join(a.get("name", "") for a in (sd.get("ar") or []) if a.get("name")),
                    "album": ((sd.get("al") or {}).get("name") or ""),
                    "duration": int((sd.get("dt") or 0) // 1000),
                })
        return {"name": name, "creator": creator, "songs": tracks}


# ───────────────────────── QQ音乐 ─────────────────────────

def _hash33(t):
    e = 0
    for ch in t:
        e = (e + (e << 5) + ord(ch)) & 0xFFFFFFFF
    return e & 2147483647


def _gtk(p_skey):
    h = 5381
    for ch in p_skey:
        h = (h + (h << 5) + ord(ch)) & 0xFFFFFFFF
    return h & 0x7FFFFFFF


def _ptuicb_args(text):
    """解析 ptuiCB('0','0','url','0','msg','nick') 参数列表。"""
    m = re.search(r"ptuiCB\((.*)\)", text or "")
    if not m:
        return []
    return re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(1))


class QQAdapter:
    key = "qq"
    name = "QQ音乐"

    def __init__(self):
        self.s = _new_session()
        self._qr_s = None

    def qr_start(self):
        s = _new_session()
        self._qr_s = s
        # 与真实浏览器一致：先访问 xlogin，拿到 pt_login_sig / uikey 等会话 Cookie 再取二维码。
        # 少了这一步，ptqrlogin 在某些账号/网络下会直接返回 67（二维码已失效）。
        login_sig = ""
        try:
            s.get("https://xui.ptlogin2.qq.com/cgi-bin/xlogin", params={
                "appid": "716027609", "daid": "383", "style": "35",
                "hide_title_bar": "1", "hide_border": "1", "target": "self",
                "border_radius": "1", "pt_3rd_aid": "100497308",
                "s_url": "https://graph.qq.com/oauth2.0/login_jump",
                "from_ptlogin": "1",
            }, headers={"Referer": "https://y.qq.com/"}, timeout=15)
            login_sig = s.cookies.get("pt_login_sig", "") or ""
        except Exception:
            login_sig = ""
        r = s.get("https://ssl.ptlogin2.qq.com/ptqrshow", params={
            "appid": "716027609", "e": "2", "l": "M", "s": "3", "d": "72", "v": "4",
            "t": f"{random.random():.16f}", "daid": "383", "pt_3rd_aid": "100497308",
            "u1": "https://graph.qq.com/oauth2.0/login_jump",
        }, headers={"Referer": "https://xui.ptlogin2.qq.com/"}, timeout=15)
        qrsig = _cookie_val(r, "qrsig")
        if not r.content or not qrsig:
            raise ImportError_("获取 QQ 音乐登录二维码失败，请检查网络后重试")
        return {"png": r.content, "state": {"qrsig": qrsig, "ptqrtoken": _hash33(qrsig),
                                            "login_sig": login_sig},
                "hint": "请用手机 QQ 扫一扫（QQ音乐 App 也可）扫描上方二维码并确认登录；二维码 2 分钟内有效"}

    def qr_poll(self, state):
        s = self._qr_s or _new_session()
        qrsig = state.get("qrsig", "")
        params = {
            "u1": "https://graph.qq.com/oauth2.0/login_jump",
            "ptqrtoken": state.get("ptqrtoken") or _hash33(qrsig),
            "ptredirect": "0", "h": "1", "t": "1", "g": "1", "from_ui": "1",
            "ptlang": "2052", "action": f"0-0-{int(time.time() * 1000)}",
            "js_ver": "23111510", "js_type": "1",
            "login_sig": state.get("login_sig") or s.cookies.get("pt_login_sig", "") or "",
            "pt_uistyle": "40", "aid": "716027609", "daid": "383",
            "pt_3rd_aid": "100497308",
            "o1vId": "3674fc47871e9c407d8838690b355408", "pt_js_version": "v1.48.1",
        }
        r = s.get("https://ssl.ptlogin2.qq.com/ptqrlogin", params=params,
                  headers={"Referer": "https://xui.ptlogin2.qq.com/"}, timeout=15)
        args = _ptuicb_args(r.text)
        if not args:
            txt = (r.text or "").strip()
            if txt and ("登录" in txt or "二维码" in txt):
                return {"status": "error", "message": f"QQ 登录服务返回异常：{txt[:80]}"}
            return {"status": "waiting", "message": "等待扫码…"}
        code = args[0]
        msg = args[4] if len(args) > 4 else ""
        nick = args[5] if len(args) > 5 else ""
        # 腾讯 ptqrlogin 返回码语义（不少旧资料写反了，这里以实测 + 官方登录页 JS 为准）：
        #   66 = 二维码未失效（还没扫）
        #   67 = 已扫描、等待手机确认（提示「二维码认证中」）——不是失效！
        #   65 = 二维码已失效（过期）
        #   68 = 手机端取消 / 拒绝
        #    0 = 登录成功（只在确认后的那一次轮询出现，第 3 个参数是 check_sig 地址）
        # 为防返回码口径再变，同时参考提示文案判断（注意「未失效」包含「失效」子串，先判 66）。
        if code == "0" or "登录成功" in msg:
            return self._finish_login(s, args, nick)
        if code == "66" or "未失效" in msg:
            return {"status": "waiting", "message": "等待扫码…（二维码 2 分钟内有效）"}
        if code == "67" or "认证中" in msg or "已扫描" in msg or "扫描成功" in msg:
            return {"status": "scanned", "message": "已扫码，请在手机 QQ 上点「确认登录」"}
        if code == "65" or ("失效" in msg and "未失效" not in msg):
            return {"status": "expired", "message": "二维码已失效（超过 2 分钟未确认），请点击「刷新二维码」"}
        if code == "68" or "取消" in msg or "拒绝" in msg:
            return {"status": "canceled", "message": "已取消登录，可重新扫码"}
        return {"status": "error", "message": f"QQ 登录未通过：{msg or ('返回码 ' + code)}"}

    def _finish_login(self, s, args, nick):
        check_url = args[2] if len(args) > 2 else ""
        if not check_url:
            raise ImportError_("QQ 登录失败：未返回校验地址")
        r2 = s.get(check_url, allow_redirects=False,
                   headers={"Referer": "https://xui.ptlogin2.qq.com/"}, timeout=15)
        # 全程复用同一会话，并把所有非空 Cookie 汇总成一条显式带上：
        # check_sig 下发的 p_skey / uin 属于 ptlogin2.qq.com 域，requests 的 CookieJar
        # 不会把它们自动发给 graph.qq.com / u.y.qq.com；不显式携带就换不到授权码。
        jar = {}

        def _sync():
            try:
                cur = s.cookies.get_dict()
            except Exception:
                cur = {}
            for k, v in (cur or {}).items():
                if v:
                    jar[k] = v

        _sync()
        for k, v in _resp_cookies(r2).items():
            if v and (k in ("p_skey", "skey", "uin") or not jar.get(k)):
                jar[k] = v
        p_skey = jar.get("p_skey") or ""
        if not p_skey:
            raise ImportError_("QQ 登录失败：没取到登录凭据（p_skey），请重试")
        gtk = _gtk(p_skey)
        uin_raw = jar.get("uin") or ""
        uid = (uin_raw or "").lstrip("o").lstrip("0") or uin_raw or ""
        if not uid:
            raise ImportError_("QQ 登录失败：没取到 QQ 号，请重试")
        cookie_hdr = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
        form = {
            "response_type": "code", "client_id": "100497308",
            "redirect_uri": "https://y.qq.com/portal/wx_redirect.html?login_type=1&surl=https://y.qq.com/",
            "scope": "get_user_info,get_app_friends", "state": "state", "switch": "",
            "from_ptlogin": "1", "src": "1", "update_auth": "1",
            "openapi": "1010_1030", "g_tk": str(gtk),
            "auth_time": time.strftime("%a %b %d %Y %H:%M:%S GMT+0800", time.localtime()),
            "ui": uuid.uuid4().hex.upper(),
        }
        r3 = s.post("https://graph.qq.com/oauth2.0/authorize", data=form, allow_redirects=False,
                    headers={"Referer": "https://xui.ptlogin2.qq.com/", "Cookie": cookie_hdr}, timeout=15)
        loc = r3.headers.get("Location") or ""
        m = re.search(r"[?&]code=([^&]+)", loc)
        if not m:
            raise ImportError_("QQ 授权未完成：没有取到授权码，请重新扫码")
        code_val = m.group(1)
        _sync()
        cookie_hdr = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
        body = json.dumps({
            "comm": {"g_tk": gtk, "platform": "yqq", "ct": 24, "cv": 0},
            "req": {"module": "QQConnectLogin.LoginServer", "method": "QQLogin",
                    "param": {"code": code_val}},
        })
        r4 = s.post("https://u.y.qq.com/cgi-bin/musicu.fcg", data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://y.qq.com/",
            "Cookie": cookie_hdr,
        }, timeout=15)
        # 解析 QQLogin 结果：设备数超限 / 风控被拒时，这里给出明确原因（而不是当成成功）
        try:
            d4 = _resp_json(r4)
        except Exception:
            d4 = {}
        req4 = d4.get("req") if isinstance(d4, dict) else None
        rc = None
        rmsg = ""
        if isinstance(req4, dict):
            rc = req4.get("code")
            rmsg = req4.get("message") or req4.get("msg") or ""
        if rc is None and isinstance(d4, dict):
            rc = d4.get("code")
            rmsg = rmsg or d4.get("message") or d4.get("msg") or ""
        _sync()
        for k, v in _resp_cookies(r4).items():
            if v:
                jar[k] = v
        got_key = any(jar.get(k) for k in ("qm_keyst", "qqmusic_key", "musicid", "euin", "musickey"))
        if rc not in (0, None) or (rc is None and not got_key):
            low = (rmsg or "").lower()
            hint = ""
            if any(w in low for w in ("device", "limit")) or "设备" in (rmsg or ""):
                hint = "（QQ音乐登录设备数已达上限：可在手机 QQ音乐 → 设置 → 设备管理 里移除旧设备后重试）"
            detail = rmsg or (f"返回码 {rc}" if rc is not None else "未返回登录凭据")
            raise ImportError_(f"QQ音乐登录被拒绝：{detail}{hint}")
        if not jar:
            raise ImportError_("QQ 音乐登录态换取失败，请重新扫码")
        if not got_key:
            # 没拿到 QQ音乐 登录 Cookie，说明只是完成了 QQ 授权但没换到音乐登录态
            raise ImportError_("QQ音乐登录状态换取失败（没拿到登录 Cookie），请重试；若手机提示设备超限，请先在 QQ音乐 里清理登录设备")
        cookie_str = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
        return {"status": "confirmed", "account": {
            "platform": "qq", "uid": uid,
            "nickname": nick or f"QQ音乐用户{uid}",
            "token": cookie_str, "extra": {},
        }}

    # ── 歌单 ──
    def playlists(self, account):
        uid = account["uid"]
        cookie = account.get("token") or ""
        params = {
            "_": int(time.time() * 1000), "cv": 4747474, "ct": 24, "format": "json",
            "inCharset": "utf-8", "outCharset": "utf-8", "notice": 0,
            "platform": "yqq.json", "needNewCode": 0, "uin": uid,
            "g_tk_new_20200303": 0, "g_tk": 0, "cid": 205360838, "userid": uid,
            "reqfrom": 1, "reqtype": 0, "hostUin": 0, "loginUin": uid,
        }
        r = self.s.get("https://c6.y.qq.com/rsc/fcgi-bin/fcg_get_profile_homepage.fcg",
                       params=params, headers={
                           "Referer": f"https://y.qq.com/portal/profile.html?uin={uid}",
                           "Cookie": cookie,
                       }, timeout=15)
        d = _resp_json(r)
        if d.get("code") not in (0, None):
            raise ImportError_(d.get("message") or d.get("msg") or "读取 QQ 音乐歌单失败，登录可能已过期，请重新扫码")
        data = d.get("data") or {}
        raw = []
        mydiss = data.get("mydiss") or {}
        if isinstance(mydiss, dict) and isinstance(mydiss.get("list"), list):
            raw += mydiss["list"]
        for key in ("mymusic", "playlist", "createdDissList", "createdList"):
            v = data.get(key)
            if isinstance(v, list):
                raw += v
            elif isinstance(v, dict) and isinstance(v.get("list"), list):
                raw += v["list"]
        out, seen = [], set()
        for it in raw:
            if not isinstance(it, dict):
                continue
            pid = it.get("dissid") or it.get("tid") or it.get("disstid") or it.get("id")
            if not pid:
                continue
            pid = str(pid)
            if pid in seen:
                continue
            seen.add(pid)
            creator = it.get("nick") or it.get("creator") or ""
            if isinstance(creator, dict):
                creator = creator.get("name") or creator.get("nick") or ""
            count = it.get("songnum") or it.get("num0") or it.get("song_count") or it.get("total") or 0
            out.append({
                "pl_id": pid,
                "name": it.get("dissname") or it.get("title") or it.get("name") or "未命名歌单",
                "creator": creator or account.get("nickname") or "",
                "count": int(count or 0),
                "cover": it.get("logo") or "",
            })
        return out

    def songs(self, account, pl_id):
        params = {
            "type": 1, "json": 1, "utf8": 1, "onlysong": 0, "new_format": 1,
            "disstid": str(pl_id), "format": "json", "outCharset": "utf-8",
            "g_tk": 5381, "loginUin": 0, "hostUin": 0, "inCharset": "utf8",
            "notice": 0, "platform": "yqq.json", "needNewCode": 0,
        }
        h = {"Referer": "https://y.qq.com/"}
        if account and account.get("token"):
            h["Cookie"] = account["token"]
        r = self.s.get("https://c.y.qq.com/qzone/fcg-bin/fcg_ucc_getcdinfo_byids_cp.fcg",
                       params=params, headers=h, timeout=20)
        d = _resp_json(r)
        cdlist = d.get("cdlist") or []
        cd = cdlist[0] if cdlist else {}
        if not cd or not (cd.get("dissname") or cd.get("songlist")):
            raise ImportError_("QQ 音乐歌单不存在或无权访问")
        songs = []
        for sd in cd.get("songlist") or []:
            title = sd.get("songname") or sd.get("name") or sd.get("songorig") or ""
            if not title:
                continue
            singer = "/".join(x.get("name", "") for x in (sd.get("singer") or []) if x.get("name"))
            album = sd.get("albumname") or ((sd.get("album") or {}).get("name") or "")
            songs.append({"title": title, "singer": singer, "album": album,
                          "duration": int(sd.get("interval") or 0)})
        creator = cd.get("creator") or {}
        if isinstance(creator, dict):
            creator = creator.get("name") or creator.get("nick") or ""
        return {"name": cd.get("dissname") or "",
                "creator": creator or cd.get("nickname") or "", "songs": songs}


# ───────────────────────── 酷狗音乐 ─────────────────────────

KG_SALT = "NVPh5oo715z5DIWAeQlhMDsWXXQV4hwt"
KG_APPID = 1005
KG_CLIENTVER = 20489
KG_SRCAPPID = 2919
KG_APPKEY = "OIlwieks28dk2k092lksi2UIkp"
KG_ANDROID_SALT = "OIlwieks28dk2k092lksi2UIkp"
KG_PUBLIC_KEY = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDIAG7QOELSYoIJvTFJhMpe1s/g"
    "bjDJX51HBNnEl5HXqTW6lQ7LC8jr9fWZTwusknp+sVGzwd40MwP6U5yDE27M/X1+UR4t"
    "vOGOqp94TJtQ1EPnWGWXngpeIW5GxoQGao1rmYWAu6oi1z9XkChrsUdC6DJE5E221wf"
    "/4WLFxwAtRQIDAQAB\n"
    "-----END PUBLIC KEY-----\n"
)


def _kg_web_sign(p):
    ps = "".join(f"{k}={p[k]}" for k in sorted(p))
    return hashlib.md5((KG_SALT + ps + KG_SALT).encode("utf-8")).hexdigest()


def _kg_android_sign(p, data=""):
    ps = "".join(f"{k}={v if not isinstance(v, (dict, list)) else json.dumps(v, separators=(',', ':'), ensure_ascii=False)}"
                 for k, v in sorted(p.items()))
    return hashlib.md5((KG_ANDROID_SALT + ps + (data or "") + KG_ANDROID_SALT).encode("utf-8")).hexdigest()


def _kg_parse_song(it):
    fn = (it.get("filename") or it.get("audio_name") or it.get("songname")
          or it.get("name") or it.get("ori_audio_name") or "").strip()
    singer = (it.get("singername") or it.get("author_name") or "").strip()
    title = (it.get("songname") or "").strip()
    if " - " in fn:
        a, b = fn.split(" - ", 1)
        if not singer:
            singer = a.strip()
        if not title:
            title = b.strip()
    elif not title:
        title = fn
    album = (it.get("album_name") or it.get("remark") or "").strip()
    dur = it.get("duration") or 0
    try:
        dur = int(dur)
    except (TypeError, ValueError):
        dur = 0
    return {"title": title, "singer": singer, "album": album, "duration": dur}


class KugouAdapter:
    key = "kugou"
    name = "酷狗音乐"

    def __init__(self):
        self.s = _new_session()
        self._qr_s = None
        self._guid = str(uuid.uuid4())
        self._mid = str(int(hashlib.md5(self._guid.encode()).hexdigest(), 16))

    def _web_params(self, extra=None, appid=KG_APPID):
        p = {
            "dfid": "-", "mid": self._mid, "uuid": "-", "appid": appid,
            "clientver": KG_CLIENTVER, "clienttime": int(time.time()),
        }
        if extra:
            p.update(extra)
        p["signature"] = _kg_web_sign(p)
        return p

    def _web_headers(self, p):
        return {"User-Agent": UA_PC, "mid": self._mid, "dfid": "-",
                "clienttime": str(p.get("clienttime", int(time.time())))}

    # ── 扫码登录 ──
    def qr_start(self):
        s = _new_session()
        self._qr_s = s
        p = self._web_params({
            "appid": 1001, "type": 1, "plat": 4,
            "qrcode_txt": "https://h5.kugou.com/apps/loginQRCode/html/index.html?appid=1005&",
            "srcappid": KG_SRCAPPID,
        }, appid=1001)
        r = s.get("https://login-user.kugou.com/v2/qrcode", params=p,
                  headers=self._web_headers(p), timeout=15)
        d = _resp_json(r)
        data = d.get("data") or {}
        key = data.get("qrcode")
        if not key:
            raise ImportError_(f"获取酷狗登录二维码失败（{d.get('error') or d.get('err_code') or '网络异常'}）")
        png = _png_from_data_url(data.get("qrcode_img")) or make_qr_png(
            f"https://h5.kugou.com/apps/loginQRCode/html/index.html?qrcode={key}")
        return {"png": png, "state": {"key": key, "guid": self._guid, "mid": self._mid},
                "hint": "请打开【酷狗音乐】App → 扫一扫，扫描上方二维码并确认登录"}

    def qr_poll(self, state):
        s = self._qr_s or _new_session()
        p = self._web_params({
            "plat": 4, "srcappid": KG_SRCAPPID,
            "qrcode": state.get("key", ""), "dev": "-",
        })
        r = s.get("https://login-user.kugou.com/v2/get_userinfo_qrcode", params=p,
                  headers=self._web_headers(p), timeout=15)
        d = _resp_json(r)
        data = d.get("data") or {}
        st = data.get("status")
        if st == 0:
            return {"status": "expired", "message": "二维码已失效，请点击「刷新二维码」"}
        if st == 2:
            return {"status": "scanned", "message": "已扫码，请在手机上确认登录"}
        if st == 4:
            token = data.get("token") or ""
            userid = data.get("userid") or data.get("uid") or ""
            if not token or not userid:
                raise ImportError_("酷狗登录成功但没取到登录凭据，请重试")
            nick = data.get("nickname") or data.get("username") or data.get("nick") or ""
            return {"status": "confirmed", "account": {
                "platform": "kugou", "uid": str(userid),
                "nickname": nick or f"酷狗用户{userid}",
                "token": str(token),
                "extra": {"mid": state.get("mid") or self._mid,
                          "guid": state.get("guid") or self._guid},
            }}
        return {"status": "waiting", "message": "等待扫码…"}

    # ── 云歌单（cloudlist AES + RSA 协议） ──
    @staticmethod
    def _aes_encrypt(plain: str, key: str, iv: str) -> bytes:
        from Crypto.Cipher import AES
        raw = plain.encode("utf-8")
        pad = 16 - (len(raw) % 16)
        raw += bytes([pad]) * pad
        return AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8")).encrypt(raw)

    @staticmethod
    def _aes_decrypt(raw: bytes, key: str, iv: str) -> bytes:
        from Crypto.Cipher import AES
        dec = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8")).decrypt(raw)
        if dec:
            pad = dec[-1]
            if 1 <= pad <= 16:
                dec = dec[:-pad]
        return dec

    def _cloudlist_call(self, account, path, data_obj):
        from Crypto.Cipher import PKCS1_v1_5
        from Crypto.PublicKey import RSA
        extra = account.get("extra") or {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except ValueError:
                extra = {}
        mid = extra.get("mid") or self._mid
        dfid = extra.get("dfid") or "-"
        userid = int(account.get("uid") or 0)
        token = account.get("token") or ""
        alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
        aes = "".join(random.choice(alphabet) for _ in range(6))
        md5 = hashlib.md5(aes.encode()).hexdigest()
        aes_key, aes_iv = md5[:16], md5[16:32]
        clienttime = int(time.time())
        key = hashlib.md5(f"{KG_APPID}{KG_APPKEY}{KG_CLIENTVER}{clienttime}".encode()).hexdigest().lower()
        pub = RSA.import_key(KG_PUBLIC_KEY)
        portrait = json.dumps({"aes": aes, "uid": userid, "token": token}, separators=(",", ":"))
        p = PKCS1_v1_5.new(pub).encrypt(portrait.encode("utf-8")).hex().upper()
        params = {"appid": KG_APPID, "clientver": KG_CLIENTVER, "mid": mid,
                  "clienttime": clienttime, "key": key, "dfid": dfid, "p": p}
        body = self._aes_encrypt(json.dumps(data_obj, separators=(",", ":")), aes_key, aes_iv)
        headers = {
            "x-router": "cloudlist.service.kugou.com", "dfid": dfid,
            "clienttime": str(clienttime), "mid": mid, "kg-rc": "1",
            "kg-thash": "5d816a0", "kg-rec": "1",
            "kg-rf": "B9EDA08A64250DEFFBCADDEE00F8F25F",
            "Content-Type": "application/json;charset=utf-8",
            "User-Agent": "Android15-1070-11083-46-0-DiscoveryDRADProtocol-wifi",
        }
        r = self.s.post("https://gateway.kugou.com" + path, params=params, data=body,
                        headers=headers, timeout=20)
        raw = r.content
        try:
            text = self._aes_decrypt(raw, aes_key, aes_iv).decode("utf-8", errors="ignore")
            return json.loads(text)
        except Exception:
            pass
        try:
            return json.loads(raw.decode("utf-8", errors="ignore"))
        except Exception:
            raise ImportError_("酷狗返回数据无法解析")

    def playlists(self, account):
        userid = int(account.get("uid") or 0)
        token = account.get("token") or ""
        out, seen = [], set()
        for page in range(1, 6):
            try:
                j = self._cloudlist_call(account, "/v7/get_all_list", {
                    "userid": userid, "token": token, "total_ver": 979,
                    "type": 2, "page": page, "pagesize": 100,
                })
            except Exception as e:  # noqa: BLE001
                if page == 1:
                    raise ImportError_(f"读取酷狗歌单失败：{e}")
                break
            status = j.get("status")
            if status not in (1, None):
                msg = j.get("error") or j.get("errmsg") or j.get("message") or f"status={status}"
                if page == 1:
                    raise ImportError_(f"读取酷狗歌单失败（{msg}），登录可能已过期，请重新扫码")
                break
            data = j.get("data") or {}
            items = None
            if isinstance(data, dict):
                for k in ("info", "list", "playlists", "lists"):
                    v = data.get(k)
                    if isinstance(v, list):
                        items = v
                        break
            elif isinstance(data, list):
                items = data
            items = items or []
            for it in items:
                if not isinstance(it, dict):
                    continue
                pid = it.get("listid") or it.get("list_id") or it.get("id") or it.get("global_collection_id")
                if not pid:
                    continue
                pid = str(pid)
                if pid in seen:
                    continue
                seen.add(pid)
                out.append({
                    "pl_id": pid,
                    "name": it.get("listname") or it.get("name") or it.get("list_name") or "未命名歌单",
                    "creator": it.get("username") or it.get("nickname") or account.get("nickname") or "",
                    "count": int(it.get("songcount") or it.get("song_count") or it.get("count") or 0),
                    "cover": it.get("pic") or it.get("imgurl") or "",
                })
            if len(items) < 100:
                break
        return out

    def _gateway_songs(self, account, pl_id):
        extra = account.get("extra") or {} if account else {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except ValueError:
                extra = {}
        mid = extra.get("mid") or self._mid
        dfid = extra.get("dfid") or "-"
        p = {
            "dfid": dfid, "mid": mid, "uuid": "-", "appid": KG_APPID,
            "clientver": KG_CLIENTVER, "clienttime": int(time.time()),
            "area_code": 1, "begin_idx": 0, "plat": 1, "type": 1, "mode": 1,
            "personal_switch": 1, "extend_fields": "abtags,hot_cmt,popularization",
            "pagesize": 300, "global_collection_id": str(pl_id),
        }
        if account and account.get("token") and account.get("uid"):
            p["token"] = account["token"]
            p["userid"] = account["uid"]
        p["signature"] = _kg_android_sign(p)
        r = self.s.get("https://gateway.kugou.com/pubsongs/v2/get_other_list_file_nofilt",
                       params=p, headers={
                           "User-Agent": "Android15-1070-11083-46-0-DiscoveryDRADProtocol-wifi",
                           "dfid": dfid, "mid": mid, "clienttime": str(p["clienttime"]),
                           "kg-rc": "1", "kg-thash": "5d816a0", "kg-rec": "1",
                           "kg-rf": "B9EDA08A64250DEFFBCADDEE00F8F25F",
                       }, timeout=20)
        d = _resp_json(r)
        data = d.get("data") or {}
        items = None
        if isinstance(data, dict):
            for k in ("info", "songs", "list", "file"):
                v = data.get(k)
                if isinstance(v, list):
                    items = v
                    break
        songs = []
        for it in items or []:
            if not isinstance(it, dict):
                continue
            s = _kg_parse_song(it)
            if s["title"]:
                songs.append(s)
        return {"name": "", "creator": "", "songs": songs}

    def _mobile_special(self, pl_id):
        last_err = None
        for scheme in ("https", "http"):
            try:
                r = self.s.get(f"{scheme}://mobilecdn.kugou.com/api/v3/special/song", params={
                    "specialid": str(pl_id), "page": 1, "pagesize": 300, "version": 8000,
                }, timeout=15)
                d = _resp_json(r)
                data = d.get("data") or {}
                items = data.get("info") if isinstance(data, dict) else None
                songs = []
                for it in items or []:
                    if not isinstance(it, dict):
                        continue
                    s = _kg_parse_song(it)
                    if s["title"]:
                        songs.append(s)
                if songs:
                    return {"name": self._special_name(pl_id), "creator": "", "songs": songs}
            except Exception as e:  # noqa: BLE001
                last_err = e
                continue
        if last_err:
            raise ImportError_(f"获取酷狗歌单歌曲失败：{last_err}")
        raise ImportError_("酷狗歌单不存在或无权访问")

    def _special_name(self, pl_id):
        try:
            r = self.s.get(f"https://www.kugou.com/yy/special/single/{pl_id}.html",
                           headers={"User-Agent": UA_PC}, timeout=10)
            html = r.content.decode("utf-8", errors="ignore")
            m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
            if m:
                t = re.sub(r"\s+", " ", m.group(1)).strip()
                t = re.sub(r"[-_|].*(酷狗音乐|酷狗).*$", "", t).strip()
                if t:
                    return t
        except Exception:
            pass
        return f"酷狗歌单 {pl_id}"

    def songs(self, account, pl_id):
        # 1) 登录用户的歌单优先走网关歌单文件接口（私有歌单也能取）
        if account:
            try:
                res = self._gateway_songs(account, pl_id)
                if res["songs"]:
                    if not res["name"]:
                        res["name"] = self._special_name(pl_id)
                    res["creator"] = res.get("creator") or account.get("nickname") or ""
                    return res
            except Exception:
                pass
        # 2) 公开歌单接口（匿名可用）
        return self._mobile_special(pl_id)


# ───────────────────────── 汽水音乐 ─────────────────────────

def _find_values(obj, keys, depth=0):
    """在嵌套 dict/list 里找第一个命中的 key 值（应对接口字段变动）。"""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] not in (None, ""):
                return obj[k]
        for v in obj.values():
            got = _find_values(v, keys, depth + 1)
            if got is not None:
                return got
    elif isinstance(obj, list):
        for v in obj:
            got = _find_values(v, keys, depth + 1)
            if got is not None:
                return got
    return None


class QishuiAdapter:
    key = "qishui"
    name = "汽水音乐"

    def __init__(self):
        self.s = _new_session()
        self._qr_s = None
        self._iid = "27960026095955"

    def _pc_headers(self, cookie=""):
        h = {"User-Agent": "LunaPC/3.0.0(290101097)",
             "Content-Type": "application/json; charset=utf-8"}
        if cookie:
            h["Cookie"] = cookie
        return h

    # ── 扫码登录 ──
    def qr_start(self):
        s = _new_session()
        self._qr_s = s
        q = {
            "passport_jssdk_version": "2.4.13", "passport_jssdk_type": "normal",
            "is_from_ttaccountsdk": "1", "aid": "386088",
            "next": "https://api.qishui.com", "need_logo": "false",
            "need_short_url": "false", "is_new_login": "1",
        }
        r = s.get("https://api.qishui.com/passport/web/get_qrcode/", params=q, timeout=15)
        d = _resp_json(r)
        data = d.get("data") or {}
        token = data.get("token")
        if not token:
            raise ImportError_("获取汽水音乐登录二维码失败，请检查网络后重试")
        # 不要用接口返回的 qrcode 图（内容指向已废弃的 sdk-next 页，扫码会 404）：
        # 官方 PC 客户端 3.7+ 的二维码内容是 light/invoke/scan_login 页面，且必须用「汽水音乐」App 的扫一扫。
        scan_url = "https://bff-pc.qishui.com/light/invoke/scan_login?" + urlencode({
            "token": token, "os": "Windows", "computer_name": "Windows-PC",
        })
        return {"png": make_qr_png(scan_url, box_size=5, border=3), "state": {"token": token},
                "hint": "请用【汽水音乐】App 扫码：打开 App → 右上角搜索 → 点搜索框右侧「扫一扫」并确认登录（抖音 App 的扫一扫无效）"}

    def qr_poll(self, state):
        s = self._qr_s or _new_session()
        token = state.get("token", "")
        q = {
            "need_logo": "false", "need_short_url": "false", "is_frontier": "true",
            "token": token, "is_new_login": "1", "next": "https://api.qishui.com",
        }
        b = {
            "passport_jssdk_version": "2.4.13", "passport_jssdk_type": "normal",
            "is_from_ttaccountsdk": "1", "aid": "386088", "iid": self._iid,
        }
        # 会话 Cookie（passport_csrf_token 等）原样带上；官方 PC 客户端还会把
        # passport_csrf_token 镜像到 x-tt-passport-csrf-token 头，缺了容易被判签名异常。
        cookie_map = {}
        try:
            cookie_map.update({k: v for k, v in (s.cookies.get_dict() or {}).items() if v})
        except Exception:
            pass
        h = {"User-Agent": UA_PC,
             "Content-Type": "application/x-www-form-urlencoded",
             "Accept": "application/json, text/javascript"}
        csrf = cookie_map.get("passport_csrf_token") or cookie_map.get("passport_csrf_token_default") or ""
        if csrf:
            h["x-tt-passport-csrf-token"] = csrf
        r = s.post("https://api.qishui.com/passport/web/check_qrconnect/", params=q, data=b,
                   headers=h, timeout=15)
        d = _resp_json(r)
        data = d.get("data") or {}
        # 错误码可能在外层（message=error）或 data 层
        err_code = data.get("error_code")
        if err_code in (None, ""):
            err_code = d.get("error_code")
        try:
            err_code = int(err_code or 0)
        except (TypeError, ValueError):
            err_code = 0
        st = str(data.get("status") or "").lower()
        desc = str(data.get("description") or (d.get("message") if d.get("message") not in (None, "", "success") else "") or "")
        # 收集登录 Cookie：会话 jar + 响应体里的 session_cookie + Set-Cookie 的 sessionid 系
        for k, v in _resp_cookies(r).items():
            if v:
                cookie_map[k] = v
        sc_body = data.get("session_cookie") or data.get("cookie") or ""
        if isinstance(sc_body, str) and sc_body:
            for part in sc_body.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k.strip() and v.strip():
                        cookie_map[k.strip()] = v.strip()
        sc_hdr = r.headers.get("set-cookie", "") or ""
        for nm in ("sessionid", "sessionid_ss", "sid_guard", "sid_tt"):
            val = _cookie_val(r, nm) or _cookie_from_header(sc_hdr, nm)
            if val:
                cookie_map[nm] = val
        has_sid = any(cookie_map.get(nm) for nm in ("sessionid", "sessionid_ss", "sid_guard", "sid_tt"))

        if err_code == 2046:
            return {"status": "error", "message": "汽水音乐要求二次身份验证（2046），当前无法完成扫码登录；请改用「导入歌单」粘贴歌单分享链接"}
        if err_code == 2156:
            return {"status": "error", "message": f"汽水音乐安全校验未通过（错误码 2156 {desc}）。可稍后重试，或改用「导入歌单」粘贴歌单分享链接"}
        if st in ("scanned", "2", "scanned_waiting_confirm"):
            return {"status": "scanned", "message": "已扫码，请在汽水音乐 App 上点「确认登录」"}
        if st in ("expired", "expire", "timeout", "4") or err_code == 2:
            return {"status": "expired", "message": "二维码已失效，请点击「刷新二维码」"}
        if st in ("canceled", "cancelled", "refused", "5"):
            return {"status": "canceled", "message": "已取消登录，可重新扫码"}
        confirmed = (
            st in ("confirmed", "3", "success", "ok", "logged_in")
            or bool(data.get("logged_in"))
            or bool(sc_body)
        )
        if confirmed:
            # 兼容：部分版本把 sessionid 直接放在响应体 data.sessionid / data.auth.sessionid
            auth_d = data.get("auth") if isinstance(data.get("auth"), dict) else {}
            raw_sid = data.get("sessionid") or auth_d.get("sessionid") or ""
            if isinstance(raw_sid, str) and raw_sid and "=" not in raw_sid:
                cookie_map.setdefault("sessionid", raw_sid)
            # 关键：sessionid 系 Cookie 通常不在响应体里，而是确认回调 redirect_url 那一跳的 Set-Cookie。
            # 不跟随官方回调域名收割，就会出现「手机显示登录成功，电脑端却拿不到登录态」。
            redirect_url = str(data.get("redirect_url") or "")
            if not has_sid and redirect_url:
                self._harvest_login_cookies(s, redirect_url, cookie_map)
                has_sid = any(cookie_map.get(nm) for nm in ("sessionid", "sessionid_ss", "sid_guard", "sid_tt"))
            if not has_sid:
                hint = "" if redirect_url else "（平台未返回登录回调地址，可能被风控）"
                return {"status": "error",
                        "message": f"汽水音乐已确认登录，但没拿到登录凭据{hint}，请重试或改用歌单分享链接导入"}
            cookie = "; ".join(f"{k}={v}" for k, v in cookie_map.items() if v)
            acct = self._me(cookie)
            return {"status": "confirmed", "account": acct}
        if err_code not in (0, 7):  # 7 是限流冷却，按等待处理
            tail = f"：{desc}" if desc else ""
            return {"status": "error", "message": f"汽水音乐登录失败（错误码 {err_code}{tail}）"}
        return {"status": "waiting", "message": "等待扫码…"}

    def _harvest_login_cookies(self, s, redirect_url, cookie_map):
        """确认登录后跟一跳官方 redirect_url，从 Set-Cookie / 会话 jar 收割 sessionid 系 Cookie。"""
        try:
            u = urlparse(redirect_url)
        except Exception:
            return
        if u.scheme != "https" or u.hostname not in ("api.qishui.com", "bff-pc.qishui.com"):
            return  # 只跟官方回调域名，避免把会话凭据发往未知站点
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookie_map.items() if v)
        h = {"User-Agent": UA_PC, "Accept": "application/json, text/javascript",
             "Referer": "https://www.qishui.com/"}
        if cookie_str:
            h["Cookie"] = cookie_str
        if u.hostname == "api.qishui.com":
            csrf = cookie_map.get("passport_csrf_token") or cookie_map.get("passport_csrf_token_default") or ""
            if csrf:
                h["x-tt-passport-csrf-token"] = csrf
        try:
            r = s.get(redirect_url, headers=h, allow_redirects=True, timeout=15)
        except Exception:
            return
        hops = list(getattr(r, "history", None) or []) + [r]
        for hop in hops:
            for k, v in _resp_cookies(hop).items():
                if v:
                    cookie_map[k] = v
        try:
            for k, v in (s.cookies.get_dict() or {}).items():
                if v:
                    cookie_map[k] = v
        except Exception:
            pass

    def _me(self, cookie):
        uid, nick = "", ""
        try:
            r = self.s.get("https://api.qishui.com/luna/pc/me", params={"aid": "386088"},
                          headers=self._pc_headers(cookie), timeout=15)
            d = _resp_json(r)
            uid = str(_find_values(d, ["uid", "user_id", "userId", "id", "open_id"]) or "")
            nick = str(_find_values(d, ["nickname", "nick_name", "user_name", "username", "name"]) or "")
        except Exception:
            pass
        if not uid:
            uid = hashlib.md5(cookie.encode()).hexdigest()[:12]
        return {"platform": "qishui", "uid": uid,
                "nickname": nick or f"汽水音乐用户{uid[:8]}",
                "token": cookie, "extra": {"iid": self._iid}}

    # ── 歌单 ──
    def playlists(self, account):
        cookie = account.get("token") or ""
        extra = account.get("extra") or {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except ValueError:
                extra = {}
        r = self.s.get("https://api.qishui.com/luna/pc/me/playlist", params={
            "aid": "386088", "iid": extra.get("iid") or self._iid,
            "version_code": "30020100",
        }, headers=self._pc_headers(cookie), timeout=15)
        d = _resp_json(r)
        items = d.get("playlists")
        if not isinstance(items, list):
            items = _find_values(d, ["playlists"]) or []
        out, seen = [], set()
        for it in items:
            if not isinstance(it, dict):
                continue
            pid = str(it.get("id") or it.get("playlist_id") or it.get("playlistId") or "")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            owner = it.get("owner") or it.get("creator") or {}
            if isinstance(owner, dict):
                owner = owner.get("nickname") or owner.get("name") or ""
            out.append({
                "pl_id": pid,
                "name": it.get("name") or it.get("title") or it.get("playlist_name") or "未命名歌单",
                "creator": owner or account.get("nickname") or "",
                "count": int(it.get("count_tracks") or it.get("track_count")
                             or it.get("song_count") or it.get("count") or 0),
                "cover": "",
            })
        if not out:
            raise ImportError_("读取汽水音乐歌单失败，登录可能已过期，请重新扫码")
        return out

    def songs(self, account, pl_id):
        # 汽水歌单曲目走分享页 SSR 数据（公开歌单匿名可用）
        r = self.s.get("https://music.douyin.com/qishui/share/playlist",
                       params={"playlist_id": str(pl_id)},
                       headers={"User-Agent": UA_MOBILE}, timeout=20)
        html = r.content.decode("utf-8", errors="ignore")
        idx = html.find("_ROUTER_DATA")
        if idx < 0:
            raise ImportError_("汽水音乐歌单不存在或未公开分享")
        j = html.find("{", idx)
        if j < 0:
            raise ImportError_("汽水音乐歌单数据解析失败")
        try:
            data, _end = json.JSONDecoder().raw_decode(html[j:])
        except Exception:
            raise ImportError_("汽水音乐歌单数据解析失败")
        page = (data.get("loaderData") or {}).get("playlist_page") or {}
        pi = page.get("playlistInfo") or {}
        owner = pi.get("owner") or {}
        if not owner and isinstance(pi.get("user_artist_info"), dict):
            owner = pi["user_artist_info"].get("user_brief") or {}
        songs = []
        for it in page.get("medias") or []:
            tr = ((it.get("entity") or {}).get("track") or {}) if isinstance(it, dict) else {}
            title = (tr.get("name") or "").strip()
            if not title:
                continue
            singer = "/".join(a.get("name", "") for a in (tr.get("artists") or [])
                              if isinstance(a, dict) and a.get("name"))
            dur = tr.get("duration")
            if isinstance(dur, dict):
                dur = dur.get("ms") or 0
            try:
                dur = int(dur or 0)
            except (TypeError, ValueError):
                dur = 0
            if dur > 10000:
                dur //= 1000
            songs.append({"title": title, "singer": singer,
                          "album": ((tr.get("album") or {}).get("name") or ""),
                          "duration": dur})
        return {"name": pi.get("title") or "",
                "creator": (owner.get("nickname") or owner.get("name") or "") if isinstance(owner, dict) else "",
                "songs": songs}


_ADAPTER_CLASSES = {
    "netease": NetEaseAdapter,
    "qq": QQAdapter,
    "kugou": KugouAdapter,
    "qishui": QishuiAdapter,
}

_singletons = {}
_singletons_lock = threading.Lock()


def adapter_for(platform):
    """取平台适配器单例（内部持 requests.Session / 二维码会话状态）。"""
    with _singletons_lock:
        a = _singletons.get(platform)
        if a is None:
            cls = _ADAPTER_CLASSES.get(platform)
            if cls is None:
                raise ImportError_(f"不支持的平台：{platform}")
            a = cls()
            _singletons[platform] = a
        return a


def new_qr_session(platform):
    """新建扫码登录会话（自动刷新/重试时每次新建，避免旧状态串台）。"""
    cls = _ADAPTER_CLASSES.get(platform)
    if cls is None:
        raise ImportError_(f"不支持的平台：{platform}")
    return cls()


# ───────────────────────── 歌单分享链接解析 ─────────────────────────

_URL_RE = re.compile(r"https?://[^\s，,。；;\"'<>）)】]+")
_ID_DIGITS = re.compile(r"\d{6,}")


def _normalize_url(u):
    u = u.strip().rstrip(".,;，。；）)】\"'")
    return u


def _extract_url(text):
    m = _URL_RE.search(text or "")
    return _normalize_url(m.group(0)) if m else ""


def _resolve_short_url(url, session=None, timeout=10):
    """跟随短链跳转拿到最终 URL（失败原样返回）。"""
    s = session or _new_session(mobile=True)
    try:
        r = s.get(url, allow_redirects=True, timeout=timeout,
                  headers={"User-Agent": UA_MOBILE})
        final = r.url or url
        html = r.content[:20000].decode("utf-8", errors="ignore")
        m = re.search(r'https?://[^\s"\'<>]*(?:playlist|special|taoge|playlist_id)[^\s"\'<>]*', html)
        if m and not any(k in final for k in ("playlist", "special", "taoge")):
            return m.group(0)
        return final
    except Exception:
        return url


def detect_platform(text):
    t = (text or "").lower()
    if "music.163" in t or "163cn.tv" in t or "163.com" in t:
        return "netease"
    if "qishui" in t or "douyin.com" in t:
        return "qishui"
    if "kugou.com" in t:
        return "kugou"
    if "qq.com" in t:
        return "qq"
    return ""


def _parse_platform_id(platform, target):
    """从 URL/分享口令里抠出歌单 ID；失败返回 ''。"""
    t = target or ""
    if platform == "netease":
        for pat in (r"playlist\?[^#\s]*?\bid=(\d+)", r"/playlist/(\d+)",
                    r"[?&]id=(\d+)", r"playlist/(\d+)"):
            m = re.search(pat, t, re.I)
            if m:
                return m.group(1)
    elif platform == "qq":
        for pat in (r"/playlist/(\d+)", r"taoge\.html\?[^\s]*?\bid=(\d+)",
                    r"disstid=(\d+)", r"playlist\?id=(\d+)", r"[?&]id=(\d+)"):
            m = re.search(pat, t, re.I)
            if m:
                return m.group(1)
    elif platform == "kugou":
        for pat in (r"special/single/(\d+)", r"specialid=(\d+)",
                    r"plist/list/(\d+)", r"/plist/(\d+)", r"share/playlist\?[^\s]*?\bid=(\d+)",
                    r"[?&]id=(\d+)"):
            m = re.search(pat, t, re.I)
            if m:
                return m.group(1)
    elif platform == "qishui":
        for pat in (r"playlist_id=(\d+)", r"/playlist/(\d+)", r"playlistId=(\d+)"):
            m = re.search(pat, t, re.I)
            if m:
                return m.group(1)
    # 兜底：文本里单独一串长数字（分享口令里常见）
    m = _ID_DIGITS.search(t)
    if m:
        digits = m.group(0)
        if platform == "qq" and len(digits) >= 7:
            return digits
        if platform == "kugou" and len(digits) >= 5:
            return digits
        if platform == "netease" and len(digits) >= 5:
            return digits
        if platform == "qishui" and len(digits) >= 15:
            return digits
    return ""


def parse_share_link(text, platform_hint=""):
    """解析用户粘贴的分享链接/分享口令 → (platform, playlist_id)。

    支持裸歌单 ID（配合 platform_hint）。
    """
    raw = (text or "").strip()
    if not raw:
        raise ImportError_("请先粘贴歌单分享链接，或直接输入歌单 ID")
    url = _extract_url(raw)
    platform = detect_platform(url or raw) or (platform_hint if platform_hint in _ADAPTER_CLASSES else "")
    target = url or raw
    if url and not detect_platform(url):
        # 短链：先跟随跳转再判断
        final = _resolve_short_url(url)
        target = final or url
        platform = detect_platform(final) or platform
    if url and platform and not _parse_platform_id(platform, target):
        # 有些短链首次没跳到带 ID 的地址，再跟随一次
        final = _resolve_short_url(url)
        if final and final != target:
            target = final
            platform = detect_platform(final) or platform
    if not url and raw.isdigit():
        platform = platform_hint or platform
        if not platform:
            raise ImportError_("只输入歌单 ID 时，请先在上方选择平台")
        return platform, raw
    if not platform:
        raise ImportError_("没认出这是哪个平台的歌单链接，支持：网易云音乐、QQ音乐、酷狗音乐、汽水音乐")
    pl_id = _parse_platform_id(platform, target)
    if not pl_id:
        raise ImportError_("没能从链接里找到歌单 ID，请在音乐 App 里重新复制完整的歌单分享链接")
    return platform, pl_id


def fetch_shared_playlist(platform, pl_id):
    """匿名取公开歌单（名称/创建者/歌曲列表）。"""
    ad = adapter_for(platform)
    res = ad.songs(None, pl_id)
    res["songs"] = [s for s in (res.get("songs") or []) if s.get("title")]
    if not res["songs"]:
        raise ImportError_("这个歌单里没有取到歌曲，可能歌单为空/已下架/仅自己可见")
    if not res.get("name"):
        res["name"] = f"{PLATFORM_NAMES.get(platform, platform)}歌单 {pl_id}"
    return res


# ───────────────────────── 本地歌单库（多用户管理） ─────────────────────────

class PlaylistStore:
    """playlists.db：accounts / playlists / songs 三级，多用户多平台共存。"""

    def __init__(self, db_path):
        self.db_path = db_path
        d = os.path.dirname(db_path)
        if d:
            os.makedirs(d, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    uid TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    token TEXT NOT NULL DEFAULT '',
                    extra TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(platform, uid)
                );
                CREATE TABLE IF NOT EXISTS playlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL DEFAULT 0,
                    platform TEXT NOT NULL,
                    pl_id TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    creator TEXT NOT NULL DEFAULT '',
                    song_count INTEGER NOT NULL DEFAULT 0,
                    cover TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(account_id, platform, pl_id)
                );
                CREATE TABLE IF NOT EXISTS songs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    playlist_id INTEGER NOT NULL,
                    idx INTEGER NOT NULL DEFAULT 0,
                    title TEXT NOT NULL DEFAULT '',
                    singer TEXT NOT NULL DEFAULT '',
                    album TEXT NOT NULL DEFAULT '',
                    duration INTEGER NOT NULL DEFAULT 0,
                    matched INTEGER NOT NULL DEFAULT 0,
                    ktv_song_id TEXT NOT NULL DEFAULT '',
                    UNIQUE(playlist_id, idx)
                );
                CREATE INDEX IF NOT EXISTS idx_pl_songs ON songs(playlist_id, idx);
                CREATE INDEX IF NOT EXISTS idx_pl_account ON playlists(account_id);
            """)
            self._conn.commit()

    def close(self):
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    # ── 账号 ──
    def upsert_account(self, account):
        platform = account["platform"]
        uid = str(account["uid"])
        nickname = account.get("nickname") or ""
        token = account.get("token") or ""
        extra = account.get("extra") or {}
        if not isinstance(extra, str):
            extra = json.dumps(extra, ensure_ascii=False)
        with self._lock:
            cur = self._conn.execute(
                "SELECT id FROM accounts WHERE platform=? AND uid=?", (platform, uid))
            row = cur.fetchone()
            if row:
                self._conn.execute(
                    "UPDATE accounts SET nickname=?, token=?, extra=? WHERE id=?",
                    (nickname, token, extra, row["id"]))
                aid = row["id"]
            else:
                cur = self._conn.execute(
                    "INSERT INTO accounts(platform, uid, nickname, token, extra, created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (platform, uid, nickname, token, extra, int(time.time())))
                aid = cur.lastrowid
            self._conn.commit()
        return aid

    def list_accounts(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM accounts ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]

    def get_account(self, account_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        return dict(row) if row else None

    def delete_account(self, account_id):
        with self._lock:
            self._conn.execute(
                "DELETE FROM songs WHERE playlist_id IN "
                "(SELECT id FROM playlists WHERE account_id=?)", (account_id,))
            self._conn.execute("DELETE FROM playlists WHERE account_id=?", (account_id,))
            self._conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
            self._conn.commit()

    def account_token(self, account_id):
        acc = self.get_account(account_id)
        return acc.get("token", "") if acc else ""

    # ── 歌单 ──
    def upsert_playlist(self, account_id, platform, pl_id, name="", creator="",
                        song_count=0, cover="", updated_at=None):
        account_id = int(account_id or 0)
        pl_id = str(pl_id)
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM playlists WHERE account_id=? AND platform=? AND pl_id=?",
                (account_id, platform, pl_id)).fetchone()
            if row:
                self._conn.execute(
                    "UPDATE playlists SET name=?, creator=?, song_count=?, cover=?, updated_at=? "
                    "WHERE id=?",
                    (name or "", creator or "", int(song_count or 0), cover or "",
                     int(updated_at or time.time()), row["id"]))
                pid = row["id"]
            else:
                cur = self._conn.execute(
                    "INSERT INTO playlists(account_id, platform, pl_id, name, creator, "
                    "song_count, cover, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (account_id, platform, pl_id, name or "", creator or "",
                     int(song_count or 0), cover or "", int(updated_at or time.time())))
                pid = cur.lastrowid
            self._conn.commit()
        return pid

    def list_playlists(self, account_id=None):
        sql = ("SELECT p.*, a.nickname AS account_nickname, a.platform AS account_platform "
               "FROM playlists p LEFT JOIN accounts a ON a.id=p.account_id ")
        args = ()
        if account_id is not None:
            sql += "WHERE p.account_id=? "
            args = (int(account_id),)
        sql += "ORDER BY p.account_id ASC, p.id ASC"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def get_playlist(self, playlist_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT p.*, a.nickname AS account_nickname FROM playlists p "
                "LEFT JOIN accounts a ON a.id=p.account_id WHERE p.id=?",
                (int(playlist_id),)).fetchone()
        return dict(row) if row else None

    def delete_playlist(self, playlist_id):
        with self._lock:
            self._conn.execute("DELETE FROM songs WHERE playlist_id=?", (int(playlist_id),))
            self._conn.execute("DELETE FROM playlists WHERE id=?", (int(playlist_id),))
            self._conn.commit()

    def rename_playlist(self, playlist_id, name):
        with self._lock:
            self._conn.execute("UPDATE playlists SET name=? WHERE id=?",
                               ((name or "").strip() or "未命名歌单", int(playlist_id)))
            self._conn.commit()

    # ── 曲目 ──
    def replace_songs(self, playlist_id, songs):
        playlist_id = int(playlist_id)
        with self._lock:
            self._conn.execute("DELETE FROM songs WHERE playlist_id=?", (playlist_id,))
            self._conn.executemany(
                "INSERT INTO songs(playlist_id, idx, title, singer, album, duration, "
                "matched, ktv_song_id) VALUES(?,?,?,?,?,?,0,'')",
                [(playlist_id, i, s.get("title") or "", s.get("singer") or "",
                  s.get("album") or "", int(s.get("duration") or 0))
                 for i, s in enumerate(songs)])
            self._conn.commit()

    def get_songs(self, playlist_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM songs WHERE playlist_id=? ORDER BY idx ASC",
                (int(playlist_id),)).fetchall()
        return [dict(r) for r in rows]

    def update_match(self, playlist_id, idx, matched, ktv_song_id=""):
        with self._lock:
            self._conn.execute(
                "UPDATE songs SET matched=?, ktv_song_id=? WHERE playlist_id=? AND idx=?",
                (int(matched), str(ktv_song_id or ""), int(playlist_id), int(idx)))
            self._conn.commit()

    def reset_matches(self, playlist_id):
        with self._lock:
            self._conn.execute(
                "UPDATE songs SET matched=0, ktv_song_id='' WHERE playlist_id=?",
                (int(playlist_id),))
            self._conn.commit()

    def count_songs(self, playlist_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c, SUM(CASE WHEN matched=1 THEN 1 ELSE 0 END) AS m "
                "FROM songs WHERE playlist_id=?", (int(playlist_id),)).fetchone()
        return int(row["c"] or 0), int(row["m"] or 0)

    def stats(self):
        with self._lock:
            a = self._conn.execute("SELECT COUNT(*) AS c FROM accounts").fetchone()["c"]
            p = self._conn.execute("SELECT COUNT(*) AS c FROM playlists").fetchone()["c"]
            s = self._conn.execute("SELECT COUNT(*) AS c FROM songs").fetchone()["c"]
            m = self._conn.execute("SELECT COUNT(*) AS c FROM songs WHERE matched=1").fetchone()["c"]
        return {"accounts": int(a), "playlists": int(p), "songs": int(s), "matched": int(m)}


# ───────────────────────── 曲库匹配 ─────────────────────────

_BRACKET_RE = re.compile(r"[\(（\[【\{].*?[\)）\]】\}]")
_FEAT_RE = re.compile(r"\b(feat|ft|featuring)\b.*$", re.I)
_TITLE_NOISE = re.compile(
    r"(高清|高质版|高音质|无损|完整版|官方版|现场版|live|伴奏|纯音乐|remix|dj版|"
    r"电影|电视剧|主题曲|插曲|片尾曲|版)$", re.I)


def normalize_title(t):
    t = (t or "").strip().lower()
    t = _BRACKET_RE.sub(" ", t)
    t = _FEAT_RE.sub(" ", t)
    t = re.sub(r"[\s\-_·•'\"’“”.,，。!！?？~～&＆()（）\[\]【】]+", "", t)
    # 去掉尾部常见修饰词（最多去两层）
    for _ in range(2):
        nt = _TITLE_NOISE.sub("", t).strip()
        if nt == t or not nt:
            break
        t = nt
    return t


def _singer_set(s):
    if isinstance(s, (list, tuple)):
        parts = s
    else:
        parts = re.split(r"[、/&,，;；]|\s+", s or "")
    out = set()
    for p in parts:
        p = re.sub(r"[\s\-_·•'\"’“”]+", "", str(p).lower())
        p = re.sub(r"^[\d]+", "", p)  # 去掉 "周杰伦" 这种噪声很少，编号歌手忽略
        if p and p not in ("未知歌手", "群星", "variousartists"):
            out.add(p)
    return out


class CatalogMatcher:
    """曲库匹配器：先用「规范化歌名 → 歌曲 ID」全库索引秒配，再用搜索兜底。

    索引构建一次（约 4~6 秒，714 万行级别的库也只用 1.5 秒取数 + 3 秒规范化），
    之后整张歌单匹配只需零点几秒；索引挂在控制器上跨歌单复用。
    """

    def __init__(self):
        self.by_title = None
        self._songs = {}

    def ensure_index(self, db):
        if self.by_title is not None:
            return
        idx = {}
        try:
            rows = db.all_song_names()
        except Exception:
            rows = []
        for sid, name in rows:
            k = normalize_title(name)
            if k:
                idx.setdefault(k, []).append(sid)
        self.by_title = idx

    def _song(self, db, sid):
        if sid in self._songs:
            return self._songs[sid]
        s = None
        try:
            s = db.song_by_id(sid)
        except Exception:
            s = None
        if s:
            self._songs[sid] = s
        return s

    def match(self, db, title, singer, _cache=None):
        nt = normalize_title(title)
        if not nt:
            return None
        if _cache is not None and nt in _cache:
            return _cache[nt]
        self.ensure_index(db)
        ns = _singer_set(singer)
        best, best_score = None, 0.0

        def consider(c, exact):
            nonlocal best, best_score
            ct = normalize_title(c.get("title", ""))
            if not ct:
                return
            if nt == ct:
                score = 100.0
            elif nt in ct or ct in nt:
                score = 60.0
            else:
                return
            cs = _singer_set(c.get("singer", ""))
            if ns & cs:
                score += 40.0
            elif ns and cs:
                # 歌手对不上：同名歌降权但保留（曲库常只有翻唱版，KTV 也能点），
                # 包含匹配则直接降到底（不可信）
                score -= 15.0 if nt == ct else 30.0
            score += min(int(c.get("hotScore") or 0), 500000) / 100000.0
            if score > best_score:
                best, best_score = c, score

        for sid in self.by_title.get(nt) or []:
            c = self._song(db, sid)
            if c:
                consider(c, exact=True)
        # 没有同名歌时，用搜索做包含匹配（歌名多了前缀/后缀修饰的情况）
        if best_score < 85.0 and 2 <= len(nt) <= 12:
            kw = _BRACKET_RE.sub(" ", (title or "").strip())
            kw = re.sub(r"\s+", " ", kw).strip(" -_") or nt
            try:
                cands = db.search_songs(kw, 0, 8)
            except Exception:
                cands = []
            for c in cands:
                consider(c, exact=False)
        # 同名（≥85，含仅翻唱版）或 包含+歌手命中（≥100）都算可点播
        result = best if best_score >= 85.0 else None
        if _cache is not None:
            _cache[nt] = result
        return result


def match_playlist_songs(db, store, playlist_id, on_progress=None, stop_event=None,
                         matcher=None):
    """把某歌单里未匹配的歌逐条匹配到曲库并写回 store（可在后台线程调用）。"""
    matcher = matcher or CatalogMatcher()
    matcher.ensure_index(db)
    songs = store.get_songs(playlist_id)
    cache = {}
    total = len(songs)
    for i, s in enumerate(songs):
        if stop_event is not None and stop_event.is_set():
            break
        if s.get("matched"):
            if on_progress:
                on_progress(i + 1, total, s)
            continue
        found = matcher.match(db, s.get("title", ""), s.get("singer", ""), _cache=cache)
        if found:
            store.update_match(playlist_id, s["idx"], 1, found.get("id", ""))
            s["matched"], s["ktv_song_id"] = 1, found.get("id", "")
        else:
            store.update_match(playlist_id, s["idx"], 2, "")
            s["matched"] = 2
        if on_progress:
            on_progress(i + 1, total, s)
    return songs
