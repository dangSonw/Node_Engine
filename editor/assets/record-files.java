package APP_PACKAGE;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.widget.Toast;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

public final class RecordFiles {
    static final int REQUEST = 14931;
    private final Activity activity;
    private byte[] pending;
    RecordFiles(Activity activity, WebView view) {
        this.activity = activity;
        view.addJavascriptInterface(this, "NodeRecordFiles");
    }
    @JavascriptInterface public void save(String text) {
        if (text == null || text.length() > 524288) return;
        byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
        if (bytes.length > 524288) return;
        activity.runOnUiThread(() -> {
            if (pending != null) return;
            pending = bytes;
            Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("application/json").putExtra(Intent.EXTRA_TITLE,"records.json");
            try { activity.startActivityForResult(intent, REQUEST); }
            catch (android.content.ActivityNotFoundException e) { pending=null; toast("File picker unavailable"); }
        });
    }
    void finish(int result, Intent data) {
        byte[] bytes=pending; pending=null;
        Uri uri=data==null?null:data.getData();
        if(result!=Activity.RESULT_OK || uri==null || !"content".equals(uri.getScheme())) return;
        if(bytes==null) { toast("Please export again"); return; }
        new Thread(() -> {
            try (OutputStream stream=activity.getContentResolver().openOutputStream(uri,"wt")) {
                if(stream==null) throw new java.io.IOException();
                stream.write(bytes);
                activity.runOnUiThread(()->toast("Backup saved"));
            } catch(Exception e) { activity.runOnUiThread(()->toast("Could not save backup")); }
        }).start();
    }
    private void toast(String text){ Toast.makeText(activity,text,Toast.LENGTH_SHORT).show(); }
}
