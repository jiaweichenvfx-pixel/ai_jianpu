package cn.shipu.player;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.io.ByteArrayInputStream;

/** A single, user-selected Mac. No JavaScript bridge or filesystem access. */
public class MainActivity extends Activity {
    private static final int PICK_MEDIA=18, SCAN=19;
    private RemoteClient remote;
    private static final int GREEN=Color.rgb(20,118,93);
    private FrameLayout root;
    private WebView web;
    private String origin, fragment="";
    private ValueCallback<Uri[]> chooser;

    private int dp(int x) { return Math.round(x*getResources().getDisplayMetrics().density); }
    private GradientDrawable rounded(int color) {
        GradientDrawable d=new GradientDrawable();
        d.setCornerRadius(dp(12)); d.setColor(color);
        return d;
    }
    private void text(LinearLayout parent,String label,int size,int color,int gap) {
        TextView v=new TextView(this);
        v.setTextSize(size); v.setTextColor(color); v.setText(label);
        v.setLineSpacing(dp(4),1); v.setPadding(0,dp(gap),0,dp(10));
        parent.addView(v);
    }
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        root=new FrameLayout(this);
        root.setBackgroundColor(Color.rgb(245,248,246));
        if(Build.VERSION.SDK_INT>=35) {
            root.setOnApplyWindowInsetsListener((v,insets)->{
                android.graphics.Insets pad=insets.getInsets(WindowInsets.Type.systemBars()|
                        WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
                v.setPadding(pad.left,pad.top,pad.right,pad.bottom);
                return insets;
            });
        }
        setContentView(root);
        if(Build.VERSION.SDK_INT>=35) {
            int flags=WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS|WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow().getInsetsController().setSystemBarsAppearance(flags,flags);
        }
        receive(getIntent());
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        receive(intent);
    }
    private void receive(Intent intent) {
        if(Intent.ACTION_SEND.equals(intent.getAction())) {
            fragment=Address.share(intent.getStringExtra(Intent.EXTRA_TEXT));
            if(fragment.isEmpty()) Toast.makeText(this,"请分享 B 站或 YouTube 视频链接",Toast.LENGTH_LONG).show();
            if(web!=null&&!fragment.isEmpty()) {
                web.loadUrl(origin+fragment);
                fragment="";
                return;
            }
        }
        if(web==null && remote==null){
            if(RemoteClient.paired(this))openRemote("");
            else home("");
        }
    }

    private Button action(LinearLayout form,String label,boolean primary) {
        Button button=new Button(this);
        button.setText(label);button.setTextSize(16);
        button.setTextColor(primary?Color.WHITE:GREEN);
        button.setBackground(rounded(primary?GREEN:0xffe2f0e9));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,dp(50));
        lp.topMargin=dp(12);form.addView(button,lp);
        return button;
    }

    private void disconnect() {
        if(remote!=null){remote.close();remote=null;}
        if(chooser!=null){chooser.onReceiveValue(null);chooser=null;}
        root.removeAllViews();
        if(web!=null){web.stopLoading();web.destroy();web=null;}
    }

    private LinearLayout form(String title) {
        ScrollView scroll=new ScrollView(this);
        LinearLayout form=new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(26),dp(38),dp(26),dp(30));
        ImageView icon=new ImageView(this);
        icon.setImageResource(getApplicationInfo().icon);
        form.addView(icon,dp(56),dp(56));
        text(form,title,28,0xff143f33,14);
        scroll.addView(form);
        root.addView(scroll);
        return form;
    }

    private void home(String notice) {
        disconnect();
        boolean paired=RemoteClient.paired(this);
        LinearLayout form=form("拾谱");
        text(form,paired?"这部手机已绑定 Mac。可以直接重连，或打开已保存的离线曲谱。":
            "在 Mac 端打开「手机连接 → 远程连接」，开启后用下方的扫码按钮绑定。手机也可以用移动网络。",16,0xff41635a,2);
        if(!fragment.isEmpty())text(form,"已收到视频链接，连接后可确认制谱。",15,GREEN,5);
        if(!notice.isEmpty())text(form,notice,15,0xff92462d,5);
        text(form,"配对码或同一 Wi-Fi 下的电脑地址",14,GREEN,10);
        EditText host=new EditText(this);
        host.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD|
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        host.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        host.setSingleLine(true);host.setHint(paired?"留空重连已绑定的 Mac":"粘贴配对码，或输入 192.168.1.25");
        if(!paired)host.setText(getPreferences(0).getString("mac",""));
        host.setTextSize(15);host.setPadding(dp(14),0,dp(14),0);
        host.setBackground(rounded(Color.WHITE));
        form.addView(host,-1,dp(54));
        Button button=action(form,"连接 Mac",paired);
        button.setOnClickListener(v->{
            String input=host.getText().toString().trim();
            if(Address.invite(input)||(input.isEmpty()&&paired)){openRemote(input);return;}
            String url=Address.base(input);
            if(url==null){host.setError("请粘贴完整配对码，或输入 Mac 局域网 IPv4 地址");return;}
            getPreferences(0).edit().putString("mac",Uri.parse(url).getHost()).apply();
            connect(url);
        });
        host.setOnEditorActionListener((v,id,event)->{button.performClick();return true;});
        action(form,paired?"扫码绑定其他 Mac":"扫码绑定",!paired).setOnClickListener(v->{
            if(checkSelfPermission(android.Manifest.permission.CAMERA)==android.content.pm.PackageManager.PERMISSION_GRANTED)scan();
            else requestPermissions(new String[]{android.Manifest.permission.CAMERA},SCAN);
        });
        offlineButton(form);
        text(form,"制谱时请保持 Mac 唤醒并运行拾谱。远程打开的曲谱和音频会自动保存在手机上。",14,0xff638278,14);
    }

    private void scan(){ startActivityForResult(new Intent(this,ScanActivity.class),SCAN); }
    @Override public void onRequestPermissionsResult(int request,String[] names,int[] grants){
        super.onRequestPermissionsResult(request,names,grants);
        if(request!=SCAN)return;
        if(grants.length>0&&grants[0]==android.content.pm.PackageManager.PERMISSION_GRANTED)scan();
        else home("未开启相机权限。请从电脑复制配对码，粘贴到下面的输入框。");
    }

    private void offlineButton(LinearLayout form) {
        if(!RemoteClient.cached(this))return;
        Button offline=action(form,"打开离线曲谱",false);
        offline.setTag("offline");
        offline.setOnClickListener(v->{
            disconnect();
            remote=new RemoteClient(getApplicationContext(),true);
            connect(RemoteClient.ORIGIN);
        });
    }

    private void openRemote(String invite) {
        disconnect();
        LinearLayout form=form(invite.isEmpty()?"正在连接 Mac":"正在绑定手机");
        text(form,"正在建立加密连接，请保持 Mac 唤醒并开启远程连接。",16,0xff41635a,4);
        form.addView(new ProgressBar(this),dp(36),dp(36));
        offlineButton(form);
        action(form,"取消并返回",false).setOnClickListener(v->home(""));
        RemoteClient client=new RemoteClient(getApplicationContext(),false);
        remote=client;
        client.start(invite,error->runOnUiThread(()->{
            if(remote!=client||isDestroyed())return;
            if(!error.isEmpty()){home(error);return;}
            root.removeAllViews();
            connect(RemoteClient.ORIGIN);
        }));
    }

    private void connect(String base) {
        origin=base;
        final RemoteClient session=remote;
        root.removeAllViews();
        WebView view=new WebView(this);
        web=view;
        WebSettings settings=view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setUserAgentString(settings.getUserAgentString()+" ShipuAndroid/1");
        CookieManager.getInstance().setAcceptThirdPartyCookies(view,false);
        view.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){
                if(session!=null)return !r.getUrl().toString().startsWith(RemoteClient.ORIGIN);
                return !Address.allowed(base,r.getUrl().toString());
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
                if(session!=null)return session.handle(r);
                if(Address.allowed(base,r.getUrl().toString()))return null;
                return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError err){
                if(r.isForMainFrame()&&v==web)v.post(()->{
                    if(web==v)home("无法连接。请检查 Mac 地址、共享开关和 Wi-Fi。");
                });
            }
            @Override public void onPageFinished(WebView v,String url){
                CookieManager.getInstance().flush();
            }
        });
        view.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView v,ValueCallback<Uri[]> result,FileChooserParams params){
                if(chooser!=null)chooser.onReceiveValue(null);
                chooser=result;
                Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("*/*").putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"audio/*","video/*"});
                try { startActivityForResult(pick,PICK_MEDIA); }
                catch(android.content.ActivityNotFoundException e){chooser=null;result.onReceiveValue(null);}
                return true;
            }
        });
        root.addView(view);
        view.loadUrl(base+fragment);
        fragment="";
    }
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if(request==SCAN && result==RESULT_OK && data!=null){
            String token=data.getStringExtra("invite");
            if(Address.invite(token))openRemote(token);
            return;
        }
        if(request==PICK_MEDIA && chooser!=null){
            Uri uri=result==RESULT_OK&&data!=null?data.getData():null;
            if(uri!=null&&!"content".equals(uri.getScheme()))uri=null;
            if(remote!=null)remote.setPicked(uri);
            chooser.onReceiveValue(uri!=null?new Uri[]{uri}:null);
            chooser=null;
        }
    }
    @Override public void onBackPressed(){
        if(web==null){if(remote!=null)home("");else super.onBackPressed();return;}
        if(web.getUrl()!=null&&web.getUrl().startsWith(origin+"#"))fragment=web.getUrl().substring(origin.length());
        home("");
    }
    @Override protected void onDestroy(){
        disconnect();
        super.onDestroy();
    }
}
