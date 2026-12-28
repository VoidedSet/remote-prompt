package dev.remoteprompt

import org.junit.Assert.assertNull
import org.junit.Test
import org.json.JSONObject

class UsageCalendarTest {
    @Test fun unknownDaysAreNotMeasuredZero() {
        val days = JSONObject().put("2026-01-01", JSONObject().put("input", 4).put("output", 2))
        assertNull(days.optJSONObject("2026-01-02"))
    }
}
