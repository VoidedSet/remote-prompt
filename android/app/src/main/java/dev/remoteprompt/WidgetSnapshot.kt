package dev.remoteprompt

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

internal fun saveWidgetSessions(context: Context, sessions: List<SessionInfo>) {
    val rows = JSONArray()
    sessions.forEach { rows.put(JSONObject().put("agent", it.agent).put("state", it.state).put("id", it.id)) }
    CredentialVault.prefs(context).edit().putString("widget_snapshot", JSONObject().put("sessions", rows).toString()).apply()
    WidgetRefresh.refresh(context)
}
