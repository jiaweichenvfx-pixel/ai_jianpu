package cn.shipu.test;

import android.app.*;
import android.net.Uri;
import android.provider.MediaStore;
import java.nio.*;
import java.io.OutputStream;
import android.os.*;
import android.content.*;
import android.view.*;
import android.widget.*;
import android.webkit.WebView;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONArray;

// Runs on an isolated test emulator whose 10.0.2.2 is the development host.
public class Smoke extends Instrumentation {
    private Activity host;
    private WebView web;
    private <T> T child(View v,Class<T> type){
        if(type.isInstance(v)) return type.cast(v);
        if(v instanceof ViewGroup){
            ViewGroup g=(ViewGroup)v;
            for(int i=0;i<g.getChildCount();i++){
                T value=child(g.getChildAt(i),type);
                if(value!=null)return value;
            }
        }
        return null;
    }
    private String eval(String script) throws Exception{
        AtomicReference<String> result=new AtomicReference<>();
        CountDownLatch latch=new CountDownLatch(1);
        runOnMainSync(()->web.evaluateJavascript(script,value->{result.set(value);latch.countDown();}));
        if(!latch.await(6,TimeUnit.SECONDS))throw new Exception("JavaScript did not return");
        return result.get();
    }
    private void expect(String expression) throws Exception{
        for(int i=0;i<275;i++){
            if("true".equals(eval("!!("+expression+")")))return;
            Thread.sleep(150);
        }
        throw new Exception("Missing "+expression+"; "+eval("document.querySelector('dialog[open]')?.innerText || document.body?.innerText?.slice(0,200)"));
    }
    private void tap(String selector) throws Exception{
        JSONArray center=new JSONArray(eval("(()=>{const el=document.querySelector('"+selector+"');"+
            "el.scrollIntoView({block:'center'});const r=el.getBoundingClientRect();"+
            "return [(r.x+r.width/2)*devicePixelRatio,(r.y+r.height/2)*devicePixelRatio]})()"));
        Thread.sleep(180);
        int[] origin=new int[2];
        runOnMainSync(()->web.getLocationOnScreen(origin));
        long t=SystemClock.uptimeMillis();
        for(int action:new int[]{MotionEvent.ACTION_DOWN,MotionEvent.ACTION_UP}){
            MotionEvent e=MotionEvent.obtain(t,SystemClock.uptimeMillis(),action,
                origin[0]+(float)center.getDouble(0),origin[1]+(float)center.getDouble(1),0);
            e.setSource(InputDevice.SOURCE_TOUCHSCREEN);
            sendPointerSync(e);
            e.recycle();
            Thread.sleep(90);
        }
    }
    private String invite;
    private boolean offlineOnly;
    public void onCreate(Bundle args){invite=args.getString("invite");offlineOnly=args.containsKey("offline");start();}
    private void open(boolean offline) throws Exception{
        runOnMainSync(()->{
            View root=host.getWindow().getDecorView();
            if(offline) root.findViewWithTag("offline").performClick();
            else{
                child(root,EditText.class).setText(invite);
                child(root,Button.class).performClick();
            }
        });
        waitForWebView();
    }
    private void waitForWebView() throws Exception{
        for(int i=0;i<170;i++){
            runOnMainSync(()->web=child(host.getWindow().getDecorView(),WebView.class));
            if(web!=null)return;
            Thread.sleep(200);
        }
        throw new Exception("No WebView after connection request");
    }
    private void checkScore() throws Exception{
        expect("document.querySelector('#score .symbol') && document.querySelector('audio').readyState>=2");
        eval("document.querySelector('#harp[aria-pressed=false]')?.click()");
        expect("document.querySelectorAll('.harpTab').length===83");
        tap("#play");
        expect("!document.querySelector('audio').paused && document.querySelector('audio').currentTime>.5 && document.querySelector('.now')");
        tap("#play");
        expect("document.querySelector('audio').paused");
    }
    private void importScale() throws Exception{
        ContentResolver store=host.getContentResolver();
        ContentValues values=new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME,"ShipuScale.wav");
        values.put(MediaStore.MediaColumns.MIME_TYPE,"audio/wav");
        Uri media=store.insert(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI,values);
        try{
            int hz=16000,count=hz*4;
            ByteBuffer buf=ByteBuffer.allocate(44+2*count).order(ByteOrder.LITTLE_ENDIAN);
            buf.put("RIFF".getBytes()).putInt(36+2*count).put("WAVEfmt ".getBytes()).putInt(16);
            buf.putShort((short)1).putShort((short)1).putInt(hz).putInt(hz*2).putShort((short)2).putShort((short)16);
            buf.put("data".getBytes()).putInt(count*2);
            int[] freq={262,294,330,349,392,440,494,523};
            for(int i=0;i<count;i++)buf.putShort((short)(15000*Math.sin(i*2*Math.PI*freq[2*i/hz]/hz)));
            try(OutputStream out=store.openOutputStream(media)){out.write(buf.array());}
            IntentFilter filter=new IntentFilter(Intent.ACTION_OPEN_DOCUMENT);
            filter.addCategory(Intent.CATEGORY_OPENABLE);
            filter.addDataType("*/*");
            ActivityMonitor picker=addMonitor(filter,new ActivityResult(Activity.RESULT_OK,new Intent().setData(media)),true);
            eval("document.getElementById('import').click()");
            tap(".pick");
            expect("document.getElementById('filename')?.innerText.includes('ShipuScale')");
            removeMonitor(picker);
            eval("document.getElementById('mode').value='melody';document.getElementById('start').click()");
            expect("document.getElementById('songName').innerText.includes('ShipuScale') && !document.querySelector('dialog').open");
            expect("document.querySelectorAll('#score .symbol').length>=6 && document.querySelector('audio').readyState>=2");
        }finally{store.delete(media,null,null);}
    }
    public void onStart(){
        Bundle status=new Bundle();
        try{
            Intent intent=new Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_TEXT,"测试视频 https://b23.tv/ShipuDemo")
                .setClassName("cn.shipu.player","cn.shipu.player.MainActivity")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            host=startActivitySync(intent);
            if(offlineOnly){
                open(true);
                expect("document.documentElement?.hasAttribute('data-offline') && document.querySelector('#tracks .info')?.innerText.includes('ShipuScale')");
                expect("document.querySelector('#tracks .cover use')?.getBBox().width>0 && document.querySelector('#tracks [data-delete] use')?.getBBox().width>0");
                eval("document.querySelector('#tracks .info').click()");
                expect("document.getElementById('songName').innerText.includes('ShipuScale') && document.querySelector('audio').readyState>=2");
                eval("document.querySelector('#harp[aria-pressed=false]')?.click()");
                tap("#play");
                expect("!document.querySelector('audio').paused && document.querySelector('audio').currentTime>.3 && document.querySelector('.now') && document.querySelector('.harpTab')");
                tap("#play");
                expect("document.querySelector('audio').paused");
                status.putString("stream","PASS Android cold offline start, saved score, audio, harp and playhead.");
                finish(Activity.RESULT_OK,status);return;
            }
            if(invite!=null){
                open(false);
                expect("document.documentElement?.hasAttribute('data-remote') && document.getElementById('originalPage')?.href.includes('b23.tv/ShipuDemo')");
                eval("document.getElementById('close').click();document.getElementById('demo').click()");
                checkScore();
                importScale();
                runOnMainSync(()->host.finish());
                waitForIdleSync();
                host=startActivitySync(new Intent(Intent.ACTION_MAIN)
                    .setClassName("cn.shipu.player","cn.shipu.player.MainActivity")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                waitForWebView();
                expect("document.querySelector('#tracks .info')?.innerText.includes('ShipuScale')");
                runOnMainSync(()->host.onBackPressed());
                open(true);
                expect("document.documentElement?.hasAttribute('data-offline') && document.querySelector('[data-open=demo]')");
                expect("document.querySelectorAll('#tracks .row').length===2");
                eval("document.querySelector('[data-open=demo]').click()");
                checkScore();
                eval("document.getElementById('library').click()");
                expect("document.querySelector('[data-delete=demo]')");
                eval("document.querySelector('[data-delete=demo]').click();document.getElementById('confirm').click()");
                expect("document.querySelectorAll('#tracks .row').length===1 && !document.querySelector('[data-open=demo]')");
                status.putString("stream","PASS Android remote pairing, Bilibili share, upload, transcription, reconnect, sync, offline playback and harmonica.");
                finish(Activity.RESULT_OK,status);
                return;
            }
            runOnMainSync(()->{
                View root=host.getWindow().getDecorView();
                child(root,EditText.class).setText("10.0.2.2");
                child(root,Button.class).performClick();
                web=child(root,WebView.class);
            });
            expect("document.querySelector('input[name=pin]')");
            eval("document.querySelector('input[name=pin]').value='030405';document.querySelector('form button').click()");
            expect("document.getElementById('originalPage')?.href.includes('b23.tv/ShipuDemo')");
            eval("document.getElementById('close').click();document.getElementById('demo').click()");
            expect("document.querySelector('#score .symbol') && document.querySelector('audio').readyState>=2");
            eval("document.querySelector('#harp[aria-pressed=false]')?.click();document.getElementById('practice').click()");
            expect("document.querySelectorAll('.harpTab').length===83");
            tap("[data-note=\"2\"]");
            expect("document.querySelector('.pointA')");
            tap("[data-note=\"5\"]");
            expect("!document.querySelector('audio').paused && document.querySelector('audio').currentTime>.75 && document.querySelector('.inRange.now')");
            eval("document.getElementById('play').click()");
            expect("document.querySelector('audio').paused && document.documentElement.scrollWidth<=innerWidth");
            status.putString("stream","PASS Android share, pairing, library, score, harp, range playback, pause.");
            finish(Activity.RESULT_OK,status);
        }catch(Throwable e){
            status.putString("stream","FAILED "+e.toString());finish(Activity.RESULT_CANCELED,status);
        }
    }
}
