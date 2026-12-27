#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.1 自定义版冒烟测试：
1) 「我的缓存」右键管理（菜单项 / 多选批量删除 / 确认取消 / 连带 .lrc）
2) 「歌单导入」页签（多用户多歌单管理、曲目点播、链接导入结果处理、扫码弹窗流程）

运行数据写到临时目录（隔离 config / playlists.db / 缓存目录），曲库 muse.db 复制一份。
"""
import os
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

tmp_root = tempfile.mkdtemp(prefix="maidong_smoke2_")
fake_local = os.path.join(tmp_root, "localappdata")
fake_data = os.path.join(fake_local, "MaidongKTVWin")
os.makedirs(fake_data, exist_ok=True)
real_db = os.path.join(REAL_DATA, "muse.db")
have_db = os.path.isfile(real_db)
if have_db:
    shutil.copy2(real_db, os.path.join(fake_data, "muse.db"))
fake_cache = os.path.join(tmp_root, "cache")
os.makedirs(fake_cache, exist_ok=True)
os.environ["LOCALAPPDATA"] = fake_local

sys.path.insert(0, BASE)
import maidong_core as core  # noqa: E402
import maidong_win as win  # noqa: E402
import playlist_import as plimport  # noqa: E402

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


class _Action:
    def __init__(self, text):
        self.text = text


class FakeMenu:
    """替代 QMenu：记录菜单项，exec 返回指定文本的 action（None=取消）。"""
    last = None
    next_text = None
    execs = 0

    def __init__(self, parent=None):
        self.actions = []
        self.separator_count = 0
        FakeMenu.last = self

    def addAction(self, text):
        a = _Action(text)
        self.actions.append(a)
        return a

    def addSeparator(self):
        self.separator_count += 1

    def exec(self, *args, **kwargs):
        FakeMenu.execs += 1
        if FakeMenu.next_text is None:
            return None
        for a in self.actions:
            if FakeMenu.next_text in a.text:
                return a
        return None


class FakeMB:
    Yes = 1
    No = 0
    Ok = 2
    answer = Yes
    calls = []

    @classmethod
    def question(cls, *a, **k):
        cls.calls.append(("question", a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else ""))
        return cls.answer

    @classmethod
    def warning(cls, *a, **k):
        cls.calls.append(("warning", a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else ""))
        return cls.Ok

    @classmethod
    def information(cls, *a, **k):
        cls.calls.append(("information", a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else ""))
        return cls.Ok


def item_pos(table, row):
    """表格第 row 行的视口坐标（用于右键菜单定位）。"""
    from PySide6.QtCore import QPoint
    it = table.item(row, 0)
    if it is not None:
        r = table.visualItemRect(it)
        if r.isValid() and not r.isEmpty():
            return r.center()
    hh = table.horizontalHeader().height()
    y = hh + row * table.verticalHeader().defaultSectionSize() + 10
    return QPoint(60, max(int(y), 10))


def main():
    from PySide6.QtWidgets import QApplication, QAbstractItemView
    from PySide6.QtCore import QItemSelectionModel

    app = QApplication.instance() or QApplication(sys.argv)

    def _stub_init(self):
        self.controller.db.open()
        self._refresh_cache_table()
        self._refresh_playlist_tree()

    win.MainWindow._init_player_and_db = _stub_init

    # 准备 3 个假缓存文件（不能等于公告文件大小）
    for name, size in (("测试歌曲A.ts", 1024), ("测试歌曲B.ts", 2048), ("测试歌曲C.ts", 3072)):
        with open(os.path.join(fake_cache, name), "wb") as f:
            f.write(b"\x47" * size)
    with open(os.path.join(fake_cache, "测试歌曲A.lrc"), "w", encoding="utf-8") as f:
        f.write("[00:00.00]test\n")

    cfg = win.load_config()
    cfg["auto_update_check"] = False
    cfg["auto_random"] = False
    cfg["cache_dir"] = fake_cache
    controller = win.Controller(cfg)
    controller.ensure_and_play = lambda song: None   # 不真的下载/播放
    window = win.MainWindow(controller)
    window.show()
    spin(app, 0.6)

    print("== 0. 页签与数据目录 ==", flush=True)
    names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    check("歌单导入" in names, f"页签包含「歌单导入」: {names}")
    check(names.index("歌单导入") == names.index("我的缓存") + 1, "「歌单导入」紧跟在「我的缓存」之后")
    check(os.path.dirname(win.PLAYLIST_DB_PATH) == fake_data,
          f"playlists.db 位于数据目录: {win.PLAYLIST_DB_PATH}")
    check(window.pl_platform.count() == 4,
          f"平台下拉有 4 个平台: {[window.pl_platform.itemText(i) for i in range(window.pl_platform.count())]}")

    # ============================================================
    print("\n== 1. 我的缓存：右键菜单与删除 ==", flush=True)
    from PySide6.QtCore import Qt
    check(window.cache_table.contextMenuPolicy() == Qt.CustomContextMenu, "缓存表启用自定义右键菜单")
    check(window.cache_table.selectionMode() == QAbstractItemView.ExtendedSelection,
          "缓存表支持 Ctrl/Shift 多选")
    rows = window.cache_table.rowCount()
    check(rows == 3, f"缓存表列出 3 个测试缓存文件（实际 {rows}）")

    orig_qmenu = win.QMenu
    orig_qmb = win.QMessageBox
    win.QMenu = FakeMenu
    win.QMessageBox = FakeMB
    try:
        # 选中第 0 行，右键菜单应列出 5 项
        window.tabs.setCurrentWidget(window.cache_tab)
        spin(app, 0.15)
        window.cache_table.selectRow(0)
        spin(app, 0.05)
        sel = window._cache_selected_songs()
        check(len(sel) == 1 and sel[0].get("filename") == "测试歌曲A.ts",
              f"单选映射正确: {[s.get('filename') for s in sel]}")
        FakeMenu.next_text = None  # 取消
        window._cache_menu(item_pos(window.cache_table, 0))
        texts = [a.text for a in FakeMenu.last.actions] if FakeMenu.last else []
        check(len(texts) == 5, f"单首右键菜单项: {texts}")
        check(any("立即播放" in t for t in texts) and any("点歌" in t for t in texts)
              and any("从缓存删除" in t and "首" not in t for t in texts)
              and any("打开所在文件夹" in t for t in texts) and any("复制歌名" in t for t in texts),
              "单首菜单包含 播放/点歌/删除/打开文件夹/复制歌名")
        check(os.path.isfile(os.path.join(fake_cache, "测试歌曲A.ts")), "右键取消菜单不删除文件")

        # 右键菜单 → 删除 → 确认 Yes：删掉 .ts 与同名 .lrc，并刷新表格
        FakeMenu.next_text = "从缓存删除"
        FakeMB.calls.clear()
        window._cache_menu(item_pos(window.cache_table, 0))
        spin(app, 0.1)
        check(not os.path.exists(os.path.join(fake_cache, "测试歌曲A.ts")), "菜单删除后 .ts 文件已删除")
        check(not os.path.exists(os.path.join(fake_cache, "测试歌曲A.lrc")), "菜单删除后同名 .lrc 已删除")
        check(window.cache_table.rowCount() == 2, f"删除后表格自动刷新为 2 行（实际 {window.cache_table.rowCount()}）")
        q = [c for c in FakeMB.calls if c[0] == "question"]
        check(q and "确定从缓存删除" in q[-1][2] and "歌词" in q[-1][2],
              "删除前弹出二次确认（提示含歌词说明）")
        check("已从缓存删除 1 首" in window.statusBar().currentMessage(),
              f"状态栏提示删除数量: {window.statusBar().currentMessage()}")

        # 多选两首 → 菜单文案带数量 → 取消不删 → 确认才删
        sm = window.cache_table.selectionModel()
        sm.select(window.cache_table.model().index(0, 0),
                  QItemSelectionModel.Select | QItemSelectionModel.Rows)
        sm.select(window.cache_table.model().index(1, 0),
                  QItemSelectionModel.Select | QItemSelectionModel.Rows)
        spin(app, 0.05)
        check(len(window._cache_selected_songs()) == 2, "Ctrl 多选选到 2 首")
        FakeMenu.next_text = None
        window._cache_menu(item_pos(window.cache_table, 0))
        texts = [a.text for a in FakeMenu.last.actions]
        check(any("从缓存删除选中的 2 首" in t for t in texts), f"多选时菜单文案带数量: {texts}")
        check(len(window._scan_cache_files()) == 2, "多选取消菜单不删文件")

        # 确认框选 No：不删
        FakeMB.answer = FakeMB.No
        window._delete_selected_cache()
        spin(app, 0.1)
        check(len(window._scan_cache_files()) == 2, "二次确认选「否」不删除")
        # 确认框选 Yes：两首一起删
        FakeMB.answer = FakeMB.Yes
        FakeMB.calls.clear()
        window._delete_selected_cache()
        spin(app, 0.1)
        check(len(window._scan_cache_files()) == 0, "多选确认后两首全部删除")
        check(window.cache_table.rowCount() == 0, "全部删除后表格为空")
        q = [c for c in FakeMB.calls if c[0] == "question"]
        check(q and "测试歌曲B" in q[-1][2] and "测试歌曲C" in q[-1][2],
              "多选确认文案列出两首歌名")

        # 无选中点「删除选中缓存」只提示不报错
        window.cache_table.clearSelection()
        window.cache_table.setCurrentCell(-1, -1)
        window._delete_cache_songs([])
        check("已经不在了" in window.statusBar().currentMessage(),
              f"空选择/文件不存在时不报错: {window.statusBar().currentMessage()}")
    finally:
        win.QMenu = orig_qmenu
        win.QMessageBox = orig_qmb
        FakeMenu.next_text = None
        FakeMB.answer = FakeMB.Yes

    # ============================================================
    print("\n== 2. 歌单导入：多用户多歌单管理 ==", flush=True)
    win.QMessageBox = FakeMB
    FakeMB.calls.clear()
    FakeMB.answer = FakeMB.Yes
    try:
        store = window._pl_store()
        a1 = store.upsert_account({"platform": "netease", "uid": "u100", "nickname": "小明",
                                   "token": "ck1", "extra": {"v": 1}})
        a1_again = store.upsert_account({"platform": "netease", "uid": "u100", "nickname": "小明改名",
                                         "token": "ck1b", "extra": {}})
        check(a1 == a1_again, f"同平台同 uid 重复登录是更新不是新增 (id={a1})")
        check(store.get_account(a1)["nickname"] == "小明改名", "重复登录更新昵称/token")
        a2 = store.upsert_account({"platform": "qq", "uid": "u200", "nickname": "小红", "token": "ck2"})
        check(a1 != a2, "不同平台账号各自独立")
        p_a = store.upsert_playlist(a1, "netease", "pl-a", "歌单甲", "小明改名", 3)
        p_b = store.upsert_playlist(a1, "netease", "pl-b", "歌单乙", "小明改名", 2)
        p_c = store.upsert_playlist(a2, "qq", "pl-c", "歌单丙", "小红", 4)
        p_shared = store.upsert_playlist(0, "qishui", "pl-share", "链接歌单", "网友", 1)
        store.replace_songs(p_a, [{"title": "歌A", "singer": "歌手A"}, {"title": "歌B", "singer": "歌手B"},
                                  {"title": "歌C", "singer": "歌手C"}])
        store.replace_songs(p_b, [{"title": "歌D", "singer": "歌手D"}, {"title": "歌E", "singer": "歌手E"}])
        store.replace_songs(p_c, [{"title": "x%d" % i, "singer": "y"} for i in range(4)])
        store.replace_songs(p_shared, [{"title": "链接曲", "singer": "某歌手"}])

        # 从曲库取 2 首真实歌曲做「可点播」
        ktv = []
        if have_db:
            for sid, _nm in controller.db.all_song_names()[:40]:
                s = controller.db.song_by_id(sid)
                if s:
                    ktv.append(s)
                if len(ktv) >= 2:
                    break
        check(len(ktv) >= 1, f"曲库样本可点播歌曲: {[(k.get('id'), k.get('title')) for k in ktv[:2]]}")
        sid0 = ktv[0]["id"] if ktv else ""
        sid1 = ktv[1]["id"] if len(ktv) > 1 else sid0
        store.update_match(p_a, 0, 1, sid0)
        store.update_match(p_a, 1, 1, sid1)
        store.update_match(p_a, 2, 2, "")
        for i in range(2):
            store.update_match(p_b, i, 2, "")
        for i in range(4):
            store.update_match(p_c, i, 2, "")
        store.update_match(p_shared, 0, 1, sid0)

        # 切到歌单页签 → _on_tab_changed 自动刷新
        window.tabs.setCurrentWidget(window.pl_tab)
        spin(app, 0.2)
        check(window.pl_list.count() == 7,
              f"左侧树: 2 个用户 + 3 个用户歌单 + 1 个链接分组 + 1 个链接歌单 = 7 项（实际 {window.pl_list.count()}）")
        texts = [window.pl_list.item(i).text() for i in range(window.pl_list.count())]
        check(any("小明改名" in t and "网易云" in t for t in texts)
              and any("小红" in t and "QQ" in t for t in texts), f"用户行带平台: {texts[:2]}")
        check(any("歌单甲（3 首）" in t for t in texts) and any("[汽水音乐] 链接歌单（1 首）" in t for t in texts),
              "歌单行显示 名称/首数/平台")
        info = window.pl_info_label.text()
        check("账号 2 个" in info and "歌单 4 个" in info and "曲目 10 首" in info and "可点播 3 首" in info,
              f"统计文案: {info}")
        check(window.pl_list.item(0).flags() == Qt.ItemIsEnabled, "用户行不可选中（仅作分组标题）")
        check(store.stats() == {"accounts": 2, "playlists": 4, "songs": 10, "matched": 3},
              f"store.stats: {store.stats()}")

        # 折叠/展开：用户行箭头、点击折叠隐藏其下歌单、不影响其他用户、可一键折叠全部、状态持久化
        head_a1 = window.pl_list.item(0)
        head_a2 = window.pl_list.item(3)
        head_shared = window.pl_list.item(5)
        check(head_a1.text().startswith("▾ 👤 小明改名") and "2 个歌单" in head_a1.text(),
              f"用户行带展开箭头与歌单数: {head_a1.text()}")
        check(head_shared.text().startswith("▾ 🔗 链接导入的歌单") and "1 个歌单" in head_shared.text(),
              f"链接分组行带展开箭头与歌单数: {head_shared.text()}")
        check(window.pl_fold_btn.text() == "折叠全部", "默认按钮为「折叠全部」")
        check(not window.pl_list.item(1).isHidden() and not window.pl_list.item(6).isHidden(),
              "默认展开时歌单可见")
        # 模拟鼠标点击用户行 → itemClicked 信号 → 折叠该用户歌单
        window.pl_list.itemClicked.emit(head_a1)
        spin(app, 0.05)
        check(window.pl_list.item(1).isHidden() and window.pl_list.item(2).isHidden(),
              "点击用户行后其下 2 个歌单隐藏（折叠）")
        check(head_a1.text().startswith("▸ 👤 小明改名"), f"折叠后箭头变 ▸: {head_a1.text()}")
        check(not window.pl_list.item(4).isHidden() and not window.pl_list.item(6).isHidden(),
              "折叠一个用户不影响其他用户和链接分组")
        check(window.cfg.get("pl_collapsed") == [f"acc:{a1}"],
              f"折叠状态写入配置: {window.cfg.get('pl_collapsed')}")
        check(f"acc:{a1}" in (win.load_config().get("pl_collapsed") or []), "折叠状态已持久化到 config.json")
        # 再次点击展开
        window.pl_list.itemClicked.emit(head_a1)
        spin(app, 0.05)
        check(not window.pl_list.item(1).isHidden() and head_a1.text().startswith("▾ "),
              "再次点击展开歌单并恢复箭头")
        check(window.cfg.get("pl_collapsed") == [], "展开后配置清空")
        # 折叠后再展开折叠着歌单所在分组：选中歌单自动展开该分组
        window._pl_toggle_group(f"acc:{a1}")
        spin(app, 0.05)
        check(window.pl_list.item(1).isHidden(), "toggle_group 折叠成功")
        window._refresh_playlist_tree(select_playlist_id=p_b)
        spin(app, 0.1)
        check(not window.pl_list.item(2).isHidden()
              and window.pl_list.item(0).text().startswith("▾ ")
              and f"acc:{a1}" not in window._pl_collapsed,
              "定位被折叠分组里的歌单时自动展开该分组")
        check(window.pl_list.currentItem() is not None
              and window.pl_list.currentItem().data(Qt.UserRole) == ("playlist", p_b),
              "自动展开后选中目标歌单")
        # 一键折叠全部 / 展开全部
        window._pl_toggle_all_groups()
        spin(app, 0.05)
        check(all(window.pl_list.item(i).isHidden() for i in (1, 2, 4, 6)),
              "折叠全部：所有用户歌单与链接歌单都隐藏")
        check(not window.pl_list.item(0).isHidden() and not window.pl_list.item(3).isHidden(),
              "折叠全部后分组行仍可见，方便切换用户")
        check(window.pl_fold_btn.text() == "展开全部", "全部折叠后按钮变「展开全部」")
        window._pl_toggle_all_groups()
        spin(app, 0.05)
        check(all(not window.pl_list.item(i).isHidden() for i in (1, 2, 4, 6)),
              "展开全部：所有歌单恢复可见")
        check(window.pl_fold_btn.text() == "折叠全部", "展开后按钮恢复「折叠全部」")
        check(window._pl_collapsed == set(), "展开全部后无折叠分组")
        # 只折叠部分分组时点「折叠全部」→ 全部折叠（不是展开）
        window._pl_toggle_group("shared")
        window._pl_toggle_all_groups()
        check(all(window.pl_list.item(i).isHidden() for i in (1, 2, 4, 6)),
              "部分折叠时点按钮 → 全部折叠")
        window._pl_toggle_all_groups()
        check(window._pl_collapsed == set(), "再点一次全部展开")
        # 重建树（切页签/刷新）后折叠状态保持
        window._pl_toggle_group(f"acc:{a1}")
        window._refresh_playlist_tree(keep_selection=False)
        spin(app, 0.1)
        check(window.pl_list.item(1).isHidden() and window.pl_list.item(0).text().startswith("▸ "),
              "重建左树后仍保持折叠状态")
        window._pl_toggle_group(f"acc:{a1}")  # 恢复全部展开，后续测试不受影响

        # 选中「歌单甲」
        item_a = window.pl_list.item(1)
        check(item_a.data(Qt.UserRole) == ("playlist", p_a), "歌单项带 ('playlist', id) 数据")
        window.pl_list.setCurrentItem(item_a)
        spin(app, 0.2)
        check(window.pl_current_playlist_id == p_a, "选中歌单后记录当前歌单 id")
        check(window.pl_table.rowCount() == 3, f"右侧曲目表 3 行（实际 {window.pl_table.rowCount()}）")
        check(window.pl_table.item(0, 1).text() == "歌A" and window.pl_table.item(0, 2).text() == "歌手A",
              "曲目表显示歌名/歌手")
        check(window.pl_table.item(0, 3).text() == "✓ 可点播" and window.pl_table.item(2, 3).text() == "未收录",
              f"点播状态列: {[window.pl_table.item(r, 3).text() for r in range(3)]}")
        title = window.pl_title_label.text()
        check("歌单甲" in title and "共 3 首" in title and "可点播 2 首" in title and "小明改名" in title,
              f"歌单标题栏: {title}")
        check(window._pl_ktv_song(window.pl_songs[0])["id"] == sid0, "可点播曲目反查曲库歌曲成功")
        check(window._pl_ktv_song(window.pl_songs[2]) is None, "未收录曲目不反查")

        # 匹配进度信号处理
        window._on_pl_match_progress(p_a, 2, 1)
        spin(app, 0.05)
        check(window.pl_table.item(1, 3).text() == "✓ 可点播" and "2/3" in window.pl_progress.text(),
              f"匹配进度更新状态格与进度文案: {window.pl_progress.text()}")
        window._on_pl_songs_ready(p_a, {"stage": "saved"})
        check("正在匹配" in window.pl_progress.text(), "saved 阶段提示正在匹配")
        window._on_pl_songs_ready(p_a, {"stage": "matched"})
        spin(app, 0.1)
        check(window.pl_progress.text() == "曲库匹配完成", f"matched 阶段提示完成: {window.pl_progress.text()}")
        check("曲库匹配完成" in window.statusBar().currentMessage(), "matched 阶段状态栏提示")

        # 点歌 / 立即播放
        controller.current = {"id": "__now__", "title": "占位", "singer": ""}
        controller.queue = []
        ok_no = window._pl_order_row(2)
        check(ok_no is False and "暂未收录" in window.statusBar().currentMessage(),
              "未收录曲目点歌返回 False 并提示")
        ok_yes = window._pl_order_row(0)
        spin(app, 0.1)
        check(ok_yes is True and any(s.get("id") == sid0 for s in controller.queue),
              f"可点播曲目点歌进入已点列表: {[s.get('id') for s in controller.queue]}")
        controller.queue = []
        window._pl_order_row(1, play=True)
        spin(app, 0.2)
        check(controller.current and controller.current.get("id") == sid1, "「立即播放」切到当前播放")

        # 全部点歌（可点播）→ 确认 Yes
        controller.queue = []
        controller.current = {"id": "__now__", "title": "占位", "singer": ""}
        FakeMB.calls.clear()
        FakeMB.answer = FakeMB.Yes
        window._pl_order_all()
        spin(app, 0.1)
        q = [c for c in FakeMB.calls if c[0] == "question"]
        check(q and "2 首" in q[-1][2] and "歌单甲" in q[-1][2], "全部点歌先弹确认框（带歌单名与数量）")
        ids = [s.get("id") for s in controller.queue]
        check(sid0 in ids and sid1 in ids, f"全部点歌把 2 首可点播加入已点列表: {ids}")
        check("已加入已点列表 2 首" in window.statusBar().currentMessage(),
              f"全部点歌状态提示: {window.statusBar().currentMessage()}")

        # 链接导入结果回调
        window.pl_link_input.setText("https://music.163.com/playlist?id=123")
        window._on_pl_link_imported(0, "解析失败：链接无效")
        spin(app, 0.05)
        w = [c for c in FakeMB.calls if c[0] == "warning"]
        check(w and "解析失败" in w[-1][2] and "导入歌单失败" in window.statusBar().currentMessage(),
              "链接导入失败弹提示并恢复按钮")
        check(window.pl_link_btn.isEnabled(), "链接导入失败后按钮恢复可点")
        window._on_pl_link_imported(p_shared, "")
        spin(app, 0.2)
        check(window.pl_link_input.text() == "", "链接导入成功后清空输入框")
        check(window.pl_current_playlist_id == p_shared and window.pl_table.rowCount() == 1,
              "链接导入成功后自动选中新歌单")
        check("链接歌单" in window.pl_title_label.text(), f"新歌单标题: {window.pl_title_label.text()}")

        # 读取用户歌单列表回调（失败 / 成功自动选中首个歌单）
        FakeMB.calls.clear()
        window._on_pl_playlists_ready(a2, 0, "模拟网络错误")
        w = [c for c in FakeMB.calls if c[0] == "warning"]
        check(w and "模拟网络错误" in w[-1][2] and "读取歌单失败" in window.statusBar().currentMessage(),
              "歌单列表读取失败弹提示")
        window._pl_auto_select_account = a1
        window._on_pl_playlists_ready(a1, 2, "")
        spin(app, 0.2)
        check(window.pl_current_playlist_id == p_a, "登录后自动选中该用户的第一个歌单")
        check("已同步「小明改名」的歌单：2 个" in window.statusBar().currentMessage(),
              f"同步完成状态提示: {window.statusBar().currentMessage()}")

        # 删除歌单（不改接口，只删本地记录）
        FakeMB.calls.clear()
        FakeMB.answer = FakeMB.Yes
        window._pl_delete_playlist(p_b)
        spin(app, 0.2)
        check(store.get_playlist(p_b) is None and store.get_songs(p_b) == [], "删除歌单同时清掉曲目")
        check("已删除歌单《歌单乙》" in window.statusBar().currentMessage(), "删除歌单状态提示")
        info = window.pl_info_label.text()
        check("歌单 3 个" in info and "曲目 8 首" in info, f"删除后统计更新: {info}")

        # 删除用户（级联删除其歌单与曲目）
        window._refresh_playlist_tree()
        target = None
        for i in range(window.pl_list.count()):
            d = window.pl_list.item(i).data(Qt.UserRole)
            if d == ("account", a2):
                target = window.pl_list.item(i)
        check(target is not None, "树里找到小红（QQ）用户行")
        if target is not None:
            window.pl_list.setCurrentItem(target)
            spin(app, 0.1)
            window._pl_delete_selected()   # 选中的是用户行 → 删用户
            spin(app, 0.2)
            q = [c for c in FakeMB.calls if c[0] == "question"]
            check(q and "小红" in q[-1][2] and "1 个歌单" in q[-1][2], "删除用户确认框列出昵称与歌单数")
            check(store.get_account(a2) is None and store.get_playlist(p_c) is None
                  and store.get_songs(p_c) == [], "删除用户级联清除其歌单与曲目")
            check("已删除用户「小红」" in window.statusBar().currentMessage(), "删除用户状态提示")
            check(any("小红" not in window.pl_list.item(i).text()
                      for i in range(window.pl_list.count())), "树刷新后不再显示该用户")
            cnt_user = sum(1 for i in range(window.pl_list.count())
                           if (window.pl_list.item(i).data(Qt.UserRole) or ("",))[0] == "account")
            check(cnt_user == 1, f"树里只剩 1 个用户（实际 {cnt_user}）")

        # 切走再切回：外部改名后自动刷新，并保持当前选中歌单
        st2 = plimport.PlaylistStore(win.PLAYLIST_DB_PATH)
        st2.rename_playlist(p_shared, "改名后的链接歌单")
        st2.close()
        item_shared = None
        for i in range(window.pl_list.count()):
            if window.pl_list.item(i).data(Qt.UserRole) == ("playlist", p_shared):
                item_shared = window.pl_list.item(i)
        check(item_shared is not None, "树里找到链接导入的歌单")
        if item_shared is not None:
            window.pl_list.setCurrentItem(item_shared)
            spin(app, 0.15)
            check(window.pl_current_playlist_id == p_shared, "选中链接歌单")
        window.tabs.setCurrentWidget(window.cache_tab)
        spin(app, 0.1)
        window.tabs.setCurrentWidget(window.pl_tab)
        spin(app, 0.2)
        texts = [window.pl_list.item(i).text() for i in range(window.pl_list.count())]
        check(any("改名后的链接歌单" in t for t in texts), f"切回歌单页签自动刷新树: {texts}")
        check(window.pl_current_playlist_id == p_shared, "刷新后保持之前选中的歌单")
        cur_it = window.pl_list.currentItem()
        check(cur_it is not None and cur_it.data(Qt.UserRole) == ("playlist", p_shared),
              "刷新后左侧选中项仍指向原歌单")

        # 刷新按钮 / 删除按钮（无选中）
        window.pl_list.setCurrentItem(None)
        window._pl_refresh_selected()
        check("请先在左侧选择" in window.statusBar().currentMessage(), "未选中时刷新给出提示")
        window._pl_delete_selected()
        check("请先在左侧选择" in window.statusBar().currentMessage(), "未选中时删除给出提示")

        # 手动调用歌曲错误/完成阶段
        window.pl_current_playlist_id = p_a
        window._on_pl_songs_ready(p_a, {"stage": "error", "error": "登录已过期"})
        check("登录已过期" in window.pl_title_label.text() or "失败" in window.pl_title_label.text(),
              f"读取失败时右侧标题提示: {window.pl_title_label.text()}")
    finally:
        win.QMessageBox = orig_qmb
        FakeMB.answer = FakeMB.Yes

    # ============================================================
    print("\n== 3. 扫码登录弹窗（假会话，验证流程） ==", flush=True)

    class FakeSession:
        def __init__(self):
            self.png = plimport.make_qr_png("https://music.example/qr/123")
            self.polls = 0

        def qr_start(self):
            return {"png": self.png, "state": {"token": "tk"}, "hint": "打开手机 App 扫一扫"}

        def qr_poll(self, state):
            self.polls += 1
            if self.polls == 1:
                return {"status": "scanned", "message": "已扫码，请在手机上确认"}
            return {"status": "confirmed", "message": "登录成功",
                    "account": {"platform": "netease", "uid": "u100", "nickname": "小明改名",
                                "token": "ck1b"}}

    png = plimport.make_qr_png("hello")
    check(isinstance(png, bytes) and png[:8] == b"\x89PNG\r\n\x1a\n" and png[-8:-4] == b"IEND"
          and len(png) > 150,
          f"纯 Python 二维码 PNG 生成: {len(png)} 字节")

    sess = FakeSession()
    dlg = win.QRLoginDialog(sess, "netease", window)
    dlg.show()
    spin(app, 0.5)
    check(dlg.lbl_hint.text() == "打开手机 App 扫一扫", f"扫码提示: {dlg.lbl_hint.text()}")
    check(dlg.lbl_status.text() == "等待扫码…", "初始状态为等待扫码")
    check(not dlg.lbl_qr.pixmap().isNull() and dlg.btn_refresh.isEnabled(), "二维码已显示且刷新按钮可用")
    dlg._timer.stop()   # 手动驱动轮询，避免测试受 2s 定时器影响
    dlg._poll()
    spin(app, 0.4)
    check(dlg.lbl_status.text() == "已扫码，请在手机上确认", f"已扫码提示: {dlg.lbl_status.text()}")
    dlg._poll()
    spin(app, 0.4)
    check(dlg.result() == win.QDialog.Accepted and dlg.account and dlg.account.get("nickname") == "小明改名",
          f"确认登录后弹窗 accept 并带回账号: {dlg.account}")
    png_w = int.from_bytes(sess.png[16:20], "big")
    shown_w = dlg.lbl_qr.pixmap().width() if not dlg.lbl_qr.pixmap().isNull() else 0
    check(shown_w == min(png_w, 322), f"二维码 {png_w}px 按原尺寸显示不模糊（实际 {shown_w}px）")
    dlg.close()

    # 风控/失败状态：明确提示原因并允许刷新重试
    dlg_err = win.QRLoginDialog(FakeSession(), "netease", window)
    dlg_err.show()
    spin(app, 0.4)
    dlg_err._timer.stop()
    dlg_err._on_poll({"status": "error", "message": "网易云风控拦截（8821）：请切换其他登录方式"})
    check("扫码登录失败" in dlg_err.lbl_qr.text() and "8821" in dlg_err.lbl_status.text()
          and dlg_err.btn_refresh.isEnabled(),
          f"扫码失败（风控）时显示原因并可刷新: {dlg_err.lbl_status.text()[:40]}")
    dlg_err.reject()

    class BadSession:
        def qr_start(self):
            raise RuntimeError("网络连接失败")

        def qr_poll(self, state):
            return {"status": "error"}

    dlg2 = win.QRLoginDialog(BadSession(), "qq", window)
    dlg2.show()
    spin(app, 0.4)
    check("失败" in dlg2.lbl_qr.text() and dlg2.btn_refresh.isEnabled(),
          f"取二维码失败提示: {dlg2.lbl_qr.text()!r}")
    check("网络连接失败" in dlg2.lbl_status.text(), f"失败原因展示: {dlg2.lbl_status.text()}")
    dlg2.reject()
    check(dlg2._closed, "取消弹窗后标记关闭并停止轮询")

    # 平台会话工厂（不联网，只验证对象接口完整）
    for key, _nm in plimport.PLATFORMS:
        s = plimport.new_qr_session(key)
        check(hasattr(s, "qr_start") and hasattr(s, "qr_poll") and hasattr(s, "playlists")
              and hasattr(s, "songs"), f"平台适配器[{key}] 接口完整")

    # ============================================================
    print("\n== 4. 网易云 eapi 扫码 / Cookie 备用登录 ==", flush=True)
    from Crypto.Cipher import AES as _AES
    import hashlib as _hl

    uri = "/api/login/qrcode/unikey"
    params = plimport._ne_eapi_encrypt(uri, {"type": 3, "header": {"os": "pc"}})
    raw = _AES.new(plimport.NE_EAPI_KEY, _AES.MODE_ECB).decrypt(bytes.fromhex(params)).decode("utf-8")
    raw = raw[:-ord(raw[-1])]
    seg = raw.split("-36cd479b6b5-")
    digest_ok = len(seg) == 3 and seg[2] == _hl.md5(
        ("nobody%suse%smd5forencrypt" % (uri, seg[1])).encode("utf-8")).hexdigest()
    check(len(seg) == 3 and seg[0] == uri and digest_ok and params == params.upper(),
          f"eapi 加密格式自检通过（{len(params)} hex 字符）")
    check('"type":3' in seg[1].replace(" ", ""), f"eapi 请求体使用 type=3: {seg[1][:60]}")

    class _FakeCookie:
        def __init__(self, n, v):
            self.name, self.value = n, v

    class _FakeJar:
        def __init__(self, cookies):
            self.cookies = cookies

        def get(self, k, default=None):
            return default

    jar_ok = _FakeJar([_FakeCookie("MUSIC_U", "tok_abc"), _FakeCookie("__csrf", "cs_1"),
                       _FakeCookie("NMTID", "nm_1")])

    def _ne_poll(resp, jar=None):
        a = plimport.NetEaseAdapter()
        a._qr_s = jar if jar is not None else jar_ok
        a._qr_dev = {}
        a._eapi_call = lambda s, dev, u, data, timeout=15: (resp, None)
        a._profile = lambda ck: {"userId": 778899, "nickname": "云村测试"}
        return a.qr_poll({"unikey": "k1"})

    r803 = _ne_poll({"code": 803, "message": "登录成功"})
    acc = r803.get("account") or {}
    check(r803.get("status") == "confirmed" and acc.get("uid") == "778899" and acc.get("nickname") == "云村测试"
          and "MUSIC_U=tok_abc" in (acc.get("token") or "") and acc.get("platform") == "netease",
          f"803 → 登录成功并带上 MUSIC_U 凭证: {acc.get('token')}")
    check(_ne_poll({"code": 802, "message": "授权中"})["status"] == "scanned", "802 → 已扫码待确认")
    check(_ne_poll({"code": 801})["status"] == "waiting", "801 → 等待扫码")
    check(_ne_poll({"code": 800})["status"] == "expired", "800 → 二维码已失效")
    r8821 = _ne_poll({"code": 8821, "message": "请切换其他登录方式或升级新版本再试"})
    check(r8821["status"] == "error" and "8821" in r8821["message"] and "Cookie 登录" in r8821["message"],
          f"8821 风控 → 明确报错并指引 Cookie 登录: {r8821['message'][:36]}…")
    r460 = _ne_poll({"code": -460, "message": "网络环境存在风险"})
    check(r460["status"] == "error" and "网络环境" in r460["message"], "460 → 网络环境风险提示")
    r999 = _ne_poll({"code": 999, "message": "未知"})
    check(r999["status"] == "error" and "999" in r999["message"], "其它未知返回码不再误当「等待扫码」")
    try:
        _ne_poll({"code": 803}, jar=_FakeJar([_FakeCookie("__csrf", "cs")]))
        check(False, "803 但无 MUSIC_U 应报错")
    except plimport.ImportError_ as e:
        check("MUSIC_U" in str(e), f"803 但没拿到凭证时明确报错: {e}")

    ad2 = plimport.NetEaseAdapter()
    ad2._profile = lambda ck: {"userId": 1, "nickname": "n"} if "MUSIC_U=" in ck else {}
    acc2 = ad2.login_cookie("Cookie: MUSIC_U=abc%3D; __csrf=xy\nfoo=1")
    check(acc2["platform"] == "netease" and acc2["uid"] == "1"
          and acc2["token"] == "MUSIC_U=abc%3D; __csrf=xy; foo=1",
          f"Cookie 文本整理并登录成功: {acc2.get('token')}")
    try:
        ad2.login_cookie("foo=bar")
        check(False, "不含 MUSIC_U 的 Cookie 应报错")
    except plimport.ImportError_ as e:
        check("MUSIC_U" in str(e) and "F12" in str(e), "缺 MUSIC_U 时给出获取步骤指引")

    check(window.pl_cookie_btn.text() == "Cookie 登录", "歌单页有「Cookie 登录」备用按钮")
    win.QMessageBox = FakeMB
    FakeMB.calls.clear()
    window.pl_cookie_done.emit(None, "没找到 MUSIC_U")
    spin(app, 0.1)
    w2 = [c for c in FakeMB.calls if c[0] == "warning"]
    check(w2 and "Cookie 登录失败" in w2[-1][2] and "MUSIC_U" in w2[-1][2],
          "Cookie 登录失败经信号回到界面并弹提示")
    window._pl_fetch_playlists_worker = lambda *a, **k: None   # 测试不联网
    FakeMB.calls.clear()
    window.pl_cookie_done.emit({"platform": "netease", "uid": "778899", "nickname": "云村测试",
                                "token": "MUSIC_U=x; __csrf=y", "extra": {}}, "")
    spin(app, 0.2)
    accs = [a for a in window._pl_store().list_accounts() if a["nickname"] == "云村测试"]
    texts = [window.pl_list.item(i).text() for i in range(window.pl_list.count())]
    check(bool(accs) and any("云村测试" in t for t in texts),
          f"Cookie 登录成功写入账号并在左侧树显示: {texts[-3:]}")
    check("登录成功：云村测试" in window.statusBar().currentMessage(), "Cookie 登录成功状态栏提示")
    check(not any(c[0] == "warning" for c in FakeMB.calls), "Cookie 登录成功不弹错误框")
    win.QMessageBox = orig_qmb

    # ============================================================
    print("\n== 5. QQ音乐 / 汽水音乐 扫码登录修复 ==", flush=True)

    class _FakeResp:
        def __init__(self, text="", content=None, headers=None, cookies=None, json_data=None):
            self.text = text
            self.content = content if content is not None else text.encode("utf-8")
            self.headers = headers or {}
            self.cookies = cookies or {}
            self._json = json_data

        def json(self):
            if self._json is None:
                raise ValueError("not json")
            return self._json

    class _FakeJar(dict):
        def get_dict(self):
            return dict(self)

    class _FakeSess:
        def __init__(self):
            self.cookies = _FakeJar()
            self.calls = []
            self.handlers = {}

        def _do(self, method, url, kw):
            self.calls.append((method, url, kw))
            for k, v in self.handlers.items():
                if k in url:
                    return v(kw, self) if callable(v) else v
            raise AssertionError("unexpected %s %s" % (method, url))

        def get(self, url, **kw):
            return self._do("GET", url, kw)

        def post(self, url, **kw):
            return self._do("POST", url, kw)

    # ---- QQ：qr_start 先拿 pt_login_sig；轮询带 login_sig；67/65/66 分支 ----
    sq = _FakeSess()

    def _h_xlogin(kw, s):
        s.cookies["pt_login_sig"] = "SIG_ABC"
        return _FakeResp("html")

    def _h_qrshow(kw, s):
        return _FakeResp(content=b"\x89PNG\r\n\x1a\nfakepng", cookies={"qrsig": "QRSIG_XYZ"})

    sq.handlers["xlogin"] = _h_xlogin
    sq.handlers["ptqrshow"] = _h_qrshow
    qa = plimport.QQAdapter()
    _orig_ns = plimport._new_session
    plimport._new_session = lambda *a, **k: sq
    try:
        qres = qa.qr_start()
    finally:
        plimport._new_session = _orig_ns
    check(qres["state"].get("login_sig") == "SIG_ABC" and qres["state"].get("ptqrtoken") == plimport._hash33("QRSIG_XYZ"),
          f"QQ 取码前先访问 xlogin 拿到 pt_login_sig: {sorted(qres['state'].keys())}")
    check(sq.calls[0][0] == "GET" and "xlogin" in sq.calls[0][1], "QQ 第一个请求是 xlogin 页面")

    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('66','0','','0','二维码未失效。', '')")
    check(qa.qr_poll(qres["state"])["status"] == "waiting", "QQ 66 → 等待扫码")
    poll_params = [c for c in sq.calls if "ptqrlogin" in c[1]][-1][2].get("params") or {}
    check(poll_params.get("login_sig") == "SIG_ABC", f"QQ 轮询携带 login_sig: {poll_params.get('login_sig')}")

    # 腾讯真实返回码：67=已扫码待确认（二维码认证中），65=已失效（过期）
    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('67','0','','0','二维码认证中。', '')")
    r67 = qa.qr_poll(qres["state"])
    check(r67["status"] == "scanned" and "确认登录" in r67["message"],
          f"QQ 67（二维码认证中）→ 已扫码待确认，不是失效: {r67['message']}")
    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('65','0','','0','二维码已失效。', '')")
    r65 = qa.qr_poll(qres["state"])
    check(r65["status"] == "expired" and "刷新二维码" in r65["message"],
          f"QQ 65（二维码已失效）→ 过期并提示刷新: {r65['message']}")
    # 文案兜底：返回码异常时按提示文案判断
    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('99','0','','0','二维码认证中。', '')")
    check(qa.qr_poll(qres["state"])["status"] == "scanned", "QQ 文案含「认证中」→ 已扫码待确认")
    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('68','0','','0','用户取消登录。', '')")
    check(qa.qr_poll(qres["state"])["status"] == "canceled", "QQ 68 → 用户取消")
    sq.handlers["ptqrlogin"] = _FakeResp(text="ptuiCB('99','0','','0','系统繁忙', '')")
    r99 = qa.qr_poll(qres["state"])
    check(r99["status"] == "error" and "系统繁忙" in r99["message"], f"QQ 其它返回码不再装等待: {r99['message']}")
    # 扫码确认后（67 → 0）走完换取登录态
    sq.cookies.update({"p_skey": "PSK", "uin": "o123456", "skey": "SK"})
    sq.handlers["check_url"] = _FakeResp(cookies={"p_skey": "PSK", "uin": "o123456", "skey": "SK"})
    sq.handlers["oauth2.0/authorize"] = _FakeResp(
        headers={"Location": "https://y.qq.com/portal/wx_redirect.html?code=CODE1&state=state"})

    def _h_login_sq(kw, s2):
        s2.cookies.update({"qm_keyst": "QKEY_SQ", "qqmusic_key": "QKEY_SQ"})
        return _FakeResp(json_data={"code": 0, "req": {"code": 0}})

    sq.handlers["musicu.fcg"] = _h_login_sq
    sq.handlers["ptqrlogin"] = _FakeResp(
        text="ptuiCB('0','0','https://check_url','0','登录成功！', '小明')")
    r0 = qa.qr_poll(qres["state"])
    racc = r0.get("account") or {}
    check(r0["status"] == "confirmed" and racc.get("platform") == "qq" and racc.get("uid") == "123456"
          and "qm_keyst=QKEY_SQ" in (racc.get("token") or ""),
          f"QQ 67 扫码 → 0 登录成功并带回账号: uid={racc.get('uid')}")
    auth_call = [c for c in sq.calls if "oauth2.0/authorize" in c[1]][-1]
    auth_ck = (auth_call[2].get("headers") or {}).get("Cookie", "")
    check("p_skey=PSK" in auth_ck and "uin=o123456" in auth_ck,
          f"QQ 授权请求显式携带 p_skey/uin（跨域 Cookie 不靠 jar 自动带）: {auth_ck[:60]}")
    fcg_call = [c for c in sq.calls if "musicu.fcg" in c[1]][-1]
    fcg_ck = (fcg_call[2].get("headers") or {}).get("Cookie", "")
    check("p_skey=PSK" in fcg_ck, f"QQ musicu.fcg 请求同样显式携带 Cookie: {fcg_ck[:40]}")

    def _qq_sess(login_json, extra_cookies=None):
        s = _FakeSess()
        s.cookies.update({"p_skey": "PSK", "uin": "o123456", "skey": "SK"})
        s.handlers["check_url"] = _FakeResp(cookies={"p_skey": "PSK", "uin": "o123456", "skey": "SK"})
        s.handlers["oauth2.0/authorize"] = _FakeResp(
            headers={"Location": "https://y.qq.com/portal/wx_redirect.html?code=CODE1&state=state"})

        def _h_login(kw, s2):
            if extra_cookies:
                s2.cookies.update(extra_cookies)
            return _FakeResp(json_data=login_json)

        s.handlers["musicu.fcg"] = _h_login
        return s

    _qq_args = ["0", "0", "https://check_url", "0", "登录成功", "小明"]
    sf = _qq_sess({"code": 0, "req": {"code": -1000, "message": "登录设备数量已达上限，请先移除其他设备"}})
    try:
        qa2 = plimport.QQAdapter()
        qa2._finish_login(sf, _qq_args, "小明")
        check(False, "QQLogin 返回失败码应报错")
    except plimport.ImportError_ as e:
        check("设备" in str(e) and "移除旧设备" in str(e), f"QQ 设备超限给出明确原因与处理建议: {e}")
    sf2 = _qq_sess({"code": 0, "req": {"code": 0}})
    try:
        qa2._finish_login(sf2, _qq_args, "小明")
        check(False, "QQLogin 成功但没拿到音乐 Cookie 应报错")
    except plimport.ImportError_ as e:
        check("登录 Cookie" in str(e), f"QQ 未换到音乐登录态时明确报错: {e}")
    sf3 = _qq_sess({"code": 0, "req": {"code": 0}}, {"qm_keyst": "QKEY_1"})
    qok = qa2._finish_login(sf3, _qq_args, "小明")
    qacc = qok.get("account") or {}
    check(qok["status"] == "confirmed" and qacc.get("uid") == "123456" and qacc.get("nickname") == "小明"
          and "qm_keyst=QKEY_1" in (qacc.get("token") or ""),
          f"QQ 登录成功识别 qm_keyst 并带回账号: uid={qacc.get('uid')}")

    # ---- 汽水音乐：二维码改为 scan_login 页 + 轮询新状态/错误码 ----
    class _FakeQSess(_FakeSess):
        pass

    def _qs_adapter(payload, set_cookie="", jar_cookies=None, sc_status=None):
        a = plimport.QishuiAdapter()
        s = _FakeQSess()
        if jar_cookies:
            s.cookies.update(jar_cookies)
        s.handlers["check_qrconnect"] = _FakeResp(json_data=payload, headers={"set-cookie": set_cookie})
        a._qr_s = s
        a._me = lambda cookie: {"platform": "qishui", "uid": "9", "nickname": "汽水测试",
                                "token": cookie, "extra": {}}
        return a

    a2046 = _qs_adapter({"data": {"error_code": 2046, "status": "new", "description": "需要二次验证"}})
    r2046 = a2046.qr_poll({"token": "t1"})
    check(r2046["status"] == "error" and "2046" in r2046["message"] and "歌单" in r2046["message"],
          f"汽水 2046 → 明确提示二次验证并用分享链接: {r2046['message'][:40]}…")
    a2156 = _qs_adapter({"data": {"error_code": 2156, "status": "new", "description": "系统繁忙"}})
    r2156 = a2156.qr_poll({"token": "t1"})
    check(r2156["status"] == "error" and "2156" in r2156["message"] and "系统繁忙" in r2156["message"],
          f"汽水 2156 → 明确报错: {r2156['message'][:40]}…")
    anew = _qs_adapter({"data": {"error_code": 0, "status": "new"}})
    check(anew.qr_poll({"token": "t1"})["status"] == "waiting", "汽水 new → 等待扫码")
    acool = _qs_adapter({"data": {"error_code": 7, "status": "new"}})
    check(acool.qr_poll({"token": "t1"})["status"] == "waiting", "汽水限流错误码 7 → 继续等待（不误报失败）")
    ascan = _qs_adapter({"data": {"error_code": 0, "status": "scanned"}})
    rscan = ascan.qr_poll({"token": "t1"})
    check(rscan["status"] == "scanned" and "确认登录" in rscan["message"], "汽水 scanned → 已扫码待确认")
    aconf_no = _qs_adapter({"data": {"error_code": 0, "status": "confirmed"}})
    rcn = aconf_no.qr_poll({"token": "t1"})
    check(rcn["status"] == "error" and "没拿到登录凭据" in rcn["message"], "汽水 confirmed 但无 sessionid → 明确报错")
    aconf = _qs_adapter({"data": {"error_code": 0, "status": "confirmed",
                                  "session_cookie": "sessionid=SID_1; sessionid_ss=SID_1; sid_guard=G1"}},
                        jar_cookies={"passport_csrf_token": "CSRF1"})
    rcf = aconf.qr_poll({"token": "t1"})
    acc_qs = rcf.get("account") or {}
    tok_qs = acc_qs.get("token") or ""
    check(rcf["status"] == "confirmed" and "sessionid=SID_1" in tok_qs and "sid_guard=G1" in tok_qs
          and "passport_csrf_token=CSRF1" in tok_qs,
          f"汽水 confirmed：从 session_cookie 收割多条登录 Cookie: {tok_qs[:60]}")
    _qs_hdr = ([c for c in aconf._qr_s.calls if "check_qrconnect" in c[1]][-1][2].get("headers") or {})
    check(_qs_hdr.get("x-tt-passport-csrf-token") == "CSRF1" and "json" in (_qs_hdr.get("Accept") or ""),
          f"汽水轮询带上 csrf 镜像头与 Accept: {_qs_hdr.get('x-tt-passport-csrf-token')}")
    aconf_hdr = _qs_adapter({"data": {"error_code": 0, "status": "3"}},
                            set_cookie="sessionid=SID_H; Path=/; HttpOnly")
    rch = aconf_hdr.qr_poll({"token": "t1"})
    check(rch["status"] == "confirmed" and "sessionid=SID_H" in ((rch.get("account") or {}).get("token") or ""),
          "汽水 status=3 + Set-Cookie sessionid → 登录成功")
    # confirmed 后按官方 redirect_url 收割 sessionid（sessionid 通常只在回调那一跳的 Set-Cookie）
    aredir = _qs_adapter({"data": {"error_code": 0, "status": "3",
                                   "redirect_url": "https://api.qishui.com/passport/web/web_login_success?x=1"}})
    aredir._qr_s.handlers["web_login_success"] = _FakeResp(
        "ok", cookies={"sessionid": "SID_R", "sessionid_ss": "SID_RS", "sid_guard": "GUARD_R"})
    rdir = aredir.qr_poll({"token": "t1"})
    tdir = ((rdir.get("account") or {}).get("token") or "")
    check(rdir["status"] == "confirmed" and "sessionid=SID_R" in tdir and "sid_guard=GUARD_R" in tdir,
          f"汽水 confirmed 后跟随官方 redirect_url 收割 sessionid: {tdir[:50]}")
    check(any("web_login_success" in c[1] for c in aredir._qr_s.calls), "汽水确实请求了官方 redirect_url")
    abad = _qs_adapter({"data": {"error_code": 0, "status": "3",
                                 "redirect_url": "https://evil.example.com/collect?x=1"}})
    rbad = abad.qr_poll({"token": "t1"})
    check(rbad["status"] == "error" and "没拿到登录凭据" in rbad["message"],
          "汽水非官方 redirect_url 不跟随（避免泄露会话 Cookie）")
    # 状态数字字符串：1=new 2=scanned 3=confirmed
    check(_qs_adapter({"data": {"error_code": 0, "status": "1"}}).qr_poll({"token": "t1"})["status"] == "waiting",
          "汽水 status=1 → 等待扫码")
    check(_qs_adapter({"data": {"error_code": 0, "status": "2"}}).qr_poll({"token": "t1"})["status"] == "scanned",
          "汽水 status=2 → 已扫码待确认")
    check(_qs_adapter({"data": {"error_code": 0, "status": "4"}}).qr_poll({"token": "t1"})["status"] == "expired",
          "汽水 status=4 → 二维码已失效")

    # 汽水二维码内容：是 scan_login 页，且提示指向汽水音乐 App 扫一扫
    sqs = _FakeQSess()
    sqs.handlers["get_qrcode"] = _FakeResp(json_data={"data": {
        "token": "TOK9", "qrcode": "data:image/png;base64,AAAA",
        "qrcode_index_url": "https://bff-pc.qishui.com/ucenter_web/app/sdk-next?token=TOK9"}})
    aqs = plimport.QishuiAdapter()
    aqs._qr_s = sqs
    _cap = {}
    _orig_make = plimport.make_qr_png

    def _cap_make(text, **kw):
        _cap["text"] = text
        return _orig_make(text, **kw)

    plimport.make_qr_png = _cap_make
    _orig_ns2 = plimport._new_session
    plimport._new_session = lambda *a, **k: sqs
    try:
        qres2 = aqs.qr_start()
    finally:
        plimport.make_qr_png = _orig_make
        plimport._new_session = _orig_ns2
    ctext = _cap.get("text", "")
    check(qres2["png"][:8] == b"\x89PNG\r\n\x1a\n" and qres2["state"].get("token") == "TOK9",
          f"汽水二维码本地重新生成（PNG {len(qres2['png'])} 字节）")
    check(ctext.startswith("https://bff-pc.qishui.com/light/invoke/scan_login?") and "token=TOK9" in ctext
          and "os=Windows" in ctext,
          f"汽水二维码内容为 scan_login 页（不是已废弃的 sdk-next）: {ctext[:72]}…")
    check("汽水音乐" in qres2["hint"] and "扫一扫" in qres2["hint"] and "抖音" in qres2["hint"],
          f"汽水扫码提示指向汽水音乐 App: {qres2['hint'][:36]}…")

    # 弹窗：小尺寸二维码被整数倍放大
    dlg_tiny = win.QRLoginDialog(plimport.new_qr_session("qq"), "qq", window)
    dlg_tiny.isVisible = lambda: True
    tiny_png = plimport.make_qr_png("hi", box_size=1, border=1)
    dlg_tiny._state = {"t": 1}
    dlg_tiny._on_qr_ready({"png": tiny_png, "state": {"t": 1}, "hint": "h"})
    pm_tiny = dlg_tiny.lbl_qr.pixmap()
    tw = pm_tiny.width() if pm_tiny is not None else 0
    check(tw > 60 and tw == pm_tiny.height(), f"小二维码整数倍放大显示: {tw}px")
    dlg_tiny._stop()

    # 弹窗：QQ 已扫码后进入快速轮询（确认后的 0 只出现一次，尽快接住）
    dlg_qq = win.QRLoginDialog(FakeSession(), "qq", window)
    dlg_qq.isVisible = lambda: True
    dlg_qq._state = {"t": 1}
    dlg_qq._on_qr_ready({"png": tiny_png, "state": {"t": 1}, "hint": "h"})
    check(dlg_qq._timer.interval() == 2000, f"QQ 初始轮询间隔 2s: {dlg_qq._timer.interval()}ms")
    dlg_qq._on_poll({"status": "scanned", "message": "已扫码，请在手机 QQ 上点「确认登录」"})
    check(dlg_qq._timer.interval() <= 1000 and "确认登录" in dlg_qq.lbl_status.text(),
          f"QQ 已扫码后加快轮询并提示确认: {dlg_qq._timer.interval()}ms / {dlg_qq.lbl_status.text()}")
    dlg_qq._stop()
    dlg_qs = win.QRLoginDialog(FakeSession(), "qishui", window)
    check(dlg_qs._timer.interval() >= 2500, f"汽水初始轮询间隔 ≥2.5s 防限流: {dlg_qs._timer.interval()}ms")
    dlg_qs._stop()

    # 关窗清理
    window.close()
    spin(app, 0.3)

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
