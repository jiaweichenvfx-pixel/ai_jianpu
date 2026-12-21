package cn.shipu.player;

public class AddressTest {
    public static void main(String[] args) {
        for (String ip: new String[]{"192.168.1.205", "172.16.2.5", "10.0.2.2"}) {
            String url = "http://"+ip+":18686/";
            assert url.equals(Address.base(ip));
            assert url.equals(Address.base(url));
            assert url.equals(Address.base(ip+":18686"));
            assert Address.allowed(url,url+"api/tracks/demo/playback/audio");
            assert !Address.allowed(url,url.replace(ip,ip+".example.com"));
            assert !Address.allowed(url,url.replace("18686","18687"));
            assert !Address.allowed(url,"http://other@"+ip+":18686/");
        }
        for (String invalid: new String[]{"127.0.0.1","0.0.0.0","8.8.8.8","192.168.1.5:22",
                "10.0.999.1","10.0.01.3","172.32.1.1","10.0.0.1/a","http://10.0.0.1@other","file://test",""})
            assert Address.base(invalid)==null : invalid;
        assert Address.share("【歌】 https://b23.tv/abc").startsWith("#share=");
        assert Address.share("https://site.example") .isEmpty();
        String code="sp1."+"a".repeat(64)+"."+"b".repeat(32);
        assert Address.invite(code);
        assert !Address.invite(code+"!");
        assert !Address.invite("https://example.com/"+code);
        assert !Address.invite(code.replace("sp1.","sp2."));
        assert Address.base(code)==null;
        assert Address.share(code).isEmpty();
        System.out.println("Private LAN address and shared text checks passed.");
    }
}
