package com.shenqi.zhaijia;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 歌单导入（分享链接/口令 → 网易云 / QQ音乐 / 酷狗）与本地歌单库、曲库匹配。 */
public class Playlists {
    public static class ImportException extends Exception {
        public ImportException(String msg) {
            super(msg);
        }
    }

    private static final Pattern URL_RE = Pattern.compile("https?://[^\\s，,。；;\"'<>）)】]+");
    private static final Pattern ID_DIGITS = Pattern.compile("\\d{6,}");
    private static final Pattern BRACKET_RE = Pattern.compile("[\\(（\\[【\\{].*?[\\)）\\]】\\}]");
    private static final Pattern FEAT_RE = Pattern.compile("\\b(feat|ft|featuring)\\b.*$", Pattern.CASE_INSENSITIVE);
    private static final Pattern TITLE_NOISE = Pattern.compile(
            "(高清|高质版|高音质|无损|完整版|官方版|现场版|live|伴奏|纯音乐|remix|dj版|电影|电视剧|主题曲|插曲|片尾曲|版)$",
            Pattern.CASE_INSENSITIVE);

    private final Context ctx;
    private SQLiteDatabase db;

    public Playlists(Context ctx) {
        this.ctx = ctx.getApplicationContext();
        File f = new File(this.ctx.getFilesDir(), "playlists.db");
        db = SQLiteDatabase.openOrCreateDatabase(f, null);
        db.execSQL("CREATE TABLE IF NOT EXISTS playlists (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                + " platform TEXT, pl_id TEXT, name TEXT, creator TEXT, song_count INTEGER DEFAULT 0,"
                + " created_at INTEGER, UNIQUE(platform, pl_id))");
        db.execSQL("CREATE TABLE IF NOT EXISTS pl_songs (playlist_id INTEGER, idx INTEGER, title TEXT,"
                + " singer TEXT, matched INTEGER DEFAULT 0, ktv_song_id TEXT, PRIMARY KEY(playlist_id, idx))");
    }

    // ───────────────────────── 链接解析 ─────────────────────────

    public static String detectPlatform(String text) {
        String t = text == null ? "" : text.toLowerCase(Locale.ROOT);
        if (t.contains("music.163") || t.contains("163cn.tv") || t.contains("163.com")) return "netease";
        if (t.contains("qishui") || t.contains("douyin.com")) return "qishui";
        if (t.contains("kugou.com")) return "kugou";
        if (t.contains("qq.com")) return "qq";
        return "";
    }

    public static String extractUrl(String text) {
        Matcher m = URL_RE.matcher(text == null ? "" : text);
        if (!m.find()) return "";
        String u = m.group(0);
        while (u.length() > 0 && ".,;，。；）)】\"'".indexOf(u.charAt(u.length() - 1)) >= 0) {
            u = u.substring(0, u.length() - 1);
        }
        return u;
    }

    private static String resolveShortUrl(String url) {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(10000);
            conn.setInstanceFollowRedirects(true);
            conn.setRequestProperty("User-Agent", Core.UA_MOBILE);
            int code = conn.getResponseCode();
            String finalUrl = conn.getURL().toString();
            String html = "";
            if (code >= 200 && code < 300) {
                java.io.InputStream in = conn.getInputStream();
                try {
                    java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
                    byte[] buf = new byte[8192];
                    int n;
                    int total = 0;
                    while ((n = in.read(buf)) > 0 && total < 20000) {
                        bos.write(buf, 0, n);
                        total += n;
                    }
                    html = new String(bos.toByteArray(), "UTF-8");
                } finally {
                    in.close();
                }
            }
            conn.disconnect();
            if (!finalUrl.contains("playlist") && !finalUrl.contains("special") && !finalUrl.contains("taoge")) {
                Matcher m = Pattern.compile("https?://[^\\s\"'<>]*(?:playlist|special|taoge|playlist_id)[^\\s\"'<>]*")
                        .matcher(html);
                if (m.find()) return m.group(0);
            }
            return finalUrl;
        } catch (Throwable t) {
            return url;
        }
    }

    public static String parsePlatformId(String platform, String target) {
        String t = target == null ? "" : target;
        Matcher m;
        if (platform.equals("netease")) {
            String[] pats = {"playlist\\?[^#\\s]*?\\bid=(\\d+)", "/playlist/(\\d+)", "[?&]id=(\\d+)"};
            for (String p : pats) {
                m = Pattern.compile(p, Pattern.CASE_INSENSITIVE).matcher(t);
                if (m.find()) return m.group(1);
            }
        } else if (platform.equals("qq")) {
            String[] pats = {"/playlist/(\\d+)", "taoge\\.html\\?[^\\s]*?\\bid=(\\d+)", "disstid=(\\d+)", "[?&]id=(\\d+)"};
            for (String p : pats) {
                m = Pattern.compile(p, Pattern.CASE_INSENSITIVE).matcher(t);
                if (m.find()) return m.group(1);
            }
        } else if (platform.equals("kugou")) {
            String[] pats = {"special/single/(\\d+)", "specialid=(\\d+)", "plist/list/(\\d+)", "[?&]id=(\\d+)"};
            for (String p : pats) {
                m = Pattern.compile(p, Pattern.CASE_INSENSITIVE).matcher(t);
                if (m.find()) return m.group(1);
            }
        } else if (platform.equals("qishui")) {
            String[] pats = {"playlist_id=(\\d+)", "/playlist/(\\d+)"};
            for (String p : pats) {
                m = Pattern.compile(p, Pattern.CASE_INSENSITIVE).matcher(t);
                if (m.find()) return m.group(1);
            }
        }
        m = ID_DIGITS.matcher(t);
        if (m.find()) {
            String digits = m.group(0);
            if (platform.equals("qq") && digits.length() >= 7) return digits;
            if (platform.equals("kugou") && digits.length() >= 5) return digits;
            if (platform.equals("netease") && digits.length() >= 5) return digits;
            if (platform.equals("qishui") && digits.length() >= 15) return digits;
        }
        return "";
    }

    public static String[] parseShareLink(String text) throws ImportException {
        String raw = text == null ? "" : text.trim();
        if (raw.isEmpty()) throw new ImportException("请先粘贴歌单分享链接，或直接输入歌单 ID");
        String url = extractUrl(raw);
        String platform = detectPlatform(url.isEmpty() ? raw : url);
        String target = url.isEmpty() ? raw : url;
        if (!url.isEmpty() && platform.isEmpty()) {
            String fin = resolveShortUrl(url);
            target = fin;
            platform = detectPlatform(fin);
        }
        if (url.isEmpty() && raw.matches("\\d+")) {
            throw new ImportException("只输入歌单 ID 时，请带上平台链接或完整分享口令");
        }
        if (platform.isEmpty()) {
            throw new ImportException("没认出这是哪个平台的歌单链接，支持：网易云音乐、QQ音乐、酷狗音乐");
        }
        String plId = parsePlatformId(platform, target);
        if (plId.isEmpty()) {
            String fin = resolveShortUrl(url);
            if (!fin.equals(target)) {
                target = fin;
                platform = detectPlatform(fin);
                if (platform.isEmpty()) platform = detectPlatform(url);
                plId = parsePlatformId(platform, target);
            }
        }
        if (plId.isEmpty()) throw new ImportException("没能从链接里找到歌单 ID，请在音乐 App 里重新复制完整的歌单分享链接");
        return new String[]{platform, plId};
    }

    // ───────────────────────── 平台取歌单 ─────────────────────────

    private static JSONObject parseJson(Core.Resp r) {
        try {
            return new JSONObject(r.text());
        } catch (Throwable t) {
            return new JSONObject();
        }
    }

    private JSONObject fetchNetease(String plId) throws Exception {
        java.util.Map<String, String> h = new java.util.HashMap<String, String>();
        h.put("User-Agent", Core.UA_PC);
        h.put("Referer", "https://music.163.com/");
        h.put("Cookie", "os=pc; appver=2.9.7");
        Core.Resp r = Core.httpGet("https://music.163.com/api/v6/playlist/detail?id=" + plId + "&n=1", h, 15);
        JSONObject d = parseJson(r);
        JSONObject p = d.optJSONObject("playlist");
        if (p == null) {
            throw new ImportException(d.optString("message", d.optString("msg", "网易云歌单不存在或无权访问")));
        }
        JSONArray trackIds = p.optJSONArray("trackIds");
        List<String> ids = new ArrayList<String>();
        if (trackIds != null) {
            for (int i = 0; i < trackIds.length(); i++) {
                JSONObject t = trackIds.optJSONObject(i);
                if (t != null && t.optLong("id", 0) > 0) ids.add(String.valueOf(t.optLong("id")));
            }
        }
        JSONArray songs = new JSONArray();
        for (int i = 0; i < ids.size(); i += 200) {
            List<String> chunk = ids.subList(i, Math.min(ids.size(), i + 200));
            StringBuilder sb = new StringBuilder("[");
            for (int k = 0; k < chunk.size(); k++) {
                if (k > 0) sb.append(",");
                sb.append("{\"id\":").append(chunk.get(k)).append("}");
            }
            sb.append("]");
            java.util.Map<String, String> h2 = new java.util.HashMap<String, String>();
            h2.put("User-Agent", Core.UA_PC);
            h2.put("Referer", "https://music.163.com/");
            h2.put("Cookie", "os=pc; appver=2.9.7");
            h2.put("Content-Type", "application/x-www-form-urlencoded");
            byte[] body = ("c=" + URLEncoder.encode(sb.toString(), "UTF-8")).getBytes("UTF-8");
            Core.Resp rr = Core.httpPost("https://music.163.com/api/v3/song/detail", h2, body, 20);
            JSONArray arr = parseJson(rr).optJSONArray("songs");
            if (arr == null) continue;
            for (int k = 0; k < arr.length(); k++) {
                JSONObject sd = arr.optJSONObject(k);
                if (sd == null) continue;
                String title = sd.optString("name", "");
                if (title.isEmpty()) continue;
                StringBuilder singer = new StringBuilder();
                JSONArray ar = sd.optJSONArray("ar");
                if (ar != null) {
                    for (int a = 0; a < ar.length(); a++) {
                        JSONObject so = ar.optJSONObject(a);
                        String nm = so == null ? "" : so.optString("name", "");
                        if (nm.isEmpty()) continue;
                        if (singer.length() > 0) singer.append("/");
                        singer.append(nm);
                    }
                }
                JSONObject item = new JSONObject();
                item.put("title", title);
                item.put("singer", singer.toString());
                songs.put(item);
            }
        }
        JSONObject out = new JSONObject();
        out.put("name", p.optString("name", ""));
        JSONObject creator = p.optJSONObject("creator");
        out.put("creator", creator == null ? "" : creator.optString("nickname", ""));
        out.put("songs", songs);
        return out;
    }

    private JSONObject fetchQq(String plId) throws Exception {
        String url = "https://c.y.qq.com/qzone/fcg-bin/fcg_ucc_getcdinfo_byids_cp.fcg?type=1&json=1&utf8=1"
                + "&onlysong=0&new_format=1&disstid=" + plId + "&format=json&outCharset=utf-8"
                + "&g_tk=5381&loginUin=0&hostUin=0&inCharset=utf8&notice=0&platform=yqq.json&needNewCode=0";
        java.util.Map<String, String> h = new java.util.HashMap<String, String>();
        h.put("User-Agent", Core.UA_PC);
        h.put("Referer", "https://y.qq.com/");
        Core.Resp r = Core.httpGet(url, h, 20);
        JSONObject d = parseJson(r);
        JSONArray cdlist = d.optJSONArray("cdlist");
        JSONObject cd = cdlist != null && cdlist.length() > 0 ? cdlist.optJSONObject(0) : null;
        if (cd == null || (cd.optString("dissname", "").isEmpty() && cd.optJSONArray("songlist") == null)) {
            throw new ImportException("QQ 音乐歌单不存在或无权访问");
        }
        JSONArray songs = new JSONArray();
        JSONArray list = cd.optJSONArray("songlist");
        if (list != null) {
            for (int i = 0; i < list.length(); i++) {
                JSONObject sd = list.optJSONObject(i);
                if (sd == null) continue;
                String title = sd.optString("songname", "");
                if (title.isEmpty()) title = sd.optString("name", "");
                if (title.isEmpty()) title = sd.optString("songorig", "");
                if (title.isEmpty()) continue;
                StringBuilder singer = new StringBuilder();
                JSONArray ar = sd.optJSONArray("singer");
                if (ar != null) {
                    for (int a = 0; a < ar.length(); a++) {
                        JSONObject so = ar.optJSONObject(a);
                        String nm = so == null ? "" : so.optString("name", "");
                        if (nm.isEmpty()) continue;
                        if (singer.length() > 0) singer.append("/");
                        singer.append(nm);
                    }
                }
                JSONObject item = new JSONObject();
                item.put("title", title);
                item.put("singer", singer.toString());
                songs.put(item);
            }
        }
        Object creator = cd.opt("creator");
        String creatorName = "";
        if (creator instanceof JSONObject) {
            creatorName = ((JSONObject) creator).optString("name", ((JSONObject) creator).optString("nick", ""));
        } else if (creator != null) {
            creatorName = String.valueOf(creator);
        }
        if (creatorName.isEmpty()) creatorName = cd.optString("nickname", "");
        JSONObject out = new JSONObject();
        out.put("name", cd.optString("dissname", ""));
        out.put("creator", creatorName);
        out.put("songs", songs);
        return out;
    }

    private String kugouName(String plId) {
        try {
            java.util.Map<String, String> h = new java.util.HashMap<String, String>();
            h.put("User-Agent", Core.UA_PC);
            Core.Resp r = Core.httpGet("https://www.kugou.com/yy/special/single/" + plId + ".html", h, 10);
            Matcher m = Pattern.compile("<title>(.*?)</title>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE)
                    .matcher(r.text());
            if (m.find()) {
                String t = m.group(1).replaceAll("\\s+", " ").trim();
                t = t.replaceAll("[-_|].*(酷狗音乐|酷狗).*$", "").trim();
                if (!t.isEmpty()) return t;
            }
        } catch (Throwable ignored) {
        }
        return "酷狗歌单 " + plId;
    }

    private JSONObject fetchKugou(String plId) throws Exception {
        Core.Resp r = null;
        Exception last = null;
        for (String scheme : new String[]{"https", "http"}) {
            try {
                java.util.Map<String, String> h = new java.util.HashMap<String, String>();
                h.put("User-Agent", Core.UA_MOBILE);
                r = Core.httpGet(scheme + "://mobilecdn.kugou.com/api/v3/special/song?specialid=" + plId
                        + "&page=1&pagesize=300&version=8000", h, 15);
                JSONObject d = parseJson(r);
                JSONObject data = d.optJSONObject("data");
                JSONArray info = data == null ? null : data.optJSONArray("info");
                JSONArray songs = new JSONArray();
                if (info != null) {
                    for (int i = 0; i < info.length(); i++) {
                        JSONObject it = info.optJSONObject(i);
                        if (it == null) continue;
                        String fn = firstNonEmpty(it.optString("filename", ""), it.optString("audio_name", ""),
                                it.optString("songname", ""), it.optString("name", ""),
                                it.optString("ori_audio_name", "")).trim();
                        String singer = firstNonEmpty(it.optString("singername", ""),
                                it.optString("author_name", "")).trim();
                        String title = it.optString("songname", "").trim();
                        if (fn.contains(" - ")) {
                            String[] parts = fn.split(" - ", 2);
                            if (singer.isEmpty()) singer = parts[0].trim();
                            if (title.isEmpty()) title = parts[1].trim();
                        } else if (title.isEmpty()) {
                            title = fn;
                        }
                        if (title.isEmpty()) continue;
                        JSONObject item = new JSONObject();
                        item.put("title", title);
                        item.put("singer", singer);
                        songs.put(item);
                    }
                }
                if (songs.length() > 0) {
                    JSONObject out = new JSONObject();
                    out.put("name", kugouName(plId));
                    out.put("creator", "");
                    out.put("songs", songs);
                    return out;
                }
                last = new Exception("空歌单");
            } catch (Exception e) {
                last = e;
            }
        }
        if (last != null) throw new ImportException("获取酷狗歌单歌曲失败：" + last.getMessage());
        throw new ImportException("酷狗歌单不存在或无权访问");
    }

    private static String firstNonEmpty(String... vals) {
        for (String v : vals) if (v != null && !v.isEmpty()) return v;
        return "";
    }

    public JSONObject fetchSharedPlaylist(String platform, String plId) throws Exception {
        if (platform.equals("qishui")) {
            throw new ImportException("安卓版暂不支持汽水音乐歌单链接（需要桌面版浏览器签名），请先用网易云 / QQ音乐 / 酷狗音乐分享链接");
        }
        if (platform.equals("netease")) return fetchNetease(plId);
        if (platform.equals("qq")) return fetchQq(plId);
        if (platform.equals("kugou")) return fetchKugou(plId);
        throw new ImportException("不支持的平台");
    }

    // ───────────────────────── 本地歌单库 ─────────────────────────

    public synchronized int importLink(String text) throws Exception {
        String[] pp = parseShareLink(text);
        String platform = pp[0];
        String plId = pp[1];
        JSONObject data = fetchSharedPlaylist(platform, plId);
        JSONArray songs = data.optJSONArray("songs");
        if (songs == null || songs.length() == 0) {
            throw new ImportException("这个歌单里没有取到歌曲，可能歌单为空/已下架/仅自己可见");
        }
        String name = data.optString("name", "");
        if (name.isEmpty()) {
            String pname = platform.equals("netease") ? "网易云" : (platform.equals("qq") ? "QQ音乐" : "酷狗音乐");
            name = pname + "歌单 " + plId;
        }
        String creator = data.optString("creator", "");
        int pid = -1;
        Cursor c = db.rawQuery("SELECT id FROM playlists WHERE platform=? AND pl_id=?", new String[]{platform, plId});
        if (c.moveToFirst()) pid = c.getInt(0);
        c.close();
        ContentValues cv = new ContentValues();
        cv.put("platform", platform);
        cv.put("pl_id", plId);
        cv.put("name", name);
        cv.put("creator", creator);
        cv.put("song_count", songs.length());
        if (pid > 0) {
            db.update("playlists", cv, "id=?", new String[]{String.valueOf(pid)});
            db.delete("pl_songs", "playlist_id=?", new String[]{String.valueOf(pid)});
        } else {
            cv.put("created_at", System.currentTimeMillis() / 1000);
            pid = (int) db.insert("playlists", null, cv);
        }
        db.beginTransaction();
        try {
            for (int i = 0; i < songs.length(); i++) {
                JSONObject s = songs.optJSONObject(i);
                if (s == null) continue;
                ContentValues row = new ContentValues();
                row.put("playlist_id", pid);
                row.put("idx", i);
                row.put("title", s.optString("title", ""));
                row.put("singer", s.optString("singer", ""));
                row.put("matched", 0);
                row.put("ktv_song_id", "");
                db.insertWithOnConflict("pl_songs", null, row, SQLiteDatabase.CONFLICT_REPLACE);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
        return pid;
    }

    public synchronized JSONArray listPlaylists() {
        JSONArray out = new JSONArray();
        Cursor c = db.rawQuery(
                "SELECT p.id, p.platform, p.name, p.creator, p.song_count,"
                        + " (SELECT COUNT(*) FROM pl_songs s WHERE s.playlist_id=p.id AND s.matched=1),"
                        + " (SELECT COUNT(*) FROM pl_songs s WHERE s.playlist_id=p.id)"
                        + " FROM playlists p ORDER BY p.id DESC", null);
        try {
            while (c.moveToNext()) {
                JSONObject o = new JSONObject();
                o.put("id", c.getInt(0));
                o.put("platform", c.getString(1));
                o.put("name", c.getString(2));
                o.put("creator", c.getString(3));
                o.put("songCount", c.getInt(4));
                o.put("matchedCount", c.getInt(5));
                o.put("total", c.getInt(6));
                out.put(o);
            }
        } catch (Throwable ignored) {
        } finally {
            c.close();
        }
        return out;
    }

    public synchronized JSONObject getPlaylist(int id) {
        Cursor c = db.rawQuery("SELECT id, platform, name, creator, song_count FROM playlists WHERE id=?",
                new String[]{String.valueOf(id)});
        try {
            if (!c.moveToFirst()) return null;
            JSONObject o = new JSONObject();
            o.put("id", c.getInt(0));
            o.put("platform", c.getString(1));
            o.put("name", c.getString(2));
            o.put("creator", c.getString(3));
            o.put("songCount", c.getInt(4));
            return o;
        } catch (Throwable t) {
            return null;
        } finally {
            c.close();
        }
    }

    public synchronized JSONArray getSongs(int playlistId) {
        JSONArray out = new JSONArray();
        Cursor c = db.rawQuery("SELECT idx, title, singer, matched, ktv_song_id FROM pl_songs WHERE playlist_id=?"
                + " ORDER BY idx ASC", new String[]{String.valueOf(playlistId)});
        try {
            while (c.moveToNext()) {
                JSONObject o = new JSONObject();
                o.put("idx", c.getInt(0));
                o.put("title", c.getString(1));
                o.put("singer", c.getString(2));
                o.put("matched", c.getInt(3));
                o.put("ktvSongId", c.getString(4));
                out.put(o);
            }
        } catch (Throwable ignored) {
        } finally {
            c.close();
        }
        return out;
    }

    public synchronized void updateMatch(int playlistId, int idx, int matched, String ktvSongId) {
        ContentValues cv = new ContentValues();
        cv.put("matched", matched);
        cv.put("ktv_song_id", ktvSongId == null ? "" : ktvSongId);
        db.update("pl_songs", cv, "playlist_id=? AND idx=?", new String[]{String.valueOf(playlistId), String.valueOf(idx)});
    }

    public synchronized void deletePlaylist(int id) {
        db.delete("pl_songs", "playlist_id=?", new String[]{String.valueOf(id)});
        db.delete("playlists", "id=?", new String[]{String.valueOf(id)});
    }

    public synchronized void resetUnmatched(int playlistId) {
        ContentValues cv = new ContentValues();
        cv.put("matched", 0);
        cv.put("ktv_song_id", "");
        db.update("pl_songs", cv, "playlist_id=? AND matched=0", new String[]{String.valueOf(playlistId)});
    }

    // ───────────────────────── 曲库匹配 ─────────────────────────

    public static String normalizeTitle(String t) {
        String s = t == null ? "" : t.trim().toLowerCase(Locale.ROOT);
        s = BRACKET_RE.matcher(s).replaceAll(" ");
        s = FEAT_RE.matcher(s).replaceAll(" ");
        s = s.replaceAll("[\\s\\-_·•'\"’“”.,，。!！?？~～&＆()（）\\[\\]【】]+", "");
        for (int i = 0; i < 2; i++) {
            String nt = TITLE_NOISE.matcher(s).replaceAll("").trim();
            if (nt.equals(s) || nt.isEmpty()) break;
            s = nt;
        }
        return s;
    }

    public static Set<String> singerSet(String singer) {
        Set<String> out = new HashSet<String>();
        if (singer == null) return out;
        for (String p : singer.split("[、/&,，;；]|\\s+")) {
            String v = p.toLowerCase(Locale.ROOT).replaceAll("[\\s\\-_·•'\"’“”]+", "");
            v = v.replaceAll("^[\\d]+", "");
            if (!v.isEmpty() && !v.equals("未知歌手") && !v.equals("群星") && !v.equals("variousartists")) {
                out.add(v);
            }
        }
        return out;
    }

    /** 单首歌名+歌手 → 曲库歌曲（matched 阈值 85 分，与桌面版一致）；找不到返回 null。 */
    public static JSONObject matchSong(Db db, String title, String singer) {
        String nt = normalizeTitle(title);
        if (nt.isEmpty() || !db.isOpen()) return null;
        Set<String> ns = singerSet(singer);
        String kw = BRACKET_RE.matcher(title == null ? "" : title.trim()).replaceAll(" ");
        kw = kw.replaceAll("\\s+", " ").trim();
        while (kw.startsWith("-") || kw.startsWith("_") || kw.startsWith(" ")) kw = kw.substring(1);
        if (kw.isEmpty()) kw = nt;

        JSONObject best = null;
        double bestScore = 0;
        List<JSONObject> cands = new ArrayList<JSONObject>();
        JSONArray a = db.searchSongs(kw, 0, 8);
        for (int i = 0; i < a.length(); i++) cands.add(a.optJSONObject(i));
        if (cands.isEmpty() && !kw.equals(nt)) {
            a = db.searchSongs(nt, 0, 8);
            for (int i = 0; i < a.length(); i++) cands.add(a.optJSONObject(i));
        }
        if (cands.isEmpty() && !ns.isEmpty()) {
            a = db.searchBySinger(singer, 0, 10);
            for (int i = 0; i < a.length(); i++) cands.add(a.optJSONObject(i));
        }
        for (JSONObject c : cands) {
            if (c == null) continue;
            String ct = normalizeTitle(c.optString("title", ""));
            if (ct.isEmpty()) continue;
            double score;
            boolean exact = nt.equals(ct);
            if (exact) score = 100.0;
            else if (nt.contains(ct) || ct.contains(nt)) score = 60.0;
            else continue;
            Set<String> cs = singerSet(c.optString("singer", ""));
            boolean overlap = false;
            for (String s : cs) {
                if (ns.contains(s)) {
                    overlap = true;
                    break;
                }
            }
            if (overlap) score += 40.0;
            else if (!ns.isEmpty() && !cs.isEmpty()) score -= exact ? 15.0 : 30.0;
            score += Math.min(c.optLong("hotScore", 0), 500000L) / 100000.0;
            if (score > bestScore) {
                bestScore = score;
                best = c;
            }
        }
        return bestScore >= 85.0 ? best : null;
    }
}
