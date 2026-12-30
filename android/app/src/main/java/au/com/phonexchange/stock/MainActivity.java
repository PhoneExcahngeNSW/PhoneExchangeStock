package au.com.phonexchange.stock;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;
import androidx.core.content.FileProvider;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.List;

/** 폰 안에서 앱(파이썬)을 켜고 그 화면을 보여 준다. */
public class MainActivity extends Activity {
    private static final int PICK = 1;
    private static String base, cookie;         // 앱이 켜져 있는 동안 그대로
    private FrameLayout root;
    private TextView wait;
    private WebView web;
    private Bridge bridge;
    private ValueCallback<Uri[]> picked;
    private Uri shot;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        bridge = new Bridge(this);
        root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.bg));
        root.setOnApplyWindowInsetsListener((v, in) -> {        // 상태 표시줄, 아래 막대, 키보드와 겹치지 않게
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        wait = new TextView(this);
        wait.setGravity(Gravity.CENTER);
        wait.setTextSize(16);
        wait.setPadding(60, 0, 60, 0);
        wait.setText("Phone Exchange\n\n켜는 중입니다. 새 버전이 있으면 받아서 엽니다…");
        root.addView(wait);
        setContentView(root);
        if (base != null) show(); else new Thread(this::startPython).start();
    }

    private void startPython() {
        try {
            synchronized (MainActivity.class) {
                if (base == null) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                    List<PyObject> r = Python.getInstance().getModule("android_main")
                            .callAttr("start", getFilesDir().getPath(), bridge).asList();
                    cookie = r.get(1).toString();
                    base = "http://127.0.0.1:" + r.get(0).toInt();
                }
            }
            runOnUiThread(this::show);
        } catch (Throwable e) {
            runOnUiThread(() -> wait.setText("앱을 켜지 못했습니다.\n이 화면을 찍어서 보내 주세요.\n\n" + e.getMessage()));
        }
    }

    private void show() {
        if (isDestroyed()) return;
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.addJavascriptInterface(new Page(), "Phone");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (ours(r.getUrl())) return false;
                open(r.getUrl().toString());        // 다른 사이트는 이 화면에 열지 않는다
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) { return pick(cb, p); }
        });
        web.setDownloadListener((url, agent, disposition, type, size) -> { if (ours(Uri.parse(url))) download(url, disposition, type); });
        CookieManager cm = CookieManager.getInstance();
        cm.removeAllCookies(x -> {
            cm.setCookie(base, cookie + "; path=/; HttpOnly; SameSite=Strict", ok -> {
                if (isDestroyed()) return;
                root.removeAllViews();
                root.addView(web, new FrameLayout.LayoutParams(-1, -1));
                web.loadUrl(base + "/");
            });
        });
    }

    private static boolean ours(Uri u) { return u.toString().startsWith(base + "/"); }

    private void open(String url) {
        try { bridge.openUrl(url); } catch (RuntimeException e) { toast("열 수 있는 앱이 없습니다."); }
    }

    private void toast(String s) { runOnUiThread(() -> Toast.makeText(this, s, Toast.LENGTH_LONG).show()); }

    /** 화면(자바스크립트)에서 부르는 기능 */
    public class Page {
        @JavascriptInterface
        public void copy(String text) {
            runOnUiThread(() -> getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Phone Exchange", text)));
        }
    }

    // ---- 사진 고르기: 갤러리에서 여러 장, 또는 카메라로 한 장
    private boolean pick(ValueCallback<Uri[]> cb, WebChromeClient.FileChooserParams p) {
        if (picked != null) picked.onReceiveValue(null);
        picked = cb;
        shot = null;
        try {
            Intent files = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE);
            Intent chooser = Intent.createChooser(files, "사진 넣기");
            File dir = new File(getCacheDir(), "camera");
            dir.mkdirs();
            File[] old = dir.listFiles();
            if (old != null) for (File f : old) f.delete();
            shot = FileProvider.getUriForFile(this, getPackageName() + ".files", new File(dir, System.currentTimeMillis() + ".jpg"));
            Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, shot)
                    .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            camera.setClipData(ClipData.newRawUri("", shot));
            chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[]{camera});
            startActivityForResult(chooser, PICK);
        } catch (RuntimeException e) {
            picked = null;
            toast("사진을 고를 앱을 열지 못했습니다.");
            return false;
        }
        return true;
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req != PICK || picked == null) return;
        Uri[] out = null;
        if (res == RESULT_OK) {
            if (data != null && data.getClipData() != null && data.getClipData().getItemCount() > 0) {
                out = new Uri[data.getClipData().getItemCount()];
                for (int i = 0; i < out.length; i++) out[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data != null && data.getData() != null) {
                out = new Uri[]{data.getData()};
            } else if (shot != null) {
                out = new Uri[]{shot};
            }
        }
        picked.onReceiveValue(out);
        picked = null;
    }

    // ---- 장바구니 파일(CSV)은 다운로드 폴더로
    private void download(String url, String disposition, String type) {
        new Thread(() -> {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setRequestProperty("Cookie", cookie);
                try (InputStream in = c.getInputStream()) {
                    ByteArrayOutputStream o = new ByteArrayOutputStream();
                    byte[] buf = new byte[16384];
                    for (int n; (n = in.read(buf)) > 0; ) o.write(buf, 0, n);
                    String name = URLUtil.guessFileName(url, disposition, type), mime = type == null ? "text/csv" : type.split(";")[0].trim();
                    bridge.saveDownload(name, mime, o.toByteArray());
                    toast("다운로드 폴더에 저장했습니다: " + name);
                }
            } catch (Exception e) {
                toast("파일을 저장하지 못했습니다.");
            }
        }).start();
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack(); else moveTaskToBack(true);
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
