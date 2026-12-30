package com.anton.agent

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.SafeBrowsingResponse
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {
    private lateinit var webView: WebView
    private lateinit var status: TextView
    private val prefs by lazy { getSharedPreferences("anton_settings", MODE_PRIVATE) }
    private val baseUrl: String get() = prefs.getString("server_url", "http://127.0.0.1:8000")!!

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildScreen()
        configureWebView()
        if (savedInstanceState == null) openAgent() else webView.restoreState(savedInstanceState)
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xFF0B1220.toInt())
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(14, 12, 14, 12)
            setBackgroundColor(0xFF111C30.toInt())
        }
        val title = TextView(this).apply {
            text = "ANTON AI AGENT"
            textSize = 16f
            setTextColor(0xFFFFFFFF.toInt())
        }
        status = TextView(this).apply {
            text = "غير متصل"
            textSize = 12f
            setTextColor(0xFFB8C5D8.toInt())
            setPadding(12, 3, 0, 0)
        }
        val settings = TextView(this).apply {
            text = "⚙"
            textSize = 22f
            setTextColor(0xFFFFFFFF.toInt())
            setPadding(14, 0, 4, 0)
            setOnClickListener { showServerSettings() }
        }
        header.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(status)
        header.addView(settings)
        webView = WebView(this)
        root.addView(header)
        root.addView(webView, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))
        setContentView(root)
    }

    private fun configureWebView() {
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            safeBrowsingEnabled = true
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)
        webView.webChromeClient = WebChromeClient()
        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                status.text = "جاري الاتصال..."
            }
            override fun onPageFinished(view: WebView?, url: String?) {
                status.text = "متصل"
            }
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return true
                val allowedOrigin = android.net.Uri.parse(baseUrl)
                val sameOrigin = uri.scheme == allowedOrigin.scheme &&
                    uri.host == allowedOrigin.host &&
                    uri.port == allowedOrigin.port
                return !sameOrigin
            }
        }
    }

    private fun openAgent() {
        status.text = "جاري الاتصال..."
        webView.loadUrl(baseUrl.trimEnd('/') + "/")
    }

    private fun showServerSettings() {
        val input = EditText(this).apply {
            setSingleLine(true)
            setText(baseUrl)
            hint = "http://127.0.0.1:8000"
        }
        AlertDialog.Builder(this)
            .setTitle("عنوان خادم ANTON")
            .setMessage("شغّل خادم الوكيل أولاً في Termux، ثم أدخل عنوانه هنا.")
            .setView(input)
            .setNegativeButton("إلغاء", null)
            .setPositiveButton("حفظ واتصال") { _, _ ->
                val candidate = input.text.toString().trim().trimEnd('/')
                val uri = android.net.Uri.parse(candidate)
                if (uri.scheme !in listOf("http", "https") || uri.host.isNullOrBlank()) {
                    Toast.makeText(this, "أدخل عنوان HTTP أو HTTPS صحيحاً", Toast.LENGTH_LONG).show()
                } else {
                    prefs.edit().putString("server_url", candidate).apply()
                    openAgent()
                }
            }
            .show()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        webView.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    override fun onBackPressed() {
        if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
    }

    override fun onDestroy() {
        webView.destroy()
        super.onDestroy()
    }
}
