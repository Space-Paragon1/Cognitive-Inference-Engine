package com.cognitiveloadrouter.app;

import android.app.AppOpsManager;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Build;
import android.os.Process;
import android.provider.Settings;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.HashMap;
import java.util.Map;

/**
 * "This phone" as a CLR source (Settings → Connected sources, opt-in).
 *
 * Reads Android's own usage history, which the student lets CLR see in
 * Settings → Usage access: which app came to the front and when the screen
 * turned on or off. Only the app's name leaves the phone, never anything from
 * inside an app. Android keeps this history for days, so the app reads what
 * happened since it last looked whenever it opens; nothing runs in the
 * background. See src/lib/phoneUsage.ts.
 */
@CapacitorPlugin(name = "PhoneUsage")
public class PhoneUsagePlugin extends Plugin {

    /** UsageEvents.Event.ACTIVITY_RESUMED (Android 10), MOVE_TO_FOREGROUND before it: the same value. */
    private static final int ACTIVITY_RESUMED = 1;

    private final Map<String, String> labels = new HashMap<>();

    @PluginMethod
    public void status(PluginCall call) {
        JSObject ret = new JSObject();
        ret.put("granted", granted());
        call.resolve(ret);
    }

    /** Opens Android's Usage access list, where the student turns CLR on or off. */
    @PluginMethod
    public void openSettings(PluginCall call) {
        Intent intent = new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(intent);
        call.resolve();
    }

    /** What happened between since and now (milliseconds), oldest first. */
    @PluginMethod
    public void events(PluginCall call) {
        if (!granted()) {
            call.reject("Usage access is off", "NOT_GRANTED");
            return;
        }
        long now = System.currentTimeMillis();
        long since = Math.max(call.getLong("since", now - 3_600_000L), now - 86_400_000L);
        UsageStatsManager usm = (UsageStatsManager) getContext().getSystemService(Context.USAGE_STATS_SERVICE);
        UsageEvents events = usm.queryEvents(since, now);
        String self = getContext().getPackageName();
        String home = homePackage();
        JSArray out = new JSArray();
        UsageEvents.Event e = new UsageEvents.Event();
        while (events.hasNextEvent()) {
            events.getNextEvent(e);
            String type = null;
            int t = e.getEventType();
            if (t == ACTIVITY_RESUMED) {
                String pkg = e.getPackageName();
                // CLR itself and the home screen are not apps the student switched to.
                if (pkg == null || pkg.equals(self) || pkg.equals(home)) continue;
                type = "APP_FOREGROUND";
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && t == UsageEvents.Event.SCREEN_INTERACTIVE) {
                type = "SCREEN_ON";
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && t == UsageEvents.Event.SCREEN_NON_INTERACTIVE) {
                type = "SCREEN_OFF";
            }
            if (type == null) continue;
            JSObject row = new JSObject();
            row.put("type", type);
            row.put("time", e.getTimeStamp());
            if (type.equals("APP_FOREGROUND")) row.put("app", label(e.getPackageName()));
            out.put(row);
        }
        JSObject ret = new JSObject();
        ret.put("events", out);
        ret.put("until", now);
        call.resolve(ret);
    }

    @SuppressWarnings("deprecation") // checkOpNoThrow, for Android 9 and older
    private boolean granted() {
        AppOpsManager ops = (AppOpsManager) getContext().getSystemService(Context.APP_OPS_SERVICE);
        int mode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
            ? ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), getContext().getPackageName())
            : ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), getContext().getPackageName());
        return mode == AppOpsManager.MODE_ALLOWED;
    }

    /** The app's name as the launcher shows it ("Instagram"), never its package name. */
    private String label(String pkg) {
        String cached = labels.get(pkg);
        if (cached != null) return cached;
        String name;
        try {
            PackageManager pm = getContext().getPackageManager();
            ApplicationInfo info = pm.getApplicationInfo(pkg, 0);
            name = pm.getApplicationLabel(info).toString();
        } catch (PackageManager.NameNotFoundException ex) {
            name = "Other app";
        }
        labels.put(pkg, name);
        return name;
    }

    private String homePackage() {
        Intent intent = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME);
        ResolveInfo info = getContext().getPackageManager().resolveActivity(intent, PackageManager.MATCH_DEFAULT_ONLY);
        return info != null && info.activityInfo != null ? info.activityInfo.packageName : "";
    }
}
