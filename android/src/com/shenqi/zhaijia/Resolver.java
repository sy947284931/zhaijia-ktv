package com.shenqi.zhaijia;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** 歌曲取址：i.php 取 token → do.php 取播放地址（MD5 签名），成功源置顶、失败源沉底。 */
public class Resolver {
    public static class ResolveException extends Exception {
        public boolean riskBlocked;

        public ResolveException(String msg, boolean risk) {
            super(msg);
            riskBlocked = risk;
        }
    }

    private static Resolver inst;

    public static synchronized Resolver get(Context ctx) {
        if (inst == null) {
            inst = new Resolver();
            SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences("zhaijia", Context.MODE_PRIVATE);
            String mac = sp.getString("device_mac", "");
            if (mac == null || mac.length() != 12) {
                mac = randomMac();
                sp.edit().putString("device_mac", mac).apply();
            }
            inst.mac = mac;
        }
        return inst;
    }

    private static String randomMac() {
        StringBuilder sb = new StringBuilder();
        java.util.Random r = new java.util.Random();
        for (int i = 0; i < 12; i++) sb.append(Integer.toHexString(r.nextInt(16)));
        return sb.toString();
    }

    private final List<String> hosts = new ArrayList<String>();
    private String mac = "ae60e9547958";
    private final String sn = Core.DEVICE_SN;
    public volatile String lastHost = "";
    private volatile boolean sawRisk403 = false;
    private volatile java.util.Set<String> riskHosts = new java.util.HashSet<String>();
    private volatile int triedHosts = 0;

    private Resolver() {
        for (String h : Core.DEFAULT_HOSTS) hosts.add(h);
    }

    public synchronized List<String> hosts() {
        return new ArrayList<String>(hosts);
    }

    private synchronized void demote(String host) {
        if (host != null && hosts.remove(host)) hosts.add(host);
    }

    private synchronized void promote(String host) {
        if (host != null && hosts.remove(host)) hosts.add(0, host);
    }

    public void demoteLast() {
        demote(lastHost);
    }

    private String fetchToken(String host) {
        long ts = System.currentTimeMillis() / 1000;
        String params = "appid=" + Core.APP_ID + "&mac=" + mac + "_" + sn + "&sn=" + sn
                + "&time=" + ts + "&ver=" + Core.VER + "&vn=" + Core.VN;
        String sign = Core.md5Hex(params + Core.APP_KEY);
        try {
            Core.RawResp r = Core.rawHttpGet(host + "/i.php?" + params + "&sign=" + sign, Core.RESOLVE_TIMEOUT_S);
            if (r.status == 403) {
                sawRisk403 = true;
                riskHosts.add(host);
                Core.log(null, "[resolve] token HTTP 403 (risk) host=" + host);
                return null;
            }
            if (r.status < 200 || r.status >= 300) {
                Core.log(null, "[resolve] token HTTP " + r.status + " host=" + host);
                return null;
            }
            JSONObject j = new JSONObject(r.body);
            if (j.optInt("code", -1) != 200) {
                Core.log(null, "[resolve] token code=" + j.optInt("code") + " host=" + host);
                return null;
            }
            String tok = j.optString("token", "");
            return tok.isEmpty() ? null : tok;
        } catch (Throwable t) {
            Core.log(null, "[resolve] token err host=" + host + " " + t);
            return null;
        }
    }

    private String fetchSongUrl(String host, String token, String musicno, String resolution) {
        long ts = System.currentTimeMillis() / 1000;
        String params = "appid=" + Core.APP_ID + "&device=" + mac + "_" + sn + "&ish265=0&ls=1"
                + "&musicno=" + musicno + "&resolution=" + resolution + "&sn=" + sn
                + "&time=" + ts + "&token=" + token;
        String sign = Core.md5Hex(params + Core.SDK_KEY);
        try {
            Core.RawResp r = Core.rawHttpGet(host + "/music/do.php?" + params + "&sign=" + sign,
                    Core.RESOLVE_DO_TIMEOUT_S);
            if (r.status == 403) {
                sawRisk403 = true;
                riskHosts.add(host);
                Core.log(null, "[resolve] do.php HTTP 403 (risk) host=" + host);
                return null;
            }
            if (r.status < 200 || r.status >= 300) {
                Core.log(null, "[resolve] do.php HTTP " + r.status + " host=" + host);
                return null;
            }
            JSONObject j = new JSONObject(r.body);
            if (j.optInt("code", -1) != 200) {
                Core.log(null, "[resolve] do.php code=" + j.optInt("code") + " host=" + host);
                return null;
            }
            String url = j.optString("data", "");
            return url.isEmpty() ? null : url;
        } catch (Throwable t) {
            Core.log(null, "[resolve] do.php err host=" + host + " " + t);
            return null;
        }
    }

    /** 返回可下载的 .ts 地址；全部失败抛 ResolveException（中文提示）。 */
    public String resolve(String musicno, String resolution) throws ResolveException {
        if (musicno == null || musicno.isEmpty()) throw new ResolveException("缺少歌曲编号", false);
        long t0 = System.currentTimeMillis();
        sawRisk403 = false;
        riskHosts = new java.util.HashSet<String>();
        triedHosts = 0;
        lastHost = "";
        List<String> list = hosts();
        long budget = Math.max(60, list.size() * (Core.RESOLVE_TIMEOUT_S + Core.RESOLVE_DO_TIMEOUT_S) + 15);
        for (String host : list) {
            if ((System.currentTimeMillis() - t0) / 1000.0 > budget) break;
            triedHosts++;
            String token = fetchToken(host);
            if (token == null) {
                demote(host);
                continue;
            }
            String url = fetchSongUrl(host, token, musicno, resolution);
            if (url == null) {
                demote(host);
                continue;
            }
            if (Core.isAnnounceUrl(url, musicno)) {
                Core.log(null, "[resolve] rejected non-song url musicno=" + musicno + " src=" + host);
                demote(host);
                continue;
            }
            promote(host);
            lastHost = host;
            Core.log(null, "[resolve] OK musicno=" + musicno + " src=" + host + " elapsed="
                    + ((System.currentTimeMillis() - t0) / 1000.0) + "s");
            return url;
        }
        int riskN = riskHosts.size();
        if (riskN > 0 && riskN >= Math.max(1, triedHosts)) {
            throw new ResolveException("歌曲源暂时限制了访问，请稍后再试", true);
        }
        if (riskN > 0 || sawRisk403) throw new ResolveException("歌曲源暂时不可用，请稍后重试", false);
        throw new ResolveException("歌曲源没有响应，请检查网络后重试", false);
    }
}
