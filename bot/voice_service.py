import asyncio
import logging
import os
import re
import tempfile

logger = logging.getLogger(__name__)

try:
    import edge_tts
except ImportError:
    edge_tts = None


def select_voice_for_text(text):
    """Choose a natural Indian Neural voice matching the reply script."""
    if not text:
        return "en-IN-PrabhatNeural"
    if any("\u0c00" <= ch <= "\u0c7f" for ch in text):
        return "te-IN-MohanNeural"
    if any("\u0b80" <= ch <= "\u0bff" for ch in text):
        return "ta-IN-ValluvarNeural"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi-IN-MadhurNeural"
    return "en-IN-PrabhatNeural"


def clean_text_for_tts(text):
    """Strip WhatsApp markdown and raw URLs so spoken audio sounds natural."""
    if not text:
        return ""
    cleaned = re.sub(r"https?://\S+", "", text)
    cleaned = cleaned.replace("*", "").replace("_", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:600]


async def _synthesize_mp3(text, voice, output_path):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_path)


def synthesize_voice_note(text, output_path=None):
    """
    Generate an MP3 voice note for `text` using free Microsoft Edge Neural TTS.
    Returns the MP3 file path on success, or None if unavailable/failed.
    """
    if edge_tts is None:
        logger.info("edge-tts is not installed; skipping voice note synthesis.")
        return None

    spoken_text = clean_text_for_tts(text)
    if not spoken_text:
        return None

    voice = select_voice_for_text(spoken_text)
    target_path = output_path
    if not target_path:
        fd, target_path = tempfile.mkstemp(suffix=".mp3", prefix="ft_tts_")
        os.close(fd)

    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # Run in a fresh thread when called inside an active event loop
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(asyncio.run, _synthesize_mp3(spoken_text, voice, target_path)).result(timeout=15)
        else:
            asyncio.run(_synthesize_mp3(spoken_text, voice, target_path))
        return target_path if os.path.exists(target_path) and os.path.getsize(target_path) > 0 else None
    except Exception as exc:
        logger.warning("TTS voice note synthesis failed: %s", exc)
        if not output_path and os.path.exists(target_path):
            try:
                os.remove(target_path)
            except OSError:
                pass
        return None


def send_voice_note_reply(user_phone, reply_text):
    """
    Synthesize `reply_text` to MP3, upload to Meta Cloud API, and send as a
    WhatsApp audio message. Never raises on failure.
    """
    mp3_path = synthesize_voice_note(reply_text)
    if not mp3_path:
        return None

    try:
        from bot.utils import upload_media_to_meta
        from bot.views import send_whatsapp_message

        media_id = upload_media_to_meta(mp3_path)
        if not media_id:
            return None
        return send_whatsapp_message(
            user_phone,
            "",
            media_id=media_id,
            media_type="audio",
        )
    except Exception as exc:
        logger.warning("Failed to send WhatsApp voice note reply: %s", exc)
        return None
    finally:
        if os.path.exists(mp3_path):
            try:
                os.remove(mp3_path)
            except OSError:
                pass
