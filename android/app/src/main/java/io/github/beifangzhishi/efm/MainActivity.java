package io.github.beifangzhishi.efm;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.view.View;
import android.webkit.*;
import android.widget.*;
import androidx.core.content.FileProvider;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import androidx.webkit.JavaScriptReplyProxy;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

public class MainActivity extends Activity {
    private static final String BRIDGE = "EFMNative";
    private static final int PICK = 17;
    private final ExecutorService imports = Executors.newSingleThreadExecutor();
    private final ExecutorService transfers = Executors.newFixedThreadPool(3);
    private final Map<String, AtomicBoolean> running = new ConcurrentHashMap<>();
    private WebView web;
    private Uri base;
    private volatile JavaScriptReplyProxy page;
    private File incoming, outgoing;
    private LinearLayout root;
    private Button refresh;
    private int importCount;
    private static JSONObject object(Object... kv) {
        JSONObject out = new JSONObject();
        try { for (int i=0;i<kv.length;i+=2) out.put((String)kv[i],kv[i+1]); }
        catch (JSONException e) { throw new IllegalArgumentException(e); }
        return out;
    }
    private static String reason(Exception e) { return e.getMessage()==null?e.getClass().getSimpleName():e.getMessage(); }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        incoming = new File(getFilesDir(),"incoming"); incoming.mkdirs();
        outgoing = new File(getCacheDir(),"outgoing"); outgoing.mkdirs();
        for(File f:children(outgoing)) if(System.currentTimeMillis()-f.lastModified()>86400000L) deleteTree(f);
        root = new LinearLayout(this); root.setOrientation(LinearLayout.VERTICAL); root.setBackgroundColor(Color.rgb(22,31,46));
        if(android.os.Build.VERSION.SDK_INT>=30)root.setOnApplyWindowInsetsListener((v,insets)->{
            android.graphics.Insets s = insets.getInsets(android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.ime());
            v.setPadding(s.left,s.top,s.right,s.bottom); return insets;
        });
        LinearLayout bar=new LinearLayout(this);
        Button settings=new Button(this); settings.setText("服务器");
        refresh=new Button(this); refresh.setText("刷新");
        bar.addView(settings,new LinearLayout.LayoutParams(0,-2,1));
        bar.addView(refresh,new LinearLayout.LayoutParams(0,-2,1));
        root.addView(bar,new LinearLayout.LayoutParams(-1,-2));
        setContentView(root);
        if(android.os.Build.VERSION.SDK_INT>=33)getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::handleBack);
        settings.setOnClickListener(v->configure());
        refresh.setOnClickListener(v->{if(web!=null)web.reload();else configure();});
        String saved=getPreferences(MODE_PRIVATE).getString("server","");
        if(!saved.isEmpty())try{loadServer(saved);}catch(Exception e){configure();}
        else configure();
        if(state==null)receive(getIntent());
    }
    private void configure() {
        EditText field=new EditText(this); field.setSingleLine(true); field.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint("https://你的服务器/efm/");
        field.setText(base==null?getPreferences(MODE_PRIVATE).getString("server",""):base.toString());
        AlertDialog d=new AlertDialog.Builder(this).setTitle("服务器地址").setMessage("输入 Everything File Manager 的内网 HTTPS 页面地址").setView(field).setNegativeButton("取消",null).setPositiveButton("连接",null).create();
        d.setOnShowListener(v->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(b->{
            try { loadServer(field.getText().toString()); d.dismiss(); }
            catch(Exception e){field.setError(reason(e));}
        })); d.show();
    }
    private static Uri normalize(String text) {
        Uri u=Uri.parse(text.trim());
        if(!"https".equals(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||u.getQuery()!=null||u.getFragment()!=null)
            throw new IllegalArgumentException("请输入完整 HTTPS 页面地址");
        String s=u.toString(); return Uri.parse(s.endsWith("/")?s:s+"/");
    }
    private static String origin(Uri u) { return u.getScheme()+"://"+u.getEncodedAuthority(); }
    private boolean trusted(Uri u, Uri b) {
        return b!=null && u!=null && origin(b).equals(origin(u)) && b.getEncodedPath().equals(u.getEncodedPath());
    }
    private void loadServer(String text) {
        Uri selected=normalize(text);
        if(!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER))
            throw new IllegalStateException("请更新 Android System WebView");
        for(AtomicBoolean flag:running.values()) flag.set(true);
        page=null;
        if(web!=null){root.removeView(web);web.destroy();}
        base=selected;
        getPreferences(MODE_PRIVATE).edit().putString("server",base.toString()).apply();
        web=new WebView(this); web.setBackgroundColor(Color.rgb(16,23,36));
        root.addView(web,new LinearLayout.LayoutParams(-1,0,1));
        WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        WebViewCompat.addWebMessageListener(web,BRIDGE,Collections.singleton(origin(selected)),(view,msg,src,main,reply)->{
            if(view!=web||!main||!origin(selected).equals(origin(src))||!trusted(Uri.parse(view.getUrl()==null?"":view.getUrl()),selected))return;
            page=reply;
            JSONObject req=null;
            try{req=new JSONObject(msg.getData());request(req,reply,selected);}catch(Exception e){
                if(req!=null&&req.has("id"))fail(reply,req.optString("id"),e);
                else emit(reply,object("event","error","message",reason(e)));
            }
        });
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return r.isForMainFrame()&&!trusted(r.getUrl(),selected);}
            @Override public void onPageStarted(WebView v,String url,android.graphics.Bitmap icon){page=null;if(!trusted(Uri.parse(url),selected)){v.stopLoading();}}
            @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError e){if(r.isForMainFrame())Toast.makeText(MainActivity.this,"连接失败："+e.getDescription(),Toast.LENGTH_LONG).show();}
        });
        web.loadUrl(selected.toString());
    }
    private void emit(JavaScriptReplyProxy reply,JSONObject msg){
        runOnUiThread(()->{if(reply!=null)try{reply.postMessage(msg.toString());}catch(Exception ignored){}});
    }
    private void notifyIncoming(){emit(page,object("event","incoming","importing",importCount>0));}
    private void finish(JavaScriptReplyProxy reply,String id,Object result){emit(reply,object("id",id,"ok",true,"result",result));}
    private void fail(JavaScriptReplyProxy reply,String id,Exception e){
        emit(reply,object("id",id,"ok",false,"error",reason(e),"status",e instanceof HttpError?((HttpError)e).status:0));
    }
    private void request(JSONObject req,JavaScriptReplyProxy reply,Uri server)throws Exception{
        String id=req.getString("id"), op=req.getString("op");
        switch(op){
            case "hello": finish(reply,id,object("version",1,"files",listIncoming(),"importing",importCount>0));return;
            case "list":finish(reply,id,listIncoming());return;
            case "pick":
                Intent picker=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);
                startActivityForResult(picker,PICK);finish(reply,id,true);return;
            case "copy":
                ((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("path",req.getString("text")));finish(reply,id,true);return;
            case "remove":
                deleteTree(incomingDir(req.getString("fileId")));finish(reply,id,true);return;
            case "cancel":
                AtomicBoolean task=running.get(req.getString("task"));if(task!=null)task.set(true);finish(reply,id,true);return;
            case "upload":case "share":case "download":case "open":break;
            default:throw new IllegalArgumentException("未知原生操作");
        }
        AtomicBoolean cancelled=new AtomicBoolean();
        if(running.putIfAbsent(id,cancelled)!=null)throw new IllegalArgumentException("重复请求");
        transfers.execute(()->{
            try{
                URL url=endpoint(server,req.getString("url"),op.equals("upload"));
                if(op.equals("upload")){
                    File f=incomingFile(req.getString("fileId"));
                    upload(url,server,f,cancelled,reply,id);
                    finish(reply,id,true);
                }else{
                    String name=safeName(req.getString("name"));
                    if(op.equals("download")){
                        saveDownload(url,name,cancelled,reply,id);finish(reply,id,true);
                    }else{
                        File f=cacheDownload(url,name,cancelled,reply,id);
                        runOnUiThread(()->{
                            try{
                                check(cancelled);
                                if(!server.equals(base)||reply!=page)throw new IOException("页面已切换");
                                Uri uri=FileProvider.getUriForFile(this,getPackageName()+".files",f);
                                String mime=mime(name);
                                Intent intent=new Intent(op.equals("open")?Intent.ACTION_VIEW:Intent.ACTION_SEND);
                                if(op.equals("open"))intent.setDataAndType(uri,mime);
                                else intent.setType(mime).putExtra(Intent.EXTRA_STREAM,uri);
                                intent.setClipData(ClipData.newRawUri(name,uri));intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                                startActivity(Intent.createChooser(intent,op.equals("open")?"打开文件":"分享文件"));
                                finish(reply,id,true);
                            }catch(Exception e){deleteTree(f.getParentFile());fail(reply,id,e);}
                            finally{running.remove(id);}
                        });
                        return;
                    }
                }
            }catch(Exception e){fail(reply,id,e);}
            running.remove(id);
        });
    }
    private static URL endpoint(Uri base,String relative,boolean upload)throws Exception{
        URL url=new URL(new URL(base.toString()),relative);
        Uri u=Uri.parse(url.toString());
        if(!origin(base).equals(origin(u))||u.getUserInfo()!=null||u.getFragment()!=null)throw new IOException("无效传输地址");
        String prefix=base.getEncodedPath()+"api/";
        String p=u.getEncodedPath();
        if(upload?!p.equals(prefix+"upload"):!(p.equals(prefix+"download")||p.equals(prefix+"archive/download")))throw new IOException("无效传输接口");
        return url;
    }
    private static HttpURLConnection connection(URL url)throws IOException{
        HttpURLConnection c=(HttpURLConnection)url.openConnection();
        c.setInstanceFollowRedirects(false);c.setConnectTimeout(15000);c.setReadTimeout(60000);return c;
    }
    private static class HttpError extends IOException{
        final int status;
        HttpError(int s,String message){super(message);status=s;}
    }
    private static void ensureOk(HttpURLConnection c)throws IOException{
        int code=c.getResponseCode(); if(code>=200&&code<300)return;
        String message="HTTP "+code;
        try(InputStream in=c.getErrorStream()){
            if(in!=null){
                ByteArrayOutputStream b=new ByteArrayOutputStream();byte[] buf=new byte[4096];int n=in.read(buf);
                if(n>0){b.write(buf,0,n);message=new JSONObject(b.toString("UTF-8")).optString("error",message);}
            }
        }catch(Exception ignored){}
        throw new HttpError(code,message);
    }
    private static void check(AtomicBoolean cancelled)throws IOException{if(cancelled.get())throw new IOException("已取消");}
    private void copy(InputStream in,OutputStream out,long total,AtomicBoolean cancelled,JavaScriptReplyProxy reply,String id)throws IOException{
        byte[] buffer=new byte[128*1024];long done=0,last=0;int n;
        while((n=in.read(buffer))!=-1){
            check(cancelled);out.write(buffer,0,n);done+=n;
            long now=android.os.SystemClock.elapsedRealtime();
            if(now-last>=250){emit(reply,object("id",id,"progress",true,"done",done,"total",total));last=now;}
        }
        check(cancelled);out.flush();
        if(total>=0&&done!=total)throw new IOException("文件传输未完成");
        emit(reply,object("id",id,"progress",true,"done",done,"total",total));
    }
    private void upload(URL url,Uri server,File f,AtomicBoolean cancelled,JavaScriptReplyProxy reply,String id)throws IOException{
        HttpURLConnection c=connection(url);
        try{
            c.setRequestMethod("POST");c.setDoOutput(true);c.setFixedLengthStreamingMode(f.length());
            c.setRequestProperty("Origin",origin(server));c.setRequestProperty("X-EFM-Request","1");
            c.setRequestProperty("Content-Type","application/octet-stream");
            try(InputStream in=new FileInputStream(f);OutputStream out=c.getOutputStream()){copy(in,out,f.length(),cancelled,reply,id);}
            ensureOk(c);
        }finally{c.disconnect();}
    }
    private void fetch(URL url,OutputStream out,AtomicBoolean cancelled,JavaScriptReplyProxy reply,String id)throws IOException{
        HttpURLConnection c=connection(url);
        try{ensureOk(c);try(InputStream in=c.getInputStream()){copy(in,out,c.getContentLengthLong(),cancelled,reply,id);}}
        finally{c.disconnect();}
    }
    private File cacheDownload(URL url,String name,AtomicBoolean cancelled,JavaScriptReplyProxy reply,String id)throws IOException{
        File dir=new File(outgoing,UUID.randomUUID().toString());
        if(!dir.mkdir())throw new IOException("无法创建分享缓存");
        File f=new File(dir,name);
        try(OutputStream out=new FileOutputStream(f)){fetch(url,out,cancelled,reply,id);return f;}
        catch(Exception e){deleteTree(dir);throw e;}
    }
    private void saveDownload(URL url,String name,AtomicBoolean cancelled,JavaScriptReplyProxy reply,String id)throws IOException{
        ContentValues v=new ContentValues();v.put(MediaStore.Downloads.DISPLAY_NAME,name);v.put(MediaStore.Downloads.MIME_TYPE,mime(name));
        v.put(MediaStore.Downloads.RELATIVE_PATH,"Download/EverythingFileManager");v.put(MediaStore.Downloads.IS_PENDING,1);
        Uri uri=getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,v);
        if(uri==null)throw new IOException("无法创建下载文件");
        try{
            try(OutputStream out=getContentResolver().openOutputStream(uri)){if(out==null)throw new IOException("无法打开下载文件");fetch(url,out,cancelled,reply,id);}
            v.clear();v.put(MediaStore.Downloads.IS_PENDING,0);getContentResolver().update(uri,v,null,null);
        }catch(Exception e){getContentResolver().delete(uri,null,null);throw e;}
    }
    private static String safeName(String name){
        String n=name.replace('/','_').replace('\\','_').replace('\u0000','_');
        if(n.isEmpty()||n.equals(".")||n.equals(".."))return "file";
        return n;
    }
    private static String mime(String name){
        int i=name.lastIndexOf('.');String m=i<0?null:MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(i+1).toLowerCase(Locale.ROOT));
        return m==null?"application/octet-stream":m;
    }
    private static File[] children(File dir){File[] f=dir.listFiles();return f==null?new File[0]:f;}
    private static void deleteTree(File f){if(f.isDirectory())for(File x:children(f))deleteTree(x);f.delete();}
    private File incomingDir(String id)throws IOException{
        if(!id.matches("[a-f0-9-]{36}"))throw new IOException("无效文件 ID");
        File dir=new File(incoming,id);if(!dir.isDirectory())throw new IOException("待上传文件已不存在");return dir;
    }
    private File incomingFile(String id)throws IOException{
        File[] files=children(incomingDir(id));if(files.length!=1||!files[0].isFile())throw new IOException("待上传文件无效");return files[0];
    }
    private JSONArray listIncoming(){
        JSONArray list=new JSONArray();File[] dirs=children(incoming);Arrays.sort(dirs,Comparator.comparingLong(File::lastModified));
        for(File dir:dirs)try{
            if(!dir.getName().matches("[a-f0-9-]{36}"))continue;
            File f=incomingFile(dir.getName());
            list.put(object("nativeId",dir.getName(),"name",f.getName(),"size",f.length()));
        }catch(IOException ignored){}
        return list;
    }
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);receive(intent);}
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request==PICK&&result==RESULT_OK&&data!=null)stage(uris(data,false));
    }
    private void receive(Intent intent){
        if(intent==null)return;
        if(Intent.ACTION_SEND.equals(intent.getAction())||Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())){
            List<Uri> list=uris(intent,true);
            if(list.isEmpty())Toast.makeText(this,"未收到文件",Toast.LENGTH_SHORT).show();else stage(list);
        }
    }
    @SuppressWarnings("deprecation")
    private List<Uri> uris(Intent intent,boolean shared){
        LinkedHashSet<Uri> uris=new LinkedHashSet<>();
        if(intent.getClipData()!=null)for(int i=0;i<intent.getClipData().getItemCount();i++)uris.add(intent.getClipData().getItemAt(i).getUri());
        if(intent.getData()!=null)uris.add(intent.getData());
        if(shared){
            if(Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())){
                ArrayList<Uri> items=intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);if(items!=null)uris.addAll(items);
            }else{Uri item=intent.getParcelableExtra(Intent.EXTRA_STREAM);if(item!=null)uris.add(item);}
        }
        uris.removeIf(u->u==null||!"content".equals(u.getScheme())||(getPackageName()+".files").equals(u.getAuthority()));
        return new ArrayList<>(uris);
    }
    private String displayName(Uri uri){
        try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){
            if(c!=null&&c.moveToFirst())return safeName(c.getString(0));
        }catch(Exception ignored){}
        return safeName(uri.getLastPathSegment()==null?"file":uri.getLastPathSegment());
    }
    private void stage(List<Uri> list){
        if(list.isEmpty())return;
        importCount++;notifyIncoming();Toast.makeText(this,"正在接收 "+list.size()+" 个文件",Toast.LENGTH_SHORT).show();
        imports.execute(()->{
            int failed=0;
            for(Uri uri:list){
                String id=UUID.randomUUID().toString();
                File temp=new File(incoming,"temp-"+id);
                try{
                    if(!temp.mkdir())throw new IOException("无法创建缓存");
                    File file=new File(temp,displayName(uri));
                    try(InputStream in=getContentResolver().openInputStream(uri);OutputStream out=new FileOutputStream(file)){
                        if(in==null)throw new IOException("无法读取文件");
                        byte[] b=new byte[128*1024];int n;while((n=in.read(b))!=-1)out.write(b,0,n);
                    }
                    if(!temp.renameTo(new File(incoming,id)))throw new IOException("保存失败");
                }catch(Exception e){failed++;deleteTree(temp);}
            }
            final int errors=failed;
            runOnUiThread(()->{importCount--;notifyIncoming();if(errors>0)Toast.makeText(this,errors+" 个文件接收失败",Toast.LENGTH_LONG).show();});
        });
    }
    @Override public void onBackPressed(){handleBack();}
    private void handleBack(){
        if(web==null){super.onBackPressed();return;}
        web.evaluateJavascript("(()=>{const d=[...document.querySelectorAll('dialog[open]')].pop();if(d){if(d.dispatchEvent(new Event('cancel',{cancelable:true}))&&d.open)d.close();return true}const b=document.getElementById('back');if(b&&!b.disabled){b.click();return true}return false})()",r->{if(!"true".equals(r))super.onBackPressed();});
    }
}
