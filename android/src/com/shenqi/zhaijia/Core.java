package com.shenqi.zhaijia;

import android.content.Context;
import android.util.Base64;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Date;
import java.util.Locale;
import java.util.Map;

import javax.crypto.Cipher;

/** 公共常量与网络/加密小工具（移植自桌面版 maidong_core.py）。 */
public class Core {
    public static final String APP_NAME = "宅家KTV by沈七";
    public static final String APP_VERSION = "1.1-android";

    // ── 曲库同步 ──
    public static final String RSA_PUB_B64 =
            "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAucL0oFErd7REM6TSNa3EZdN1YaOs4J1eCybLPyoQ9ru3q1HU67agC9FzhrCG/RvAQUya5iPmQ8Caed05vqcCVcyJChmkSOGQ7DVShe2rGuTMNlpoRV6UzfcraaVS++7m2K/+kSZJ8OAhhhVuqPruMjsFYpdtstAwvyZT28b+eENwzpp9UHqsooZc7FZ0H8kTbs6XMkw4nIWo+4HoPAhNLEY+xdHvwY6drF/3WDTvsaoMrs73TVQCEEHzZNIz2H/is9VLMnIyOfnfcJi9br78Fj2xHzxu3sAySBOTVLmUMxqYh/g1ox5OXGcW93HJkQLkBi42tFAEkWYlYyl93+jbbQIDAQAB";
    public static final String LOGIN_URL = "https://mconn.cherryonline.cn/mls-api/v1/login";
    public static final String SYNC_URL = "https://mconn.cherryonline.cn/mls-api/v1/sqlite/sync";
    public static final String CATALOG_DEVICE_ID = "s00e04b021b2d";
    public static final String CATALOG_UA = "MaidongKTV/1.2";

    // ── 歌曲取址（与桌面版 / 安卓原版一致） ──
    public static final String APP_ID = "d4eeacc6cec3434fbc8c41608a3056a0";
    public static final String APP_KEY = "024210cba40d4385a93e6c2d3249bfb5";
    public static final String SDK_KEY = "19042303a8374f67ae3fe1e25c97936f";
    public static final String VER = "2.0";
    public static final String VN = "4.1.3.03281430";
    public static final String DEVICE_SN = "2d7bb4a7d7f8";
    public static final String[] DEFAULT_HOSTS = {
            "http://w345.my",
            "http://e.ac19.cn",
            "http://desktok.top",
            "http://zk.ktv1.top:6677",
            "http://w.w345.my",
            "http://mm.kk456.top",
            "http://b.sktv.top",
            "http://z.w345.my",
    };
    public static final int RESOLVE_TIMEOUT_S = 5;
    public static final int RESOLVE_DO_TIMEOUT_S = 12;
    public static final long ANNOUNCE_FILE_SIZE = 18248220L;
    public static final String[] ANNOUNCE_URL_HOSTS = {"wb66.cn", "ai679.cn", "ac16.vip"};

    public static final int PAGE_SIZE = 30;
    public static final String UA_PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36";
    public static final String UA_MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1";

    private static File logFile;

    public static synchronized void log(Context ctx, String msg) {
        try {
            if (logFile == null && ctx != null) {
                File d = new File(ctx.getFilesDir(), "logs");
                if (!d.exists()) d.mkdirs();
                logFile = new File(d, "maidong.log");
            }
            String line = new SimpleDateFormat("MM-dd HH:mm:ss", Locale.US).format(new Date()) + " " + msg;
            Log.i("ZhaijiaKTV", msg);
            if (logFile != null) {
                try {
                    if (logFile.length() > 1024 * 1024) {
                        // 日志过大先砍掉前半，避免无限增长
                        byte[] tail = new byte[256 * 1024];
                        java.io.RandomAccessFile raf = new java.io.RandomAccessFile(logFile, "r");
                        try {
                            raf.seek(logFile.length() - tail.length);
                            raf.readFully(tail);
                        } finally {
                            raf.close();
                        }
                        FileOutputStream reset = new FileOutputStream(logFile, false);
                        reset.write(tail);
                        reset.close();
                    }
                } catch (Throwable ignored) {
                }
                FileOutputStream fos = new FileOutputStream(logFile, true);
                try {
                    fos.write((line + "\n").getBytes("UTF-8"));
                } finally {
                    fos.close();
                }
            }
        } catch (Throwable ignored) {
        }
    }

    public static String md5Hex(String s) {
        try {
            return md5Hex(s.getBytes("UTF-8"));
        } catch (Exception e) {
            return "";
        }
    }

    public static String md5Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("MD5");
            byte[] d = md.digest(data);
            StringBuilder sb = new StringBuilder();
            for (byte b : d) sb.append(String.format(Locale.US, "%02x", b & 0xFF));
            return sb.toString();
        } catch (Exception e) {
            return "";
        }
    }

    public static String rsaEncryptB64(String plain) throws Exception {
        byte[] der = Base64.decode(RSA_PUB_B64, Base64.DEFAULT);
        PublicKey pub = KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(der));
        Cipher c = Cipher.getInstance("RSA/ECB/PKCS1Padding");
        c.init(Cipher.ENCRYPT_MODE, pub);
        return Base64.encodeToString(c.doFinal(plain.getBytes("UTF-8")), Base64.NO_WRAP);
    }

    // ── 裸 HTTP（只发 Host + Accept，模拟干净请求，避开源站风控） ──
    public static class RawResp {
        public int status;
        public String body;
    }

    public static RawResp rawHttpGet(String url, int timeoutSec) throws IOException {
        URL u = new URL(url);
        String host = u.getHost();
        int port = u.getPort() > 0 ? u.getPort() : 80;
        String path = u.getFile();
        if (path == null || path.isEmpty()) path = "/";
        String hostHdr = u.getPort() > 0 ? host + ":" + port : host;
        Socket sock = new Socket();
        try {
            sock.connect(new InetSocketAddress(host, port), timeoutSec * 1000);
            sock.setSoTimeout(timeoutSec * 1000);
            OutputStream out = sock.getOutputStream();
            String req = "GET " + path + " HTTP/1.1\r\nHost: " + hostHdr
                    + "\r\nAccept: */*\r\nConnection: close\r\n\r\n";
            out.write(req.getBytes("ISO-8859-1"));
            out.flush();
            ByteArrayOutputStream raw = new ByteArrayOutputStream();
            InputStream in = sock.getInputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) raw.write(buf, 0, n);
            return parseRaw(raw.toByteArray());
        } finally {
            try {
                sock.close();
            } catch (IOException ignored) {
            }
        }
    }

    private static int indexOf(byte[] data, byte[] pat, int from) {
        outer:
        for (int i = from; i <= data.length - pat.length; i++) {
            for (int j = 0; j < pat.length; j++) {
                if (data[i + j] != pat[j]) continue outer;
            }
            return i;
        }
        return -1;
    }

    private static RawResp parseRaw(byte[] raw) throws IOException {
        byte[] sep = "\r\n\r\n".getBytes("ISO-8859-1");
        int he = indexOf(raw, sep, 0);
        if (he < 0) throw new IOException("bad http response");
        String head = new String(raw, 0, he, "ISO-8859-1");
        String[] lines = head.split("\r\n");
        String[] sp = lines[0].split(" ");
        if (sp.length < 2) throw new IOException("bad status line");
        RawResp resp = new RawResp();
        resp.status = Integer.parseInt(sp[1].trim());
        boolean chunked = false;
        int contentLength = -1;
        for (int i = 1; i < lines.length; i++) {
            int c = lines[i].indexOf(':');
            if (c <= 0) continue;
            String k = lines[i].substring(0, c).trim().toLowerCase(Locale.US);
            String v = lines[i].substring(c + 1).trim();
            if (k.equals("transfer-encoding") && v.toLowerCase(Locale.US).contains("chunked")) chunked = true;
            if (k.equals("content-length")) {
                try {
                    contentLength = Integer.parseInt(v);
                } catch (Exception ignored) {
                }
            }
        }
        int bodyStart = he + sep.length;
        byte[] body;
        if (chunked) {
            body = decodeChunked(raw, bodyStart);
        } else if (contentLength >= 0 && bodyStart + contentLength <= raw.length) {
            body = Arrays.copyOfRange(raw, bodyStart, bodyStart + contentLength);
        } else {
            body = Arrays.copyOfRange(raw, bodyStart, raw.length);
        }
        resp.body = new String(body, "UTF-8");
        return resp;
    }

    private static byte[] decodeChunked(byte[] raw, int pos) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        int i = pos;
        while (i < raw.length) {
            int lineEnd = indexOf(raw, "\r\n".getBytes("ISO-8859-1"), i);
            if (lineEnd < 0) break;
            String sizeLine = new String(raw, i, lineEnd - i, "ISO-8859-1").trim();
            int semi = sizeLine.indexOf(';');
            if (semi >= 0) sizeLine = sizeLine.substring(0, semi);
            int size;
            try {
                size = Integer.parseInt(sizeLine, 16);
            } catch (Exception e) {
                break;
            }
            i = lineEnd + 2;
            if (size == 0) break;
            int end = Math.min(i + size, raw.length);
            out.write(raw, i, end - i);
            i = end + 2;
        }
        return out.toByteArray();
    }

    // ── HttpURLConnection 通用请求 ──
    public static class Resp {
        public int status;
        public byte[] bytes;

        public String text() {
            try {
                return new String(bytes, "UTF-8");
            } catch (Exception e) {
                return "";
            }
        }
    }

    public static Resp httpRequest(String method, String url, Map<String, String> headers,
                                   byte[] body, int connectMs, int readMs) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(connectMs);
        conn.setReadTimeout(readMs);
        conn.setInstanceFollowRedirects(true);
        conn.setRequestMethod(method);
        if (headers != null) {
            for (Map.Entry<String, String> e : headers.entrySet()) {
                if (e.getValue() != null) conn.setRequestProperty(e.getKey(), e.getValue());
            }
        }
        if (body != null) {
            conn.setDoOutput(true);
            conn.setFixedLengthStreamingMode(body.length);
            OutputStream os = conn.getOutputStream();
            try {
                os.write(body);
            } finally {
                os.close();
            }
        }
        Resp resp = new Resp();
        try {
            resp.status = conn.getResponseCode();
        } catch (IOException e) {
            conn.disconnect();
            throw e;
        }
        InputStream in = null;
        try {
            in = resp.status >= 400 ? conn.getErrorStream() : conn.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            if (in != null) {
                byte[] buf = new byte[64 * 1024];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
            resp.bytes = out.toByteArray();
        } finally {
            if (in != null) {
                try {
                    in.close();
                } catch (IOException ignored) {
                }
            }
            conn.disconnect();
        }
        return resp;
    }

    public static Resp httpGet(String url, Map<String, String> headers, int timeoutSec) throws IOException {
        return httpRequest("GET", url, headers, null, timeoutSec * 1000, timeoutSec * 1000);
    }

    public static Resp httpPost(String url, Map<String, String> headers, byte[] body, int timeoutSec) throws IOException {
        return httpRequest("POST", url, headers, body, timeoutSec * 1000, timeoutSec * 1000);
    }

    public static boolean isAnnounceUrl(String url, String musicno) {
        try {
            URL u = new URL(url);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.US);
            for (String bad : ANNOUNCE_URL_HOSTS) {
                if (host.equals(bad) || host.endsWith("." + bad)) return true;
            }
            String path = u.getPath() == null ? "" : u.getPath();
            String fn = path.contains("/") ? path.substring(path.lastIndexOf('/') + 1) : path;
            return !fn.equals(musicno + ".ts");
        } catch (Exception e) {
            return true;
        }
    }
}
