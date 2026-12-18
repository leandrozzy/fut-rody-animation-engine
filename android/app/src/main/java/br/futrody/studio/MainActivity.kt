package br.futrody.studio

import android.content.Intent
import android.media.MediaPlayer
import android.webkit.WebView
import android.widget.MediaController
import android.widget.VideoView
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState); Api.load(this)
        setContent { MaterialTheme { Surface(Modifier.fillMaxSize()) { Root() } } }
    }
}

fun JSONArray.list(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

@Composable
fun Root() {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var logged by remember { mutableStateOf(Api.token.isNotEmpty()) }
    if (!logged) Login { Api.save(ctx); logged = true } else Main { Api.token = ""; Api.save(ctx); logged = false }
}

@Composable
fun Login(onOk: () -> Unit) {
    val scope = rememberCoroutineScope(); var base by remember { mutableStateOf(Api.base.ifEmpty { "http://" }) }
    var name by remember { mutableStateOf("") }; var pw by remember { mutableStateOf("") }; var msg by remember { mutableStateOf("") }
    Column(Modifier.padding(24.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text("FUT RODY AI STUDIO", style = MaterialTheme.typography.headlineMedium)
        Text("Informe o endereço do servidor de produção (backend) e entre.")
        OutlinedTextField(base, { base = it }, label = { Text("Servidor (URL)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(name, { name = it }, label = { Text("Usuário") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(pw, { pw = it }, label = { Text("Senha (mín. 8)") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((label, ep) in listOf("Entrar" to "login", "Criar conta" to "register")) Button({
                Api.base = base; scope.launch {
                    val r = Api.call("POST", "/api/auth/$ep", JSONObject().put("name", name).put("password", pw))
                    if (r.ok) { Api.token = r.obj().getString("token"); onOk() } else msg = r.error()
                }
            }) { Text(label) }
        }
        if (msg.isNotEmpty()) Text(msg, color = MaterialTheme.colorScheme.error)
    }
}

@Composable
fun Main(logout: () -> Unit) {
    var tab by remember { mutableIntStateOf(0) }; var watch by remember { mutableStateOf<JSONObject?>(null) }
    val tabs = listOf("Início" to Icons.Default.Home, "Personagens" to Icons.Default.Person, "Criar" to Icons.Default.Add, "Biblioteca" to Icons.Default.PlayArrow, "Estúdio" to Icons.Default.Star, "Config." to Icons.Default.Settings)
    Scaffold(bottomBar = { NavigationBar { tabs.forEachIndexed { i, t -> NavigationBarItem(tab == i && watch == null, { tab = i; watch = null }, { Icon(t.second, null) }, label = { Text(t.first, maxLines = 1) }) } } }) { pad ->
        Box(Modifier.padding(pad).padding(12.dp)) {
            if (watch != null) Player(watch!!) { watch = null }
            else when (tab) { 0 -> Home(); 1 -> Characters(); 2 -> Create { watch = it }; 3 -> Library { watch = it }; 4 -> Studio(); else -> Settings(logout) }
        }
    }
}

@Composable
fun Home() {
    var eps by remember { mutableStateOf(listOf<JSONObject>()) }; var health by remember { mutableStateOf("verificando…") }
    LaunchedEffect(Unit) { while (true) { health = Api.call("GET", "/api/health").let { if (it.ok) "servidor ok (executor: ${it.obj().optString("executor")})" else it.error() }
        eps = Api.call("GET", "/api/episodes").arr().list(); delay(3000) } }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Fut Rody Studio", style = MaterialTheme.typography.headlineSmall); Text(health)
        Text("Produções", style = MaterialTheme.typography.titleMedium)
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) { items(eps) { e ->
            Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(10.dp)) {
                Text("T${e.optInt("season")}E${e.optInt("number")} — ${e.optJSONObject("plot")?.optString("title") ?: e.optString("idea").take(40)}")
                Text("Estado: ${e.optString("status")}")
            } } } }
    }
}

@Composable
fun Characters() {
    val scope = rememberCoroutineScope(); var list by remember { mutableStateOf(listOf<JSONObject>()) }; var sel by remember { mutableStateOf<JSONObject?>(null) }
    suspend fun reload() { list = Api.call("GET", "/api/characters").arr().list(); sel = sel?.let { s -> list.firstOrNull { it.getString("id") == s.getString("id") } } }
    LaunchedEffect(Unit) { reload() }
    if (sel == null) LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) { items(list) { c ->
        Card(onClick = { sel = c }, modifier = Modifier.fillMaxWidth()) { Column(Modifier.padding(12.dp)) {
            Text(c.getString("name"), style = MaterialTheme.typography.titleMedium)
            Text("Perna: ${c.optString("dominant_leg")} • Altura: ${c.opt("height_m").takeIf { it != JSONObject.NULL } ?: "—"} • Voz: ${c.opt("voice_id").takeIf { it != JSONObject.NULL } ?: "—"}")
        } } } }
    else CharacterEditor(sel!!, { scope.launch { reload() } }, { sel = null })
}

@Composable
fun CharacterEditor(c: JSONObject, changed: () -> Unit, back: () -> Unit) {
    val scope = rememberCoroutineScope(); val ctx = androidx.compose.ui.platform.LocalContext.current; val id = c.getString("id")
    var h by remember { mutableStateOf(c.opt("height_m").takeIf { it != JSONObject.NULL }?.toString() ?: "") }
    var age by remember { mutableStateOf(c.opt("age").takeIf { it != JSONObject.NULL }?.toString() ?: "") }
    var pers by remember { mutableStateOf(c.opt("personality").takeIf { it != JSONObject.NULL }?.toString() ?: "") }
    var msg by remember { mutableStateOf("") }; var voices by remember { mutableStateOf(listOf<JSONObject>()) }; var viewer by remember { mutableStateOf(false) }
    var mp by remember { mutableStateOf<MediaPlayer?>(null) }; var modelUrl by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { voices = Api.call("GET", "/api/voices").arr().list(); modelUrl = Api.url(Api.call("GET", "/api/characters/$id/model").obj().optString("url")) }
    DisposableEffect(Unit) { onDispose { mp?.release() } }
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(back) { Text("← Voltar") }
        Text(c.getString("name"), style = MaterialTheme.typography.headlineSmall)
        Button({ viewer = !viewer }) { Text(if (viewer) "Ocultar 3D" else "Ver modelo 3D") }
        if (viewer && modelUrl.isNotEmpty()) AndroidView({ x -> WebView(x).apply { settings.javaScriptEnabled = true
            loadDataWithBaseURL("https://localhost", "<html><body style='margin:0'><script type='module' src='https://ajax.googleapis.com/ajax/libs/model-viewer/3.5.0/model-viewer.min.js'></script><model-viewer src='$modelUrl' camera-controls auto-rotate style='width:100%;height:320px'></model-viewer></body></html>", "text/html", "utf-8", null) } }, Modifier.fillMaxWidth().height(320.dp))
        OutlinedTextField(h, { h = it }, label = { Text("Altura (m)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(age, { age = it }, label = { Text("Idade") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(pers, { pers = it }, label = { Text("Personalidade") }, modifier = Modifier.fillMaxWidth())
        Text("Lateralidade (perna dominante)")
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            for ((k, l) in listOf("right" to "Destro", "left" to "Canhoto", "ambidextrous" to "Ambidestro"))
                FilterChip(c.optString("dominant_leg") == k, { scope.launch { val r = Api.call("PUT", "/api/characters/$id", JSONObject().put("dominant_leg", k)); msg = if (r.ok) "" else r.error(); changed() } }, { Text(l) })
        }
        Button({ scope.launch { val b = JSONObject(); h.toDoubleOrNull()?.let { b.put("height_m", it) }; age.toIntOrNull()?.let { b.put("age", it) }; b.put("personality", pers)
            val r = Api.call("PUT", "/api/characters/$id", b); msg = if (r.ok) "Salvo" else r.error(); changed() } }) { Text("Salvar dados") }
        if (msg.isNotEmpty()) Text(msg)
        Text("Voz permanente: ${c.opt("voice_id").takeIf { it != JSONObject.NULL } ?: "não definida"}", style = MaterialTheme.typography.titleMedium)
        Text("Vozes 'provisória' são protótipos (qualidade não profissional). Vozes neurais aparecem após configurar o provedor em Config.")
        for (v in voices) Card(Modifier.fillMaxWidth()) { Row(Modifier.padding(8.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) { Text(v.optString("label")); Text(v.optString("tier"), style = MaterialTheme.typography.bodySmall) }
            IconButton({ scope.launch {
                val r = Api.call("GET", "/api/voices/${Uri.encode(v.getString("id"))}/sample")
                if (!r.ok) msg = r.error() else { mp?.release(); mp = MediaPlayer().apply { setDataSource(Api.url(r.obj().getString("url"))); setOnPreparedListener { it.start() }; prepareAsync() } } } }) { Icon(Icons.Default.PlayArrow, "ouvir") }
            Button({ scope.launch { Api.call("PUT", "/api/characters/$id/voice", JSONObject().put("voice_id", v.getString("id"))); changed() } }) { Text("Usar") }
        } }
    }
}

@Composable
fun Create(watch: (JSONObject) -> Unit) {
    val scope = rememberCoroutineScope(); var chars by remember { mutableStateOf(listOf<JSONObject>()) }
    var idea by remember { mutableStateOf("") }; var min by remember { mutableStateOf("0") }; var sec by remember { mutableStateOf("30") }; var extras by remember { mutableStateOf("0") }
    val picked = remember { mutableStateListOf<String>() }; var scen by remember { mutableStateOf(listOf<JSONObject>()) }; var scenSel by remember { mutableStateOf<JSONObject?>(null) }
    var ep by remember { mutableStateOf<JSONObject?>(null) }; var msg by remember { mutableStateOf("") }; var fb by remember { mutableStateOf("") }; var busy by remember { mutableStateOf(false) }
    var prog by remember { mutableStateOf<JSONObject?>(null) }
    LaunchedEffect(Unit) { chars = Api.call("GET", "/api/characters").arr().list() }
    LaunchedEffect(ep?.optInt("id"), ep?.optString("status")) { // acompanha produção
        val e = ep ?: return@LaunchedEffect
        while (ep?.optString("status") in listOf("queued", "producing")) { delay(2000); prog = Api.call("GET", "/api/episodes/${e.getInt("id")}/progress").obj(); ep = Api.call("GET", "/api/episodes/${e.getInt("id")}").obj() }
    }
    suspend fun act(path: String, body: JSONObject = JSONObject()) { busy = true; val r = Api.call("POST", "/api/episodes/${ep!!.getInt("id")}/$path", body); busy = false; if (r.ok) { ep = r.obj(); msg = "" } else msg = r.error() }
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (ep == null) {
            Text("Novo episódio", style = MaterialTheme.typography.headlineSmall)
            OutlinedTextField(idea, { idea = it }, label = { Text("Ideia da história") }, modifier = Modifier.fillMaxWidth(), minLines = 3)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OutlinedTextField(min, { min = it }, label = { Text("Minutos") }, modifier = Modifier.weight(1f)); OutlinedTextField(sec, { sec = it }, label = { Text("Segundos") }, modifier = Modifier.weight(1f)) }
            Text("Personagens oficiais (1 a 7)")
            @OptIn(ExperimentalLayoutApi::class) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { for (c in chars) { val id = c.getString("id")
                FilterChip(id in picked, { if (id in picked) picked.remove(id) else picked.add(id) }, { Text(c.getString("name")) }) } }
            OutlinedTextField(extras, { extras = it }, label = { Text("Personagens extras (a IA cria/recomenda)") }, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({ scope.launch { scen = Api.call("GET", "/api/scenarios/recommend?idea=${Uri.encode(idea)}").arr().list() } }) { Text("Recomendar cenários") }
                OutlinedButton({ scope.launch { scen = Api.call("GET", "/api/scenarios/recommend?idea=${Uri.encode(idea)}&exclude=${scen.joinToString(",") { it.getString("id") }}").arr().list() } }, enabled = scen.isNotEmpty()) { Text("Outras opções") }
            }
            for (s in scen) Row { RadioButton(scenSel?.getString("id") == s.getString("id"), { scenSel = s }); Text(s.getString("name"), Modifier.padding(top = 12.dp)) }
            Button({ scope.launch { val r = Api.call("POST", "/api/episodes", JSONObject().put("idea", idea).put("minutes", min.toIntOrNull() ?: 0).put("seconds", sec.toIntOrNull() ?: 0)
                .put("characters", JSONArray(picked.toList())).put("extras", extras.toIntOrNull() ?: 0).put("scenario", scenSel ?: JSONObject.NULL)); if (r.ok) ep = r.obj() else msg = r.error() } }) { Text("Criar episódio") }
        } else {
            val e = ep!!; val st = e.optString("status")
            Text("Episódio ${e.getInt("id")} — estado: $st", style = MaterialTheme.typography.titleMedium)
            e.optJSONObject("plot")?.let { p ->
                Text(p.optString("title"), style = MaterialTheme.typography.headlineSmall); Text(p.optString("logline"))
                p.optJSONArray("scenes")?.list()?.forEach { s -> Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(8.dp)) {
                    Text("Cena ${s.optInt("idx") + 1} • ${s.optInt("duration_s")}s • ${s.optString("location")}"); Text(s.optString("summary"))
                    s.optJSONArray("dialogue")?.list()?.forEach { d -> Text("${d.optString("actor")}: ${d.optString("text")}  (${d.optString("emotion")})") } } } }
            }
            if (st in listOf("draft", "plot_review")) {
                OutlinedTextField(fb, { fb = it }, label = { Text("Ajustes desejados no enredo (opcional)") }, modifier = Modifier.fillMaxWidth())
                Button({ scope.launch { act("plot", JSONObject().put("feedback", fb.ifBlank { JSONObject.NULL })) } }, enabled = !busy) { Text(if (e.isNull("plot")) "Gerar enredo com IA" else "Regenerar / melhorar enredo") }
                if (!e.isNull("plot")) Button({ scope.launch { act("approve") } }) { Text("Aprovar enredo") }
            }
            if (st in listOf("approved", "failed", "cancelled", "blocked")) Button({ scope.launch { act("produce") } }, enabled = !busy) { Text("Produzir vídeo") }
            if (st in listOf("queued", "producing")) { LinearProgressIndicator(progress = { ((prog?.optDouble("percent") ?: 0.0) / 100).toFloat() }, modifier = Modifier.fillMaxWidth()); Text("${prog?.optDouble("percent") ?: 0.0}%")
                OutlinedButton({ scope.launch { act("cancel") } }) { Text("Cancelar") } }
            if (st == "done") Button({ watch(e) }) { Text("Assistir") }
            if (st == "blocked") Text("Produção bloqueada: ${prog?.optJSONObject("job")?.optString("log") ?: "veja Diagnóstico"}")
            OutlinedButton({ ep = null; prog = null }) { Text("Novo episódio") }
        }
        if (busy) CircularProgressIndicator(); if (msg.isNotEmpty()) Text(msg, color = MaterialTheme.colorScheme.error)
    }
}

@Composable
fun Library(open: (JSONObject) -> Unit) {
    var eps by remember { mutableStateOf(listOf<JSONObject>()) }
    LaunchedEffect(Unit) { eps = Api.call("GET", "/api/episodes").arr().list() }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) { items(eps) { e ->
        Card(onClick = { if (e.optString("status") == "done") open(e) }, modifier = Modifier.fillMaxWidth()) { Column(Modifier.padding(12.dp)) {
            Text("T${e.optInt("season")}E${e.optInt("number")} — ${e.optJSONObject("plot")?.optString("title") ?: e.optString("idea").take(40)}"); Text("${e.optInt("duration_s")}s • ${e.optString("status")}") } } } }
}

@Composable
fun Player(e: JSONObject, back: () -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current; val scope = rememberCoroutineScope(); var fix by remember { mutableStateOf("") }; var msg by remember { mutableStateOf("") }
    val url = Api.url(e.getString("video_url"))
    Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.verticalScroll(rememberScrollState())) {
        TextButton(back) { Text("← Voltar") }
        AndroidView({ x -> VideoView(x).apply { setMediaController(MediaController(x).also { it.setAnchorView(this) }); setVideoURI(Uri.parse(url)); start() } }, Modifier.fillMaxWidth().height(480.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button({ scope.launch { val f = withContext(Dispatchers.IO) { File(ctx.cacheDir, "ep${e.getInt("id")}.mp4").also { f -> java.net.URL(url).openStream().use { i -> f.outputStream().use { o -> i.copyTo(o) } } } }
                val uri = FileProvider.getUriForFile(ctx, "br.futrody.studio.files", f); ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "Compartilhar")) } }) { Text("Compartilhar") }
            OutlinedButton({ ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }) { Text("Baixar/abrir") }
        }
        OutlinedTextField(fix, { fix = it }, label = { Text("Corrigir por texto (ex.: 'na cena 2, deixe o Rody mais animado')") }, modifier = Modifier.fillMaxWidth())
        Button({ scope.launch { val r = Api.call("POST", "/api/episodes/${e.getInt("id")}/corrections", JSONObject().put("text", fix)); msg = if (r.ok) "Reprocessando só as cenas afetadas — acompanhe em Início." else r.error() } }) { Text("Aplicar correção") }
        if (msg.isNotEmpty()) Text(msg)
    }
}

@Composable
fun Settings(logout: () -> Unit) {
    val scope = rememberCoroutineScope(); var prov by remember { mutableStateOf("anthropic") }; var model by remember { mutableStateOf("") }; var key by remember { mutableStateOf("") }; var baseUrl by remember { mutableStateOf("") }
    var el by remember { mutableStateOf("") }; var msg by remember { mutableStateOf("") }; var cur by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { cur = Api.call("GET", "/api/settings/providers").body }
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Provedores (as chaves são enviadas ao servidor e nunca ficam no app)", style = MaterialTheme.typography.titleMedium)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) { for (p in listOf("anthropic", "openai_compatible")) FilterChip(prov == p, { prov = p }, { Text(p) }) }
        OutlinedTextField(model, { model = it }, label = { Text("Modelo de IA (roteiro)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(baseUrl, { baseUrl = it }, label = { Text("Base URL (só openai_compatible)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(key, { key = it }, label = { Text("Chave da IA de roteiro") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(el, { el = it }, label = { Text("Chave ElevenLabs (vozes neurais)") }, modifier = Modifier.fillMaxWidth())
        Button({ scope.launch { val b = JSONObject().put("llm", JSONObject().put("provider", prov).put("model", model).put("api_key", key).put("base_url", baseUrl))
            if (el.isNotBlank()) b.put("voice", JSONObject().put("elevenlabs_key", el)); val r = Api.call("PUT", "/api/settings/providers", b); msg = if (r.ok) "Configuração salva no servidor" else r.error(); cur = r.body; key = ""; el = "" } }) { Text("Salvar") }
        if (msg.isNotEmpty()) Text(msg)
        Text("Diagnóstico", style = MaterialTheme.typography.titleMedium); Text("Servidor: ${Api.base}"); Text("Estado dos provedores: $cur")
        OutlinedButton(logout) { Text("Sair") }
    }
}

@Composable
fun Studio() {
    val scope = rememberCoroutineScope(); var series by remember { mutableStateOf(listOf<JSONObject>()) }; var motions by remember { mutableStateOf(listOf<JSONObject>()) }
    var usage by remember { mutableStateOf("") }; var scen by remember { mutableStateOf(listOf<JSONObject>()) }; var idea by remember { mutableStateOf("") }; var msg by remember { mutableStateOf("") }
    var sb by remember { mutableStateOf(listOf<JSONObject>()) }; var epId by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { series = Api.call("GET", "/api/series").arr().list(); motions = Api.call("GET", "/api/motions").arr().list(); usage = Api.call("GET", "/api/usage").body; scen = Api.call("GET", "/api/scenarios").arr().list() }
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Temporadas e continuidade", style = MaterialTheme.typography.titleMedium)
        for (s in series) { Text("Série: ${s.optString("title")} — temporadas ${s.optJSONArray("seasons")}")
            s.optJSONArray("episodes")?.list()?.forEach { Text("  T${it.optInt("season")}E${it.optInt("number")}: ${it.optString("idea").take(40)} (${it.optString("status")})") }
            Text("Memória narrativa: ${s.optJSONArray("memory")?.length() ?: 0} episódio(s) registrados") }
        Text("Storyboard", style = MaterialTheme.typography.titleMedium)
        OutlinedTextField(epId, { epId = it }, label = { Text("Nº do episódio") }, modifier = Modifier.fillMaxWidth())
        Button({ scope.launch { val r = Api.call("GET", "/api/episodes/$epId/storyboard"); if (r.ok) sb = r.arr().list() else msg = r.error() } }) { Text("Ver storyboard") }
        for (c in sb) Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(8.dp)) { Text("Cena ${c.optInt("idx") + 1} • ${c.optInt("duration_s")}s • câmera: ${c.optString("camera")}"); Text(c.optString("summary"))
            c.optJSONArray("beats")?.list()?.forEach { Text("  ${it.optDouble("t")}s ${it.optString("type")} ${it.optString("actor")} ${it.optString("text")}") } } }
        Text("Cenários", style = MaterialTheme.typography.titleMedium); Text("Catálogo ainda sem modelos 3D: o motor usa campo procedural.")
        OutlinedTextField(idea, { idea = it }, label = { Text("Ideia (para recomendação por IA)") }, modifier = Modifier.fillMaxWidth())
        Button({ scope.launch { val r = Api.call("POST", "/api/scenarios/recommend_ai", JSONObject().put("idea", idea)); if (r.ok) { scen = r.arr().list(); msg = "" } else msg = r.error() } }) { Text("Recomendar com IA") }
        for (c in scen) Text("• ${c.optString("name")} ${c.optString("motivo")}")
        Text("Biblioteca de movimentos", style = MaterialTheme.typography.titleMedium)
        for (m in motions) Text("• ${m.optString("id")}: ${m.optString("source")} — ${m.optString("qualidade")}")
        Text("Custos / consumo", style = MaterialTheme.typography.titleMedium); Text(usage)
        if (msg.isNotEmpty()) Text(msg, color = MaterialTheme.colorScheme.error)
    }
}
