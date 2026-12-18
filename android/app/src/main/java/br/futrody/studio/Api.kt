package br.futrody.studio

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Cliente HTTP do backend. Credenciais de provedores NUNCA ficam no app: só o token de sessão do usuário. */
object Api {
    var base = ""; var token = ""
    fun load(c: Context) { val p = c.getSharedPreferences("s", 0); base = p.getString("base", "") ?: ""; token = p.getString("token", "") ?: "" }
    fun save(c: Context) { c.getSharedPreferences("s", 0).edit().putString("base", base).putString("token", token).apply() }

    class Res(val code: Int, val body: String) {
        val ok get() = code in 200..299
        fun obj(): JSONObject = try { JSONObject(body) } catch (e: Exception) { JSONObject() }
        fun arr(): JSONArray = try { JSONArray(body) } catch (e: Exception) { JSONArray() }
        fun error(): String = obj().let { it.optString("detail").ifEmpty { it.optString("error", "erro $code") } }
    }

    suspend fun call(method: String, path: String, body: JSONObject? = null): Res = withContext(Dispatchers.IO) {
        try {
            val c = URL(base.trimEnd('/') + path).openConnection() as HttpURLConnection
            c.requestMethod = method; c.connectTimeout = 15000; c.readTimeout = 120000
            if (token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) { c.doOutput = true; c.setRequestProperty("Content-Type", "application/json"); c.outputStream.use { it.write(body.toString().toByteArray()) } }
            val code = c.responseCode
            val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.readText() ?: ""
            Res(code, text)
        } catch (e: Exception) { Res(0, JSONObject().put("error", "sem conexão com o servidor: ${e.message}").toString()) }
    }
    fun url(path: String) = base.trimEnd('/') + path
}
