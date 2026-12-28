package dev.remoteprompt

import androidx.glance.appwidget.updateAll
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.launch

object WidgetRefresh {
    fun refresh(context: android.content.Context) {
        MainScope().launch { SessionWidget().updateAll(context) }
    }
}
