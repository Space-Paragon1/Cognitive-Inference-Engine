package com.cognitiveloadrouter.app;

import android.content.Context;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Whether this build can use push notifications. The push plugin crashes the app
 * when Firebase isn't set up, which is so for any build made without
 * google-services.json (see the README's "Push notifications"). Firebase's Gradle
 * plugin adds the google_app_id string only when that file was there, so the web
 * app asks here before it starts push (lib/push.ts).
 */
@CapacitorPlugin(name = "ClrPush")
public class ClrPushPlugin extends Plugin {

    @PluginMethod
    public void available(PluginCall call) {
        Context context = getContext();
        int id = context.getResources().getIdentifier("google_app_id", "string", context.getPackageName());
        JSObject result = new JSObject();
        result.put("available", id != 0);
        call.resolve(result);
    }
}
