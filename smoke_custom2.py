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
