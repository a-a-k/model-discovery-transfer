package studyprobe;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.Map;
import java.util.Timer;
import java.util.TimerTask;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.springframework.http.client.ClientHttpResponse;
import org.springframework.web.client.RestTemplate;

/** Study instrumentation installed identically on both arms. No request data exported. */
public final class BookingProbe {
    private static final Map<Thread,String> active = new ConcurrentHashMap<>();
    private static final Pattern ACCOUNT = Pattern.compile("\"accountId\"\\s*:\\s*\"([^\"]+)\"");
    private static String key(String id) {
        try {
            byte[] digest=MessageDigest.getInstance("SHA-256").digest(id.getBytes(StandardCharsets.UTF_8));
            return Base64.getUrlEncoder().withoutPadding().encodeToString(digest).substring(0,16);
        } catch(Exception e) { throw new IllegalStateException(e); }
    }
    private static String classify(Thread thread) {
        boolean read=false;
        for (StackTraceElement e:thread.getStackTrace()) {
            String f=e.getClassName()+"."+e.getMethodName();
            if (f.contains("getPoolEntryBlocking") || f.contains("leaseConnection")) return "lease";
            if (f.contains("socketConnect") || f.contains("connect0") ||
                f.equals("java.net.Socket.connect") || f.contains("PlainSocketImpl.doConnect")) return "connect";
            if (f.contains("socketRead") || f.contains("SocketInputStream.read")) read=true;
        }
        return read ? "read" : "other";
    }
    // Installed after Spring Cloud has initialized the load-balancer interceptors.
    public static void observeTarget(RestTemplate client, int timeout) {
        System.out.println("BOOK_LIMIT "+timeout);
        client.getInterceptors().add((request,body,execution)->{
            String tag=active.get(Thread.currentThread());
            if (tag!=null && !tag.endsWith(" verify")) {
                System.out.println("BOOK_LIMIT "+timeout);
                String host=request.getURI().getHost();
                System.out.println("BOOK_EVENT "+System.currentTimeMillis()+" "+tag+
                    " target_"+(host==null ? "unknown" : key(host)));
            }
            return execution.execute(request,body);
        });
    }
    public static RestTemplate attach(RestTemplate client) {
        String factory=client.getRequestFactory().getClass().getSimpleName();
        System.out.println("BOOK_FACTORY "+factory);
        Timer timer=new Timer("study-booking-observer",true);
        timer.schedule(new TimerTask() {
            public void run() {
                for(Map.Entry<Thread,String> e:active.entrySet()) {
                    String label=e.getValue();
                    String state=classify(e.getKey());
                    if (label.equals(active.get(e.getKey())))
                        System.out.println("BOOK_EVENT "+System.currentTimeMillis()+" "+label+" "+state);
                }
            }
        },1000L,1000L);
        client.getInterceptors().add((request,body,execution)->{
            String path=request.getURI().getPath();
            String stage,id;
            if (path.contains("/securityservice/securityConfigs/")) {
                stage="verify";
                id=path.substring(path.lastIndexOf('/')+1);
            } else if (path.contains("/orderservice/order/security/")) {
                stage="lookup";
                id=path.substring(path.lastIndexOf('/')+1);
            } else if (path.endsWith("/orderservice/order")) {
                Matcher m=ACCOUNT.matcher(new String(body,StandardCharsets.UTF_8));
                if (!m.find()) return execution.execute(request,body);
                stage="create";
                id=m.group(1);
            } else return execution.execute(request,body);
            System.out.println("BOOK_FACTORY "+factory);
            Thread t=Thread.currentThread();
            String tag=key(id)+" "+stage;
            active.put(t,tag);
            System.out.println("BOOK_EVENT "+System.currentTimeMillis()+" "+tag+" begin");
            try {
                ClientHttpResponse result=execution.execute(request,body);
                System.out.println("BOOK_EVENT "+System.currentTimeMillis()+" "+tag+" response");
                return result;
            } catch(IOException | RuntimeException e) {
                Throwable root=e;
                for (int i=0; i<8 && root.getCause()!=null; i++) root=root.getCause();
                System.out.println("BOOK_EVENT "+System.currentTimeMillis()+" "+tag+" error_"+root.getClass().getSimpleName());
                throw e;
            } finally { active.remove(t); }
        });
        return client;
    }
}
