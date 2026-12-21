package cn.shipu.player;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.hardware.Camera;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

/** A single-purpose scanner. Frames stay in memory and only Shipu codes are accepted. */
@SuppressWarnings("deprecation")
public final class ScanActivity extends Activity implements SurfaceHolder.Callback {
    private Camera camera;
    private SurfaceView preview;
    private TextView hint;
    private final ExecutorService decoder=Executors.newSingleThreadExecutor();
    private long last;

    @Override public void onCreate(Bundle saved){
        super.onCreate(saved);
        FrameLayout root=new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        preview=new SurfaceView(this);
        preview.getHolder().addCallback(this);
        root.addView(preview);
        hint=new TextView(this);
        hint.setBackgroundColor(0xcc0b332e);hint.setTextColor(Color.WHITE);
        hint.setGravity(Gravity.CENTER);hint.setTextSize(16);
        int pad=(int)(28*getResources().getDisplayMetrics().density);
        hint.setPadding(pad,pad,pad,pad*2);
        hint.setText("对准 Mac 上「远程连接」的二维码\n点此返回，改用配对码");
        hint.setOnClickListener(v->finish());
        root.addView(hint,new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM));
        setContentView(root);
    }

    @Override public void surfaceCreated(SurfaceHolder holder){open(holder);}
    @Override public void surfaceChanged(SurfaceHolder holder,int format,int w,int h){}
    @Override public void surfaceDestroyed(SurfaceHolder holder){release();}
    @Override protected void onResume(){
        super.onResume();
        if(preview.getHolder().getSurface().isValid())open(preview.getHolder());
    }
    @Override protected void onPause(){release();super.onPause();}
    @Override protected void onDestroy(){decoder.shutdownNow();super.onDestroy();}

    private void open(SurfaceHolder holder){
        if(camera!=null || isFinishing())return;
        try{
            camera=Camera.open();
            Camera.Parameters p=camera.getParameters();
            if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            Camera.Size size=p.getPreviewSize();
            for(Camera.Size candidate:p.getSupportedPreviewSizes()){
                if(Math.abs(candidate.width-1280)<Math.abs(size.width-1280))size=candidate;
            }
            p.setPreviewSize(size.width,size.height);
            camera.setParameters(p);
            camera.setDisplayOrientation(90);
            preview.setLayoutParams(new FrameLayout.LayoutParams(preview.getWidth(),
                preview.getWidth()*size.width/size.height,Gravity.CENTER));
            camera.setPreviewDisplay(holder);
            camera.startPreview();
            camera.setOneShotPreviewCallback(this::frame);
        }catch(Exception e){
            release();
            Toast.makeText(this,"无法使用相机，请粘贴配对码",Toast.LENGTH_LONG).show();
            finish();
        }
    }
    private void release(){
        if(camera==null)return;
        camera.setOneShotPreviewCallback(null);
        camera.stopPreview();
        camera.release();camera=null;
    }
    private void frame(byte[] pixels,Camera source){
        if(camera!=source)return;
        if(pixels==null||SystemClock.elapsedRealtime()-last<180){
            source.setOneShotPreviewCallback(this::frame);return;
        }
        last=SystemClock.elapsedRealtime();
        Camera.Size size=source.getParameters().getPreviewSize();
        decoder.execute(()->{
            String result=null;
            try{
                PlanarYUVLuminanceSource y=new PlanarYUVLuminanceSource(pixels,size.width,size.height,
                    0,0,size.width,size.height,false);
                result=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(y))).getText();
            }catch(ReaderException | RuntimeException ignored){}
            final String value=result;
            runOnUiThread(()->{
                if(camera!=source || isFinishing())return;
                if(Address.invite(value)){
                    setResult(RESULT_OK,new Intent().putExtra("invite",value));
                    finish();
                }else{
                    if(value!=null)hint.setText("请扫描拾谱的远程二维码\n点此返回，改用配对码");
                    source.setOneShotPreviewCallback(this::frame);
                }
            });
        });
    }
}
