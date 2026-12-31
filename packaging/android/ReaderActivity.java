package com.bkris2315.libris.reader;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.IOException;

public final class ReaderActivity extends Activity {
    private static final String HOME = "https://libris.invalid/index.html";
    private static final int PICK_FILES = 12;
    private WebView reader;
    private ValueCallback<Uri[]> pending;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        reader = new WebView(this);
        setContentView(reader);
        reader.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        reader.getSettings().setJavaScriptEnabled(true);
        reader.getSettings().setDomStorageEnabled(true);
        reader.getSettings().setAllowFileAccess(false);
        reader.getSettings().setAllowContentAccess(false);
        reader.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(HOME + "#");
            }

            @Override public WebResourceResponse shouldInterceptRequest(WebView w, WebResourceRequest request) {
                if (HOME.equals(request.getUrl().toString())) {
                    try {
                        return new WebResourceResponse("text/html", "UTF-8", getAssets().open("index.html"));
                    } catch (IOException error) {
                        throw new IllegalStateException(error);
                    }
                }
                return new WebResourceResponse("text/plain", "UTF-8", null);
            }
        });
        reader.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> callback,
                                                       FileChooserParams params) {
                if (pending != null) pending.onReceiveValue(null);
                pending = callback;
                Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                pick.addCategory(Intent.CATEGORY_OPENABLE);
                pick.setType("*/*");
                pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                startActivityForResult(pick, PICK_FILES);
                return true;
            }
        });
        reader.loadUrl(HOME);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_FILES || pending == null) return;
        Uri[] selected = null;
        if (result == RESULT_OK && data != null) {
            ClipData items = data.getClipData();
            if (items != null) {
                selected = new Uri[items.getItemCount()];
                for (int i = 0; i < selected.length; i++) selected[i] = items.getItemAt(i).getUri();
            } else if (data.getData() != null) {
                selected = new Uri[] {data.getData()};
            }
        }
        pending.onReceiveValue(selected);
        pending = null;
    }

    @Override public void onBackPressed() {
        reader.evaluateJavascript(
            "(()=>{const d=document.querySelector('dialog[open]');if(d){d.close();return true;}" +
            "if(location.hash==='#read'){location.hash='library';return true;}return false;})()",
            handled -> { if (!"true".equals(handled)) finish(); });
    }

    @Override protected void onDestroy() {
        if (pending != null) pending.onReceiveValue(null);
        reader.destroy();
        super.onDestroy();
    }
}
