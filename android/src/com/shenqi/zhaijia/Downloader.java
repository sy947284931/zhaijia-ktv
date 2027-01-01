package com.shenqi.zhaijia;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.atomic.AtomicBoolean;

/** 歌曲下载（.part 下完再改名 + 解密 + 公告文件拦截）。 */
public class Downloader {
    public interface Progress {
        void onProgress(long done, long total);
    }

    public static class CancelledException extends IOException {
        public CancelledException() {
            super("cancelled");
        }
    }

    public static class SourceDeadException extends IOException {
        public SourceDeadException(String msg) {
            super(msg);
        }
    }

    public static class AnnounceException extends IOException {
        public AnnounceException() {
            super("announce");
        }
    }

    /** 下载并解密；dest 为最终文件（如 cloud-song/8762954.ts）。返回最终字节数。 */
    public static long downloadSong(String url, File dest, Progress p, AtomicBoolean cancel) throws IOException {
        File dir = dest.getParentFile();
        if (dir != null && !dir.exists()) dir.mkdirs();
        File part = new File(dest.getAbsolutePath() + ".part");
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(30000);
        conn.setInstanceFollowRedirects(true);
        int code;
        try {
            code = conn.getResponseCode();
        } catch (IOException e) {
            conn.disconnect();
            throw e;
        }
        if (code == 403 || code == 404 || code == 410) {
            conn.disconnect();
            throw new SourceDeadException("HTTP " + code);
        }
        if (code < 200 || code >= 300) {
            conn.disconnect();
            throw new IOException("HTTP " + code);
        }
        long total = conn.getContentLength();
        if (total == Core.ANNOUNCE_FILE_SIZE) {
            conn.disconnect();
            Core.log(null, "[download] announcement size in header rejected file=" + dest.getName());
            throw new AnnounceException();
        }
        long done = 0;
        InputStream in = null;
        OutputStream out = null;
        try {
            in = conn.getInputStream();
            out = new FileOutputStream(part);
            byte[] buf = new byte[256 * 1024];
            int n;
            while ((n = in.read(buf)) > 0) {
                if (cancel != null && cancel.get()) throw new CancelledException();
                out.write(buf, 0, n);
                done += n;
                if (p != null && total > 0) p.onProgress(done, total);
            }
            out.flush();
        } catch (IOException e) {
            try {
                out.close();
            } catch (Throwable ignored) {
            }
            out = null;
            try {
                in.close();
            } catch (Throwable ignored) {
            }
            in = null;
            conn.disconnect();
            if (!(e instanceof CancelledException)) part.delete();
            else part.delete();
            throw e;
        } finally {
            try {
                if (out != null) out.close();
            } catch (Throwable ignored) {
            }
            try {
                if (in != null) in.close();
            } catch (Throwable ignored) {
            }
            conn.disconnect();
        }
        if (done == Core.ANNOUNCE_FILE_SIZE) {
            part.delete();
            Core.log(null, "[download] announcement file rejected file=" + dest.getName());
            throw new AnnounceException();
        }
        if (dest.exists()) dest.delete();
        if (!part.renameTo(dest)) {
            // rename 失败（极少见）：退回复制
            try {
                java.io.FileInputStream fis = new java.io.FileInputStream(part);
                try {
                    FileOutputStream fos = new FileOutputStream(dest);
                    try {
                        byte[] b = new byte[256 * 1024];
                        int n;
                        while ((n = fis.read(b)) > 0) fos.write(b, 0, n);
                    } finally {
                        fos.close();
                    }
                } finally {
                    fis.close();
                }
            } finally {
                part.delete();
            }
        }
        TsDecryptor.ensureDecrypted(dest);
        Core.log(null, "[download] done file=" + dest.getName() + " bytes=" + done);
        return done;
    }
}
