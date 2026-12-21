package cn.shipu.player

import java.io.Closeable
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory
import kotlinx.coroutines.*

// Use Android's current network, DNS and trust store for the outer WebSocket.
// iroh authenticates the Mac and encrypts every stream inside that transport.
internal class SystemRelay(private val scope: CoroutineScope) : Closeable {
    private val host = "aps1-1.relay.n0.iroh.link"
    private val listener = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
    private val sockets = ConcurrentHashMap.newKeySet<Socket>()
    val url = "http://127.0.0.1:${listener.localPort}/"

    init {
        scope.launch {
            while (isActive) {
                val local = try { listener.accept() } catch (_: Exception) { break }
                if (sockets.size > 12 || listener.isClosed) { local.close(); continue }
                sockets.add(local)
                launch {
                    val tcp = Socket()
                    sockets.add(tcp)
                    try {
                        forward(local, tcp)
                    } catch (_: Exception) {
                        // iroh handles backoff and retry on a network change.
                    } finally {
                        closeSocket(tcp)
                        closeSocket(local)
                    }
                }
            }
        }
    }

    private suspend fun forward(local: Socket, tcp: Socket) = coroutineScope {
        local.tcpNoDelay = true
        tcp.tcpNoDelay = true
        local.soTimeout = 10000
        val input = local.getInputStream().buffered()
        val header = StringBuilder()
        while (!header.endsWith("\r\n\r\n")) {
            val next = input.read()
            if (next < 0 || header.length >= 8192) return@coroutineScope
            header.append(next.toChar())
        }
        when (header.toString().substringBefore("\r\n")) {
            "GET /ping HTTP/1.1" -> Unit
            "GET /relay HTTP/1.1" -> if (!header.contains("upgrade: websocket", true)) return@coroutineScope
            else -> return@coroutineScope
        }
        tcp.connect(InetSocketAddress(host, 443), 10000)
        tcp.soTimeout = 12000
        val ssl = (SSLSocketFactory.getDefault() as SSLSocketFactory)
            .createSocket(tcp, host, 443, true) as SSLSocket
        ssl.sslParameters = ssl.sslParameters.apply { endpointIdentificationAlgorithm = "HTTPS" }
        ssl.startHandshake()
        val request = header.replace(Regex("(?im)^host: [^\\r\\n]+"), "Host: $host")
        ssl.outputStream.write(request.toByteArray(Charsets.ISO_8859_1))
        ssl.soTimeout = 0
        local.soTimeout = 0
        launch {
            try { input.copyTo(ssl.outputStream, 65536) }
            finally { closeSocket(tcp) }
        }
        try { ssl.inputStream.copyTo(local.getOutputStream(), 65536) }
        finally { closeSocket(local) }
    }

    private fun closeSocket(socket: Socket) {
        runCatching { socket.close() }
        sockets.remove(socket)
    }

    override fun close() {
        listener.close()
        sockets.forEach { closeSocket(it) }
    }
}
