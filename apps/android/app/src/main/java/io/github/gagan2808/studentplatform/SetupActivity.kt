package io.github.gagan2808.studentplatform

import android.content.Intent
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import kotlin.concurrent.thread

/** First start: the student enters (or confirms) their school's platform address. */
class SetupActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)
        val input = findViewById<EditText>(R.id.server)
        val error = findViewById<TextView>(R.id.error)
        val button = findViewById<Button>(R.id.connect)
        val progress = findViewById<ProgressBar>(R.id.progress)
        ServerConfig.get(this)?.let { input.setText(it) }

        fun connect() {
            error.visibility = View.GONE
            val origin = ServerConfig.normalize(input.text.toString()).getOrElse {
                error.text = it.message
                error.visibility = View.VISIBLE
                return
            }
            button.isEnabled = false
            progress.visibility = View.VISIBLE
            button.text = getString(R.string.setup_checking)
            thread {
                val result = ServerConfig.verify(origin)
                runOnUiThread {
                    button.isEnabled = true
                    progress.visibility = View.GONE
                    button.text = getString(R.string.setup_connect)
                    result.onSuccess {
                        ServerConfig.save(this, origin)
                        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
                        finish()
                    }.onFailure {
                        error.text = it.message ?: "Couldn't connect. Check the address and your internet connection."
                        error.visibility = View.VISIBLE
                    }
                }
            }
        }
        button.setOnClickListener { connect() }
        findViewById<Button>(R.id.use_phone).setOnClickListener {
            ServerConfig.usePhone(this)
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP))
            finish()
        }
        input.setOnEditorActionListener { _, id, _ -> if (id == EditorInfo.IME_ACTION_GO) { connect(); true } else false }
    }
}
