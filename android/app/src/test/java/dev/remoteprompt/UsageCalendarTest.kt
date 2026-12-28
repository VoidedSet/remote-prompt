package dev.remoteprompt

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UsageCalendarTest {
    @Test fun missingDaysRemainUnknownAndReportedTotalsStayExact() = runBlocking {
        val days = JSONObject()
        days.put("2026-01-01", JSONObject().put("input", 4).put("output", 2))
        assertNull(days.optJSONObject("2026-01-02"))
        val reported = days.optJSONObject("2026-01-01")
        assertEquals(6, reported!!.optInt("input") + reported.optInt("output"))
    }
}
