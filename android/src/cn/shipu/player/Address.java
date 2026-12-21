package cn.shipu.player;

import java.net.URI;
import java.net.URLEncoder;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class Address {
    private static final Pattern LAN=Pattern.compile(
        "(?:http://)?((?:10|192\\.168|172\\.(?:1[6-9]|2[0-9]|3[01]))(?:\\.(?:0|[1-9][0-9]{0,2})){2,3})(?::18686)?/?");
    private static final Pattern VIDEO=Pattern.compile(
        "https?://(?:(?:www\\.|m\\.|music\\.)?(?:bilibili\\.com|youtube\\.com)|b23\\.tv|youtu\\.be)/[^\\s，。、【】「」<>]+|\\bBV[A-Za-z0-9]{10}\\b",
        Pattern.CASE_INSENSITIVE);

    static boolean invite(String value) {
        return value!=null && value.matches("sp1\\.[0-9a-f]{64}\\.[A-Za-z0-9_-]{32}");
    }

    static String base(String input) {
        Matcher m=LAN.matcher(input.trim());
        if(!m.matches()) return null;
        String[] parts=m.group(1).split("\\.");
        if(parts.length!=4) return null;
        for(String n:parts) if(Integer.parseInt(n)>255) return null;
        return "http://"+m.group(1)+":18686/";
    }

    static boolean allowed(String base,String target) {
        try {
            URI uri=URI.create(target);
            return "http".equals(uri.getScheme()) && URI.create(base).getRawAuthority().equals(uri.getRawAuthority());
        } catch (IllegalArgumentException ex) { return false; }
    }

    static String share(String text) {
        if(text==null||text.length()>16384) return "";
        Matcher m=VIDEO.matcher(text);
        if(!m.find()||m.group().length()>2048) return "";
        try { return "#share="+URLEncoder.encode(m.group(),"UTF-8"); }
        catch (java.io.UnsupportedEncodingException impossible) { throw new AssertionError(impossible); }
    }

    private Address() {}
}
