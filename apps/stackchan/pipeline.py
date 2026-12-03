"""Speech-to-speech pipeline assembly for the voice server.

The adapter can either build its own STSPipeline or accept one; we always
build ours so the client contract and intent handling stay in one place:

- Wake words gate microphone speech, not intentional device events. The
  client signals head pats and camera checks as direct invocations carrying
  text or images, while ambient speech always arrives as microphone audio,
  so only audio-bearing turns go through wake-word filtering.
- The configured STT sample rate propagates to the voice recorder, keeping
  recorded WAV headers aligned with the actual microphone rate.
"""

from aiavatar.sts.pipeline import STSPipeline


class DeviceEventAwarePipeline(STSPipeline):
    def is_awake(self, request, last_request_at) -> bool:
        if request.files or (request.text and not request.audio_data):
            return True
        return super().is_awake(request, last_request_at)


def build_pipeline(settings, *, vad, stt, llm, tts, db_path) -> DeviceEventAwarePipeline:
    server_settings = settings["server"]
    return DeviceEventAwarePipeline(
        vad=vad,
        stt=stt,
        llm=llm,
        tts=tts,
        stt_sample_rate=settings["stt"]["sample_rate"],
        wakewords=server_settings["wakewords"],
        wakeword_timeout=server_settings["wakeword_timeout"],
        merge_request_threshold=server_settings["merge_request_threshold"],
        merge_request_prefix=server_settings["merge_request_prefix"],
        timestamp_interval_seconds=server_settings["timestamp_interval_seconds"],
        timestamp_prefix=server_settings["timestamp_prefix"],
        timestamp_timezone=server_settings["timestamp_timezone"],
        db_connection_str=db_path,
        voice_recorder_enabled=settings["recording"]["voice_enabled"],
        voice_recorder_dir=settings["recording"]["voice_dir"],
        invoke_queue_idle_timeout=server_settings["invoke_queue_idle_timeout"],
        invoke_timeout=server_settings["invoke_timeout"],
        use_invoke_queue=server_settings["use_invoke_queue"],
        insert_channel_tag=server_settings["insert_channel_tag"],
        debug=server_settings["debug"],
    )
