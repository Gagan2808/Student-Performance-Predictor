package io.github.gagan2808.studentplatform

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/** Private on-phone database (app-only storage, excluded from backups). Used in on-phone mode. */
class LocalStore(context: Context) : SQLiteOpenHelper(context, "student_platform_local.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE profile (id INTEGER PRIMARY KEY CHECK (id = 1), full_name TEXT NOT NULL, school TEXT NOT NULL DEFAULT '', class_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)")
        db.execSQL("CREATE TABLE predictions (id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL DEFAULT '', inputs TEXT NOT NULL, predicted_score REAL NOT NULL, predicted_grade TEXT NOT NULL, pass_probability REAL NOT NULL, created_at TEXT NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) { /* schema v1 */ }

    data class Profile(val fullName: String, val school: String, val className: String, val createdAt: String)
    data class Prediction(val id: Long, val label: String, val inputs: String, val score: Double, val grade: String,
                          val passProbability: Double, val createdAt: String)

    fun profile(): Profile {
        readableDatabase.rawQuery("SELECT full_name, school, class_name, created_at FROM profile WHERE id = 1", null).use { c ->
            if (c.moveToFirst()) return Profile(c.getString(0), c.getString(1), c.getString(2), c.getString(3))
        }
        val p = Profile("Student", "", "", now())
        writableDatabase.insert("profile", null, ContentValues().apply {
            put("id", 1); put("full_name", p.fullName); put("school", ""); put("class_name", ""); put("created_at", p.createdAt)
        })
        return p
    }

    fun updateProfile(fullName: String?, school: String?, className: String?) {
        profile()
        val v = ContentValues()
        fullName?.let { v.put("full_name", it) }; school?.let { v.put("school", it) }; className?.let { v.put("class_name", it) }
        if (v.size() > 0) writableDatabase.update("profile", v, "id = 1", null)
    }

    fun insert(label: String, inputs: String, score: Double, grade: String, passProbability: Double): Prediction {
        val created = now()
        val id = writableDatabase.insertOrThrow("predictions", null, ContentValues().apply {
            put("label", label); put("inputs", inputs); put("predicted_score", score); put("predicted_grade", grade)
            put("pass_probability", passProbability); put("created_at", created)
        })
        return Prediction(id, label, inputs, score, grade, passProbability, created)
    }

    fun count(): Int = readableDatabase.rawQuery("SELECT COUNT(*) FROM predictions", null).use { it.moveToFirst(); it.getInt(0) }

    fun page(offset: Int, limit: Int): List<Prediction> = query("ORDER BY created_at DESC, id DESC LIMIT $limit OFFSET $offset")

    fun get(id: Long): Prediction? = query("WHERE id = $id").firstOrNull()

    fun delete(id: Long): Boolean = writableDatabase.delete("predictions", "id = ?", arrayOf(id.toString())) > 0

    fun wipe() {
        writableDatabase.delete("predictions", null, null)
        writableDatabase.delete("profile", null, null)
    }

    private fun query(tail: String): List<Prediction> =
        readableDatabase.rawQuery("SELECT id, label, inputs, predicted_score, predicted_grade, pass_probability, created_at FROM predictions $tail", null).use { c ->
            buildList { while (c.moveToNext()) add(Prediction(c.getLong(0), c.getString(1), c.getString(2), c.getDouble(3), c.getString(4), c.getDouble(5), c.getString(6))) }
        }

    companion object {
        fun now(): String = java.time.Instant.now().truncatedTo(java.time.temporal.ChronoUnit.SECONDS).toString()
    }
}
