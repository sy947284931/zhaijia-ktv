package com.shenqi.zhaijia;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.media.MediaPlayer;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.VideoView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 宅家KTV 安卓版主界面：左侧视频播放区（VideoView），右侧 WebView 控制面板（assets/app.html）。
 * 所有网络 / 曲库下载 / 取址 / 解密 / 歌单导入都在后台线程池执行，WebView 通过 JS 桥异步收发。
 */
public class MainActivity extends Activity {
    private static final String PREFS = "zhaijia";

    private Context app;
    private Handler ui;
    private WebView web;
    private VideoView video;
    private TextView placeholder;
    private LinearLayout videoBox;
    private TextView fsExit;
    private boolean fullscreen = false;
    private MediaPlayer curMp;

    private final Db db = new Db();
    private Playlists playlists;
    private ExecutorService pool;
    private SharedPreferences sp;

    // ── 播放队列状态（只在主线程读写）──
    private JSONObject current;
    private volatile String currentQid = "";
    private final List<JSONObject> waiting = new ArrayList<JSONObject>();
    private String playerState = "idle"; // idle | preparing | playing | paused
    private int duration = 0;
    private int qseq = 0;
    private AtomicBoolean curCancel;

    private volatile boolean catalogBusy = false;
    private volatile boolean cacheRunning = false;
    private final AtomicBoolean cacheStop = new AtomicBoolean(false);

    // ───────────────────────── 生命周期 ─────────────────────────

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        app = getApplicationContext();
        ui = new Handler(Looper.getMainLooper());
        sp = getSharedPreferences(PREFS, MODE_PRIVATE);
        pool = Executors.newFixedThreadPool(4);
        Core.log(app, "[app] start " + Core.APP_VERSION);
        playlists = new Playlists(this);

        buildUi();
        ensureDb();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.HORIZONTAL);
        root.setBackgroundColor(Color.parseColor("#0b0c10"));
        root.setKeepScreenOn(true);

        // 左：视频区
        videoBox = new LinearLayout(this);
        videoBox.setOrientation(LinearLayout.VERTICAL);
        videoBox.setBackgroundColor(Color.BLACK);
        root.addView(videoBox, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 58f));

        FrameLayout vf = new FrameLayout(this);
        videoBox.addView(vf, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        video = new VideoView(this);
        vf.addView(video, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        placeholder = new TextView(this);
        placeholder.setTextColor(Color.parseColor("#E8B94F"));
        placeholder.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        placeholder.setGravity(Gravity.CENTER);
        placeholder.setText("宅家KTV\n点一首歌开始唱");
        vf.addView(placeholder, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        // 全屏时浮在画面右上角的退出按钮
        fsExit = new TextView(this);
        fsExit.setText("✕ 退出全屏");
        fsExit.setTextColor(Color.WHITE);
        fsExit.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        fsExit.setPadding(30, 14, 30, 14);
        fsExit.setBackgroundColor(Color.parseColor("#99000000"));
        FrameLayout.LayoutParams fslp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.END);
        fslp.setMargins(0, 18, 18, 0);
        fsExit.setVisibility(View.GONE);
        fsExit.setOnClickListener(v -> setFullscreen(false));
        vf.addView(fsExit, fslp);

        video.setOnPreparedListener(mp -> {
            try {
                mp.setLooping(false);
            } catch (Throwable ignored) {
            }
            curMp = mp;
            if (current == null || !"preparing".equals(playerState)) return;
            try {
                video.start();
            } catch (Throwable t) {
                Core.log(app, "[play] start failed " + t);
                return;
            }
            playerState = "playing";
            duration = video.getDuration();
            JSONObject song = current.optJSONObject("song");
            if (song != null) recordHistory(song);
            placeholder.setVisibility(View.GONE);
            applyVocal(mp, current);
            emitQueue();
            ui.removeCallbacks(ticker);
            ui.post(ticker);
        });
        video.setOnCompletionListener(mp -> {
            curMp = null;
            if (current == null) return;
            Core.log(app, "[play] completed " + currentQid);
            current = null;
            currentQid = "";
            startNext();
        });
        video.setOnErrorListener((mp, what, extra) -> {
            curMp = null;
            Core.log(app, "[play] error what=" + what + " extra=" + extra);
            if (current != null) {
                JSONObject s = current.optJSONObject("song");
                emitEvent("toast", "《" + (s == null ? "" : s.optString("title", "")) + "》视频播放出错，已跳过");
            }
            current = null;
            currentQid = "";
            ui.postDelayed(this::startNext, 600);
            return true;
        });

        // 右：WebView 控制面板
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#0f1015"));
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setAllowContentAccess(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setTextZoom(100);
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onConsoleMessage(String message, int lineNumber, String sourceID) {
                Core.log(app, "[web] " + message + " @" + lineNumber);
            }
        });
        web.addJavascriptInterface(new Bridge(), "AndroidBridge");
        root.addView(web, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 42f));

        setContentView(root);
        web.loadUrl("file:///android_asset/app.html");
    }

    @Override
    protected void onPause() {
        super.onPause();
        if ("playing".equals(playerState)) {
            try {
                video.pause();
                playerState = "paused";
                emitQueue();
            } catch (Throwable ignored) {
            }
        }
    }

    @Override
    protected void onDestroy() {
        try {
            ui.removeCallbacksAndMessages(null);
            pool.shutdownNow();
            db.close();
            curMp = null;
            if (video != null) video.stopPlayback();
        } catch (Throwable ignored) {
        }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (fullscreen) {
            setFullscreen(false);
            return;
        }
        super.onBackPressed();
    }

    // ───────────────────────── JS 桥 ─────────────────────────

    private class Bridge {
        @JavascriptInterface
        public void req(final String id, final String action, final String argsJson) {
            pool.execute(() -> {
                try {
                    JSONObject args = (argsJson == null || argsJson.isEmpty()) ? new JSONObject() : new JSONObject(argsJson);
                    Object r = dispatch(action, args);
                    if (r == null) return; // 已自行响应（异步任务）
                    JSONObject resp = new JSONObject();
                    resp.put("id", id);
                    resp.put("ok", true);
                    resp.put("data", r);
                    emit("resp", resp);
                } catch (Throwable t) {
                    try {
                        JSONObject resp = new JSONObject();
                        resp.put("id", id);
                        resp.put("ok", false);
                        resp.put("error", friendly(t));
                        emit("resp", resp);
                    } catch (Throwable ignored) {
                    }
                }
            });
        }

        @JavascriptInterface
        public void log(String msg) {
            Core.log(app, "[web] " + msg);
        }
    }

    private Object dispatch(String action, JSONObject args) throws Exception {
        Core.log(app, "[req] " + action);
        switch (action) {
            case "status":
                return doStatus();
            case "importExternal":
                return doImportExternal();
            case "syncCatalog":
                return doSyncCatalog();
            case "hot":
                requireDb();
                return jo("total", db.songCount(), "songs", db.hotSongs(args.optInt("offset", 0), args.optInt("limit", 40)));
            case "search":
                requireDb();
                return doSearch(args);
            case "singerSearch":
                requireDb();
                return doSingerSearch(args);
            case "getSong":
                requireDb();
                JSONObject s = db.songById(args.optString("id", ""));
                if (s == null) throw new IllegalStateException("曲库里没有这首歌");
                return s;
            case "enqueue":
                doEnqueue(args);
                return jo("ok", true);
            case "queueState":
                return queuePayload();
            case "removeQueue":
                final String rq = args.optString("qid", "");
                runOnUi(() -> removeFromQueue(rq));
                return jo("ok", true);
            case "clearQueue":
                runOnUi(() -> {
                    waiting.clear();
                    emitQueue();
                    emitEvent("toast", "已清空待播列表");
                });
                return jo("ok", true);
            case "skip":
                runOnUi(this::skipCurrent);
                return jo("ok", true);
            case "toggle":
                runOnUi(this::togglePlay);
                return jo("ok", true);
            case "seek":
                final int ms = args.optInt("ms", 0);
                runOnUi(() -> seekTo(ms));
                return jo("ok", true);
            case "getHistory":
                return getHistory();
            case "clearHistory":
                sp.edit().remove("history").apply();
                return jo("ok", true);
            case "listPlaylists":
                return playlists.listPlaylists();
            case "importPlaylist":
                return doImportPlaylist(args);
            case "getPlaylistSongs":
                return doGetPlaylistSongs(args.optInt("id", 0));
            case "deletePlaylist":
                playlists.deletePlaylist(args.optInt("id", 0));
                return jo("ok", true);
            case "rematchPlaylist":
                return doRematchPlaylist(args.optInt("id", 0));
            case "cachePlaylist":
                return doCachePlaylist(args.optInt("id", 0));
            case "cancelCache":
                cacheStop.set(true);
                return jo("ok", true);
            case "listCache":
                requireDb();
                return listCache(args.optString("q", ""));
            case "deleteCache":
                return deleteCache(args.optString("musicno", ""));
            case "setResolution":
                sp.edit().putString("resolution", args.optString("resolution", "720")).apply();
                return jo("ok", true);
            case "getSettings":
                return getSettings();
            case "listSources":
                return doListSources();
            case "clearCache":
                return clearCacheAll();
            case "toggleVocal":
                return toggleVocalPref();
            case "replay":
                runOnUi(this::replayCurrent);
                return jo("ok", true);
            case "moveQueue":
                final String mq = args.optString("qid", "");
                final int mto = args.optInt("to", 0);
                runOnUi(() -> moveQueueItem(mq, mto));
                return jo("ok", true);
            case "setFullscreen":
                final boolean fs = args.optBoolean("on", false);
                runOnUi(() -> setFullscreen(fs));
                return jo("ok", true);
            default:
                throw new IllegalArgumentException("未知操作：" + action);
        }
    }

    private static JSONObject jo(Object... kv) {
        JSONObject o = new JSONObject();
        for (int i = 0; i + 1 < kv.length; i += 2) {
            try {
                o.put(String.valueOf(kv[i]), kv[i + 1]);
            } catch (Throwable ignored) {
            }
        }
        return o;
    }

    private void emit(String type, JSONObject payload) {
        final String js = "window.__onEvent && window.__onEvent(" + JSONObject.quote(type) + ","
                + (payload == null ? "null" : payload.toString()) + ")";
        ui.post(() -> {
            try {
                web.evaluateJavascript(js, null);
            } catch (Throwable ignored) {
            }
        });
    }

    private void emitEvent(String type, String text) {
        emit(type, jo("text", text));
    }

    private void runOnUi(Runnable r) {
        if (Looper.myLooper() == Looper.getMainLooper()) r.run();
        else ui.post(r);
    }

    private String friendly(Throwable t) {
        if (t == null) return "操作失败";
        if (t instanceof Resolver.ResolveException) return t.getMessage();
        if (t instanceof Playlists.ImportException) return t.getMessage();
        if (t instanceof Downloader.SourceDeadException || t instanceof Downloader.AnnounceException) return "这首歌暂时下载不了，请换一首歌试试";
        if (t instanceof java.net.SocketTimeoutException) return "网络超时，请稍后重试";
        if (t instanceof java.net.UnknownHostException) return "网络连接失败，请检查网络";
        if (t instanceof IllegalArgumentException || t instanceof IllegalStateException) return t.getMessage();
        if (t instanceof IOException) return "这首歌暂时下载不了，请换一首歌试试";
        String m = t.getMessage();
        return (m == null || m.isEmpty()) ? "操作失败，请稍后重试" : m;
    }

    // ───────────────────────── 曲库 ─────────────────────────

    private boolean ensureDb() {
        if (db.isOpen()) return true;
        File f = Catalog.activeDb(app);
        if (!f.isFile() || f.length() < 1024) return false;
        return db.open(f);
    }

    private void requireDb() {
        if (!ensureDb()) throw new IllegalStateException("还没有曲库，请先在首页导入或同步曲库");
    }

    private void reloadDb() {
        db.close();
        ensureDb();
    }

    /** 设置里「歌曲源站」查看：按当前优先级列出源池与上次成功源（r13 / v1.1）。 */
    private JSONObject doListSources() {
        Resolver r = Resolver.get(app);
        java.util.List<String> hs = r.hosts();
        JSONArray arr = new JSONArray();
        for (int i = 0; i < hs.size(); i++) {
            String h = hs.get(i);
            JSONObject o = new JSONObject();
            try {
                o.put("host", h);
                o.put("current", h.equals(r.lastHost));
                String note = "默认源站";
                if (h.contains("b.sktv.top") || h.contains("z.w345.my")) note = "后备 · 开源分支收录";
                else if (h.contains("mm.kk456.top")) note = "后备 · 偶发公告替换流";
                else if (h.contains("zk.ktv1.top")) note = "备用 · 电视版入口";
                o.put("note", note);
            } catch (Throwable ignored) {
            }
            arr.put(o);
        }
        return jo("ok", true, "hosts", arr, "count", hs.size(),
                "lastHost", r.lastHost == null ? "" : r.lastHost);
    }

    private JSONObject doStatus() {
        boolean has = Catalog.hasDb(app);
        long count = 0;
        if (has && ensureDb()) count = db.songCount();
        File ext = Catalog.externalDb(app);
        File in = Catalog.internalDb(app);
        JSONObject o = new JSONObject();
        try {
            o.put("hasDb", has);
            o.put("version", Catalog.localVersion(app));
            o.put("count", count);
            o.put("activePath", Catalog.activeDb(app).getAbsolutePath());
            o.put("externalExists", ext != null && ext.isFile() && ext.length() > 1024);
            o.put("externalPath", ext == null ? "" : ext.getAbsolutePath());
            o.put("externalSizeMB", ext != null && ext.isFile() ? ext.length() / 1048576 : 0);
            o.put("internalExists", in.isFile() && in.length() > 1024);
            o.put("internalSizeMB", in.isFile() ? in.length() / 1048576 : 0);
            o.put("cacheCount", cacheFiles().length);
            o.put("appVersion", Core.APP_VERSION);
            o.put("resolution", sp.getString("resolution", "720"));
            o.put("vocalOriginal", sp.getBoolean("vocal_original", true));
        } catch (Throwable ignored) {
        }
        return o;
    }

    private JSONObject doImportExternal() throws Exception {
        if (catalogBusy) throw new IllegalStateException("曲库任务正在进行中，请稍候");
        File ext = Catalog.externalDb(app);
        if (ext == null || !ext.isFile() || ext.length() <= 1024) {
            throw new IllegalStateException("没有找到可导入的 muse.db（" + (ext == null ? "" : ext.getAbsolutePath()) + "）");
        }
        catalogBusy = true;
        pool.execute(() -> {
            boolean ok = false;
            try {
                emit("catalogProgress", jo("pct", 0, "detail", "正在导入本地曲库"));
                ok = Catalog.importExternal(app, (pct, detail) -> emit("catalogProgress", jo("pct", pct, "detail", detail)));
            } catch (Throwable t) {
                Core.log(app, "[catalog] import err " + t);
            }
            if (ok) reloadDb();
            catalogBusy = false;
            JSONObject done = jo("ok", ok, "status", doStatus());
            if (!ok) {
                try {
                    done.put("error", "导入本地曲库失败，请确认 muse.db 文件完整");
                } catch (Throwable ignored) {
                }
            }
            emit("catalogDone", done);
        });
        return jo("started", true);
    }

    private JSONObject doSyncCatalog() throws Exception {
        if (catalogBusy) throw new IllegalStateException("曲库任务正在进行中，请稍候");
        catalogBusy = true;
        pool.execute(() -> {
            String err = null;
            String[] res = null;
            try {
                emit("catalogProgress", jo("pct", 0, "detail", "正在连接曲库服务器"));
                res = Catalog.downloadAndInstall(app, (pct, detail) -> emit("catalogProgress", jo("pct", pct, "detail", detail)));
                reloadDb();
            } catch (Throwable t) {
                Core.log(app, "[catalog] sync err " + t);
                err = t.getMessage() == null ? "曲库同步失败，请稍后重试" : t.getMessage();
            }
            catalogBusy = false;
            JSONObject done = jo("ok", err == null, "status", doStatus());
            try {
                if (err != null) done.put("error", err);
                if (res != null) {
                    done.put("version", res[0]);
                    if (res.length > 1) done.put("sizeText", res[1]);
                }
            } catch (Throwable ignored) {
            }
            emit("catalogDone", done);
        });
        return jo("started", true);
    }

    private JSONObject doSearch(JSONObject args) {
        String q = args.optString("q", "").trim();
        int offset = args.optInt("offset", 0);
        int limit = args.optInt("limit", 40);
        JSONObject o = new JSONObject();
        try {
            o.put("total", db.countSearchSongs(q));
            o.put("songs", db.searchSongs(q, offset, limit));
            o.put("q", q);
            o.put("offset", offset);
        } catch (Throwable ignored) {
        }
        return o;
    }

    private JSONObject doSingerSearch(JSONObject args) {
        String q = args.optString("q", "").trim();
        int offset = args.optInt("offset", 0);
        int limit = args.optInt("limit", 40);
        JSONObject o = new JSONObject();
        try {
            o.put("total", db.countSearchBySinger(q));
            o.put("songs", db.searchBySinger(q, offset, limit));
            o.put("q", q);
            o.put("offset", offset);
        } catch (Throwable ignored) {
        }
        return o;
    }

    // ───────────────────────── 播放队列 ─────────────────────────

    private void doEnqueue(JSONObject args) {
        final JSONObject song = args.optJSONObject("song");
        final String mode = args.optString("mode", "tail");
        if (song == null) return;
        runOnUi(() -> {
            String id = song.optString("id", "");
            String title = song.optString("title", "");
            if (current != null) {
                JSONObject cs = current.optJSONObject("song");
                if (cs != null && !id.isEmpty() && id.equals(cs.optString("id", ""))) {
                    emitEvent("toast", "《" + title + "》正在播放");
                    return;
                }
            }
            for (JSONObject w : waiting) {
                JSONObject ws = w.optJSONObject("song");
                if (ws != null && !id.isEmpty() && id.equals(ws.optString("id", ""))) {
                    emitEvent("toast", "《" + title + "》已经在队列里了");
                    return;
                }
            }
            try {
                JSONObject it = new JSONObject();
                it.put("qid", "q" + (++qseq));
                it.put("song", song);
                if ("next".equals(mode) && current != null) waiting.add(0, it);
                else waiting.add(it);
                emitEvent("toast", ("next".equals(mode) && current != null ? "下一首播放：" : "已点：") + title);
                if (current == null) startNext();
                else emitQueue();
            } catch (Throwable ignored) {
            }
        });
    }

    private JSONObject queuePayload() {
        JSONArray w = new JSONArray();
        for (JSONObject it : waiting) w.put(it);
        JSONObject o = new JSONObject();
        try {
            if (current != null) o.put("current", current);
            o.put("queue", w);
            o.put("state", playerState);
            o.put("dur", duration);
            o.put("vocalOriginal", sp.getBoolean("vocal_original", true));
        } catch (Throwable ignored) {
        }
        return o;
    }

    private void emitQueue() {
        emit("queue", queuePayload());
    }

    /** 主线程：结束当前歌曲，开始下一首（或回到空闲）。 */
    private void startNext() {
        runOnUi(() -> {
            if (curCancel != null) curCancel.set(true);
            try {
                video.stopPlayback();
            } catch (Throwable ignored) {
            }
            curMp = null;
            ui.removeCallbacks(ticker);
            duration = 0;
            if (waiting.isEmpty()) {
                current = null;
                currentQid = "";
                curCancel = null;
                playerState = "idle";
                placeholder.setVisibility(View.VISIBLE);
                placeholder.setText("宅家KTV\n点一首歌开始唱");
                emitQueue();
                return;
            }
            current = waiting.remove(0);
            currentQid = current.optString("qid");
            playerState = "preparing";
            final AtomicBoolean cancel = new AtomicBoolean(false);
            curCancel = cancel;
            final String qid = currentQid;
            final JSONObject song = current.optJSONObject("song");
            placeholder.setVisibility(View.VISIBLE);
            placeholder.setText("正在准备：" + (song == null ? "" : song.optString("title", "")) + "\n请稍候…");
            emitQueue();
            pool.execute(() -> {
                File f = null;
                Throwable err = null;
                try {
                    f = prepareSong(song, cancel, qid, null);
                } catch (Downloader.CancelledException ce) {
                    return;
                } catch (Throwable t) {
                    err = t;
                }
                final File ff = f;
                final Throwable fe = err;
                runOnUi(() -> {
                    if (!qid.equals(currentQid)) return;
                    if (ff == null && fe == null) return; // 已取消
                    if (fe != null || ff == null) {
                        Core.log(app, "[play] prepare failed " + fe);
                        emitEvent("toast", "《" + (song == null ? "" : song.optString("title", "")) + "》" + friendly(fe) + "，已跳过");
                        current = null;
                        currentQid = "";
                        startNext();
                        return;
                    }
                    playFile(ff);
                });
            });
        });
    }

    private void playFile(File f) {
        try {
            playerState = "preparing";
            video.setVideoPath(f.getAbsolutePath());
        } catch (Throwable t) {
            Core.log(app, "[play] setVideoPath failed " + t);
            emitEvent("toast", "视频播放出错，已跳过");
            current = null;
            currentQid = "";
            ui.postDelayed(this::startNext, 600);
        }
    }

    private void skipCurrent() {
        if (current == null) return;
        current = null;
        currentQid = "";
        startNext();
    }

    private void removeFromQueue(String qid) {
        if (qid.isEmpty()) return;
        if (qid.equals(currentQid)) {
            skipCurrent();
            return;
        }
        for (int i = 0; i < waiting.size(); i++) {
            if (qid.equals(waiting.get(i).optString("qid"))) {
                waiting.remove(i);
                break;
            }
        }
        emitQueue();
    }

    private void togglePlay() {
        try {
            if ("playing".equals(playerState)) {
                video.pause();
                playerState = "paused";
                emitQueue();
            } else if ("paused".equals(playerState)) {
                video.start();
                playerState = "playing";
                emitQueue();
            }
        } catch (Throwable ignored) {
        }
    }

    private void seekTo(int ms) {
        if (!"playing".equals(playerState) && !"paused".equals(playerState)) return;
        try {
            int d = video.getDuration();
            if (d > 0 && ms > d) ms = d;
            video.seekTo(ms);
        } catch (Throwable ignored) {
        }
    }

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            if (!"playing".equals(playerState) && !"paused".equals(playerState)) return;
            int pos = 0;
            int dur = duration;
            try {
                pos = video.getCurrentPosition();
                int d = video.getDuration();
                if (d > 0) dur = d;
            } catch (Throwable ignored) {
            }
            emit("pos", jo("pos", pos, "dur", dur));
            ui.postDelayed(this, 500);
        }
    };

    // ───────────────────────── 下载 / 缓存 ─────────────────────────

    private interface PctCb {
        void onPct(int pct);
    }

    private File cacheDir() {
        File d = new File(app.getFilesDir(), "cloud-song");
        if (!d.exists()) d.mkdirs();
        return d;
    }

    private File cacheFile(String musicno) {
        return new File(cacheDir(), musicno + ".ts");
    }

    private boolean isCached(String musicno) {
        if (musicno == null || musicno.isEmpty()) return false;
        File f = cacheFile(musicno);
        return f.isFile() && f.length() > 1024;
    }

    private File[] cacheFiles() {
        File[] fs = cacheDir().listFiles((d, n) -> n.endsWith(".ts"));
        if (fs == null) return new File[0];
        Arrays.sort(fs, new Comparator<File>() {
            @Override
            public int compare(File a, File b) {
                return Long.compare(b.lastModified(), a.lastModified());
            }
        });
        return fs;
    }

    /**
     * 准备歌曲文件：已缓存直接返回；否则取址 + 下载（带 v1.5.8 源池轮转重试）。
     * qid 非空时把进度事件绑定到播放器的当前项；cb 用于其他进度回调（歌单批量缓存）。
     * cancel 置位后抛 Downloader.CancelledException。qid 不再是当前项时返回 null。
     */
    private File prepareSong(JSONObject song, AtomicBoolean cancel, String qid, PctCb cb) throws Exception {
        if (song == null) throw new IOException("歌曲信息为空");
        final String musicno = song.optString("musicno", "");
        final String title = song.optString("title", "");
        if (musicno.isEmpty()) throw new IOException("缺少歌曲编号");
        File dest = cacheFile(musicno);
        if (dest.isFile() && dest.length() > 1024) {
            TsDecryptor.ensureDecrypted(dest);
            return dest;
        }
        Resolver r = Resolver.get(app);
        String res = sp.getString("resolution", "720");
        int maxAttempts = Math.max(3, r.hosts().size());
        int maxRounds = maxAttempts + r.hosts().size() + 2;
        int attempt = 0;
        int rounds = 0;
        Throwable last = null;
        while (attempt < maxAttempts && rounds < maxRounds) {
            if (cancel != null && cancel.get()) throw new Downloader.CancelledException();
            if (qid != null && !qid.equals(currentQid)) return null;
            rounds++;
            try {
                if (qid != null) emit("prep", jo("qid", qid, "title", title, "round", rounds));
                String url = r.resolve(musicno, res);
                if (cancel != null && cancel.get()) throw new Downloader.CancelledException();
                Downloader.Progress prog = (done, total) -> {
                    int pct = total > 0 ? (int) (done * 100 / total) : 0;
                    if (qid != null && qid.equals(currentQid)) emit("prepPct", jo("qid", qid, "pct", pct));
                    if (cb != null) cb.onPct(pct);
                };
                Downloader.downloadSong(url, dest, prog, cancel);
                return dest;
            } catch (Downloader.CancelledException ce) {
                throw ce;
            } catch (Throwable e) {
                if (cancel != null && cancel.get()) throw new Downloader.CancelledException();
                last = e;
                boolean dead = (e instanceof Downloader.SourceDeadException) || (e instanceof Downloader.AnnounceException);
                if (e instanceof Resolver.ResolveException) {
                    attempt += 3;
                    if (((Resolver.ResolveException) e).riskBlocked) break;
                } else if (!dead) {
                    attempt += 1;
                }
                Core.log(app, "[download] round " + rounds + " attempt " + attempt + "/" + maxAttempts
                        + (dead ? " source-dead, free retry " : " failed ") + "song=" + title + " " + e);
                r.demoteLast();
                if (!dead && attempt < maxAttempts && rounds < maxRounds) {
                    emit("prep", jo("qid", qid == null ? "" : qid, "title", title, "round", rounds, "retry", true));
                }
            }
        }
        if (last instanceof Exception) throw (Exception) last;
        throw new IOException("下载失败");
    }

    private JSONObject doCachePlaylist(int playlistId) throws Exception {
        if (cacheRunning) throw new IllegalStateException("已有歌单缓存任务正在进行，请先等待或点击停止");
        ensureDb();
        JSONArray songs = playlists.getSongs(playlistId);
        final List<JSONObject> targets = new ArrayList<JSONObject>();
        int need = 0;
        int skipped = 0;
        for (int i = 0; i < songs.length(); i++) {
            JSONObject s = songs.optJSONObject(i);
            if (s == null || s.optInt("matched", 0) != 1) continue;
            JSONObject song = db.songById(s.optString("ktvSongId", ""));
            if (song == null) continue;
            targets.add(song);
            if (isCached(song.optString("musicno", ""))) skipped++;
            else need++;
        }
        int total = targets.size();
        if (total == 0) throw new IllegalStateException("这个歌单里没有可点播的歌曲（先看看匹配结果）");
        if (need == 0) {
            return jo("started", false, "allCached", true, "total", total, "need", 0, "skipped", skipped);
        }
        cacheRunning = true;
        cacheStop.set(false);
        final int totalF = total;
        final int skippedF = skipped;
        pool.execute(() -> {
            // st[0]=ok st[1]=skipped st[2]=failed st[3]=done
            final int[] st = new int[]{0, skippedF, 0, 0};
            List<String> failedTitles = new ArrayList<String>();
            boolean stopped = false;
            emitCacheProgress("running", totalF, 0, 0, skippedF, 0, "", 0);
            for (final JSONObject song : targets) {
                if (cacheStop.get()) {
                    stopped = true;
                    break;
                }
                String mno = song.optString("musicno", "");
                String title = song.optString("title", "");
                File dest = cacheFile(mno);
                if (dest.isFile() && dest.length() > 1024) {
                    TsDecryptor.ensureDecrypted(dest);
                    // 跳过数已在开始时按 isCached 统计过（st[1] 初值 = skippedF），这里只推进进度
                    st[3]++;
                    emitCacheProgress("running", totalF, st[3], st[0], st[1], st[2], title, 100);
                    continue;
                }
                emitCacheProgress("running", totalF, st[3], st[0], st[1], st[2], title, 0);
                try {
                    prepareSong(song, cacheStop, null, pct -> emitCacheProgress("running", totalF, st[3], st[0], st[1], st[2], title, pct));
                    st[0]++;
                    st[3]++;
                } catch (Downloader.CancelledException ce) {
                    stopped = true;
                    break;
                } catch (Throwable t) {
                    st[2]++;
                    st[3]++;
                    failedTitles.add(title);
                    Core.log(app, "[cache] fail " + title + " " + t);
                }
                emitCacheProgress("running", totalF, st[3], st[0], st[1], st[2], "", 0);
            }
            int ok = st[0], skippedN = st[1], failed = st[2], done = st[3];
            if (cacheStop.get() && done < totalF) stopped = true;
            JSONObject payload = new JSONObject();
            try {
                payload.put("state", stopped ? "stopped" : "done");
                payload.put("total", totalF);
                payload.put("done", done);
                payload.put("ok", ok);
                payload.put("skipped", skippedN);
                payload.put("failed", failed);
                payload.put("failedTitles", new JSONArray(failedTitles));
                payload.put("current", "");
                payload.put("pct", 0);
            } catch (Throwable ignored) {
            }
            emit("cacheDone", payload);
            cacheStop.set(false);
            cacheRunning = false;
        });
        return jo("started", true, "allCached", false, "total", total, "need", need, "skipped", skipped);
    }

    private void emitCacheProgress(String state, int total, int done, int ok, int skipped, int failed, String current, int pct) {
        JSONObject p = new JSONObject();
        try {
            p.put("state", state);
            p.put("total", total);
            p.put("done", done);
            p.put("ok", ok);
            p.put("skipped", skipped);
            p.put("failed", failed);
            p.put("current", current == null ? "" : current);
            p.put("pct", pct);
        } catch (Throwable ignored) {
        }
        emit("cacheProgress", p);
    }

    private JSONArray listCache(String q) {
        String kw = q == null ? "" : q.trim().toLowerCase();
        File[] fs = cacheFiles();
        JSONArray out = new JSONArray();
        if (fs.length == 0) return out;
        List<String> names = new ArrayList<String>();
        for (File f : fs) names.add(f.getName());
        Map<String, JSONObject> byName = db.songsByFilenames(names);
        for (File f : fs) {
            String fn = f.getName();
            String mno = fn.substring(0, fn.length() - 3);
            JSONObject song = byName.get(fn);
            JSONObject o;
            if (song != null) {
                o = song;
            } else {
                o = jo("id", "cache:" + mno, "title", mno, "singer", "未知歌手", "musicno", mno, "filename", fn, "hotScore", 0);
            }
            try {
                if (kw.isEmpty() || o.optString("title", "").toLowerCase().contains(kw)
                        || o.optString("singer", "").toLowerCase().contains(kw)) {
                    o.put("cached", true);
                    o.put("sizeMB", Math.round(f.length() / 1048576.0 * 10) / 10.0);
                    o.put("mtime", f.lastModified());
                    out.put(o);
                }
            } catch (Throwable ignored) {
            }
        }
        return out;
    }

    private JSONObject deleteCache(String musicno) throws Exception {
        if (musicno == null || musicno.isEmpty()) throw new IllegalArgumentException("缺少歌曲编号");
        if (current != null) {
            JSONObject cs = current.optJSONObject("song");
            if (cs != null && musicno.equals(cs.optString("musicno", ""))) {
                throw new IllegalStateException("这首歌正在播放，无法删除缓存");
            }
        }
        File f = cacheFile(musicno);
        if (f.exists() && !f.delete()) throw new IllegalStateException("删除缓存失败");
        return jo("ok", true);
    }

    // ───────────────────────── 全屏 / 设置 / 原唱 ─────────────────────────

    /** 主线程：全屏（隐藏右侧面板，视频铺满；状态栏/导航栏沉浸隐藏）。 */
    private void setFullscreen(boolean on) {
        if (fullscreen == on) return;
        fullscreen = on;
        LinearLayout.LayoutParams lp = (LinearLayout.LayoutParams) videoBox.getLayoutParams();
        lp.weight = on ? 100f : 58f;
        videoBox.setLayoutParams(lp);
        web.setVisibility(on ? View.GONE : View.VISIBLE);
        fsExit.setVisibility(on ? View.VISIBLE : View.GONE);
        View decor = getWindow().getDecorView();
        if (on) {
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        } else {
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
        }
        Core.log(app, "[ui] fullscreen=" + on);
        emit("fullscreen", jo("on", on));
    }

    /** 主线程：切原唱/伴唱。双音轨优先切轨，单音轨按 accomp 切声道（与桌面版逻辑一致）。 */
    private void applyVocal(MediaPlayer mp, JSONObject cur) {
        if (mp == null) return;
        boolean original = sp.getBoolean("vocal_original", true);
        try {
            MediaPlayer.TrackInfo[] tracks = mp.getTrackInfo();
            List<Integer> audio = new ArrayList<Integer>();
            if (tracks != null) {
                for (int i = 0; i < tracks.length; i++) {
                    try {
                        if (tracks[i] != null && tracks[i].getTrackType()
                                == MediaPlayer.TrackInfo.MEDIA_TRACK_TYPE_AUDIO) {
                            audio.add(i);
                        }
                    } catch (Throwable ignored) {
                    }
                }
            }
            if (audio.size() >= 2) {
                // 第 1 条音轨=原唱，第 2 条=伴唱
                int idx = original ? audio.get(0) : audio.get(1);
                mp.selectTrack(idx);
                mp.setVolume(1f, 1f);
                Core.log(app, "[vocal] track original=" + original + " idx=" + idx);
                return;
            }
            int accomp = 0;
            if (cur != null) {
                JSONObject s = cur.optJSONObject("song");
                if (s != null) accomp = s.optInt("accomp", 0);
            }
            if (original || (accomp != 1 && accomp != 2)) {
                mp.setVolume(1f, 1f);
            } else if (accomp == 1) {
                mp.setVolume(1f, 0f); // 左伴右原：伴唱只留左声道
            } else {
                mp.setVolume(0f, 1f); // 左原右伴：伴唱只留右声道
            }
            Core.log(app, "[vocal] channel original=" + original + " accomp=" + accomp);
        } catch (Throwable t) {
            Core.log(app, "[vocal] apply failed " + t);
        }
    }

    private JSONObject toggleVocalPref() {
        boolean v = !sp.getBoolean("vocal_original", true);
        sp.edit().putBoolean("vocal_original", v).apply();
        runOnUi(() -> {
            applyVocal(curMp, current);
            emitQueue();
        });
        Core.log(app, "[vocal] toggle original=" + v);
        return jo("ok", true, "vocalOriginal", v,
                "message", v ? "已切换为原唱" : "已切换为伴唱");
    }

    private void replayCurrent() {
        if (current == null) {
            emitEvent("toast", "当前没有播放的歌曲");
            return;
        }
        try {
            video.seekTo(0);
            video.start();
            playerState = "playing";
            emitQueue();
        } catch (Throwable t) {
            Core.log(app, "[play] replay failed " + t);
        }
    }

    private void moveQueueItem(String qid, int to) {
        int from = -1;
        for (int i = 0; i < waiting.size(); i++) {
            if (qid.equals(waiting.get(i).optString("qid"))) {
                from = i;
                break;
            }
        }
        if (from < 0) return;
        JSONObject it = waiting.remove(from);
        int j = Math.max(0, Math.min(waiting.size(), to));
        waiting.add(j, it);
        emitQueue();
    }

    private JSONObject clearCacheAll() throws Exception {
        if (cacheRunning) throw new IllegalStateException("歌单正在缓存中，请先停止缓存再清空");
        String keep = "";
        if (current != null) {
            JSONObject cs = current.optJSONObject("song");
            if (cs != null) keep = cs.optString("musicno", "");
        }
        int n = 0;
        long freed = 0;
        for (File f : cacheFiles()) {
            String name = f.getName();
            String mno = name.endsWith(".ts") ? name.substring(0, name.length() - 3) : name;
            if (!keep.isEmpty() && keep.equals(mno)) continue;
            long sz = f.length();
            if (f.delete()) {
                n++;
                freed += sz;
            }
        }
        Core.log(app, "[cache] cleared " + n);
        JSONObject o = jo("ok", true, "removed", n,
                "freedMB", Math.round(freed / 1048576.0 * 10) / 10.0);
        o.put("status", doStatus());
        return o;
    }

    private JSONObject getSettings() {
        JSONObject st = doStatus();
        try {
            st.put("vocalOriginal", sp.getBoolean("vocal_original", true));
            File[] fs = cacheFiles();
            long bytes = 0;
            for (File f : fs) bytes += f.length();
            st.put("cacheCount", fs.length);
            st.put("cacheBytes", bytes);
            st.put("cacheMB", Math.round(bytes / 1048576.0 * 10) / 10.0);
            st.put("historyCount", loadHistory().length());
        } catch (Throwable ignored) {
        }
        return st;
    }

    // ───────────────────────── 历史 ─────────────────────────

    private JSONArray loadHistory() {
        String raw = sp.getString("history", "");
        if (raw == null || raw.isEmpty()) return new JSONArray();
        try {
            JSONArray a = new JSONArray(raw);
            return a == null ? new JSONArray() : a;
        } catch (Throwable t) {
            return new JSONArray();
        }
    }

    private void recordHistory(JSONObject song) {
        try {
            JSONArray old = loadHistory();
            JSONArray out = new JSONArray();
            JSONObject item = new JSONObject(song.toString());
            item.put("played_at", System.currentTimeMillis() / 1000);
            out.put(item);
            String id = song.optString("id", "");
            for (int i = 0; i < old.length() && out.length() < 100; i++) {
                JSONObject o = old.optJSONObject(i);
                if (o == null) continue;
                if (!id.isEmpty() && id.equals(o.optString("id", ""))) continue;
                out.put(o);
            }
            sp.edit().putString("history", out.toString()).apply();
        } catch (Throwable ignored) {
        }
    }

    private JSONArray getHistory() {
        return loadHistory();
    }

    // ───────────────────────── 歌单 ─────────────────────────

    private JSONObject doImportPlaylist(JSONObject args) throws Exception {
        ensureDb();
        String text = args.optString("text", "").trim();
        if (text.isEmpty()) throw new IllegalArgumentException("请先粘贴歌单分享链接或口令");
        emit("playlistProgress", jo("stage", "fetch", "done", 0, "total", 0, "detail", "正在获取歌单歌曲…"));
        int pid = playlists.importLink(text);
        JSONObject pl = playlists.getPlaylist(pid);
        String name = pl == null ? "" : pl.optString("name", "");
        JSONArray songs = playlists.getSongs(pid);
        int total = songs.length();
        emit("playlistProgress", jo("stage", "match", "playlistId", pid, "done", 0, "total", total, "matched", 0, "detail", "正在匹配曲库…"));
        int matched = matchPlaylist(pid);
        return jo("playlistId", pid, "name", name, "total", total, "matched", matched);
    }

    private int matchPlaylist(int pid) {
        JSONArray songs = playlists.getSongs(pid);
        int total = songs.length();
        int matched = 0;
        int sinceEmit = 0;
        for (int i = 0; i < total; i++) {
            JSONObject s = songs.optJSONObject(i);
            if (s == null) continue;
            int idx = s.optInt("idx", i);
            JSONObject hit = null;
            try {
                hit = Playlists.matchSong(db, s.optString("title", ""), s.optString("singer", ""));
            } catch (Throwable t) {
                Core.log(app, "[playlist] match err " + t);
            }
            if (hit != null) {
                matched++;
                playlists.updateMatch(pid, idx, 1, hit.optString("id", ""));
            } else if (s.optInt("matched", 0) == 1) {
                playlists.updateMatch(pid, idx, 0, "");
            }
            sinceEmit++;
            if (sinceEmit >= 5 || i == total - 1) {
                sinceEmit = 0;
                emit("playlistProgress", jo("stage", "match", "playlistId", pid, "done", i + 1, "total", total,
                        "matched", matched, "detail", "正在匹配曲库 " + (i + 1) + "/" + total));
            }
        }
        return matched;
    }

    private JSONObject doRematchPlaylist(int pid) throws Exception {
        ensureDb();
        JSONObject pl = playlists.getPlaylist(pid);
        if (pl == null) throw new IllegalStateException("歌单不存在");
        int matched = matchPlaylist(pid);
        JSONArray songs = playlists.getSongs(pid);
        return jo("playlistId", pid, "total", songs.length(), "matched", matched);
    }

    private JSONObject doGetPlaylistSongs(int pid) throws Exception {
        ensureDb();
        JSONObject pl = playlists.getPlaylist(pid);
        if (pl == null) throw new IllegalStateException("歌单不存在");
        JSONArray songs = playlists.getSongs(pid);
        for (int i = 0; i < songs.length(); i++) {
            JSONObject s = songs.optJSONObject(i);
            if (s == null) continue;
            if (s.optInt("matched", 0) == 1) {
                JSONObject song = db.songById(s.optString("ktvSongId", ""));
                if (song != null) {
                    s.put("song", song);
                    s.put("cached", isCached(song.optString("musicno", "")));
                } else {
                    s.put("matched", 0);
                    s.put("ktvSongId", "");
                }
            }
        }
        return jo("playlist", pl, "songs", songs);
    }
}
