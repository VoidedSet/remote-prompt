package dev.remoteprompt

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.json.JSONObject

class UsageCalendarTest {
    @Test fun unknownDaysAreNotMeasuredZero() {
        val days = JSONObject().put("2026-01-01", JSONObject().put("input", 4).put("output", 2))
        assertNull(days.optJSONObject("2026-01-02"))
        assertEquals(6, days.getJSONObject("2026-01-01").optInt("input") + days.getJSONObject("2026-01-01").optInt("output"))
    }
}
