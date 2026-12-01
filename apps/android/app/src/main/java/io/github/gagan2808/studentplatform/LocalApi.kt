package io.github.gagan2808.studentplatform

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/**
 * On-phone mode: answers the website's API calls inside the app (same paths and response shapes as the
 * server), using LocalModel for predictions and LocalStore for the student's private data.
 * Only features that make sense for one person on one phone exist here; school-server features
 * (accounts, admin, notifications, app releases) answer 404 "needs a school server".
 */
class LocalApi(private val context: Context) {
    private val model by lazy { LocalModel(asset("model/model.json")) }
    private val store by lazy { LocalStore(context) }

    fun handle(method: String, rawPath: String, body: String): JSONObject = try {
        val path = rawPath.substringBefore('?')
        val query = rawPath.substringAfter('?', "").split('&').filter { '=' in it }
            .associate { it.substringBefore('=') to java.net.URLDecoder.decode(it.substringAfter('='), "UTF-8") }
        val json = if (body.isBlank()) JSONObject() else JSONObject(body)
        route(method.uppercase(), path, query, json)
    } catch (e: ApiError) {
        reply(e.status, JSONObject().put("detail", e.message))
    } catch (e: Exception) {
        reply(500, JSONObject().put("detail", "Something went wrong in the app: ${e.javaClass.simpleName}"))
    }

    private fun route(method: String, path: String, query: Map<String, String>, body: JSONObject): JSONObject {
        val predictionId = Regex("^/api/predictions/(\\d+)$").find(path)?.groupValues?.get(1)?.toLong()
        return when {
            method == "GET" && path == "/api/health" -> ok(JSONObject().put("status", "ok").put("mode", "phone"))
            method == "GET" && path == "/api/public-config" -> ok(JSONObject().put("registration_open", false)
                .put("announcement", "").put("email_enabled", false).put("environment", "phone"))
            method == "GET" && (path == "/api/auth/me" || path == "/api/me") -> ok(user())
            method == "PATCH" && path == "/api/me" -> { updateProfile(body); ok(user()) }
            method == "DELETE" && path == "/api/me" -> { store.wipe(); reply(204, JSONObject()) }
            method == "POST" && path == "/api/auth/logout" -> reply(204, JSONObject())
            method == "GET" && path == "/api/model/schema" -> ok(asset("model/schema.json"))
            method == "GET" && path == "/api/model/insights" -> ok(asset("model/insights.json"))
            method == "GET" && path == "/api/model/explore" -> ok(asset("model/explore.json"))
            method == "POST" && path == "/api/predict" -> {
                val inputs = InputRules.validate(body, model.ranges, allowLabel = false)
                ok(result(inputs))
            }
            method == "POST" && path == "/api/predictions" -> {
                val inputs = InputRules.validate(body, model.ranges, allowLabel = true)
                val label = InputRules.cleanText(body.optString("label", ""), "label", 80)
                val r = result(inputs)
                val saved = store.insert(label, JSONObject(inputs).toString(), r.getDouble("predicted_score"),
                    r.getString("predicted_grade"), r.getDouble("pass_probability"))
                reply(201, r.put("prediction", prediction(saved)))
            }
            method == "GET" && path == "/api/predictions" -> {
                val page = (query["page"]?.toIntOrNull() ?: 1).coerceAtLeast(1)
                val size = (query["page_size"]?.toIntOrNull() ?: 20).coerceIn(1, 100)
                ok(JSONObject().put("total", store.count()).put("page", page).put("page_size", size)
                    .put("items", JSONArray(store.page((page - 1) * size, size).map { prediction(it) })))
            }
            method == "GET" && predictionId != null -> ok(prediction(store.get(predictionId) ?: throw ApiError(404, "Prediction not found.")))
            method == "DELETE" && predictionId != null ->
                if (store.delete(predictionId)) reply(204, JSONObject()) else throw ApiError(404, "Prediction not found.")
            method == "GET" && path == "/api/dashboard" -> ok(dashboard())
            method == "GET" && path == "/api/notifications/unread-count" -> ok(JSONObject().put("unread", 0).put("latest", JSONObject.NULL))
            else -> throw ApiError(404, "This needs a school server. Connect to one from My profile.")
        }
    }

    private fun result(inputs: Map<String, Any>): JSONObject {
        val score = Math.round(model.score(inputs) * 10) / 10.0
        val p = Math.round(model.passProbability(inputs) * 1000) / 1000.0
        return JSONObject().put("predicted_score", score).put("predicted_grade", model.grade(model.score(inputs)))
            .put("pass_probability", p).put("predicted_pass", if (p >= 0.5) "Pass" else "Fail").put("risk_level", model.risk(p))
            .put("what_if", JSONArray(model.whatIf(inputs).map {
                JSONObject().put("feature", it.feature).put("label", it.label).put("from", it.from).put("to", it.to).put("score_change", it.change)
            }))
    }

    private fun user(): JSONObject {
        val p = store.profile()
        return JSONObject().put("id", 1).put("email", "").put("full_name", p.fullName).put("role", "student")
            .put("school", p.school).put("class_name", p.className).put("created_at", p.createdAt)
            .put("last_login_at", JSONObject.NULL).put("local", true).put("prediction_count", store.count())
    }

    private fun updateProfile(body: JSONObject) {
        val name = body.optString("full_name", "").takeIf { body.has("full_name") }?.let { InputRules.cleanText(it, "full name", 120) }
        if (name != null && name.length < 2) throw ApiError(422, "Please check: full name: should have at least 2 characters")
        store.updateProfile(name,
            body.optString("school").takeIf { body.has("school") }?.let { InputRules.cleanText(it, "school", 120) },
            body.optString("class_name").takeIf { body.has("class_name") }?.let { InputRules.cleanText(it, "class name", 60) })
    }

    private fun prediction(p: LocalStore.Prediction) = JSONObject().put("id", p.id).put("label", p.label)
        .put("inputs", JSONObject(p.inputs)).put("predicted_score", p.score).put("predicted_grade", p.grade)
        .put("pass_probability", p.passProbability).put("created_at", p.createdAt)

    private fun dashboard(): JSONObject {
        val all = store.page(0, 1000)
        val latest = all.firstOrNull()
        return JSONObject().put("user", user()).put("announcement", "").put("prediction_count", all.size)
            .put("average_score", if (all.isEmpty()) JSONObject.NULL else Math.round(all.map { it.score }.average() * 10) / 10.0)
            .put("best_score", all.maxOfOrNull { it.score } ?: JSONObject.NULL)
            .put("latest", latest?.let { prediction(it) } ?: JSONObject.NULL)
            .put("latest_risk", latest?.let { model.risk(it.passProbability) } ?: JSONObject.NULL)
            .put("trend", JSONArray(all.take(20).reversed().map {
                JSONObject().put("created_at", it.createdAt).put("predicted_score", it.score).put("pass_probability", it.passProbability)
            }))
    }

    private fun asset(name: String) = JSONObject(context.assets.open(name).bufferedReader().use { it.readText() })
    private fun ok(body: JSONObject) = reply(200, body)
    private fun reply(status: Int, body: JSONObject) = JSONObject().put("status", status).put("body", body)
}

class ApiError(val status: Int, message: String) : Exception(message)

/** The same input rules as the server's StudentInputs schema (ranges, allowed options, no unknown fields). */
object InputRules {
    val CATEGORIES = mapOf(
        "parental_education" to listOf("No Degree", "High School", "Bachelor's", "Master's"),
        "motivation_level" to listOf("Low", "Medium", "High"),
        "internet_access" to listOf("No", "Yes"),
        "extracurricular" to listOf("No", "Yes"),
    )

    fun validate(body: JSONObject, ranges: Map<String, Pair<Double, Double>>, allowLabel: Boolean): Map<String, Any> {
        val problems = mutableListOf<String>()
        val out = LinkedHashMap<String, Any>()
        val known = ranges.keys + CATEGORIES.keys + (if (allowLabel) setOf("label") else emptySet())
        body.keys().forEach { if (it !in known) problems.add("${it.replace('_', ' ')}: Extra inputs are not permitted") }
        for ((f, range) in ranges) {
            val v = body.opt(f)
            val d = (v as? Number)?.toDouble()
            when {
                v == null || v == JSONObject.NULL -> problems.add("${f.replace('_', ' ')}: Field required")
                d == null || d.isNaN() -> problems.add("${f.replace('_', ' ')}: Input should be a valid number")
                d < range.first -> problems.add("${f.replace('_', ' ')}: Input should be greater than or equal to ${fmt(range.first)}")
                d > range.second -> problems.add("${f.replace('_', ' ')}: Input should be less than or equal to ${fmt(range.second)}")
                else -> out[f] = d
            }
        }
        for ((f, options) in CATEGORIES) {
            val v = body.opt(f) as? String
            if (v == null || v !in options) problems.add("${f.replace('_', ' ')}: Input should be ${options.joinToString(", ") { "'$it'" }}")
            else out[f] = v
        }
        if (problems.isNotEmpty()) throw ApiError(422, "Please check: " + problems.joinToString("; "))
        return out
    }

    fun cleanText(value: String, name: String, max: Int): String {
        val v = value.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (v.length > max) throw ApiError(422, "Please check: $name: should have at most $max characters")
        if ('<' in v || '>' in v) throw ApiError(422, "Please check: $name: must not contain < or >")
        return v
    }

    private fun fmt(d: Double) = if (d % 1.0 == 0.0) d.toLong().toString() else d.toString()
}
