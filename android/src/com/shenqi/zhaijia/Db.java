package com.shenqi.zhaijia;

import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** muse.db（官方曲库，约 71 万首）只读查询。SQL 与桌面版 maidong_core.MuseDb 保持一致。 */
public class Db {
    public static final String SONG_SELECT =
            "SELECT s.id, s.name, s.name_cap, s.name_full, s.lang, s.filename, s.accomp, s.hot_score, "
                    + "(SELECT group_concat(sg.name,'、') FROM song_singer_relations ssr "
                    + "INNER JOIN singers sg ON sg.id=ssr.singer_id WHERE ssr.song_id=s.id) AS singer_names "
                    + "FROM songs s ";
    public static final String RECOMMEND_ORDER =
            "ORDER BY s.rec_score DESC, s.local_hot_score DESC, s.hot_score DESC";

    private SQLiteDatabase db;

    public synchronized boolean open(File f) {
        if (db != null && db.isOpen()) return true;
        if (f == null || !f.isFile() || f.length() < 1024) return false;
        try {
            db = SQLiteDatabase.openDatabase(f.getAbsolutePath(), null, SQLiteDatabase.OPEN_READONLY);
            return true;
        } catch (Throwable t) {
            Core.log(null, "[db] open failed " + t);
            db = null;
            return false;
        }
    }

    public synchronized void close() {
        if (db != null) {
            try {
                db.close();
            } catch (Throwable ignored) {
            }
            db = null;
        }
    }

    public synchronized boolean isOpen() {
        return db != null && db.isOpen();
    }

    public static String textCondition(String q, String alias, String[] cols, List<String> args) {
        boolean ascii = true;
        for (int i = 0; i < q.length(); i++) {
            if (q.charAt(i) >= 128) {
                ascii = false;
                break;
            }
        }
        if (ascii) {
            String pattern = q.toUpperCase(Locale.ROOT).replace("[", "[[]") + "*";
            List<String> indexed = new ArrayList<String>();
            for (String c : cols) if (c.equals("name_cap") || c.equals("name_full")) indexed.add(c);
            if (indexed.isEmpty()) for (String c : cols) indexed.add(c);
            StringBuilder sb = new StringBuilder("(");
            for (int i = 0; i < indexed.size(); i++) {
                if (i > 0) sb.append(" OR ");
                sb.append(alias).append(indexed.get(i)).append(" GLOB ?");
                args.add(pattern);
            }
            return sb.append(")").toString();
        }
        String pattern = "%" + q + "%";
        List<String> textCols = new ArrayList<String>();
        for (String c : cols) if (c.equals("name_trim") || c.equals("name")) textCols.add(c);
        if (textCols.isEmpty()) for (String c : cols) textCols.add(c);
        StringBuilder sb = new StringBuilder("(");
        for (int i = 0; i < textCols.size(); i++) {
            if (i > 0) sb.append(" OR ");
            sb.append(alias).append(textCols.get(i)).append(" LIKE ?");
            args.add(pattern);
        }
        return sb.append(")").toString();
    }

    private JSONObject rowToSong(Cursor c) {
        try {
            JSONObject o = new JSONObject();
            String filename = c.isNull(5) ? "" : c.getString(5);
            String name = c.isNull(1) ? "" : c.getString(1);
            o.put("id", c.getString(0));
            o.put("title", name);
            o.put("singer", c.isNull(8) || c.getString(8) == null || c.getString(8).isEmpty() ? "未知歌手" : c.getString(8));
            o.put("language", c.isNull(4) ? "" : c.getString(4));
            o.put("filename", filename);
            o.put("musicno", filename.contains(".") ? filename.substring(0, filename.lastIndexOf('.')) : filename);
            int accomp = 0;
            if (!c.isNull(6)) {
                try {
                    accomp = Integer.parseInt(c.getString(6).trim());
                } catch (Exception ignored) {
                }
            }
            o.put("accomp", accomp);
            o.put("hotScore", c.isNull(7) ? 0 : c.getLong(7));
            return o;
        } catch (Exception e) {
            return null;
        }
    }

    private synchronized JSONArray querySongs(String sql, String[] args) {
        JSONArray out = new JSONArray();
        if (!isOpen()) return out;
        Cursor c = null;
        try {
            c = db.rawQuery(sql, args);
            while (c.moveToNext()) {
                JSONObject o = rowToSong(c);
                if (o != null) out.put(o);
            }
        } catch (Throwable t) {
            Core.log(null, "[db] query failed " + t);
        } finally {
            if (c != null) {
                try {
                    c.close();
                } catch (Throwable ignored) {
                }
            }
        }
        return out;
    }

    private synchronized long queryCount(String sql, String[] args) {
        if (!isOpen()) return 0;
        Cursor c = null;
        try {
            c = db.rawQuery(sql, args);
            if (c.moveToFirst()) return c.getLong(0);
        } catch (Throwable t) {
            Core.log(null, "[db] count failed " + t);
        } finally {
            if (c != null) {
                try {
                    c.close();
                } catch (Throwable ignored) {
                }
            }
        }
        return 0;
    }

    public long songCount() {
        return queryCount("SELECT COUNT(*) FROM songs WHERE deleted_at IS NULL", null);
    }

    public JSONArray searchSongs(String keyword, int offset, int limit) {
        String q = keyword == null ? "" : keyword.trim();
        if (q.isEmpty()) return new JSONArray();
        List<String> args = new ArrayList<String>();
        String cond = textCondition(q, "s.", new String[]{"name", "name_cap", "name_full", "name_trim"}, args);
        args.add(String.valueOf(limit));
        args.add(String.valueOf(offset));
        return querySongs(SONG_SELECT + " WHERE s.deleted_at IS NULL AND " + cond + " "
                + RECOMMEND_ORDER + ", s.name ASC LIMIT ? OFFSET ?", args.toArray(new String[0]));
    }

    public long countSearchSongs(String keyword) {
        String q = keyword == null ? "" : keyword.trim();
        if (q.isEmpty()) return 0;
        List<String> args = new ArrayList<String>();
        String cond = textCondition(q, "s.", new String[]{"name", "name_cap", "name_full", "name_trim"}, args);
        return queryCount("SELECT COUNT(*) FROM songs s WHERE s.deleted_at IS NULL AND " + cond,
                args.toArray(new String[0]));
    }

    public JSONArray searchBySinger(String keyword, int offset, int limit) {
        String q = keyword == null ? "" : keyword.trim();
        if (q.isEmpty()) return new JSONArray();
        List<String> args = new ArrayList<String>();
        String cond = textCondition(q, "sg.", new String[]{"name", "name_cap", "name_full", "name_trim"}, args);
        args.add(String.valueOf(limit));
        args.add(String.valueOf(offset));
        return querySongs(SONG_SELECT + " WHERE s.deleted_at IS NULL AND s.id IN ("
                + "SELECT ssr.song_id FROM song_singer_relations ssr WHERE ssr.singer_id IN ("
                + "SELECT sg.id FROM singers sg WHERE sg.deleted_at IS NULL AND " + cond + ")) "
                + RECOMMEND_ORDER + " LIMIT ? OFFSET ?", args.toArray(new String[0]));
    }

    public long countSearchBySinger(String keyword) {
        String q = keyword == null ? "" : keyword.trim();
        if (q.isEmpty()) return 0;
        List<String> args = new ArrayList<String>();
        String cond = textCondition(q, "sg.", new String[]{"name", "name_cap", "name_full", "name_trim"}, args);
        return queryCount("SELECT COUNT(*) FROM songs s WHERE s.deleted_at IS NULL AND s.id IN ("
                + "SELECT ssr.song_id FROM song_singer_relations ssr WHERE ssr.singer_id IN ("
                + "SELECT sg.id FROM singers sg WHERE sg.deleted_at IS NULL AND " + cond + "))",
                args.toArray(new String[0]));
    }

    public JSONArray hotSongs(int offset, int limit) {
        return querySongs(SONG_SELECT + " WHERE s.deleted_at IS NULL " + RECOMMEND_ORDER + " LIMIT ? OFFSET ?",
                new String[]{String.valueOf(limit), String.valueOf(offset)});
    }

    public JSONObject songById(String id) {
        if (id == null || id.isEmpty()) return null;
        JSONArray arr = querySongs(SONG_SELECT + " WHERE s.id=? AND s.deleted_at IS NULL LIMIT 1",
                new String[]{id});
        return arr.length() > 0 ? arr.optJSONObject(0) : null;
    }

    public Map<String, JSONObject> songsByFilenames(List<String> names) {
        Map<String, JSONObject> out = new HashMap<String, JSONObject>();
        if (names == null || names.isEmpty() || !isOpen()) return out;
        for (int i = 0; i < names.size(); i += 400) {
            List<String> chunk = names.subList(i, Math.min(names.size(), i + 400));
            StringBuilder marks = new StringBuilder();
            String[] args = new String[chunk.size()];
            for (int k = 0; k < chunk.size(); k++) {
                if (k > 0) marks.append(",");
                marks.append("?");
                args[k] = chunk.get(k);
            }
            JSONArray arr = querySongs(SONG_SELECT + " WHERE s.deleted_at IS NULL AND s.filename IN ("
                    + marks + ")", args);
            for (int k = 0; k < arr.length(); k++) {
                JSONObject s = arr.optJSONObject(k);
                if (s != null && s.optString("filename", "").length() > 0) {
                    out.put(s.optString("filename"), s);
                }
            }
        }
        return out;
    }
}
