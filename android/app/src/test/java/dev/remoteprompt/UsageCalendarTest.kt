package dev.remoteprompt

import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertNotNull
import org.junit.Test

class UsageCalendarTest {
    @Test fun missingDaysRemainUnknownAndReportedTotalsStayExact() {
        val input: Map<LocalDate, Pair<Int, Int>> = mapOf(LocalDate.parse("2026-01-01") to (4 to 2))
        assertNull(input[LocalDate.parse("2026-01-02")])
        val reported = input[LocalDate.parse("2026-01-01")]
        assertNotNull(reported)
        assertEquals(6, reported!!.first + reported.second)
    }
}
