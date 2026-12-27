#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6 自定义版冒烟测试：按钮皮肤 / 全屏顶部信息浮层 / 我的缓存页签。

所有运行数据写到临时目录（隔离用户真实 config/state/history），
曲库 muse.db 复制一份进临时目录，缓存目录只读引用真实目录做列表验证。
"""
import os
import re
import shutil
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.abspath(__file__))
os.environ["PATH"] = BASE + os.pathsep + os.environ.get("PATH", "")
os.environ.setdefault("MAIDONG_MPV_VO", "null")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if hasattr(os, "add_dll_directory"):
    try:
        os.add_dll_directory(BASE)
    except OSError:
        pass

REAL_DATA = os.path.join(os.environ.get("LOCALAPPDATA", ""), "MaidongKTVWin")
REAL_CACHE = os.path.join(REAL_DATA, "cloud-song")
try:
    import json
    with open(os.path.join(REAL_DATA, "config.json"), "r", encoding="utf-8") as f:
        REAL_CACHE = json.load(f).get("cache_dir") or REAL_CACHE
except Exception:
    pass

tmp_root = tempfile.mkdtemp(prefix="maidong_smoke_")
fake_local = os.path.join(tmp_root, "localappdata")
fake_data = os.path.join(fake_local, "MaidongKTVWin")
os.makedirs(fake_data, exist_ok=True)
real_db = os.path.join(REAL_DATA, "muse.db")
have_db = os.path.isfile(real_db)
if have_db:
    shutil.copy2(real_db, os.path.join(fake_data, "muse.db"))
os.environ["LOCALAPPDATA"] = fake_local

sys.path.insert(0, BASE)
import maidong_core as core  # noqa: E402
import maidong_win as win  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        FAILS.append(msg)


def spin(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def main():
    # 1) 皮肤 QSS：所有占位符都有值、按钮渐变生效
    for name in win.SKIN_NAMES:
        qss = win.skin_stylesheet(name)
        left = re.findall(r"@[A-Z0-9_]+@", qss)
        check(not left, f"皮肤[{name}] QSS 无未替换占位符 {left[:3]}")
        check("qlineargradient" in qss and "border-radius:12px" in qss,
              f"皮肤[{name}] 按钮渐变+大圆角样式生效")

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)

    # 不启动 mpv/曲库自动下载，只验证界面逻辑
    def _stub_init(self):
        self.controller.db.open()
        self._refresh_cache_table()

    win.MainWindow._init_player_and_db = _stub_init

    cfg = win.load_config()
    cfg["auto_update_check"] = False
    cfg["auto_random"] = False
    cfg["cache_dir"] = REAL_CACHE
    controller = win.Controller(cfg)
    window = win.MainWindow(controller)
    window.show()
    spin(app, 0.5)

    # 2) 页签
    names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    check("我的缓存" in names, f"页签包含「我的缓存」: {names}")
    check(names.index("我的缓存") == names.index("本地") + 1, "「我的缓存」紧跟在「本地」之后")

    # 3) 我的缓存页签：列出缓存文件并反查曲库
    files = window._scan_cache_files()
    window._refresh_cache_table()
    spin(app, 0.1)
    rows = window.cache_table.rowCount()
    check(rows == len(files), f"缓存表行数={rows} 与磁盘文件数={len(files)} 一致")
    check(rows > 0, "缓存表非空（本机已有下载过的歌）")
    titles, singers = [], []
    for r in range(min(rows, 5)):
        titles.append(window.cache_table.item(r, 0).text())
        singers.append(window.cache_table.item(r, 1).text())
    print("      示例:", list(zip(titles, singers)), flush=True)
    if have_db:
        known = sum(1 for s in singers if s and s != "未知歌手")
        check(known >= 1, f"曲库反查生效（前 {len(singers)} 首里 {known} 首有歌手名）")
    info = window.cache_info_label.text()
    check("已缓存歌曲" in info and "MB" in info, f"缓存统计文案: {info[:60]}")

    # 搜索过滤
    kw = titles[0][:1] if titles else "a"
    window.cache_search.setText(kw)
    spin(app, 0.1)
    filtered = window.cache_table.rowCount()
    check(filtered <= rows, f"关键词「{kw}」过滤后 {filtered} 首 <= 全部 {rows} 首")
    window.cache_search.setText("")
    spin(app, 0.1)
    check(window.cache_table.rowCount() == rows, "清空关键词恢复全部缓存歌曲")

    # 选中并“立即播放”走本地文件（controller.current 被设置即可）
    first = window.cache_table.songs[0] if window.cache_table.songs else None
    if first:
        check(bool(window.controller.is_cached(first)), f"缓存歌 is_cached=True: {first.get('title')}")

    # 4) 全屏顶部信息浮层
    from maidong_win import FullscreenInfoOverlay  # noqa: F401
    ov = FullscreenInfoOverlay()
    ov.set_now_next({"title": "测试歌曲", "singer": "测试歌手"},
                    {"title": "下一首歌", "singer": "下位歌手"})
    ov.set_lyric("这是一句字幕")
    ov.follow(window)
    check("测试歌曲" in ov.lbl_now.text() and "下一首歌" in ov.lbl_next.text(),
          f"浮层正在播放/下一首文案: {ov.lbl_now.text()} | {ov.lbl_next.text()}")
    check(ov.lbl_lyric.isVisible() or ov.lbl_lyric.text() == "这是一句字幕", "浮层字幕文本已设置")
    ov.set_lyric("")
    check(ov.lbl_lyric.text() == "" and not ov.lbl_lyric.isVisible(), "空歌词自动隐藏字幕行")
    ov.close()

    window._enter_fullscreen()
    spin(app, 0.4)
    check(window._is_fullscreen and window._fs_overlay is not None, "进入全屏创建浮层")
    check(window._fs_overlay.isVisible(), "全屏浮层可见")
    window._set_fs_chrome(False)
    spin(app, 0.1)
    check(not window.ctrl_widget.isVisible() and not window._fs_overlay.isVisible(),
          "鼠标静止隐藏控制条时浮层一起隐藏")
    window._set_fs_chrome(True)
    spin(app, 0.1)
    check(window.ctrl_widget.isVisible() and window._fs_overlay.isVisible(),
          "鼠标移动后控制条与浮层一起显示")
    window._sync_overlay()
    check("正在播放" in window._fs_overlay.lbl_now.text(), "浮层文案与当前播放同步")
    window._exit_fullscreen()
    spin(app, 0.2)
    check(not window._is_fullscreen and not window._fs_overlay.isVisible(), "退出全屏隐藏浮层")

    # 5) 关窗不残留浮层
    window.close()
    spin(app, 0.3)
    check(window._fs_overlay is None, "关闭主窗口后浮层已清理")

    try:
        import sqlite3
    except Exception:
        pass
    print("\n结果:", "全部通过" if not FAILS else f"{len(FAILS)} 项失败: {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        try:
            shutil.rmtree(tmp_root, ignore_errors=True)
        except Exception:
            pass
    sys.exit(rc)
