package com.matplatform.demo

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Runtime fault injection switches controlled via adb broadcast (PRD FR-F00-03):
 * adb shell am broadcast -a com.matplatform.demo.SET --es key <switch> --ez value true|false
 */
object FaultState {
    @Volatile var crashOnSubmit = false
    @Volatile var anrOnDetail = false
    @Volatile var blankDetail = false
    @Volatile var blankContentKeepChrome = false
    @Volatile var errorToastOnSearch = false
    @Volatile var altIds = false
    @Volatile var popupOnLaunch = false
    @Volatile var slowLoading = false
    @Volatile var carouselHome = false

    fun apply(key: String, value: Boolean) {
        when (key) {
            "crash_on_submit" -> crashOnSubmit = value
            "anr_on_detail" -> anrOnDetail = value
            "blank_detail" -> blankDetail = value
            "blank_content_keep_chrome" -> blankContentKeepChrome = value
            "error_toast_on_search" -> errorToastOnSearch = value
            "alt_ids" -> altIds = value
            "popup_on_launch" -> popupOnLaunch = value
            "slow_loading" -> slowLoading = value
            "carousel_home" -> carouselHome = value
        }
    }
}

class FaultSwitchReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != "com.matplatform.demo.SET") return
        val key = intent.getStringExtra("key") ?: return
        val value = intent.getBooleanExtra("value", false)
        FaultState.apply(key, value)
    }
}
