package com.vision.remote.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper

/** The phone's sound while a call has it: out of a headset when there is one, else the loudspeaker, not the earpiece. */
class Route(context: Context) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private var focus: AudioFocusRequest? = null

    /** Held to the ear rather than out loud, when nothing is plugged in or paired. */
    var earpiece = false
        set(value) {
            field = value
            choose()
        }

    private val devices = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>?) = choose()
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>?) = choose()
    }

    /** False when something more important has the sound, a phone call say. `onFocus`: what becomes of it later. */
    fun take(onFocus: (Int) -> Unit): Boolean {
        give()
        val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT).setAudioAttributes(CALL)
            .setOnAudioFocusChangeListener(onFocus, main).build()
        if (audio.requestAudioFocus(request) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) return false
        focus = request
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        audio.registerAudioDeviceCallback(devices, main)
        choose()
        return true
    }

    fun give() {
        val held = focus ?: return
        focus = null
        audio.unregisterAudioDeviceCallback(devices)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) audio.clearCommunicationDevice()
        else loud(false)
        audio.mode = AudioManager.MODE_NORMAL
        audio.abandonAudioFocusRequest(held)
    }

    private fun choose() {
        if (focus == null) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val preferred = WIRED + listOf(
                AudioDeviceInfo.TYPE_BLE_HEADSET, AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_HEARING_AID,
                if (earpiece) AudioDeviceInfo.TYPE_BUILTIN_EARPIECE else AudioDeviceInfo.TYPE_BUILTIN_SPEAKER,
            )
            val best = audio.availableCommunicationDevices.filter { it.type in preferred }.minByOrNull { preferred.indexOf(it.type) } ?: return
            if (audio.communicationDevice?.id != best.id) audio.setCommunicationDevice(best)
        } else {
            val wired = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS).any { it.type in WIRED }
            loud(!wired && !earpiece)
        }
    }

    @Suppress("DEPRECATION")  // before Android 12 it is the only way
    private fun loud(on: Boolean) { audio.isSpeakerphoneOn = on }

    companion object {
        val CALL: AudioAttributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()

        private val WIRED = listOf(AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_USB_HEADSET)
    }
}
