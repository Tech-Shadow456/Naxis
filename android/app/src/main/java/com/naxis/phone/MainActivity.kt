package com.naxis.phone

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.webkit.JsPromptResult
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import java.net.InetSocketAddress
import java.net.Socket

class MainActivity : Activity() {
    private lateinit var web: WebView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        web.setBackgroundColor(Color.parseColor("#0b0e14"))
        setContentView(web)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.webViewClient = WebViewClient()
        // The dashboard asks you to type APPROVE / ROLLBACK / a sell price: show those boxes natively.
        web.webChromeClient = object : WebChromeClient() {
            override fun onJsPrompt(view: WebView, url: String, message: String, defaultValue: String?, result: JsPromptResult): Boolean {
                val input = EditText(this@MainActivity)
                input.setText(defaultValue ?: "")
                AlertDialog.Builder(this@MainActivity).setMessage(message).setView(input)
                    .setPositiveButton("OK") { _, _ -> result.confirm(input.text.toString()) }
                    .setNegativeButton("Cancel") { _, _ -> result.cancel() }
                    .setOnCancelListener { result.cancel() }.show()
                return true
            }
        }
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        startForegroundService(Intent(this, NaxisService::class.java))
        web.loadData("<body style='background:#0b0e14;color:#9fb0c8;font-family:sans-serif;padding:24px'>" +
            "<h2>NAXIS is starting...</h2><p>The first start takes up to a minute.</p></body>", "text/html", "utf-8")
        Thread {
            val deadline = System.currentTimeMillis() + 120_000
            while (System.currentTimeMillis() < deadline) {
                try {
                    Socket().use { it.connect(InetSocketAddress("127.0.0.1", 8000), 500) }
                    runOnUiThread { web.loadUrl("http://127.0.0.1:8000/") }
                    return@Thread
                } catch (e: Exception) { Thread.sleep(500) }
            }
            runOnUiThread { web.loadData("<body style='background:#0b0e14;color:#f0d98a;font-family:sans-serif;padding:24px'>" +
                "<h2>NAXIS could not start</h2><p>Close the app and open it again. If it keeps failing, send a screenshot to the developer.</p></body>", "text/html", "utf-8") }
        }.start()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }
}
