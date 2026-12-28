package dev.remoteprompt

import android.content.Context
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.actionStartActivity
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Column
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.padding
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

class SessionWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val prefs = CredentialVault.prefs(context)
        val snapshot = runCatching { JSONObject(prefs.getString("widget_snapshot", "{}") ?: "{}") }.getOrDefault(JSONObject())
        provideContent {
            Column(GlanceModifier.fillMaxSize().background(ColorProvider(android.graphics.Color.rgb(25,25,25))).padding(12.dp)) {
                Text("Remote Prompt",style=TextStyle(color=ColorProvider(android.graphics.Color.WHITE),fontSize=16.sp))
                val rows=snapshot.optJSONArray("sessions")
                if(rows==null||rows.length()==0) Text("Open app to refresh sessions",style=TextStyle(color=ColorProvider(android.graphics.Color.LTGRAY),fontSize=12.sp))
                else for(index in 0 until rows.length()) {
                    val row=rows.optJSONObject(index)?:continue
                    Text(row.optString("agent")+" · "+row.optString("state"),modifier=GlanceModifier.fillMaxWidth().padding(vertical=5.dp).clickable(actionStartActivity<MainActivity>()),style=TextStyle(color=ColorProvider(android.graphics.Color.WHITE),fontSize=13.sp))
                }
                Text("Open app for the live feed · previews hidden",style=TextStyle(color=ColorProvider(android.graphics.Color.LTGRAY),fontSize=11.sp))
            }
        }
    }
}

class SessionWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = SessionWidget()
}
