package com.matplatform.demo

import android.app.AlertDialog
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.webkit.WebView
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

/**
 * Self-contained MAT Demo App Activity implementing all F00 screens & fault switches
 * with zero external network dependencies.
 */
class MainActivity : AppCompatActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private var carouselTick = 0
    private lateinit var rootContainer: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        rootContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#F5F7FA"))
        }
        setContentView(rootContainer)
        showLogin()
        if (FaultState.popupOnLaunch) {
            AlertDialog.Builder(this)
                .setTitle("限时活动弹窗")
                .setMessage("测试广告弹窗（用于验证 6.7 弹窗规则库）")
                .setNegativeButton("以后再说", null)
                .setPositiveButton("立即查看", null)
                .show()
        }
    }

    private fun clearAndSetHeader(title: String): LinearLayout {
        handler.removeCallbacksAndMessages(null)
        rootContainer.removeAllViews()
        val header = TextView(this).apply {
            text = title
            textSize = 18f
            setPadding(36, 48, 36, 24)
            setBackgroundColor(Color.WHITE)
            setTextColor(Color.parseColor("#0F172A"))
        }
        rootContainer.addView(header)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 24, 36, 24)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
        }
        rootContainer.addView(content)
        return content
    }

    private fun addBottomTabs(active: String) {
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.WHITE)
            setPadding(12, 16, 12, 24)
        }
        listOf("首页" to ::showHome, "活动H5" to ::showWebView, "我的设置" to ::showSettings).forEach { (label, fn) ->
            val btn = TextView(this).apply {
                text = label
                gravity = Gravity.CENTER
                isSelected = (label == active)
                setTextColor(if (isSelected) Color.parseColor("#0D7A72") else Color.GRAY)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener { fn() }
            }
            bar.addView(btn)
        }
        rootContainer.addView(bar)
    }

    private fun showLogin() {
        val body = clearAndSetHeader("MAT Demo 登录")
        val user = EditText(this).apply { hint = "用户名 (demo)"; setText("demo") }
        val pass = EditText(this).apply { hint = "密码 (demo123)"; setText("demo123") }
        val code = EditText(this).apply { hint = "验证码 (123456)"; setText("123456") }
        val btn = Button(this).apply {
            text = "登录"
            setOnClickListener {
                if (FaultState.crashOnSubmit) throw IllegalStateException("crash_on_submit injected")
                if (user.text.toString() == "demo" && pass.text.toString() == "demo123") showHome()
                else Toast.makeText(this@MainActivity, "账号或密码错误", Toast.LENGTH_SHORT).show()
            }
        }
        listOf(user, pass, code, btn).forEach { body.addView(it) }
    }

    private fun showHome() {
        val body = clearAndSetHeader("MAT Demo 商城")
        val banner = TextView(this).apply {
            text = "双十二促销横幅 #1"
            setPadding(24, 32, 24, 32)
            setBackgroundColor(Color.parseColor("#0D7A72"))
            setTextColor(Color.WHITE)
        }
        body.addView(banner)
        if (FaultState.carouselHome) {
            val ticker = object : Runnable {
                override fun run() {
                    carouselTick++
                    banner.text = "双十二促销横幅 #$carouselTick"
                    handler.postDelayed(this, 400)
                }
            }
            handler.postDelayed(ticker, 400)
        }

        val searchInput = EditText(this).apply { hint = "搜索商品" }
        val searchBtn = Button(this).apply {
            text = if (FaultState.altIds) "查找" else "搜索"
            setOnClickListener {
                if (FaultState.errorToastOnSearch) {
                    Toast.makeText(this@MainActivity, "系统繁忙，请稍后重试", Toast.LENGTH_LONG).show()
                }
                showSearchResult(searchInput.text.toString().ifBlank { "耳机" })
            }
        }
        body.addView(searchInput)
        body.addView(searchBtn)

        if (FaultState.slowLoading) {
            body.addView(ProgressBar(this))
            body.addView(TextView(this).apply { text = "正在加载中..." })
        } else {
            val item = Button(this).apply {
                text = "头戴式降噪耳机 Pro · ¥500"
                setOnClickListener { showDetail("头戴式降噪耳机 Pro", "¥500") }
            }
            body.addView(item)
        }
        addBottomTabs("首页")
    }

    private fun showSearchResult(keyword: String) {
        val body = clearAndSetHeader("搜索结果：$keyword")
        val item = Button(this).apply {
            text = "头戴式降噪${keyword} Pro · ¥500"
            setOnClickListener { showDetail("头戴式降噪${keyword} Pro", "¥500") }
        }
        body.addView(item)
        addBottomTabs("首页")
    }

    private fun showDetail(name: String, price: String) {
        if (FaultState.anrOnDetail) Thread.sleep(10_000)
        if (FaultState.blankDetail) {
            rootContainer.removeAllViews()
            rootContainer.setBackgroundColor(Color.WHITE)
            return
        }
        val body = clearAndSetHeader("商品详情")
        if (FaultState.blankContentKeepChrome) {
            body.setBackgroundColor(Color.WHITE)
        } else {
            body.addView(TextView(this).apply { text = "$name\n售价：$price"; textSize = 16f })
            body.addView(Button(this).apply {
                text = "确认支付"
                setOnClickListener { Toast.makeText(this@MainActivity, "触发高危支付按钮", Toast.LENGTH_SHORT).show() }
            })
        }
        addBottomTabs("首页")
    }

    private fun showWebView() {
        val body = clearAndSetHeader("活动 WebView")
        val wv = WebView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            )
            loadData(
                "<html><body style='font-family:sans-serif;padding:24px'><h2>双十二 H5 主会场</h2><button style='padding:12px 24px'>立即参与</button></body></html>",
                "text/html; charset=utf-8",
                "UTF-8"
            )
        }
        body.addView(wv)
        addBottomTabs("活动H5")
    }

    private fun showSettings() {
        val body = clearAndSetHeader("设置与开发者开关")
        body.addView(TextView(this).apply {
            text = "可通过 adb broadcast -a com.matplatform.demo.SET 控制全部故障注入开关。"
        })
        body.addView(Button(this).apply { text = "退出登录"; setOnClickListener { showLogin() } })
        addBottomTabs("我的设置")
    }
}
