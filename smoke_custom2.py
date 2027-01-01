#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.1 自定义版冒烟测试：
1) 「我的缓存」右键管理（菜单项 / 多选批量删除 / 确认取消 / 连带 .lrc）
2) 「歌单导入」页签（多用户多歌单管理、曲目点播、链接导入结果处理、扫码弹窗流程）

运行数据写到临时目录（隔离 config / playlists.db / 缓存目录），曲库 muse.db 复制一份。
"""
import json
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
    # 缓存搜索：按歌名/歌手实时过滤，清空恢复
    window.cache_search.setText("测试歌曲B")
    spin(app, 0.1)
    check(window.cache_table.rowCount() == 1
          and window.cache_table.item(0, 0).text() == "测试歌曲B"
          and "筛选出 1 首" in window.cache_info_label.text(),
          f"缓存搜索过滤并统计命中数: {window.cache_info_label.text()[:40]}")
    window.cache_search.setText("未知歌手 测试歌曲B")
    spin(app, 0.1)
    check(window.cache_table.rowCount() == 1, "缓存搜索支持多关键词（歌名 + 歌手）")
    window.cache_search.setText("")
    spin(app, 0.1)
    check(window.cache_table.rowCount() == 3, "清空缓存搜索恢复全部歌曲")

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

        # 歌单内搜索：过滤右侧曲目、保留原序号、点歌按过滤后行定位
        check(window.pl_search.placeholderText() == "在当前歌单里搜歌名 / 歌手",
              "歌单页签有独立的曲目搜索框")
        window.pl_search.setText("歌B")
        spin(app, 0.1)
        check(window.pl_table.rowCount() == 1 and window.pl_table.item(0, 1).text() == "歌B"
              and window.pl_table.item(0, 0).text() == "2",
              f"歌单搜索过滤并保留原序号: rows={window.pl_table.rowCount()}")
        check("搜索「歌B」命中 1 首" in window.pl_title_label.text(),
              f"歌单标题显示搜索命中数: {window.pl_title_label.text()}")
        controller.current = {"id": "__now__", "title": "占位", "singer": ""}
        controller.queue = []
        ok_f = window._pl_order_row(0)
        check(ok_f is True and any(s.get("id") == sid1 for s in controller.queue),
              f"搜索过滤后点歌定位到被过滤出的歌: {[s.get('id') for s in controller.queue]}")
        controller.queue = []
        window.pl_search.setText("歌手C 歌C")
        spin(app, 0.1)
        check(window.pl_table.rowCount() == 1 and window.pl_table.item(0, 1).text() == "歌C",
              "歌单搜索支持多关键词（歌名 + 歌手）")
        window.pl_search.setText("不存在的歌")
        spin(app, 0.1)
        check(window.pl_table.rowCount() == 0 and "没有匹配" in window.pl_title_label.text(),
              f"歌单搜索无结果提示: {window.pl_title_label.text()}")
        window.pl_search.setText("")
        spin(app, 0.1)
        check(window.pl_table.rowCount() == 3 and "搜索「" not in window.pl_title_label.text(),
              "清空歌单搜索恢复全部曲目")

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
    print("\n== 2b. 历史 / 缓存 / 歌单搜索 ==", flush=True)
    check(window.history_search.placeholderText() == "在历史记录里搜歌名 / 歌手",
          "历史页签有独立的搜索框")
    check(window.cache_search.placeholderText() == "在已缓存的歌里搜歌名 / 歌手",
          "缓存页签有独立的搜索框")
    check(window.pl_search.placeholderText() == "在当前歌单里搜歌名 / 歌手",
          "歌单页签有独立的搜索框")
    orig_hist = list(controller.played_history)
    controller.played_history = [
        {"id": "cloud:1", "title": "晴天", "singer": "周杰伦", "played_at": 1700000300},
        {"id": "cloud:2", "title": "稻香", "singer": "周杰伦", "played_at": 1700000200},
        {"id": "local:3", "title": "泡沫", "singer": "邓紫棋", "played_at": 1700000100},
    ]
    window._refresh_history()
    check(window.history_table.rowCount() == 3, "历史表列出 3 条记录")
    window.history_search.setText("周杰伦")
    spin(app, 0.1)
    check(window.history_table.rowCount() == 2
          and [window.history_table.item(i, 0).text() for i in range(2)] == ["晴天", "稻香"],
          "历史搜索按歌手过滤并保持时间倒序")
    check("搜索「周杰伦」命中 2 首" in window.history_info_label.text(),
          f"历史统计显示搜索命中数: {window.history_info_label.text()}")
    window.history_search.setText("晴天")
    spin(app, 0.1)
    check(window.history_table.rowCount() == 1
          and window.history_table.item(0, 0).text() == "晴天"
          and window._history_song_at(0) and window._history_song_at(0).get("id") == "cloud:1",
          "历史搜索定位到对应歌曲（行映射正确）")
    controller.current = {"id": "__now__", "title": "占位", "singer": ""}
    controller.queue = []
    window._history_order(0)
    check(any(s.get("id") == "cloud:1" for s in controller.queue),
          "历史搜索过滤后双击点歌定位正确")
    controller.queue = []
    window.history_search.setText("邓紫棋")
    spin(app, 0.1)
    check(window.history_table.rowCount() == 1
          and window.history_table.item(0, 3).text() == "本地"
          and window._history_song_at(0).get("id") == "local:3",
          "历史搜索按歌手匹配本地的歌")
    window.history_search.setText("完全没有的歌")
    spin(app, 0.1)
    check(window.history_table.rowCount() == 0 and window._history_song_at(0) is None
          and "命中 0 首" in window.history_info_label.text(),
          "历史搜索无结果提示 0 首")
    window.history_search.setText("")
    spin(app, 0.1)
    check(window.history_table.rowCount() == 3
          and "搜索「" not in window.history_info_label.text(),
          "清空历史搜索恢复全部记录")
    controller.played_history = orig_hist
    window._refresh_history()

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

    def _qq_sess(login_json, extra_cookies=None, base_cookies=None, check_cookies=None, check_url="https://check_url"):
        s = _FakeSess()
        if base_cookies is None:
            base_cookies = {"p_skey": "PSK", "uin": "o123456", "skey": "SK"}
        s.cookies.update(base_cookies)
        s.handlers["check_url" if check_url == "https://check_url" else "check_sig"] = _FakeResp(
            cookies=check_cookies if check_cookies is not None
            else {"p_skey": "PSK", "uin": "o123456", "skey": "SK"})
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

    # 真机问题复现：扫码后 Cookie 里没有 uin（uin 只在 check_sig 地址的 query 里），仍应登录成功
    _uin_url = "https://ssl.ptlogin2.graph.qq.com/check_sig?pttype=1&uin=o007654321&service=login&ptsigx=abc"
    sf_no_uin = _qq_sess({"code": 0, "req": {"code": 0}}, {"qm_keyst": "QKEY_2"},
                         base_cookies={"pt_login_sig": "SIGX"},
                         check_cookies={"p_skey": "PSK2", "skey": "SK2"}, check_url=_uin_url)
    qnouin = qa2._finish_login(sf_no_uin, ["0", "0", _uin_url, "0", "登录成功", "%E5%B0%8F%E6%98%8E"],
                               "%E5%B0%8F%E6%98%8E")
    qa_no = qnouin.get("account") or {}
    check(qnouin["status"] == "confirmed" and qa_no.get("uid") == "7654321" and qa_no.get("nickname") == "小明"
          and "qm_keyst=QKEY_2" in (qa_no.get("token") or ""),
          f"QQ Cookie 无 uin 时从 check_sig 地址解析 QQ 号并登录成功: uid={qa_no.get('uid')} nick={qa_no.get('nickname')}")
    _sig_call = [c for c in sf_no_uin.calls if "check_sig" in c[1]][-1]
    check("pt_login_sig=SIGX" in ((_sig_call[2].get("headers") or {}).get("Cookie") or ""),
          "QQ check_sig 请求显式携带已有会话 Cookie")
    check("uin=o007654321" in (qa_no.get("token") or "") or "uin=7654321" in (qa_no.get("token") or ""),
          f"QQ 最终 Cookie 补上 uin: {qa_no.get('token', '')[:60]}")

    # 授权被拒时给出可诊断信息
    sf_deny = _qq_sess({"code": 0, "req": {"code": 0}}, {"qm_keyst": "QKEY_3"})
    sf_deny.handlers["oauth2.0/authorize"] = _FakeResp(
        headers={"Location": "https://graph.qq.com/oauth2.0/show?which=Login&display=pc"})
    try:
        qa2._finish_login(sf_deny, _qq_args, "小明")
        check(False, "QQ authorize 未返回 code 应报错")
    except plimport.ImportError_ as e:
        check("授权未完成" in str(e) and "授权码" in str(e), f"QQ 授权失败提示明确: {e}")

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
    acool2 = _qs_adapter({"data": {"error_code": 7, "status": "new"}})
    acool2._last_status = "scanned"
    rc2 = acool2.qr_poll({"token": "t1"})
    check(rc2["status"] == "scanned" and "确认登录" in rc2["message"],
          f"汽水已扫码后遇限流 7 不回退成等待: {rc2['message']}")
    areg = _qs_adapter({"data": {"error_code": 0, "status": "new"}})
    areg._last_status = "scanned"
    check(areg.qr_poll({"token": "t1"})["status"] == "scanned", "汽水已扫码后偶发 new 不回退成等待")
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
    _qs_call = [c for c in aconf._qr_s.calls if "check_qrconnect" in c[1]][-1]
    _qs_body = _qs_call[2].get("data") or ""
    _qs_stub = (_qs_call[2].get("headers") or {}).get("x-ss-stub") or ""
    _exp_stub = __import__("hashlib").md5(_qs_body.encode("utf-8")).hexdigest().upper()
    check(_qs_stub == _exp_stub and _qs_body.startswith("is_frontier=false"),
          f"汽水轮询 body 按 key 排序并带 x-ss-stub=MD5 大写、is_frontier 按取码值回传: {_qs_body[:60]}")
    _qs_hdr2 = ([c for c in aconf._qr_s.calls if "check_qrconnect" in c[1]][-1][2].get("headers") or {})
    check((_qs_hdr2.get("x-tt-passport-verify-portrait") or "").endswith(".login")
          and len(_qs_hdr2.get("x-tt-passport-trace-id") or "") == 8,
          "汽水轮询带 x-tt-passport-verify-portrait / x-tt-passport-trace-id 头")
    _qs_qs = [c for c in aconf._qr_s.calls if "check_qrconnect" in c[1]][-1][1].split("?", 1)[-1]
    check("msToken=" in _qs_qs and "device_id=" in _qs_qs and "install_id=" in _qs_qs
          and "did=" in _qs_qs and "iid=" in _qs_qs
          and "request_host=app%253A%252F%252Fresources" in _qs_qs,
          "汽水轮询 query 带完整 SDK 公共参数（msToken/device_id/install_id/request_host 预转义）")
    # is_frontier 取自服务端取码响应，为 true 时轮询原样回传 true
    afr = _qs_adapter({"data": {"error_code": 0, "status": "new"}})
    afr.qr_poll({"token": "t1", "is_frontier": True})
    _fr_body = [c for c in afr._qr_s.calls if "check_qrconnect" in c[1]][-1][2].get("data") or ""
    check(_fr_body.startswith("is_frontier=true"), f"汽水 is_frontier=true 时轮询回传 true: {_fr_body[:40]}")
    # 限流 7：5 秒冷却期内不再发请求（避免连环限流把整个确认窗口打没）
    acd = _qs_adapter({"data": {"error_code": 7, "status": "new"}})
    _st_cd = {"token": "t1"}
    r_cd1 = acd.qr_poll(_st_cd)
    _n1 = len([c for c in acd._qr_s.calls if "check_qrconnect" in c[1]])
    acd._qr_s.handlers["check_qrconnect"] = _FakeResp(json_data={"data": {"error_code": 0, "status": "new"}})
    acd._last_poll_at = time.monotonic() - 3.0   # 超过最小间隔 2.5s，但仍在 5s 冷却期内
    r_cd2 = acd.qr_poll(_st_cd)
    _n2 = len([c for c in acd._qr_s.calls if "check_qrconnect" in c[1]])
    check(r_cd1["status"] == "waiting" and _n2 == _n1 and r_cd2["status"] == "waiting" and "自动重试" in r_cd1["message"],
          f"汽水限流 7 → 5 秒冷却期内跳过请求、不误报失败: {r_cd1['message']}")
    # 最小轮询间隔 2.5s 内复用上次结果
    acd._last_poll_at = time.monotonic()
    acd._cooldown_until = 0.0
    r_cd3 = acd.qr_poll(_st_cd)
    _n3 = len([c for c in acd._qr_s.calls if "check_qrconnect" in c[1]])
    check(_n3 == _n2 and r_cd3["status"] == "waiting", "汽水同一 token 2.5 秒内不重复请求")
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

    # 汽水二维码内容：原样使用服务端下发的 qrcode_index_url（sdk-next 页）
    # 说明：scan_login 改写页只能上报「已扫码」，确认后服务端永远停在 scanned
    sqs = _FakeQSess()
    _idx_url = "https://bff-pc.qishui.com/ucenter_web/app/sdk-next?next_url=x&qr_source_aid=386088&token=TOK9&uc_sdk=scan-auth"
    sqs.handlers["get_qrcode"] = _FakeResp(json_data={"data": {
        "token": "TOK9", "qrcode": "data:image/png;base64,AAAA",
        "qrcode_index_url": _idx_url, "is_frontier": False, "expire_time": 1798386939}})
    aqs = plimport.QishuiAdapter()
    aqs._qr_s = sqs
    _cap = {}
    _orig_make = plimport.make_qr_png

    def _cap_make(text, **kw):
        _cap["text"] = text
        return _orig_make(text, **kw)

    _orig_get_signer = plimport._qishui_get_signer
    _orig_rel_signer = plimport._qishui_release_signer
    plimport._qishui_get_signer = lambda: None          # 强制走纯 HTTP 兜底分支
    plimport._qishui_release_signer = lambda: None
    plimport.make_qr_png = _cap_make
    _orig_ns2 = plimport._new_session
    plimport._new_session = lambda *a, **k: sqs
    try:
        qres2 = aqs.qr_start()
    finally:
        plimport.make_qr_png = _orig_make
        plimport._new_session = _orig_ns2
        plimport._qishui_get_signer = _orig_get_signer
        plimport._qishui_release_signer = _orig_rel_signer
    ctext = _cap.get("text", "")
    check(qres2["png"][:8] == b"\x89PNG\r\n\x1a\n" and qres2["state"].get("token") == "TOK9",
          f"汽水二维码本地重新生成（PNG {len(qres2['png'])} 字节）")
    check(ctext == _idx_url and qres2["state"].get("signed") is False,
          f"汽水二维码原样使用 qrcode_index_url（不再改写 scan_login，无签名页时走 HTTP 兜底）: {ctext[:72]}…")
    check("汽水音乐" in qres2["hint"] and "扫一扫" in qres2["hint"] and "抖音" in qres2["hint"],
          f"汽水扫码提示指向汽水音乐 App 扫一扫: {qres2['hint'][:40]}…")
    _qs2 = qres2["state"]
    check(_qs2.get("is_frontier") is False and _qs2.get("expire_time") == 1798386939
          and len(_qs2.get("device_id") or "") == 16 and len(_qs2.get("install_id") or "") == 15
          and (_qs2.get("ms_token") or "").endswith("==") and len(_qs2.get("ms_token") or "") == 120
          and (_qs2.get("verify_portrait_id") or "").endswith(".login"),
          f"汽水会话状态完整（device_id/install_id/ms_token/verify_portrait_id/is_frontier）")
    _gq_call = [c for c in sqs.calls if "get_qrcode" in c[1]][-1]
    _gq_hdr = _gq_call[2].get("headers") or {}
    _gq_qs = _gq_call[1].split("?", 1)[-1]
    check((_gq_hdr.get("x-tt-passport-verify-portrait") or "").endswith(".login")
          and len(_gq_hdr.get("x-tt-passport-trace-id") or "") == 8,
          "汽水取码带 x-tt-passport-verify-portrait / x-tt-passport-trace-id 头")
    check("msToken=" in _gq_qs and "device_id=" in _gq_qs and "install_id=" in _gq_qs
          and "request_host=app%253A%252F%252Fresources" in _gq_qs,
          "汽水取码带完整 SDK 公共参数")
    # 设备身份持久化复用（同一身份持续使用，避免每次随机 device_id 被风控 error_code=7）
    _dev1 = plimport._qs_load_device()
    _dev_path = plimport._qs_device_file()
    plimport._QS_DEVICE = None
    _dev2 = plimport._qs_load_device()
    check(_dev1 == _dev2 and len(_dev1["device_id"]) == 16 and len(_dev1["install_id"]) == 15
          and os.path.isfile(_dev_path),
          f"汽水设备身份持久化复用（非每次随机）: {_dev1['device_id'][:4]}***")
    _ms_a, _ms_b = plimport._qs_ms_token(), plimport._qs_ms_token()
    check(len(_ms_a) == 120 and _ms_a.endswith("==") and _ms_a != _ms_b,
          f"汽水 msToken 每次随机 88 字节 base64url + ==: {len(_ms_a)} 字符")

    # 汽水签名页模式（正式路径）：取码/轮询都经安全页发（页面自动补 a_bogus），
    # 登录态从隔离浏览器 Cookie 罐收割；完成后关闭会话并释放无头浏览器
    class _FakeSigner:
        def __init__(self):
            self.calls = []
            self.closed = []
            self.jar = {"sessionid": "SID_SIGN", "sessionid_ss": "SID_SIGN_SS",
                        "passport_csrf_token": "CSRF_S"}

        def new_session(self, ms_token):
            self.calls.append(("new_session", ms_token))
            return {"ctx": "CTX_S", "tid": "T_S", "sid": "S_S"}

        def browser_info(self, page):
            return "ENC_FP123"

        def request(self, page, method, url, headers=None, body=None, timeout=20):
            self.calls.append((method, url, headers or {}, body, (page or {}).get("sid")))
            if "get_qrcode" in url:
                payload = {"data": {"token": "TOK_S", "qrcode_index_url": _idx_url,
                                    "is_frontier": False, "expire_time": 1798386939}}
            else:
                payload = {"data": {"error_code": 0, "status": "confirmed"}}
            return {"status": 200, "body": __import__("json").dumps(payload),
                    "responseURL": url + "&a_bogus=" + "B" * 44, "headers": ""}

        def cookies(self, page):
            return dict(self.jar)

        def close_session(self, page):
            self.closed.append(page)

    _fs = _FakeSigner()
    _fb = {"released": 0}
    _orig_get_signer = plimport._qishui_get_signer
    _orig_rel_signer = plimport._qishui_release_signer
    plimport._qishui_get_signer = lambda: _fs
    plimport._qishui_release_signer = lambda: _fb.__setitem__("released", _fb["released"] + 1)
    _cap2 = {}
    _orig_make2 = plimport.make_qr_png

    def _cap_make2(text, **kw):
        _cap2["text"] = text
        return _orig_make2(text, **kw)

    plimport.make_qr_png = _cap_make2
    try:
        asig = plimport.QishuiAdapter()
        asig._me = lambda cookie: {"platform": "qishui", "uid": "8", "nickname": "签名页测试",
                                   "token": cookie, "extra": {}}
        sres = asig.qr_start()
        sst = sres["state"]
        spoll = asig.qr_poll(sst)
    finally:
        plimport.make_qr_png = _orig_make2
        plimport._qishui_get_signer = _orig_get_signer
        plimport._qishui_release_signer = _orig_rel_signer
    _gq_s = [c for c in _fs.calls if c[0] == "GET" and "get_qrcode" in c[1]]
    _pl_s = [c for c in _fs.calls if c[0] == "POST" and "check_qrconnect" in c[1]]
    check(_gq_s and _gq_s[0][2].get("Cookie") is None and _cap2.get("text") == _idx_url,
          f"汽水签名页模式：取码经页面发（不带手工 Cookie），二维码仍用 index_url 原样: {_cap2.get('text', '')[:56]}…")
    check(sst.get("signed") is True and sst.get("token") == "TOK_S",
          "汽水签名页模式：状态标记 signed=True，token 来自签名页响应")
    check("account_sdk_source_info=ENC_FP123" in _gq_s[0][1]
          and "x-tt-trace-id" in _gq_s[0][2] and _gq_s[0][2].get("x-tt-passport-trace-id"),
          "汽水签名页模式：取码带真实浏览器指纹 account_sdk_source_info 与 x-tt-trace-id")
    check(bool(_pl_s) and _pl_s[0][3].startswith("is_frontier=false") and _pl_s[0][4] == "S_S"
          and (_pl_s[0][2].get("x-ss-stub") or "") == __import__("hashlib").md5(
              (_pl_s[0][3] or "").encode("utf-8")).hexdigest().upper(),
          "汽水签名页模式：轮询在页面会话里发，body 排序并带 x-ss-stub")
    sat = (spoll.get("account") or {}).get("token") or ""
    check(spoll["status"] == "confirmed" and "sessionid=SID_SIGN" in sat and "sessionid_ss=SID_SIGN_SS" in sat,
          f"汽水签名页模式：从浏览器 Cookie 罐收割 sessionid 登录成功: {sat[:48]}")
    check(bool(_fs.closed) and _fb["released"] >= 1,
          "汽水签名页模式：登录成功后关闭浏览器会话并释放无头浏览器")
    # 签名页请求异常时轮询不判失败（保留已扫码状态、自动重试）
    _sbad = plimport.QishuiAdapter()
    _sbad._signer = _fs
    _sbad._signer_page = {"sid": "S_S"}
    _sbad._last_status = "scanned"

    def _boom(*a, **k):
        raise RuntimeError("signer timeout")

    _sbad._signer = type("X", (), {"request": staticmethod(_boom), "cookies": lambda self, p: {},
                                   "close_session": lambda self, p: None})()
    _rbad2 = _sbad.qr_poll({"token": "t1", "signed": True})
    check(_rbad2["status"] == "scanned" and "自动重试" in _rbad2["message"],
          f"汽水签名页异常时保留已扫码状态并自动重试: {_rbad2['message']}")

    # 汽水 2046 二次验证闭环：安全页拉起官方验证组件 → 窗口显示 → 用户完成后带 biz_params+isResend 重发
    _nbp = plimport._qs_norm_biz_params
    check(_nbp({"a": "1", "b": None, "c": {"x": 2}}) == {"a": "1", "c": '{"x":2}'}
          and _nbp('{"k": "v", "n": 3}') == {"k": "v", "n": "3"}
          and _nbp("a=1&b=hello+world") == {"a": "1", "b": "hello world"}
          and _nbp(None) == {} and _nbp("") == {},
          "汽水 biz_params 三种形态（对象/JSON 串/查询串）归一为键值对")

    class _MfaSigner:
        def __init__(self, resend_payloads=None):
            self.calls = []
            self.started = []
            self.shown = 0
            self.hidden = 0
            self.closed = []
            self.state = {"state": "running"}
            self.resend_payloads = list(resend_payloads or [])
            self.jar = {"sessionid": "SID_MFA", "passport_csrf_token": "CSRF_M"}

        def new_session(self, ms_token):
            return {"ctx": "CTX_M", "tid": "T_M", "sid": "S_M"}

        def browser_info(self, page):
            return "ENC_MFA"

        def start_second_verify(self, page, decision, general=None):
            self.started.append((dict(decision or {}), dict(general or {})))
            self.state = {"state": "running"}
            return True

        def show_window(self, page):
            self.shown += 1
            return True

        def hide_window(self, page):
            self.hidden += 1

        def mfa_state(self, page):
            return dict(self.state)

        def request(self, page, method, url, headers=None, body=None, timeout=20):
            self.calls.append((method, url, headers or {}, body, (page or {}).get("sid")))
            if "get_qrcode" in url:
                payload = {"data": {"token": "TOK_M", "qrcode_index_url": _idx_url, "is_frontier": False}}
            elif "isResend=true" in url:
                payload = (self.resend_payloads.pop(0) if self.resend_payloads
                           else {"data": {"error_code": 0, "status": "waiting"}})
            else:
                payload = {"data": {
                    "error_code": 2046, "status": "new", "description": "为保障你的账号安全，请完成二次验证",
                    "biz_params": {"verify_ticket": "TK1", "extra": {"a": 1}},
                    "url": "https://verify.zijieapi.com/obj/verify.js",
                    "verify_from": "verify", "verify_ways": [{"way": "sms"}],
                    "verify_scene_desc": "登录保护",
                    "event_params": {"verify_reason": "login", "verify_scene": "scan"}}}
            return {"status": 200, "body": __import__("json").dumps(payload),
                    "responseURL": url + "&a_bogus=" + "B" * 44, "headers": ""}

        def cookies(self, page):
            return dict(self.jar)

        def close_session(self, page):
            self.closed.append(page)

    def _mfa_setup(signer, resend_payloads=None):
        if resend_payloads is not None:
            signer.resend_payloads = list(resend_payloads)
        plimport._qishui_get_signer = lambda: signer
        plimport._qishui_release_signer = lambda: _mrel.__setitem__("n", _mrel["n"] + 1)
        plimport.make_qr_png = lambda text, **kw: _orig_make2(text, **kw)
        a = plimport.QishuiAdapter()
        a._me = lambda cookie: {"platform": "qishui", "uid": "7", "nickname": "二次验证测试",
                                "token": cookie, "extra": {}}
        return a, a.qr_start()

    _mrel = {"n": 0}
    _orig_get_m = plimport._qishui_get_signer
    _orig_rel_m = plimport._qishui_release_signer
    _orig_make_m = plimport.make_qr_png
    try:
        # 2046 → 拉起验证窗口，等待用户在浏览器里完成；轮询期间不重复打服务端
        _ms1 = _MfaSigner([{"data": {"error_code": 0, "status": "confirmed"}}])
        _am1, _mres1 = _mfa_setup(_ms1)
        _mst1 = _mres1["state"]
        _mr1 = _am1.qr_poll(_mst1)
        check(_mr1["status"] == "scanned" and "安全验证" in _mr1["message"] and "浏览器窗口" in _mr1["message"],
              f"汽水 2046 → 提示在弹出的浏览器窗口完成安全验证: {_mr1['message'][:40]}…")
        check(_ms1.shown == 1 and len(_ms1.started) == 1,
              "汽水 2046 → 在安全页拉起官方二次验证组件并显示验证窗口")
        _dec0, _gp0 = _ms1.started[0]
        check(_dec0.get("verify_ticket") is None and _dec0.get("url") == "https://verify.zijieapi.com/obj/verify.js"
              and str(_dec0.get("biz_params") or "") and bool(_dec0.get("verify_portrait_id")),
              "汽水 2046 决策 {**外层, **data} 合并后交给官方组件（含 url/biz_params/verify_portrait_id）")
        check(_gp0.get("device_id") == _mst1["device_id"] and _gp0.get("iid") == _mst1["install_id"]
              and _gp0.get("device_platform") == "PC",
              f"汽水二次验证组件拿到设备通用参数 generalParams: {_gp0.get('device_platform')}")
        _ms1.state = {"state": "running"}
        _mr1b = _am1.qr_poll(_mst1)
        check(_mr1b["status"] == "scanned" and "安全验证" in _mr1b["message"]
              and len([c for c in _ms1.calls if "check_qrconnect" in c[1]]) == 1,
              "汽水二次验证进行中：轮询只读本地窗口状态，不重复请求服务端")
        # 用户在窗口里完成验证 → 带原决策 biz_params + isResend=true 重发确认 → 登录成功
        _ms1.state = {"state": "done", "result": {"status": True}}
        _mr2 = _am1.qr_poll(_mst1)
        _resend_calls = [c for c in _ms1.calls if "check_qrconnect" in c[1] and "isResend=true" in c[1]]
        _rc0 = _resend_calls[0] if _resend_calls else ("", "", {}, "", "")
        _rb = _rc0[3] or ""
        check(len(_resend_calls) == 1 and "verify_ticket=TK1" in _rb and "extra=" in _rb
              and _rb.startswith("is_frontier=false") and "token=TOK_M" in _rb,
              f"汽水验证完成后重发 check_qrconnect(isResend=true) 并并入 biz_params: {_rb[:90]}")
        check((_rc0[2].get("x-ss-stub") or "") == __import__("hashlib").md5(_rb.encode("utf-8")).hexdigest().upper()
              and _rc0[1].count("isResend=true") == 1,
              "汽水重发请求：x-ss-stub 按新 body 重算，isResend=true 在查询参数里")
        _mk = (_mr2.get("account") or {}).get("token") or ""
        check(_mr2["status"] == "confirmed" and "sessionid=SID_MFA" in _mk and _ms1.closed,
              f"汽水二次验证通过 → 重发确认拿到登录态并关闭验证窗口: {_mk[:40]}")
        check(_mrel["n"] >= 1, "汽水二次验证登录成功后释放浏览器")

        # 重发后平台仍返回 2046：保持等待并再次显示验证窗口
        _ms2 = _MfaSigner([{"data": {"error_code": 2046, "status": "new",
                                     "biz_params": {"verify_ticket": "TK2"}}}])
        _am2, _mres2 = _mfa_setup(_ms2)
        _mst2 = _mres2["state"]
        _am2.qr_poll(_mst2)
        _ms2.state = {"state": "done", "result": {"status": True}}
        _mr3 = _am2.qr_poll(_mst2)
        check(_mr3["status"] == "scanned" and "仍要求" in _mr3["message"] and len(_ms2.started) == 2
              and _mst2.get("mfa_active") is True and bool(_mst2.get("mfa_decision", {}).get("verify_ticket") is None)
              and _ms2.shown == 2,
              f"汽水重发后仍 2046 → 更新决策并再次弹出验证窗口: {_mr3['message'][:36]}…")

        # 用户取消/验证失败：收起窗口并明确报错（可刷新重试）
        _ms3 = _MfaSigner()
        _am3, _mres3 = _mfa_setup(_ms3)
        _mst3 = _mres3["state"]
        _am3.qr_poll(_mst3)
        _ms3.state = {"state": "done", "result": {"status": False, "message": "用户取消二次验证"}}
        _mr4 = _am3.qr_poll(_mst3)
        check(_mr4["status"] == "error" and "二次验证未完成" in _mr4["message"] and "用户取消" in _mr4["message"]
              and _ms3.hidden >= 1 and _ms3.closed,
              f"汽水二次验证取消 → 明确报错并收起验证窗口: {_mr4['message'][:44]}…")

        # 组件加载失败：同样明确报错，不无限等待
        _ms4 = _MfaSigner()
        _am4, _mres4 = _mfa_setup(_ms4)
        _mst4 = _mres4["state"]
        _am4.qr_poll(_mst4)
        _ms4.state = {"state": "error", "message": "二次验证组件加载失败：verify.js"}
        _mr5 = _am4.qr_poll(_mst4)
        check(_mr5["status"] == "error" and "组件加载失败" in _mr5["message"],
              f"汽水二次验证组件异常 → 明确报错: {_mr5['message'][:44]}…")
    finally:
        plimport._qishui_get_signer = _orig_get_m
        plimport._qishui_release_signer = _orig_rel_m
        plimport.make_qr_png = _orig_make_m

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

    # ============================================================
    print("\n== 8. 歌单批量缓存 + 源池 v1.5.8 ==", flush=True)
    import requests as _rq8
    check(core.DEFAULT_HOSTS[:1] == ["http://w345.my"] and len(core.DEFAULT_HOSTS) == 8
          and "http://b.sktv.top" in core.DEFAULT_HOSTS and "http://z.w345.my" in core.DEFAULT_HOSTS,
          f"源池 8 源轮转：w345.my 主源 + 开源分支收录的 b.sktv.top / z.w345.my: {core.DEFAULT_HOSTS}")
    _e404 = _rq8.exceptions.HTTPError("404")
    _e404.response = type("R", (), {"status_code": 404})()
    _e500 = _rq8.exceptions.HTTPError("500")
    _e500.response = type("R", (), {"status_code": 500})()
    check(core.is_source_dead_error(core.AnnouncementFileError("a"))
          and core.is_source_dead_error(_e404) and not core.is_source_dead_error(_e500),
          "源已死判据：公告文件 / 403 / 404 / 410 免费换源，500 等仍计尝试次数")

    # 源已死免费换源 + 沉底轮转（模拟：404 → 公告 → 成功）
    _calls = {"resolve": 0, "download": 0}
    _ctl2 = win.Controller(dict(cfg))
    _ctl2.ensure_and_play = lambda song: None
    _ctl2.resolver.hosts = ["http://dead1", "http://dead2", "http://good"]

    def _fake_resolve(musicno, resolution="720"):
        _calls["resolve"] += 1
        _ctl2.resolver.last_host = _ctl2.resolver.hosts[0]
        return f"http://cdn.example/{musicno}.ts"

    def _fake_download(url, dest, on_progress=None, logger=None):
        _calls["download"] += 1
        if _calls["download"] == 1:
            raise _e404
        if _calls["download"] == 2:
            raise core.AnnouncementFileError("announce")
        with open(dest, "wb") as f:
            f.write(b"\x47" * 4096)
        return 4096

    _ctl2.resolver.resolve = _fake_resolve
    _orig_dl = core.download_song
    core.download_song = _fake_download
    try:
        _fsong = {"id": "smoke_r9_fake", "musicno": "1234567",
                  "filename": "1234567.ts", "title": "模拟歌", "singer": "模拟"}
        _ctl2._download_worker(_fsong, False)
    finally:
        core.download_song = _orig_dl
    check(_calls == {"resolve": 3, "download": 3},
          f"下载遇到 404/公告免费换源重试 3 轮成功: {_calls}")
    check(os.path.isfile(os.path.join(fake_cache, "1234567.ts")), "换源重试后文件成功落盘")
    try:
        os.remove(os.path.join(fake_cache, "1234567.ts"))
    except OSError:
        pass

    # 页面按钮
    check(hasattr(window, "pl_cache_btn") and window.pl_cache_btn.text() == "缓存歌单"
          and hasattr(window, "pl_cache_stop_btn") and window.pl_cache_stop_btn.text() == "停止缓存",
          "歌单页有「缓存歌单」「停止缓存」按钮")
    check(window.pl_cache_stop_btn.isHidden(), "未缓存时「停止缓存」按钮隐藏")

    if have_db and len(ktv) >= 2:
        from PySide6.QtWidgets import QApplication as _QA
        _app8 = _QA.instance()
        window.pl_current_playlist_id = p_a
        window.pl_search.setText("")
        window._pl_show_playlist(p_a)
        spin(_app8, 0.1)
        _song0 = window._pl_ktv_song(window.pl_songs[0])
        _song1 = window._pl_ktv_song(window.pl_songs[1])
        _f0 = controller.cache_path(_song0)
        _f1 = controller.cache_path(_song1)
        _ids = {_song0["id"], _song1["id"]}
        for _f in (_f0, _f1):
            try:
                os.remove(_f)
            except OSError:
                pass
        _res_calls = []

        def _fake_res8(musicno, resolution="720"):
            _res_calls.append(musicno)
            return f"http://cdn.example/{musicno}.ts"

        def _fake_dl8(url, dest, on_progress=None, logger=None):
            with open(dest, "wb") as f:
                f.write(b"\x47" * 2048)
            if on_progress:
                on_progress(1024, 2048)
                on_progress(2048, 2048)
            return 2048

        _orig_res8 = controller.resolver.resolve
        _orig_dl8 = core.download_song
        controller.resolver.resolve = _fake_res8
        core.download_song = _fake_dl8
        try:
            win.QMessageBox = FakeMB
            FakeMB.answer = FakeMB.Yes
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            check(not window.pl_cache_btn.isEnabled() and not window.pl_cache_stop_btn.isHidden(),
                  "开始缓存后禁用「缓存歌单」并显示「停止缓存」")
            spin(_app8, 0.1)
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 10:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            _qs = [c for c in FakeMB.calls if c[0] == "question"]
            check(_qs and "歌单甲" in _qs[-1][2] and f"{len(_ids)} 首" in _qs[-1][2]
                  and "已缓存会自动跳过" in _qs[-1][2],
                  f"缓存前弹确认框（歌单名/数量/跳过说明）: {_qs[-1][2][:46] if _qs else ''}")
            check(os.path.isfile(_f0) and os.path.isfile(_f1)
                  and set(_res_calls) == {_song0["musicno"], _song1["musicno"]},
                  f"歌单可点播歌曲全部下载到缓存目录: {[os.path.basename(_f0), os.path.basename(_f1)]}")
            check("缓存完成：成功 2 首" in window.pl_cache_label.text()
                  and "跳过已缓存 0 首" in window.pl_cache_label.text()
                  and "失败 0 首" in window.pl_cache_label.text(),
                  f"缓存完成后显示汇总: {window.pl_cache_label.text()}")
            check(window.pl_cache_btn.isEnabled() and window.pl_cache_stop_btn.isHidden(),
                  "缓存完成后恢复按钮状态")
            _infos = [c for c in FakeMB.calls if c[0] == "information"]
            check(not _infos,
                  f"r12：缓存完成后不再弹窗提示（information 次数={len(_infos)}）")
            check("缓存完成：成功 2 首" in window.statusBar().currentMessage(),
                  f"缓存完成后状态栏显示汇总: {window.statusBar().currentMessage()}")
            _cache_names = [f for f in os.listdir(fake_cache)]
            check(os.path.basename(_f0) in _cache_names and os.path.basename(_f1) in _cache_names
                  and window.cache_table.rowCount() >= 2,
                  f"「我的缓存」刷新后能看到新下载的歌: rows={window.cache_table.rowCount()}")

            # ── r11：歌单缓存 → 我的缓存 / 歌单「已缓存」标记 实时同步 ──
            _cache_titles = [window.cache_table.item(r, 0).text()
                             for r in range(window.cache_table.rowCount())
                             if window.cache_table.item(r, 0) is not None]
            check(_song0.get("title", "") in _cache_titles and _song1.get("title", "") in _cache_titles,
                  f"歌单缓存完的歌出现在「我的缓存」列表: {[t for t in _cache_titles if t in (_song0.get('title'), _song1.get('title'))]}")
            check(window.pl_table.item(0, 3).text() == "✓ 已缓存"
                  and window.pl_table.item(1, 3).text() == "✓ 已缓存",
                  f"歌单页对应行标记为已缓存: {[window.pl_table.item(r, 3).text() for r in range(2)]}")
            check("已缓存 2 首" in window.pl_title_label.text(),
                  f"歌单标题显示已缓存数量: {window.pl_title_label.text()}")

            # 逐首实时同步：第一首下完、第二首还在下载时，「我的缓存」和歌单标记已经更新
            os.remove(_f0)
            os.remove(_f1)
            window._refresh_cache_table()
            window._refresh_playlist_tree(keep_selection=True)
            window.pl_current_playlist_id = p_a
            window._pl_show_playlist(p_a)
            window.tabs.setCurrentWidget(window.pl_tab)
            spin(_app8, 0.1)
            _titles_before = [window.cache_table.item(r, 0).text()
                              for r in range(window.cache_table.rowCount())
                              if window.cache_table.item(r, 0) is not None]
            check(_song0["title"] not in _titles_before and _song1["title"] not in _titles_before
                  and window.pl_table.item(0, 3).text() == "✓ 可点播",
                  "缓存前「我的缓存」无这两首、歌单状态为可点播")
            import threading as _th8
            _gate8 = _th8.Event()
            _seen8 = _th8.Event()

            def _fake_dl_gate(url, dest, on_progress=None, logger=None):
                if _seen8.is_set():
                    _gate8.wait(5)
                with open(dest, "wb") as f:
                    f.write(b"\x47" * 2048)
                _seen8.set()
                return 2048

            core.download_song = _fake_dl_gate
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            _t0 = time.time()
            while not _seen8.is_set() and time.time() - _t0 < 5:
                spin(_app8, 0.03)
            spin(_app8, 0.3)
            _still_running = controller.is_playlist_caching()
            _titles_mid = [window.cache_table.item(r, 0).text()
                           for r in range(window.cache_table.rowCount())
                           if window.cache_table.item(r, 0) is not None]
            check(_still_running and _song0["title"] in _titles_mid,
                  f"歌单仍在缓存中时，第一首已实时出现在「我的缓存」（运行中={_still_running}）")
            check(window.pl_table.item(0, 3).text() == "✓ 已缓存"
                  and "已缓存 1 首" in window.pl_title_label.text(),
                  f"歌单仍在缓存中时，第一首行已标已缓存、标题计数实时更新: {window.pl_title_label.text()}")
            _gate8.set()
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 10:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            check(os.path.isfile(_f0) and os.path.isfile(_f1)
                  and "已缓存 2 首" in window.pl_title_label.text()
                  and window.pl_table.item(1, 3).text() == "✓ 已缓存",
                  "第二首下完后「我的缓存」与歌单标记全部同步完成")
            core.download_song = _fake_dl8

            # 再点一次：全部已缓存 → 直接提示无需下载，不再取址（也不弹窗）
            _res_calls.clear()
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            spin(_app8, 0.2)
            _infos = [c for c in FakeMB.calls if c[0] == "information"]
            check(not _res_calls and not _infos
                  and "已全部缓存" in window.pl_cache_label.text()
                  and "无需重复下载" in window.statusBar().currentMessage(),
                  f"全部已缓存时不重复下载、不弹窗，仅标签/状态栏提示: {window.pl_cache_label.text()}")

            # 删掉其中一首的缓存再点：自动跳过已缓存，只下缺的那首
            os.remove(_f1)
            _res_calls.clear()
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 10:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            _qs = [c for c in FakeMB.calls if c[0] == "question"]
            check(_qs and "其中 1 首已缓存会自动跳过，本次需下载 1 首" in _qs[-1][2],
                  f"部分已缓存时确认框说明跳过数量: {_qs[-1][2][:60] if _qs else ''}")
            check(len(_res_calls) == 1 and os.path.isfile(_f1),
                  f"自动跳过已缓存只下载缺少的 1 首（取址 {len(_res_calls)} 次）")
            check("缓存完成：成功 1 首" in window.pl_cache_label.text()
                  and "跳过已缓存 1 首" in window.pl_cache_label.text(),
                  f"部分缓存汇总正确: {window.pl_cache_label.text()}")

            # 停止缓存：下载进行中调用「停止缓存」→ 丢弃 .part、不计失败、状态为已停止
            os.remove(_f0)
            os.remove(_f1)
            _res_calls.clear()

            def _fake_dl_slow(url, dest, on_progress=None, logger=None):
                with open(dest + ".part", "wb") as f:
                    f.write(b"\x47" * 512)
                for _k in range(1, 41):
                    time.sleep(0.02)
                    if on_progress:
                        on_progress(_k * 25, 1000)
                os.replace(dest + ".part", dest)
                return 1000

            core.download_song = _fake_dl_slow
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            spin(_app8, 0.25)
            check(not window.pl_cache_stop_btn.isHidden()
                  and "缓存中" in window.pl_cache_label.text(),
                  f"缓存进行中显示进度: {window.pl_cache_label.text()[:44]}")
            window._pl_cache_stop()
            spin(_app8, 0.05)
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 10:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            check(window.pl_cache_label.text().startswith("已停止缓存")
                  and window.pl_cache_btn.isEnabled() and window.pl_cache_stop_btn.isHidden(),
                  f"停止缓存后显示已停止并恢复按钮: {window.pl_cache_label.text()}")
            check(not os.path.exists(_f0) and not os.path.exists(_f0 + ".part")
                  and not os.path.exists(_f1),
                  "停止缓存后当前文件与 .part 清理干净，不再继续下一首")
            check(not any(c[0] == "information" and "没下载成功" in c[2] for c in FakeMB.calls),
                  "用户主动停止不弹失败提示")

            # 下载失败：记录失败歌名，结果写在标签/悬停提示/状态栏，不弹窗
            os.remove(_f0) if os.path.exists(_f0) else None
            os.remove(_f1) if os.path.exists(_f1) else None

            def _fake_res_fail(musicno, resolution="720"):
                _res_calls.append(musicno)
                raise core.ResolveError("模拟源站全挂")

            controller.resolver.resolve = _fake_res_fail
            _res_calls.clear()
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 20:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            _infos = [c for c in FakeMB.calls if c[0] == "information"]
            check("失败 2 首" in window.pl_cache_label.text() and not _infos,
                  f"全部失败时汇总失败数且不弹窗: {window.pl_cache_label.text()}")
            check(_song0.get("title", "") in window.pl_cache_label.toolTip()
                  and _song1.get("title", "") in window.pl_cache_label.toolTip()
                  and "失败 2 首" in window.statusBar().currentMessage()
                  and "没下载成功" in window.statusBar().currentMessage(),
                  f"失败歌名写在标签悬停提示与状态栏: {window.statusBar().currentMessage()[:60]}")
            check(not os.path.exists(_f0) and not os.path.exists(_f1),
                  "下载失败不会留下缓存文件")

            # r12：文件已经落盘但下载收尾报错 → 不能算失败（明明已下载却又提示失败）
            def _fake_res_ok(musicno, resolution="720"):
                _res_calls.append(musicno)
                return f"http://cdn.example/{musicno}.ts"

            def _fake_dl_write_then_raise(url, dest, on_progress=None, logger=None):
                with open(dest, "wb") as f:
                    f.write(b"\x47" * 2048)
                raise OSError("模拟下载落盘后收尾报错")

            controller.resolver.resolve = _fake_res_ok
            core.download_song = _fake_dl_write_then_raise
            FakeMB.calls.clear()
            window._pl_cache_selected_playlist()
            _t0 = time.time()
            while controller.is_playlist_caching() and time.time() - _t0 < 20:
                spin(_app8, 0.05)
            spin(_app8, 0.3)
            check("成功 2 首" in window.pl_cache_label.text()
                  and "失败 0 首" in window.pl_cache_label.text()
                  and not any(c[0] == "information" for c in FakeMB.calls),
                  f"文件已落盘时即便收尾报错也按成功计，不误报失败: {window.pl_cache_label.text()}")
            _titles_after = [window.cache_table.item(r, 0).text()
                             for r in range(window.cache_table.rowCount())
                             if window.cache_table.item(r, 0) is not None]
            check(_song0.get("title", "") in _titles_after
                  and _song1.get("title", "") in _titles_after
                  and window.pl_table.item(0, 3).text() == "✓ 已缓存"
                  and "已缓存 2 首" in window.pl_title_label.text(),
                  f"落盘成功的歌同步进「我的缓存」并标记已缓存: {window.pl_cache_label.text()}")
        finally:
            controller.resolver.resolve = _orig_res8
            core.download_song = _orig_dl8
            FakeMB.answer = FakeMB.Yes
            win.QMessageBox = orig_qmb
            # 清理本段产生的缓存文件，避免影响后续用例
            for _f in (_f0, _f1):
                try:
                    os.remove(_f)
                except OSError:
                    pass
            window._refresh_cache_table()

    # ============================================================
    print("\n== 9. 扫码点歌（同步上游 v1.5.8）==", flush=True)
    import requests as _rq

    check(cfg.get("remote_enabled", True) is True, "配置默认开启扫码点歌（remote_enabled=True）")
    check(hasattr(window, "btn_remote") and window.btn_remote.text() == "扫码点歌",
          "顶栏有「扫码点歌」入口按钮")
    check(hasattr(window, "remote_check") and window.remote_check.isChecked(),
          "设置页有「开启扫码点歌」开关且默认勾选")
    check(isinstance(win.lan_ip(), str) and win.lan_ip().count(".") == 3,
          f"能取到本机局域网地址: {win.lan_ip()}")
    controller.queue = []
    controller.current = None
    url = window._start_remote() or window.remote.url
    check(bool(url) and url.startswith("http://") and str(window.remote.port) in url
          and window.remote.ip in url,
          f"扫码点歌服务启动并返回实际地址: {url}")
    pix = win.qr_pixmap(url, 320)
    check(not pix.isNull() and pix.width() == 320, "二维码按实际地址生成（320px）")
    sess = _rq.Session()
    sess.trust_env = False
    try:
        r = sess.get(url, timeout=10)
        check(r.status_code == 200 and "宅家KTV" in r.text and "手机点歌" in r.text,
              "手机点歌页可访问（含品牌与功能文案）")
        if have_db:
            r = sess.get(url + "api/hot", timeout=15)
            hot_j = r.json() if r.status_code == 200 else {}
            check(r.status_code == 200 and bool(hot_j.get("songs")),
                  f"热门歌曲接口返回歌曲: {len(hot_j.get('songs') or [])} 首")
            r = sess.get(url + "api/search", params={"q": "偏爱"}, timeout=20)
            s_j = r.json() if r.status_code == 200 else {}
            songs = s_j.get("songs") or []
            check(r.status_code == 200 and bool(songs), f"手机搜索接口有结果: {len(songs)} 首")
            if len(songs) >= 2:
                target, target2 = songs[0], songs[1]
                r = sess.post(url + "api/order", json={"id": target["id"]}, timeout=15)
                j = r.json()
                spin(app, 0.1)
                in_q = any(s["id"] == target["id"] for s in controller.queue)
                is_cur = bool(controller.current and controller.current["id"] == target["id"])
                check(r.status_code == 200 and j.get("ok") and (in_q or is_cur),
                      f"手机点歌成功进入队列/播放: {target.get('title')}")
                r = sess.post(url + "api/order", json={"id": target2["id"]}, timeout=15)
                j2 = r.json()
                spin(app, 0.1)
                check(j2.get("ok") and any(s["id"] == target2["id"] for s in controller.queue),
                      f"连点第二首进入已点列表: {target2.get('title')}")
                r = sess.get(url + "api/queue", timeout=10)
                qj = r.json()
                check(r.status_code == 200 and (qj.get("current") or qj.get("queue")),
                      "已点列表接口返回当前/队列")
                r = sess.post(url + "api/remove", json={"id": target2["id"]}, timeout=10)
                spin(app, 0.1)
                check(r.status_code == 200 and r.json().get("ok")
                      and not any(s["id"] == target2["id"] for s in controller.queue),
                      "手机删除已点歌曲生效")
                # ── r10：手机点歌升级（点歌人 / 切歌 / 原唱开关 / 调顺序） ──
                page = sess.get(url, timeout=10).text
                check(all(k in page for k in ("切歌", "原唱", "/api/skip", "/api/vocal",
                                              "/api/move", "点歌人", "改名", "歌友")),
                      "手机点歌页含切歌/原唱开关/调顺序/点歌人改名入口")
                # 当前正在播的 target 是没填名字点的 → 系统随机分配「歌友XXXX」
                qj = sess.get(url + "api/queue", timeout=10).json()
                cur_by = (qj.get("current") or {}).get("by", "")
                check((qj.get("current") or {}).get("id") == target["id"]
                      and cur_by.startswith("歌友") and len(cur_by) >= 6,
                      f"未填用户名点歌时系统随机分配点歌人: {cur_by}")
                check("vocal_original" in qj and qj.get("vocal_original") is True,
                      "已点接口返回原唱开关状态（默认原唱开）")
                spin(app, 0.05)
                window._refresh_now()
                check(cur_by in window.now_label.text() and "点" in window.now_label.text(),
                      f"电脑端正在播放显示点歌人: {window.now_label.text()}")
                if len(songs) >= 3:
                    t3 = songs[2]
                    r = sess.post(url + "api/order",
                                  json={"id": target2["id"], "user": "小明"}, timeout=15)
                    j_ming = r.json()
                    r = sess.post(url + "api/order",
                                  json={"id": t3["id"], "user": "  "}, timeout=15)
                    j_anon = r.json()
                    spin(app, 0.05)
                    qj = sess.get(url + "api/queue", timeout=10).json()
                    qlist = qj.get("queue") or []
                    check(j_ming.get("ok") and j_ming.get("by") == "小明"
                          and len(qlist) >= 2 and qlist[0].get("id") == target2["id"]
                          and qlist[0].get("by") == "小明",
                          "指定用户名点歌：已点列表记录点歌人「小明」")
                    anon_by = j_anon.get("by") or ""
                    check(j_anon.get("ok") and anon_by.startswith("歌友")
                          and len(qlist) >= 2 and qlist[1].get("by") == anon_by,
                          f"用户名留空点歌：系统随机分配点歌人 {anon_by}")
                    check(controller.order_owner.get(target2["id"]) == "小明"
                          and controller.order_owner.get(t3["id"]) == anon_by,
                          "控制器记录每首歌的点歌人")
                    window._refresh_queue()
                    spin(app, 0.05)
                    _it0 = window.queue_list.item(0)
                    _it1 = window.queue_list.item(1)
                    it0 = _it0.text() if _it0 is not None else ""
                    it1 = _it1.text() if _it1 is not None else ""
                    check("小明 点" in it0 and (anon_by + " 点") in it1,
                          f"电脑端已点列表显示点歌人: {it0} / {it1}")
                    r = sess.post(url + "api/move", json={"id": t3["id"], "dir": -1}, timeout=10)
                    jm = r.json()
                    spin(app, 0.05)
                    ids_now = [s["id"] for s in controller.queue]
                    check(r.status_code == 200 and jm.get("ok") and jm.get("moved")
                          and ids_now[:2] == [t3["id"], target2["id"]],
                          "手机上调顺序：第 2 首上移到下一首")
                    qj = sess.get(url + "api/queue", timeout=10).json()
                    check([s.get("id") for s in (qj.get("queue") or [])][:2]
                          == [t3["id"], target2["id"]]
                          and qj["queue"][0].get("by") == anon_by,
                          "调序后点歌人跟着歌曲走")
                    r = sess.post(url + "api/move", json={"id": t3["id"], "dir": -1}, timeout=10)
                    jm2 = r.json()
                    check(jm2.get("ok") and not jm2.get("moved")
                          and "第一位" in jm2.get("message", ""),
                          "已在第一位再上移：提示已到顶且顺序不变")
                    r = sess.post(url + "api/move", json={"id": target2["id"], "to": 0}, timeout=10)
                    jm3 = r.json()
                    spin(app, 0.05)
                    check(jm3.get("ok") and jm3.get("moved")
                          and [s["id"] for s in controller.queue][:2] == [target2["id"], t3["id"]],
                          "手机上调顺序：支持直接移动到指定位（to=0）")
                    r = sess.post(url + "api/move", json={"id": "no-such-id", "dir": -1}, timeout=10)
                    check(r.status_code == 404 and not r.json().get("ok"),
                          "调整不在已点列表里的歌：返回 404 失败")
                    window._refresh_queue()
                    window.queue_list.setCurrentRow(1)
                    window._queue_move(-1)
                    spin(app, 0.05)
                    check([s["id"] for s in controller.queue][:2] == [t3["id"], target2["id"]],
                          "电脑端已点列表「上移」生效")
                    window._refresh_queue()
                    window.queue_list.setCurrentRow(0)
                    window._queue_move(-1)
                    spin(app, 0.05)
                    check([s["id"] for s in controller.queue][:2] == [t3["id"], target2["id"]],
                          "电脑端已点列表已在顶再上移不变")
                    # 原唱开关
                    r = sess.post(url + "api/vocal", json={"original": False}, timeout=10)
                    jv = r.json()
                    spin(app, 0.1)
                    check(r.status_code == 200 and jv.get("ok") and jv.get("vocal_original") is False
                          and cfg.get("vocal_original") is False
                          and window.btn_vocal.text() == "伴唱",
                          "手机切伴唱：配置与电脑端「原唱/伴唱」按钮同步")
                    qj = sess.get(url + "api/queue", timeout=10).json()
                    check(qj.get("vocal_original") is False,
                          "切伴唱后已点接口读到原唱开关关闭")
                    r = sess.post(url + "api/vocal", json={}, timeout=10)
                    jv2 = r.json()
                    spin(app, 0.1)
                    check(jv2.get("ok") and jv2.get("vocal_original") is True
                          and cfg.get("vocal_original") is True
                          and window.btn_vocal.text() == "原唱",
                          "手机再次点击原唱开关：切回原唱并同步电脑端按钮")
                    # 切歌
                    cur_before = controller.current["id"]
                    next_before = controller.queue[0]["id"] if controller.queue else None
                    owner_before = controller.order_owner.get(next_before)
                    r = sess.post(url + "api/skip", json={"id": cur_before}, timeout=10)
                    js = r.json()
                    spin(app, 0.1)
                    check(r.status_code == 200 and js.get("ok") and next_before is not None
                          and controller.current["id"] == next_before
                          and controller.current_owner == owner_before
                          and all(s["id"] != next_before for s in controller.queue),
                          "手机切歌：当前歌切到已点列表第一首，点歌人跟着走")
                    r = sess.post(url + "api/skip", json={"id": cur_before}, timeout=10)
                    js2 = r.json()
                    check(not js2.get("ok") and "已经切" in js2.get("message", ""),
                          "旧歌 id 再点切歌：提示已切走，不会连切两首")
                    controller.clear_queue()
                    cur_now = controller.current["id"] if controller.current else ""
                    r = sess.post(url + "api/skip", json={"id": cur_now}, timeout=10)
                    spin(app, 0.1)
                    check(r.json().get("ok") and controller.current is None,
                          "已点列表为空时切歌：停止播放")
                    r = sess.post(url + "api/skip", json={}, timeout=10)
                    js3 = r.json()
                    check(not js3.get("ok") and "没有在播放" in js3.get("message", ""),
                          "当前没有播放时切歌：给出明确提示")
            r = sess.post(url + "api/order", json={"id": "no-such-id"}, timeout=10)
            check(r.status_code == 404 and not r.json().get("ok"), "不存在的歌曲点歌返回明确失败")
            r = sess.post(url + "api/order", data="not-json", timeout=10)
            check(r.status_code == 400 and not r.json().get("ok"), "非法请求体返回 400")
            r = sess.get(url + "api/nope", timeout=10)
            check(r.status_code == 404, "未知接口返回 404")
        # 关闭开关 → 保存后服务停止；重新勾选 → 再次启动
        window.remote_check.setChecked(False)
        window._save_settings()
        spin(app, 0.1)
        check(window.remote.url is None and cfg.get("remote_enabled") is False,
              "设置里关闭扫码点歌后服务停止且写入配置")
        window.remote_check.setChecked(True)
        window._save_settings()
        spin(app, 0.1)
        check(bool(window.remote.url) and cfg.get("remote_enabled") is True,
              "重新勾选并保存后服务自动恢复")
        # 服务起停
        window.remote.stop()
        check(window.remote.url is None, "服务停止后 url 清空")
        try:
            sess.get(url, timeout=3)
            still_up = True
        except _rq.RequestException:
            still_up = False
        check(not still_up, "服务停止后端口不再响应")
        url2 = window.remote.start()
        check(bool(url2) and sess.get(url2, timeout=10).status_code == 200, "服务可重新启动")
        controller.queue = []
        controller.current = None
    finally:
        try:
            window.remote.stop()
        except Exception:
            pass

    # ============================================================
    print("\n== 16. 源站点查看 / 检测 / 自定义源池（r13）==", flush=True)
    check(hasattr(window, "b_sources") and hasattr(window, "sources_label")
          and "默认源池：8 个" in window.sources_label.text(),
          f"设置页有「查看 / 检测源站点」入口并显示默认源池数: {window.sources_label.text()}")
    check(not window._saved_source_hosts(), "默认配置没有自定义源池")
    _sdlg = win.SourceDialog(list(core.DEFAULT_HOSTS), parent=window)
    check(_sdlg.table.rowCount() == 8 and _sdlg.table.columnCount() == 6,
          f"源站点弹窗列出 8 个默认源站 6 列: rows={_sdlg.table.rowCount()}")
    check(_sdlg.table.item(0, 1).text() == "http://w345.my"
          and _sdlg.table.item(0, 2).text() == "默认"
          and _sdlg.table.item(0, 3).text() == "未检测",
          f"源站行内容: host={_sdlg.table.item(0,1).text()} 状态={_sdlg.table.item(0,3).text()}")
    ok_add, msg_bad = _sdlg._add_host("   ")
    check(not ok_add and "格式" in msg_bad, f"非法源站地址拒绝添加: {msg_bad}")
    ok_add, msg_dup = _sdlg._add_host("w345.my")
    check(not ok_add and "已在列表" in msg_dup, f"重复源站拒绝添加: {msg_dup}")
    ok_add, msg_add = _sdlg._add_host("my.source.example:8080/path?x=1")
    check(ok_add and _sdlg.table.rowCount() == 9
          and _sdlg.result_hosts()[-1] == "http://my.source.example:8080"
          and _sdlg.table.item(8, 2).text() == "自定义",
          f"添加自定义源站并规范化地址: {_sdlg.result_hosts()[-1]}")
    _sdlg._reload_table(keep_row=8)
    _sdlg._move_row(8, -1)
    check(_sdlg.result_hosts()[7] == "http://my.source.example:8080"
          and _sdlg.result_hosts()[8] == "http://z.w345.my",
          f"源站上移调整优先级: {_sdlg.result_hosts()[7:9]}")
    _sdlg._move_row(7, 1)
    check(_sdlg.result_hosts()[7] == "http://z.w345.my", "源站下移恢复顺序")
    _sdlg._remove_row(8)
    check(_sdlg.table.rowCount() == 8 and _sdlg.result_hosts() == list(core.DEFAULT_HOSTS),
          "删除自定义源站后恢复默认 8 源")
    _sdlg._add_host("http://probe.example")
    _sdlg._reset_default()
    check(_sdlg.result_hosts() == list(core.DEFAULT_HOSTS) and _sdlg.table.rowCount() == 8,
          "恢复默认源池重置列表")

    # 检测：模拟不同源站返回不同状态，验证并行检测与表格状态
    _orig_check = core.check_source_host
    _probe_seen = []

    def _fake_check(host, musicno=core.SOURCE_PROBE_MUSICNO, resolution="720"):
        _probe_seen.append(host)
        time.sleep(0.05)
        if "w345.my" == host.replace("http://", ""):
            return {"host": host, "ok": True, "status": "ok", "label": "✓ 可用",
                    "latency": 0.42, "detail": "取址成功，文件来自 cdn.example", "url_host": "cdn.example"}
        if "e.ac19.cn" in host:
            return {"host": host, "ok": False, "status": "risk", "label": "受限 403",
                    "latency": 0.1, "detail": "do.php 返回 403，源站限制了当前网络访问", "url_host": ""}
        return {"host": host, "ok": False, "status": "timeout", "label": "超时",
                "latency": 5.0, "detail": "获取 token 超时", "url_host": ""}

    core.check_source_host = _fake_check
    try:
        _sdlg._start_probe()
        check(len(_probe_seen) <= 8 and not _sdlg.b_probe.isEnabled(),
              "批量检测在后台并行开始且按钮防重复点击")
        _t0 = time.time()
        while _sdlg._pending and time.time() - _t0 < 5:
            spin(app, 0.05)
        spin(app, 0.2)
        check(not _sdlg._pending and len(_probe_seen) == 8,
              f"8 个源站检测全部回收: {len(_probe_seen)}")
        check(_sdlg.table.item(0, 3).text() == "✓ 可用" and _sdlg.table.item(0, 4).text() == "0.42s"
              and "cdn.example" in _sdlg.table.item(0, 5).text(),
              f"可用源站行显示状态/延迟/说明: {_sdlg.table.item(0,3).text()} {_sdlg.table.item(0,4).text()}")
        check(_sdlg.table.item(1, 3).text() == "受限 403" and _sdlg.table.item(2, 3).text() == "超时",
              f"受限/超时源站分别显示: {_sdlg.table.item(1,3).text()} / {_sdlg.table.item(2,3).text()}")
        check("1 个可用 · 7 个暂不可用" in _sdlg.lbl_summary.text(),
              f"检测汇总显示可用/不可用数量: {_sdlg.lbl_summary.text()}")
        # 全挂时的提示
        core.check_source_host = lambda host, musicno=core.SOURCE_PROBE_MUSICNO, resolution="720": {
            "host": host, "ok": False, "status": "risk", "label": "受限 403",
            "latency": 0.1, "detail": "403", "url_host": ""}
        _sdlg._start_probe()
        _t0 = time.time()
        while _sdlg._pending and time.time() - _t0 < 5:
            spin(app, 0.05)
        spin(app, 0.2)
        check("都暂时不可用" in _sdlg.lbl_summary.text(),
              f"全部不可用时给出风控/补充源站提示: {_sdlg.lbl_summary.text()}")
        # 关闭弹窗时停止轮询并丢弃残留结果
        _sdlg._start_probe()
        _sdlg.reject()
        check(not _sdlg._probe_timer.isActive() and not _sdlg._pending,
              "关闭弹窗会停止检测定时器并清空待收结果")
    finally:
        core.check_source_host = _orig_check

    # check_source_host 状态分类（模拟底层响应）
    _o_tok = core.SongUrlResolver._fetch_token
    _o_url = core.SongUrlResolver._fetch_song_url
    _o_file = core._probe_song_file
    try:
        def _t_set(tok, st):
            def _f(self, host):
                self.last_token_status = st
                return tok
            return _f

        def _u_set(url, st):
            def _f(self, host, token, musicno, resolution):
                self.last_url_status = st
                return url
            return _f

        core.SongUrlResolver._fetch_token = _t_set(None, "risk")
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "risk" and "403" in _r["detail"], f"检测分类：token 403 → 受限: {_r}")
        core.SongUrlResolver._fetch_token = _t_set("tok", "ok")
        core.SongUrlResolver._fetch_song_url = _u_set(None, "diagnostic")
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "diagnostic" and "诊断" in _r["detail"], f"检测分类：诊断对象: {_r['status']}")
        core.SongUrlResolver._fetch_song_url = _u_set("http://wb66.cn/x/10188555.ts", "ok")
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "ad" and "拦截" in _r["detail"], f"检测分类：公告/替换流: {_r['status']}")
        core.SongUrlResolver._fetch_song_url = _u_set("http://cdn.example/7300616.ts", "ok")
        core._probe_song_file = lambda url: 404
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "file_dead" and "404" in _r["detail"], f"检测分类：取址成功文件 404: {_r['status']}")
        core._probe_song_file = lambda url: 200
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "ok" and _r["ok"] and _r["url_host"] == "cdn.example"
              and _r["latency"] >= 0,
              f"检测分类：真歌可用: {_r['status']} {_r['detail']}")
        core.SongUrlResolver._fetch_token = lambda self, host: (_ for _ in ()).throw(TimeoutError("timed out"))
        _r = core.check_source_host("http://a.example")
        check(_r["status"] == "timeout", f"检测分类：超时: {_r['status']}")
        # 源站检测不修改实例/默认源池
        check(core.DEFAULT_HOSTS == list(core.DEFAULT_HOSTS) and len(core.DEFAULT_HOSTS) == 8,
              "检测不影响默认源池")
    finally:
        core.SongUrlResolver._fetch_token = _o_tok
        core.SongUrlResolver._fetch_song_url = _o_url
        core._probe_song_file = _o_file

    # 保存并应用 / 取消 / 恢复默认
    class _FakeSourceDlg:
        _next_hosts = []
        _next_code = None

        def __init__(self, hosts, parent=None):
            self.hosts = list(hosts)
            self.parent = parent

        def exec(self):
            return self._next_code

        def result_hosts(self):
            return list(self._next_hosts)

    _orig_sd = win.SourceDialog
    win.SourceDialog = _FakeSourceDlg
    try:
        _FakeSourceDlg._next_code = win.QDialog.Accepted
        _FakeSourceDlg._next_hosts = ["http://custom1.example/", "http://w345.my"]
        window._open_sources_dialog()
        check(cfg.get("source_hosts") == ["http://custom1.example", "http://w345.my"]
              and controller.resolver.hosts == ["http://custom1.example", "http://w345.my"],
              f"保存自定义源池写入配置并立即生效: {cfg.get('source_hosts')}")
        check("自定义源池：2 个" in window.sources_label.text(),
              f"设置页摘要显示自定义源池数量: {window.sources_label.text()}")
        _disk_cfg = json.load(open(os.path.join(fake_data, "config.json"), encoding="utf-8"))
        check(_disk_cfg.get("source_hosts") == ["http://custom1.example", "http://w345.my"],
              "自定义源池已落盘 config.json")
        _ctl_src = win.Controller(dict(cfg))
        check(_ctl_src.resolver.hosts == ["http://custom1.example", "http://w345.my"],
              f"重启后控制器沿用自定义源池: {_ctl_src.resolver.hosts}")
        # 取消：不改配置
        _FakeSourceDlg._next_code = win.QDialog.Rejected
        _FakeSourceDlg._next_hosts = []
        window._open_sources_dialog()
        check(cfg.get("source_hosts") == ["http://custom1.example", "http://w345.my"],
              "取消源站点弹窗不会改动配置")
        # 恢复默认：清掉自定义键
        _FakeSourceDlg._next_code = win.QDialog.Accepted
        _FakeSourceDlg._next_hosts = list(core.DEFAULT_HOSTS)
        window._open_sources_dialog()
        check("source_hosts" not in cfg and controller.resolver.hosts == list(core.DEFAULT_HOSTS),
              f"恢复默认源池后移除自定义配置: resolver={len(controller.resolver.hosts)}")
        check("默认源池：8 个" in window.sources_label.text(),
              f"设置页摘要恢复默认: {window.sources_label.text()}")
    finally:
        win.SourceDialog = _orig_sd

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
