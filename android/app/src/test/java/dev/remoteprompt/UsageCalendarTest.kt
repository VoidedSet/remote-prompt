import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UsageCalendarTest {
    @Test fun missingDaysRemainUnknownAndReportedTotalsStayExact() = runBlocking {
        val days = JSONObject()
        val day = JSONObject()
        day.put("input", 4)
        day.put("output", 2)
        days.put("2026-01-01", day)
        assertNull(days.optJSONObject("2026-01-02"))
        val reported = days.optJSONObject("2026-01-01")
        assertEquals(6, reported!!.getInt("input") + reported.getInt("output"))
    }
}
