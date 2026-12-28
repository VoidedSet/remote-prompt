package dev.remoteprompt

import android.app.Application
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.activity.result.contract.ActivityResultContractsimport androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import android.content.Intent
import android.speech.RecognizerIntent
import android.view.WindowManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

private val Page = Color(0xFF0B0B0B)
private val Card = Color(0xFF191919)
private val Ink = Color(0xFFEFEFEF)
private val Muted = Color(0xFF9C9C9C)
private val Orange = Color(0xFFE76624)
private val Blue = Color(0xFF338CED)
private val Levels = listOf(Color(0xFF202020), Color(0xFF1757AC), Color(0xFF2370CD), Blue, Color(0xFF84B9F3))

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = android.graphics.Color.rgb(11, 11, 11)
        window.navigationBarColor = android.graphics.Color.rgb(11, 11, 11)
        setContent { RemotePromptApp() }
    }
}

private data class SessionInfo(val id: String, val agent: String, val state: String, val workspace: String)
private data class FeedEvent(val seq: Long, val kind: String, val text: String)

private object CredentialVault {
    fun prefs(context: android.content.Context) = EncryptedSharedPreferences.create(
        context, "remote_prompt_secure",
        MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
    )
}

private class BridgeClient(private val base: String, private val token: String) {
    init { require(base.startsWith("https://")) { "Use the bridge's private HTTPS address." } }

    private suspend fun request(path: String, method: String = "GET", body: JSONObject? = null): JSONObject = withContext(Dispatchers.IO) {
        val connection = URL(base.trimEnd('/') + path).openConnection() as HttpURLConnection
        connection.connectTimeout = 5000
        connection.readTimeout = 5000
        connection.requestMethod = method
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.setRequestProperty("Accept", "application/json")
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toString().toByteArray()) }
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw IllegalStateException("Bridge request failed ($code)")
            JSONObject(response)
        } finally { connection.disconnect() }
    }

    suspend fun pair(code: String): String = request("/api/pair", "POST", JSONObject().put("code", code).put("name", "Android phone")).getString("token")
    suspend fun sessions(): List<SessionInfo> = request("/api/sessions").getJSONArray("sessions").toObjects().map {
        SessionInfo(it.getString("id"), it.getString("agent"), it.getString("state"), it.optString("workspace"))
    }.filter { !it.id.startsWith("root-") && it.state != "closed" }
    suspend fun events(id: String, after: Long): JSONObject = request("/api/events?session=${java.net.URLEncoder.encode(id, "UTF-8")}&after=$after")
    suspend fun usage(): JSONObject = request("/api/usage").getJSONObject("days")
    suspend fun prompt(session: String, text: String) { request("/api/sessions/$session/prompt", "POST", JSONObject().put("id", UUID.randomUUID().toString()).put("text", text)) }
    suspend fun interrupt(session: String) { request("/api/sessions/$session/interrupt", "POST", JSONObject().put("id", UUID.randomUUID().toString())) }
}

private fun JSONArray.toObjects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

@Composable
private fun RemotePromptApp() {
    val context = LocalContext.current
    val prefs = remember { CredentialVault.prefs(context) }
    var base by remember { mutableStateOf(prefs.getString("base", "") ?: "") }
    var token by remember { mutableStateOf(prefs.getString("token", "") ?: "") }
    var code by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("Not paired") }
    var tab by remember { mutableStateOf(0) }
    var sessions by remember { mutableStateOf(emptyList<SessionInfo>()) }
    var selected by remember { mutableStateOf<SessionInfo?>(null) }
    var events by remember { mutableStateOf(emptyList<FeedEvent>()) }
    var cursor by remember { mutableLongStateOf(0L) }
    var draft by remember { mutableStateOf("") }
    val appScope = remember { kotlinx.coroutines.MainScope() }
    var usage by remember { mutableStateOf(JSONObject()) }
    val client = remember(base, token) { if (base.isNotBlank() && token.isNotBlank()) runCatching { BridgeClient(base, token) }.getOrNull() else null }
    val speech = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
        if (!spoken.isNullOrBlank()) draft = listOf(draft, spoken).filter { it.isNotBlank() }.joinToString(" ")
    }

    LaunchedEffect(client, selected, tab) {
        while (client != null) {
            try {
                if (tab == 0 && selected == null) { sessions = client.sessions(); saveWidgetSessions(context, sessions) }
                if (tab == 0 && selected != null) {
                    val result = client.events(selected!!.id, cursor)
                    val next = result.optLong("cursor", cursor)
                    if (result.optBoolean("gap")) {
                        cursor = 0
                        events = listOf(FeedEvent(0, "notice", "Older feed events have expired; showing available history."))
                    }
                    result.optJSONArray("events")?.toObjects()?.forEach { item ->
                        val seq = item.optLong("seq")
                        if (seq > cursor) events = events + FeedEvent(seq, item.optString("kind"), item.optString("text"))
                    }
                    cursor = maxOf(cursor, next)
                    status = "Connected · ${result.optString("state")}"
                }
                if (tab == 1) usage = client.usage()
                if (tab == 0 && selected == null) status = "Connected"
            } catch (e: Exception) { status = "Laptop unreachable · ${e.message ?: "retrying"}" }
            delay(1800)
        }
    }

    MaterialTheme(colorScheme = darkColorScheme(background = Page, surface = Card, primary = Orange, onBackground = Ink, onSurface = Ink)) {
        Column(Modifier.fillMaxSize().background(Page).statusBarsPadding().navigationBarsPadding().padding(horizontal = 18.dp)) {
            Row(Modifier.fillMaxWidth().padding(top = 16.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                Text("Remote Prompt", fontSize = 23.sp, fontWeight = FontWeight.SemiBold, color = Ink)
                Text(status, fontSize = 11.sp, color = Muted, maxLines = 2)
            }
            if (client == null) {
                CardBlock {
                    Text("Connect to your laptop", fontSize = 19.sp, fontWeight = FontWeight.Medium)
                    Spacer(Modifier.height(7.dp)); Text("Enter the private HTTPS bridge address and the short-lived code shown in the laptop terminal.", color = Muted, fontSize = 13.sp)
                    Spacer(Modifier.height(14.dp)); InputLine(base, { base = it }, "https://laptop.tailnet.ts.net")
                    Spacer(Modifier.height(8.dp)); InputLine(code, { code = it.take(6) }, "six-digit code")
                    Spacer(Modifier.height(11.dp)); ActionButton("Pair securely") {
                        if (!base.startsWith("https://") || !code.matches(Regex("\\d{6}"))) status = "Enter an HTTPS address and six-digit code"
                        else appScope.launch {
                            try { val newToken = BridgeClient(base, "").pair(code); token = newToken; prefs.edit().putString("base", base).putString("token", newToken).apply(); status = "Paired" }
                            catch (e: Exception) { status = "Pairing failed · ${e.message}" }
                        }
                    }
                }
            } else if (selected != null && tab == 0) {
                ActionButton("← Sessions") { selected = null; events = emptyList(); cursor = 0 }
                Spacer(Modifier.height(8.dp)); Text("${selected!!.agent} · ${selected!!.state}", fontSize = 17.sp)
                LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(vertical = 10.dp), reverseLayout = false) {
                    items(events) { item ->
                        CardBlock(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                            Text(item.kind.uppercase(), fontSize = 10.sp, color = if (item.kind == "text") Blue else Orange)
                            if (item.text.isNotBlank()) Text(item.text, color = Ink, fontSize = 14.sp)
                        }
                    }
                }
                CardBlock {
                    BasicTextField(draft, { draft = it }, Modifier.fillMaxWidth().heightIn(min = 54.dp), textStyle = androidx.compose.ui.text.TextStyle(color = Ink, fontSize = 15.sp), decorationBox = { inner -> if (draft.isEmpty()) Text("Write a follow-up…", color = Muted); inner() })
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ActionButton("🎙") { val intent = android.content.Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM).putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak a draft; review it before sending"); speech.launch(intent) }
                        ActionButton("Send") { val c=client;val s=selected;if(c!=null&&s!=null&&draft.isNotBlank())scopeLaunch(context){try{c.prompt(s.id,draft);draft=""}catch(e:Exception){status="Prompt failed · ${e.message}"}} }
                        ActionButton("Stop") { val c=client;val s=selected;if(c!=null&&s!=null)scopeLaunch(context){runCatching{c.interrupt(s.id)}} }
                        ActionButton("Share") { val text=events.joinToString("\n"){ "${it.kind}: ${it.text}" };if(text.isNotBlank()){val i=android.content.Intent(android.content.Intent.ACTION_SEND).setType("text/plain").putExtra(android.content.Intent.EXTRA_TEXT,text);context.startActivity(android.content.Intent.createChooser(i,"Share session excerpt"))} }
                    }
                }
                Text("Tool-free Claude session. Speech only drafts text; review before sending.", color = Muted, fontSize = 11.sp, modifier = Modifier.padding(vertical = 5.dp))
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 10.dp)) { ActionButton("Sessions") { tab = 0 }; ActionButton("Usage") { tab = 1 } }
                if (tab == 0) {
                    LazyColumn(Modifier.weight(1f)) { items(sessions) { s -> CardBlock(Modifier.fillMaxWidth().padding(vertical = 5.dp).clickable { selected=s;cursor=0;events=emptyList() }) { Text("${s.agent}   ${s.state}", fontWeight = FontWeight.Medium); Text(s.workspace, color = Muted, fontSize = 12.sp) } } }
                } else {
                    Text("Reported usage · no estimated costs", color = Muted, fontSize = 12.sp)
                    UsageCalendar(usage)
                }
            }
        }
    }
}

@Composable private fun CardBlock(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) { Surface(modifier.padding(vertical = 4.dp), shape = RoundedCornerShape(13.dp), color = Card) { Column(Modifier.fillMaxWidth().padding(14.dp), content = content) } }
@Composable private fun InputLine(value:String,onChange:(String)->Unit,hint:String){OutlinedTextField(value,onChange,modifier=Modifier.fillMaxWidth(),placeholder={Text(hint,color=Muted)},singleLine=true,colors=OutlinedTextFieldDefaults.colors(focusedTextColor=Ink,unfocusedTextColor=Ink,focusedBorderColor=Orange,unfocusedBorderColor=Muted))}
@Composable private fun ActionButton(label:String,onClick:()->Unit){Button(onClick,contentPadding=PaddingValues(horizontal=12.dp,vertical=7.dp),colors=ButtonDefaults.buttonColors(containerColor=Color(0xFF262626),contentColor=Ink)){Text(label,fontSize=13.sp)}}
@Composable private fun UsageCalendar(days:JSONObject){
    val context=LocalContext.current
    val start=remember { java.time.LocalDate.now().minusDays(363).with(java.time.DayOfWeek.SUNDAY) }
    var selected by remember { mutableStateOf(java.time.LocalDate.now().toString()) }
    val dates=(0..363).map{start.plusDays(it.toLong())}.filter{!it.isAfter(java.time.LocalDate.now())}
    val max=remember(days.toString()){(0 until days.length()).mapNotNull{key->days.optJSONObject(days.names()?.optString(key) ?: "")?.let{it.optLong("input")+it.optLong("output")}}.maxOrNull()?:0L}
    Column {
        Text("Daily tokens · ${java.time.LocalDate.now().year}",color=Muted,fontSize=12.sp,modifier=Modifier.padding(vertical=12.dp))
        Column(Modifier.horizontalScroll(rememberScrollState())) {
            Row(horizontalArrangement=Arrangement.spacedBy(3.dp)) { dates.chunked(7).forEachIndexed{week,daysOfWeek->
                Column(verticalArrangement=Arrangement.spacedBy(3.dp)){daysOfWeek.forEach{day->val rowInfo=days.optJSONObject(day.toString());val value=if(rowInfo==null)null else rowInfo.optLong("input").plus(rowInfo.optLong("output"));val level=if(value==null||value==0L||max==0L)0 else ((value.toDouble()/max*4).toInt().coerceIn(1,4));Box(Modifier.size(12.dp).background(Levels[level],RoundedCornerShape(3.dp)).clickable{selected=day.toString()},contentAlignment=Alignment.Center){if(selected==day.toString())Text("·",fontSize=11.sp,color=Ink)}}}
            }}
        }
        Spacer(Modifier.height(10.dp))
        Text("Less   ▪ ▪ ▪ ▪   More",color=Muted,fontSize=12.sp)
        val info=days.optJSONObject(selected)
        Text(if(info==null)"$selected · usage unknown / not reported" else "$selected · ${info.optLong("input")} input + ${info.optLong("output")} output tokens",color=Ink,fontSize=13.sp,modifier=Modifier.padding(vertical=12.dp))
        Text("Select any calendar square for daily totals. Days without reports remain unknown.",color=Muted,fontSize=11.sp)
    }
}

private fun scopeLaunch(context: android.content.Context, block: suspend () -> Unit) {
    kotlinx.coroutines.MainScope().launch { block() }
}
