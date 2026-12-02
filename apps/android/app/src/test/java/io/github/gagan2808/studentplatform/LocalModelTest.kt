package io.github.gagan2808.studentplatform

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

/** The phone must give exactly the same answers as the server (fixtures exported from Python). */
class LocalModelTest {
    private val model = LocalModel(JSONObject(File("src/main/assets/model/model.json").readText()))
    private val parity = JSONObject(javaClass.classLoader!!.getResource("parity.json")!!.readText())

    private fun JSONObject.toMap(): Map<String, Any?> = keys().asSequence().associateWith { if (isNull(it)) null else get(it) }

    @Test
    fun scoresMatchPythonForTwoHundredStudents() {
        val rows = parity.getJSONArray("rows")
        val raw = parity.getJSONArray("raw_score")
        val proba = parity.getJSONArray("pass_probability")
        var maxScore = 0.0
        var maxProb = 0.0
        for (i in 0 until rows.length()) {
            val row = rows.getJSONObject(i).toMap()
            maxScore = maxOf(maxScore, Math.abs(model.rawScore(row) - raw.getDouble(i)))
            maxProb = maxOf(maxProb, Math.abs(model.passProbability(row) - proba.getDouble(i)))
        }
        assertTrue("score differs by $maxScore", maxScore < 1e-9)
        assertTrue("probability differs by $maxProb", maxProb < 1e-12)
    }

    @Test
    fun whatIfMatchesPython() {
        val cases = parity.getJSONArray("what_if")
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val expected = case.getJSONArray("result")
            val actual = model.whatIf(case.getJSONObject("row").toMap())
            assertEquals(expected.length(), actual.size)
            for (j in 0 until expected.length()) {
                assertEquals(expected.getJSONObject(j).getString("feature"), actual[j].feature)
                assertEquals(expected.getJSONObject(j).getDouble("score_change"), actual[j].change, 1e-9)
            }
        }
    }

    @Test
    fun gradesAndRisk() {
        assertEquals("A", model.grade(85.0)); assertEquals("B", model.grade(84.9)); assertEquals("F", model.grade(49.9))
        assertEquals("at_risk", model.risk(0.49)); assertEquals("borderline", model.risk(0.5)); assertEquals("on_track", model.risk(0.75))
    }

    @Test
    fun inputValidationMatchesTheServer() {
        val good = JSONObject("""{"study_hours_per_week":12,"attendance_pct":85,"previous_score":65,"sleep_hours":7,
            "assignments_completed_pct":80,"tutoring_sessions_per_month":1,"parental_education":"High School",
            "motivation_level":"Medium","internet_access":"Yes","extracurricular":"No"}""")
        assertEquals(10, InputRules.validate(good, model.ranges, allowLabel = false).size)
        fun rejects(change: JSONObject.() -> Unit, text: String) {
            val bad = JSONObject(good.toString()).apply(change)
            try { InputRules.validate(bad, model.ranges, allowLabel = false); fail("accepted $bad") }
            catch (e: ApiError) { assertEquals(422, e.status); assertTrue(e.message, e.message!!.contains(text)) }
        }
        rejects({ put("attendance_pct", 150) }, "less than or equal to 100")
        rejects({ put("sleep_hours", 1) }, "greater than or equal to 3")
        rejects({ put("motivation_level", "Extreme") }, "motivation level")
        rejects({ put("unknown", 1) }, "Extra inputs")
        rejects({ remove("previous_score") }, "Field required")
        try { InputRules.cleanText("<script>", "label", 80); fail() } catch (e: ApiError) { assertEquals(422, e.status) }
    }
}
