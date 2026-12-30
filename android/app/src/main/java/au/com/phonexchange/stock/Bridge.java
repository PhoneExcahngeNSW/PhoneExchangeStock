package au.com.phonexchange.stock;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.io.IOException;
import java.io.OutputStream;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** 파이썬(app/phone.py)이 부르는 안드로이드 기능. 이름을 바꾸면 app/phone.py도 바꾸고 LAUNCHER_API를 올린다. */
public class Bridge {
    private static final String KEY = "phoneexchange-secrets";
    private static final String ALBUM = Environment.DIRECTORY_PICTURES + "/PhoneExchange/";
    private final Context ctx;

    Bridge(Context ctx) { this.ctx = ctx.getApplicationContext(); }

    // ---- 비밀번호: 폰의 보안 저장소(Keystore)에 있는, 밖으로 꺼낼 수 없는 키로 암호화
    private static synchronized SecretKey key() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        SecretKey k = (SecretKey) ks.getKey(KEY, null);
        if (k != null) return k;
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
        return g.generateKey();
    }

    public byte[] encrypt(byte[] data) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, key());
        byte[] iv = c.getIV(), body = c.doFinal(data);          // iv는 12바이트
        byte[] out = Arrays.copyOf(iv, iv.length + body.length);
        System.arraycopy(body, 0, out, iv.length, body.length);
        return out;
    }

    public byte[] decrypt(byte[] data) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, data, 0, 12));
        return c.doFinal(data, 12, data.length - 12);
    }

    // ---- 갤러리의 PhoneExchange 앨범
    public void clearImages(String prefix) {
        ctx.getContentResolver().delete(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                MediaStore.Images.Media.RELATIVE_PATH + "=? AND " + MediaStore.Images.Media.DISPLAY_NAME + " LIKE ?"
                        + " AND " + MediaStore.Images.Media.OWNER_PACKAGE_NAME + "=?",
                new String[]{ALBUM, prefix + "%", ctx.getPackageName()});
    }

    public void saveImage(String name, byte[] data) throws IOException {
        save(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, ALBUM, name, "image/jpeg", data);
    }

    void saveDownload(String name, String type, byte[] data) throws IOException {
        save(MediaStore.Downloads.EXTERNAL_CONTENT_URI, Environment.DIRECTORY_DOWNLOADS + "/", name, type, data);
    }

    private void save(Uri where, String dir, String name, String type, byte[] data) throws IOException {
        ContentResolver cr = ctx.getContentResolver();
        ContentValues v = new ContentValues();
        v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        v.put(MediaStore.MediaColumns.MIME_TYPE, type);
        v.put(MediaStore.MediaColumns.RELATIVE_PATH, dir);
        v.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri u = cr.insert(where, v);
        if (u == null) throw new IOException("저장할 수 없습니다.");
        try {
            try (OutputStream o = cr.openOutputStream(u)) { o.write(data); }
            v.clear();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            cr.update(u, v, null, null);
        } catch (IOException e) {
            cr.delete(u, null, null);
            throw e;
        }
    }

    // ---- 다른 앱, 다시 시작
    public void openUrl(String url) {
        Uri u = Uri.parse(url);
        if (!"https".equals(u.getScheme()) && !"http".equals(u.getScheme())) return;
        ctx.startActivity(new Intent(Intent.ACTION_VIEW, u).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    public void restart() {
        ctx.startActivity(Intent.makeRestartActivityTask(new Intent(ctx, MainActivity.class).getComponent()));
        Runtime.getRuntime().exit(0);
    }

    public void quit() { Runtime.getRuntime().exit(0); }
}
