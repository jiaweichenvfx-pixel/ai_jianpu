package cn.shipu.player

import android.content.Context
import android.net.Uri
import android.util.AtomicFile
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import computer.iroh.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.io.Closeable
import java.io.File
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.security.SecureRandom
import java.util.function.Consumer

/** APK-bundled player. No remote HTML, filesystem URL or injected JS interface. */
class RemoteClient(private val app: Context, private val offline: Boolean) : Closeable {
    companion object {
        const val ORIGIN = "https://appassets.androidplatform.net/"
        private val track = Regex("/api/tracks/(demo|[0-9a-f]{32})(?:/(audio|vocals))?")
        private val target = Regex("[0-9a-f]{64}")
        private val alpn = "shipu/1".toByteArray()
        private var initialized = false
        @Synchronized private fun initialize(app: Context) {
            if (!initialized) {
                IrohAndroid.installAndroidContext(app.applicationContext)
                initialized = true
            }
        }
        @JvmStatic fun paired(app: Context) = app.getSharedPreferences("shipu", 0).contains("macId")
        @JvmStatic fun cached(app: Context) = File(app.filesDir,"scores").listFiles()?.any { File(it,"info.json").isFile } == true
        private fun write(file: File, data: ByteArray) {
            val store = AtomicFile(file)
            val writer = store.startWrite()
            try { writer.write(data); store.finishWrite(writer) }
            catch (e: Exception) { store.failWrite(writer); throw e }
        }
    }

    private val prefs = app.getSharedPreferences("shipu", 0)
    private val scores = File(app.filesDir, "scores")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val mutex = Mutex()
    private val sync = Mutex()
    @Volatile private var conn: Connection? = null
    @Volatile private var endpoint: Endpoint? = null
    @Volatile private var relay: SystemRelay? = null
    @Volatile var picked: Uri? = null
    private lateinit var mac: String
    @Volatile private var transfer = "{}"

    private fun progress(name: String, done: Long, total: Long) {
        transfer = JSONObject().put("channel",name).put("done",done).put("total",total).toString()
    }

    // The random device key never enters WebView. Keep it across failed attempts
    // in case the Mac persisted a pairing before the reply was lost.
    private fun identity(): ByteArray {
        val file = File(app.noBackupFilesDir, "identity")
        if (!file.exists()) write(file, ByteArray(32).also { SecureRandom().nextBytes(it) })
        return AtomicFile(file).readFully().also { require(it.size == 32) }
    }

    fun start(invite: String, ready: Consumer<String>) {
        scope.launch {
            val error = try {
                withTimeout(26000L) {
                    initialize(app)
                    val parts = invite.split('.')
                    mac = if (invite.isEmpty()) prefs.getString("macId", "")!! else parts[1]
                    require(target.matches(mac))
                    val adapter = SystemRelay(scope)
                    relay = adapter
                    val opts = EndpointOptions(preset=presetMinimal(), secretKey=identity(),
                        alpns=listOf(alpn), relayMode=RelayMode.customFromUrls(listOf(adapter.url)))
                    endpoint = Endpoint.bind(opts)
                    val reply = rpc("/pair", token=parts.getOrNull(2))
                    check(reply.getJSONObject("data").getBoolean("paired"))
                    prefs.edit().putString("macId", mac).commit()
                }
                ""
            } catch (e: Rejected) { e.message!! }
            catch (_: LinkageError) { "这台设备无法加载连接组件，请使用同一 Wi-Fi 连接。" }
            catch (_: Exception) { "未能连接 Mac。请检查两端网络和电脑的远程开关，或打开离线曲谱。" }
            if (isActive) ready.accept(error)
        }
    }

    private suspend fun connection(): Connection = mutex.withLock {
        conn?.takeIf { it.closeReason() == null } ?: withTimeout(18000L) {
            val address = EndpointAddr(EndpointId.fromString(mac), relay!!.url, emptyList())
            endpoint!!.connect(address, alpn).also { conn = it }
        }
    }

    private class Rejected(val status: Int, message: String) : Exception(message)

    private suspend fun rpc(path: String, body: JSONObject? = null, token: String? = null,
                            file: File? = null): JSONObject {
        val message = JSONObject().put("path", path).put("invite", token).put("body", body)
        val bytes = message.toString().toByteArray()
        require(bytes.size <= 16384)
        val upload = if (path == "/api/import") {
            if (body!!.getLong("size") !in 1..120L*1024*1024)
                throw Rejected(413, "远程导入仅支持 120 MB 以内的音视频。")
            picked ?: throw Rejected(422, "请重新选择音视频文件。")
        } else null
        val existing = conn
        // Only an idempotent read on a stale connection may be replayed.
        suspend fun request(): JSONObject {
            val stream = connection().openBi()
            val send = stream.send()
            val recv = stream.recv()
            try {
                send.writeAll(ByteBuffer.allocate(4+bytes.size).putInt(bytes.size).put(bytes).array())
                if (upload != null) {
                    var remaining = body!!.getLong("size")
                    val total = remaining
                    progress("upload",0,total)
                    app.contentResolver.openInputStream(upload)!!.use { source ->
                        val chunk = ByteArray(128*1024)
                        while (remaining > 0) {
                            val n = source.read(chunk, 0, minOf(remaining, chunk.size.toLong()).toInt())
                            if (n <= 0) throw Rejected(422, "文件读取不完整，请重新选择。")
                            send.writeAll(if (n == chunk.size) chunk else chunk.copyOf(n))
                            remaining -= n
                            progress("upload",total-remaining,total)
                        }
                    }
                    picked = null
                }
                send.finish()
                val size = ByteBuffer.wrap(recv.readExact(4u)).int
                require(size in 1..16*1024*1024)
                val reply = JSONObject(recv.readExact(size.toUInt()).decodeToString())
                val code = reply.getInt("status")
                if (code != 200) throw Rejected(code,reply.optJSONObject("data")?.optString("detail") ?: "Mac 无法处理该请求。")
                if (file != null) {
                    var left = reply.getLong("size")
                    require(left in 1..64L*1024*1024)
                    val total = left
                    val channel = path.substringAfterLast('/')
                    progress(channel,0,total)
                    val temporary = File.createTempFile("download", ".part", file.parentFile)
                    try {
                        temporary.outputStream().use { dest ->
                            while (left > 0) {
                                val part = recv.readExact(minOf(128L*1024,left).toUInt())
                                dest.write(part)
                                left -= part.size
                                progress(channel,total-left,total)
                            }
                        }
                        check(temporary.renameTo(file))
                    } finally { temporary.delete() }
                }
                return reply
            } finally {
                if (upload != null || file != null) transfer = "{}"
                send.close(); recv.close(); stream.close()
            }
        }
        try { return request() }
        catch (e: Rejected) { throw e }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) {
            mutex.withLock { if (conn === existing) conn = null }
            if (body != null || existing == null) throw e
            return request()
        }
    }

    private fun response(mime: String, data: String, status: Int = 200): WebResourceResponse =
        WebResourceResponse(mime,"UTF-8",status,if(status == 200) "OK" else "Error",
            mapOf("Cache-Control" to "no-store", "X-Content-Type-Options" to "nosniff",
                "Content-Security-Policy" to "default-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'none'"),
            data.byteInputStream())

    private fun asset(path: String): WebResourceResponse {
        val name = if (path == "/") "index.html" else path.removePrefix("/")
        val type = when {
            name == "index.html" -> "text/html"
            name == "style.css" -> "text/css"
            name.matches(Regex("[a-z]+\\.mjs")) -> "text/javascript"
            name in listOf("icons.svg","logo.svg") -> "image/svg+xml"
            else -> throw Rejected(404, "资源不存在")
        }
        val source = app.assets.open(name).bufferedReader().use { it.readText() }
        val flags = "data-phone data-android data-remote" + if (offline) " data-offline" else ""
        return response(type, if (name == "index.html") source.replace("<html ", "<html $flags ") else source)
    }

    private fun saved(): JSONArray {
        val items = scores.listFiles().orEmpty().mapNotNull {
            runCatching { JSONObject(File(it,"info.json").readText()) }.getOrNull()
        }.sortedByDescending { it.optLong("created") }
        val list = JSONArray()
        for (info in items) {
            val entry = JSONObject()
            for (key in listOf("id","title","duration","key","bpm","created"))
                entry.put(key, info.opt(key))
            list.put(entry)
        }
        return list
    }

    private suspend fun api(path: String, method: String, body: JSONObject?): WebResourceResponse {
        val match = track.matchEntire(path)
        val json = "application/json"
        if (match != null) {
            val (id, channel) = match.destructured
            val folder = File(scores,id)
            val info = File(folder,"info.json")
            if (method == "DELETE" && offline && channel.isEmpty()) {
                check(folder.deleteRecursively())
                return response(json,"{}")
            }
            if (method != "GET") throw Rejected(403,"无法修改电脑上的曲谱。")
            if (channel.isNotEmpty()) return WebResourceResponse("audio/mpeg",null,FileInputStream(File(folder,"$channel.mp3")))
            return sync.withLock {
                if (offline) {
                    if (!info.isFile) throw Rejected(404,"这首曲子还没有保存在手机上。")
                    return@withLock response(json, info.readText())
                }
                val score = rpc(path).getJSONObject("data")
                require(score.getString("id") == id)
                folder.mkdirs()
                // Audio for a track ID is immutable. Re-fetch the score for Mac edits.
                for (name in listOf("audio","vocals")) {
                    if (name == "vocals" && !score.optBoolean("hasVocals")) continue
                    val media = File(folder, "$name.mp3")
                    if (!media.isFile) rpc("$path/$name", file=media)
                }
                if (id == "demo" && !score.has("created")) score.put("created",System.currentTimeMillis())
                val value = score.toString()
                write(info, value.toByteArray())
                response(json, value)
            }
        }
        if (offline) return when (path) {
            "/api/tracks" -> response(json, saved().toString())
            "/api/health" -> response(json,"{}")
            else -> throw Rejected(503,"请先连接 Mac。")
        }
        if (method !in listOf("GET","POST") || (method == "POST") != (body != null))
            throw Rejected(400, "请重新提交。")
        val data = rpc(path,body).get("data")
        return response(json, data.toString())
    }

    fun handle(request: WebResourceRequest): WebResourceResponse {
        try {
            val url = request.url.toString()
            if (!url.startsWith(ORIGIN)) throw Rejected(403,"仅允许拾谱资源。")
            val path = url.substring(ORIGIN.length-1).substringBefore('#')
            if (!path.startsWith("/api/")) return asset(path.substringBefore('?'))
            if (path == "/api/transfer" && request.method == "GET") return response("application/json",transfer)
            val header = request.requestHeaders.entries.find { it.key.equals("X-Shipu-Body",true) }?.value
            val body = header?.let { JSONObject(Uri.decode(it)) }
            // WebView invokes this callback on its resource thread, never the UI thread.
            return runBlocking {
                scope.async { withTimeout(if (path.startsWith("/api/tracks/") || path == "/api/import") 900000L else 45000L) {
                    api(path,request.method,body)
                } }.await()
            }
        } catch (e: Rejected) {
            return response("application/json",JSONObject().put("detail",e.message).toString(),e.status)
        } catch (_: Exception) {
            val message = if (offline) "离线曲谱不完整，请重新连接 Mac 同步。" else "连接中断，请重试。也可以按返回键，打开离线曲谱。"
            return response("application/json",JSONObject().put("detail",message).toString(),503)
        }
    }

    override fun close() {
        scope.cancel()
        relay?.close()
        CoroutineScope(Dispatchers.IO).launch {
            runCatching { conn?.close(0,byteArrayOf()) }
            runCatching { endpoint?.shutdown() }
        }
    }
}
