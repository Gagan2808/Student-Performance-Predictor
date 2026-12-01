package io.github.gagan2808.studentplatform

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min

/**
 * The platform's trained models running natively on the phone (on-phone mode).
 * Built from model.json, which tools/export_model.py exports from the server's own scikit-learn pipelines:
 * StandardScaler + OneHotEncoder, GradientBoostingRegressor (score), LogisticRegression (pass chance).
 * The unit test LocalModelTest checks the answers against Python's for 200 students.
 */
class LocalModel(json: JSONObject) {
    private class Preprocess(o: JSONObject) {
        val numeric = o.getJSONArray("numeric").strings()
        val median = o.getJSONArray("median").doubles()
        val mean = o.getJSONArray("mean").doubles()
        val scale = o.getJSONArray("scale").doubles()
        val categorical = o.getJSONArray("categorical").strings()
        val categories = (0 until o.getJSONArray("categories").length()).map { o.getJSONArray("categories").getJSONArray(it).strings() }
        val mode = o.getJSONArray("mode").strings()

        fun transform(row: Map<String, Any?>): DoubleArray {
            val out = ArrayList<Double>()
            numeric.forEachIndexed { i, name ->
                val v = (row[name] as? Number)?.toDouble()?.takeUnless { it.isNaN() } ?: median[i]
                out.add((v - mean[i]) / scale[i])
            }
            categorical.forEachIndexed { i, name ->
                val v = (row[name] as? String)?.takeIf { it.isNotEmpty() } ?: mode[i]
                categories[i].forEach { out.add(if (it == v) 1.0 else 0.0) }
            }
            return out.toDoubleArray()
        }
    }

    private class Tree(o: JSONObject) {
        val left = o.getJSONArray("left").ints()
        val right = o.getJSONArray("right").ints()
        val feature = o.getJSONArray("feature").ints()
        val threshold = o.getJSONArray("threshold").doubles()
        val value = o.getJSONArray("value").doubles()

        fun predict(x: DoubleArray): Double {
            var n = 0
            // scikit-learn compares features as 32-bit floats; doing the same keeps results identical.
            while (left[n] != -1) n = if (x[feature[n]].toFloat().toDouble() <= threshold[n]) left[n] else right[n]
            return value[n]
        }
    }

    private val regPre = Preprocess(json.getJSONObject("regressor").getJSONObject("preprocess"))
    private val init = json.getJSONObject("regressor").getDouble("init")
    private val learningRate = json.getJSONObject("regressor").getDouble("learning_rate")
    private val trees = json.getJSONObject("regressor").getJSONArray("trees").let { a -> (0 until a.length()).map { Tree(a.getJSONObject(it)) } }
    private val clfPre = Preprocess(json.getJSONObject("classifier").getJSONObject("preprocess"))
    private val coef = json.getJSONObject("classifier").getJSONArray("coef").doubles()
    private val intercept = json.getJSONObject("classifier").getDouble("intercept")
    val ranges: Map<String, Pair<Double, Double>> = json.getJSONObject("ranges").let { r ->
        r.keys().asSequence().associateWith { k -> r.getJSONArray(k).let { it.getDouble(0) to it.getDouble(1) } }
    }
    private val whatIfSteps: Map<String, Double> = json.getJSONObject("what_if_steps").let { s ->
        s.keys().asSequence().associateWith { s.getDouble(it) }
    }
    private val grades = json.getJSONArray("grade_boundaries").let { a -> (0 until a.length()).map { a.getJSONArray(it).getDouble(0) to a.getJSONArray(it).getString(1) } }
    val labels: Map<String, String> = json.getJSONObject("labels").let { l -> l.keys().asSequence().associateWith { l.getString(it) } }
    val trainedAt: String = json.getString("trained_at")

    fun rawScore(row: Map<String, Any?>): Double {
        val x = regPre.transform(row)
        var s = init
        for (t in trees) s += learningRate * t.predict(x)
        return s
    }

    fun passProbability(row: Map<String, Any?>): Double {
        val x = clfPre.transform(row)
        var z = intercept
        for (i in x.indices) z += coef[i] * x[i]
        return 1.0 / (1.0 + exp(-z))
    }

    fun score(row: Map<String, Any?>) = min(100.0, max(0.0, rawScore(row)))
    fun grade(score: Double): String = grades.first { score >= it.first }.second
    fun risk(p: Double) = when { p < 0.5 -> "at_risk"; p < 0.75 -> "borderline"; else -> "on_track" }

    /** Score change if one habit changes at a time (same rules as student_performance.predict.what_if). */
    fun whatIf(row: Map<String, Any?>): List<WhatIf> {
        val base = score(row)
        val steps = whatIfSteps + ("sleep_hours" to if ((row["sleep_hours"] as Number).toDouble() < 7.5) 1.0 else -1.0)
        return steps.mapNotNull { (f, delta) ->
            val (lo, hi) = ranges.getValue(f)
            val from = (row[f] as Number).toDouble()
            val to = min(hi, max(lo, from + delta))
            if (to == from) null else WhatIf(f, labels.getValue(f), from, to, Math.round((score(row + (f to to)) - base) * 100) / 100.0)
        }.sortedByDescending { it.change }
    }

    data class WhatIf(val feature: String, val label: String, val from: Double, val to: Double, val change: Double)
}

private fun JSONArray.strings() = List(length()) { getString(it) }
private fun JSONArray.doubles() = DoubleArray(length()) { getDouble(it) }
private fun JSONArray.ints() = IntArray(length()) { getInt(it) }
