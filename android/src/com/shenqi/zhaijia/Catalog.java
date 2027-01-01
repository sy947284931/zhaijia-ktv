package com.shenqi.zhaijia;

import android.content.Context;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;

/** 曲库同步：login → cookie → sync → 下载 gz（断点续传）→ md5 校验 → 解压安装。 */
public class Catalog {
    public interface Progress {
        void onProgress(int pct, String detail);
    }

    public static File internalDb(Context c) {
        return new File(c.getFilesDir(), "muse.db");
    }

    public static File internalVersionFile(Context c) {
        return new File(c.getFilesDir(), "db_version.txt");
    }

    public static File externalDb(Context c) {
        File d = c.getExternalFilesDir(null);
        return d == null ? null : new File(d, "muse.db");
    }

    public static File activeDb(Context c) {
        File in = internalDb(c);
        if (in.isFile() && in.length() > 1024) return in;
        File ext = externalDb(c);
        if (ext != null && ext.isFile() && ext.length() > 1024) return ext;
        return in;
    }

    public static boolean hasDb(Context c) {
        File f = activeDb(c);
        return f.isFile() && f.length() > 1024;
    }

    public static String localVersion(Context c) {
        String v = readText(internalVersionFile(c));
        if (v != null && !v.isEmpty()) return v;
        File ext = externalDb(c);
        if (ext != null) {
            v = readText(new File(ext.getParentFile(), "db_version.txt"));
            if (v != null && !v.isEmpty()) return v;
        }
        return "";
    }

    public static void writeText(File f, String text) {
        try {
            FileOutputStream fos = new FileOutputStream(f, false);
            try {
                fos.write(text.getBytes("UTF-8"));
            } finally {
                fos.close();
            }
        } catch (Throwable ignored) {
        }
    }

    public static String readText(File f) {
        try {
            if (f == null || !f.isFile()) return null;
            InputStream in = new FileInputStream(f);
            try {
                byte[] buf = new byte[(int) Math.min(f.length(), 4096)];
                int n = in.read(buf);
                if (n <= 0) return null;
                return new String(buf, 0, n, "UTF-8").trim();
            } finally {
                in.close();
            }
        } catch (Throwable t) {
            return null;
        }
    }

    /** 把外部文件目录里的 muse.db（adb push 进去的）导入为内部曲库。 */
    public static boolean importExternal(Context c, Progress p) {
        File ext = externalDb(c);
        if (ext == null || !ext.isFile() || ext.length() <= 1024) return false;
        try {
            if (p != null) p.onProgress(5, "正在导入本地曲库文件");
            File dst = internalDb(c);
            File tmp = new File(c.getFilesDir(), "muse.db.import");
            copyWithProgress(ext, tmp, p, 5, 90);
            if (dst.exists()) dst.delete();
            if (!tmp.renameTo(dst)) {
                copyWithProgress(tmp, dst, null, 0, 0);
                tmp.delete();
            }
            File extVer = new File(ext.getParentFile(), "db_version.txt");
            String ver = readText(extVer);
            writeText(internalVersionFile(c), ver != null && !ver.isEmpty() ? ver : "local");
            writeText(new File(c.getFilesDir(), "db_sync_at.txt"), String.valueOf(System.currentTimeMillis()));
            if (p != null) p.onProgress(100, "曲库导入完成");
            return true;
        } catch (Throwable t) {
            Core.log(c, "[catalog] import external failed " + t);
            return false;
        }
    }

    private static void copyWithProgress(File src, File dst, Progress p, int pctFrom, int pctTo) throws IOException {
        long total = src.length();
        long done = 0;
        InputStream in = new FileInputStream(src);
        OutputStream out = new FileOutputStream(dst);
        try {
            byte[] buf = new byte[512 * 1024];
            int n;
            long lastPct = -1;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                done += n;
                if (p != null && total > 0) {
                    int pct = pctFrom + (int) ((pctTo - pctFrom) * done / total);
                    if (pct != lastPct) {
                        lastPct = pct;
                        p.onProgress(pct, "正在导入本地曲库 " + (done / 1048576) + "MB / " + (total / 1048576) + "MB");
                    }
                }
            }
        } finally {
            try {
                in.close();
            } catch (Throwable ignored) {
            }
            try {
                out.close();
            } catch (Throwable ignored) {
            }
        }
    }

    /** 取远端曲库信息（url/md5/version）；失败返回 null。 */
    public static String[] fetchMeta(Context ctx) {
        try {
            String enc = Core.rsaEncryptB64("{\"device_id\":\"" + Core.CATALOG_DEVICE_ID + "\"}");
            JSONObject body = new JSONObject();
            body.put("encrypted_data", enc);
            body.put("ip", "172.16.32.15");
            body.put("dns", "");
            body.put("router", "");
            body.put("subnet_mask", "255.255.255.0");
            body.put("channel", "common");
            body.put("mode", "ott");
            HttpURLConnection conn = (HttpURLConnection) new URL(Core.LOGIN_URL).openConnection();
            conn.setConnectTimeout(20000);
            conn.setReadTimeout(20000);
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setRequestProperty("User-Agent", Core.CATALOG_UA);
            conn.setRequestProperty("Accept", "*/*");
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            byte[] payload = body.toString().getBytes("UTF-8");
            conn.setFixedLengthStreamingMode(payload.length);
            OutputStream os = conn.getOutputStream();
            try {
                os.write(payload);
            } finally {
                os.close();
            }
            int code = conn.getResponseCode();
            String cookie = null;
            Map<String, List<String>> hdr = conn.getHeaderFields();
            if (hdr != null) {
                for (Map.Entry<String, List<String>> e : hdr.entrySet()) {
                    if (e.getKey() != null && e.getKey().equalsIgnoreCase("Set-Cookie") && e.getValue() != null) {
                        for (String v : e.getValue()) {
                            if (v.startsWith("muse-portal-connector=")) {
                                cookie = v.split(";")[0];
                                break;
                            }
                        }
                    }
                }
            }
            InputStream in = conn.getInputStream();
            try {
                while (in.read() >= 0) { /* drain */ }
            } finally {
                in.close();
            }
            conn.disconnect();
            Core.log(ctx, "[catalog] login HTTP " + code + " cookie=" + (cookie != null ? "yes" : "no"));
            if (code < 200 || code >= 300 || cookie == null) return null;

            JSONObject syncBody = new JSONObject();
            syncBody.put("last_sync_at", 0);
            syncBody.put("music_file_type", 214);
            HttpURLConnection conn2 = (HttpURLConnection) new URL(Core.SYNC_URL).openConnection();
            conn2.setConnectTimeout(20000);
            conn2.setReadTimeout(20000);
            conn2.setRequestMethod("POST");
            conn2.setDoOutput(true);
            conn2.setRequestProperty("User-Agent", Core.CATALOG_UA);
            conn2.setRequestProperty("Accept", "*/*");
            conn2.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            conn2.setRequestProperty("Cookie", cookie);
            byte[] payload2 = syncBody.toString().getBytes("UTF-8");
            conn2.setFixedLengthStreamingMode(payload2.length);
            OutputStream os2 = conn2.getOutputStream();
            try {
                os2.write(payload2);
            } finally {
                os2.close();
            }
            int code2 = conn2.getResponseCode();
            String text = "";
            if (code2 >= 200 && code2 < 300) {
                InputStream in2 = conn2.getInputStream();
                try {
                    java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n = in2.read(buf)) > 0) bos.write(buf, 0, n);
                    text = new String(bos.toByteArray(), "UTF-8");
                } finally {
                    in2.close();
                }
            }
            conn2.disconnect();
            Core.log(ctx, "[catalog] sync HTTP " + code2);
            if (code2 < 200 || code2 >= 300) return null;
            JSONObject d = new JSONObject(text);
            JSONArray files = d.optJSONArray("files");
            if (files == null || files.length() == 0) return null;
            JSONObject f = files.optJSONObject(0);
            if (f == null) return null;
            String url = f.optString("url", "");
            if (url.isEmpty()) return null;
            String version = f.optString("date", "");
            if (version.isEmpty()) version = f.optString("day", "");
            if (version.isEmpty()) version = f.optString("db_vc", "0");
            if (version.isEmpty()) version = "0";
            return new String[]{url, f.optString("md5", "").toUpperCase(Locale.US), version};
        } catch (Throwable t) {
            Core.log(ctx, "[catalog] fetch meta failed " + t);
            return null;
        }
    }

    /** 下载并安装曲库（带断点续传与重试），成功返回 [version, sizeText]。 */
    public static String[] downloadAndInstall(Context ctx, Progress p) throws Exception {
        String[] meta = fetchMeta(ctx);
        if (meta == null) throw new IOException("连不上曲库服务器，请检查网络后重试");
        final String url = meta[0];
        final String md5 = meta[1];
        final String version = meta[2];
        File gz = new File(ctx.getFilesDir(), "muse.db.gz.download");
        File gzMeta = new File(ctx.getFilesDir(), "muse.db.gz.download.meta.json");
        // 续传元信息核对：不是同一个版本就清掉重下
        String savedMeta = readText(gzMeta);
        boolean same = false;
        if (savedMeta != null && gz.exists()) {
            try {
                JSONObject m = new JSONObject(savedMeta);
                same = version.equals(m.optString("version", "")) && md5.equalsIgnoreCase(m.optString("md5", ""));
            } catch (Throwable ignored) {
            }
        }
        if (!same) {
            if (gz.exists()) gz.delete();
            try {
                JSONObject m = new JSONObject();
                m.put("version", version);
                m.put("md5", md5);
                writeText(gzMeta, m.toString());
            } catch (Throwable ignored) {
            }
        }

        int maxAttempts = 6;
        Exception lastErr = null;
        for (int attempt = 1; attempt <= maxAttempts; attempt++) {
            try {
                long offset = gz.exists() ? gz.length() : 0;
                HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
                conn.setConnectTimeout(30000);
                conn.setReadTimeout(60000);
                conn.setRequestProperty("User-Agent", Core.CATALOG_UA);
                if (offset > 0) conn.setRequestProperty("Range", "bytes=" + offset + "-");
                int code = conn.getResponseCode();
                if (code == 416 && offset > 0) {
                    conn.disconnect();
                    break; // 已经下完，交给 md5 校验
                }
                if (code != 200 && code != 206) {
                    conn.disconnect();
                    throw new IOException("下载曲库失败：HTTP " + code);
                }
                long total = 0;
                if (code == 206) {
                    String cr = conn.getHeaderField("Content-Range");
                    Matcher m = Pattern.compile("/(\\d+)\\s*$").matcher(cr == null ? "" : cr);
                    if (m.find()) total = Long.parseLong(m.group(1));
                } else {
                    offset = 0;
                    long cl = conn.getContentLength();
                    total = cl > 0 ? cl : 0;
                }
                InputStream in = conn.getInputStream();
                OutputStream out = new FileOutputStream(gz, code == 206);
                try {
                    byte[] buf = new byte[256 * 1024];
                    long done = offset;
                    long lastPct = -1;
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        out.write(buf, 0, n);
                        done += n;
                        if (total > 0 && p != null) {
                            int pct = (int) (done * 100 / total);
                            if (pct != lastPct) {
                                lastPct = pct;
                                p.onProgress(Math.min(99, pct),
                                        "正在下载曲库 " + (done / 1048576) + "MB / " + (total / 1048576) + "MB");
                            }
                        }
                    }
                    out.flush();
                } finally {
                    try {
                        in.close();
                    } catch (Throwable ignored) {
                    }
                    try {
                        out.close();
                    } catch (Throwable ignored) {
                    }
                    conn.disconnect();
                }
                if (total > 0 && gz.length() < total) throw new IOException("曲库下载中断");
                lastErr = null;
                break;
            } catch (Exception e) {
                lastErr = e;
                Core.log(ctx, "[catalog] download attempt " + attempt + "/" + maxAttempts + " failed " + e);
                if (p != null) p.onProgress(-1, "下载中断，正在重试（" + attempt + "/" + maxAttempts + "）…");
                if (attempt < maxAttempts) Thread.sleep(1200L * attempt);
            }
        }
        if (lastErr != null) throw lastErr;

        // md5 校验
        if (p != null) p.onProgress(99, "正在校验曲库文件");
        if (md5 != null && !md5.isEmpty()) {
            String actual = fileMd5(gz);
            if (!md5.equalsIgnoreCase(actual)) {
                gz.delete();
                throw new IOException("曲库文件校验失败（MD5 不一致），请重新下载");
            }
        }
        // 解压安装
        if (p != null) p.onProgress(99, "正在解压安装曲库");
        File tmp = new File(ctx.getFilesDir(), "muse.db.tmp");
        InputStream gin = new GZIPInputStream(new FileInputStream(gz), 512 * 1024);
        OutputStream gout = new FileOutputStream(tmp);
        try {
            byte[] buf = new byte[512 * 1024];
            int n;
            while ((n = gin.read(buf)) > 0) gout.write(buf, 0, n);
            gout.flush();
        } finally {
            try {
                gin.close();
            } catch (Throwable ignored) {
            }
            try {
                gout.close();
            } catch (Throwable ignored) {
            }
        }
        File dst = internalDb(ctx);
        if (dst.exists()) dst.delete();
        if (!tmp.renameTo(dst)) {
            copyWithProgress(tmp, dst, null, 0, 0);
            tmp.delete();
        }
        gz.delete();
        gzMeta.delete();
        writeText(internalVersionFile(ctx), version);
        writeText(new File(ctx.getFilesDir(), "db_sync_at.txt"), String.valueOf(System.currentTimeMillis()));
        long len = dst.length();
        if (p != null) p.onProgress(100, "曲库安装完成");
        Core.log(ctx, "[catalog] installed version=" + version + " bytes=" + len);
        return new String[]{version, String.valueOf(len)};
    }

    public static String fileMd5(File f) throws Exception {
        MessageDigest md = MessageDigest.getInstance("MD5");
        InputStream in = new FileInputStream(f);
        try {
            byte[] buf = new byte[256 * 1024];
            int n;
            while ((n = in.read(buf)) > 0) md.update(buf, 0, n);
        } finally {
            in.close();
        }
        byte[] d = md.digest();
        StringBuilder sb = new StringBuilder();
        for (byte b : d) sb.append(String.format(Locale.US, "%02x", b & 0xFF));
        return sb.toString();
    }
}
