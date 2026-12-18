#!/usr/bin/env python3
"""
Jarvis - a voice assistant that understands Hindi, Punjabi and English.

Ears  : ElevenLabs Scribe (speech-to-text, auto-detects language)
Brain : Claude (with tools to open apps/websites, search, take notes)
Voice : ElevenLabs text-to-speech (your chosen voice)

Usage:
  python jarvis.py          press Enter to talk, or type a message
  python jarvis.py --wake   always listening: say "Hey Jarvis", he answers "Haanji Robin"
Say/type "quit" (or tell Jarvis to stop) to exit.
"""
import datetime
import io
import os
import platform
import re
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path

import anthropic
import pygame
import speech_recognition as sr
from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs

load_dotenv()

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")
# eleven_multilingual_v2 handles Hindi well. If Punjabi sounds wrong, try eleven_v3.
TTS_MODEL = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2")
NOTES_FILE = Path(os.getenv("JARVIS_NOTES_FILE", Path.home() / "jarvis_notes.txt"))

for key in ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"):
    if not os.getenv(key):
        sys.exit(f"Missing {key}. Copy .env.example to .env and fill it in.")

claude = anthropic.Anthropic()
eleven = ElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
recognizer = sr.Recognizer()
pygame.mixer.init()

SYSTEM_PROMPT = """You are Jarvis, a friendly personal voice assistant for one person.
- The user speaks Hindi, Punjabi or English (sometimes mixed). Always reply in the
  language the user just used. Write Hindi in Devanagari and Punjabi in Gurmukhi so
  the voice pronounces it correctly. If they mix languages, use their main one.
- Replies are spoken aloud: keep them short and natural (1-3 sentences). No markdown,
  no lists, no emojis.
- When the user asks you to open an app or website, search something, save a note or
  stop, use the matching tool, then confirm briefly.
- When they ask for ideas or advice, give 2-3 concrete, practical suggestions.
- If you can't do something with your tools, say so honestly and offer an alternative.
"""

TOOLS = [
    {
        "name": "open_app",
        "description": "Open an application on the user's computer, e.g. Chrome, Notepad, "
                       "Calculator, VS Code, Spotify, WhatsApp, Terminal.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "App name"}},
            "required": ["name"],
        },
    },
    {
        "name": "open_website",
        "description": "Open a website in the browser, e.g. 'youtube', 'gmail', 'maps', "
                       "or a full URL.",
        "input_schema": {
            "type": "object",
            "properties": {"site": {"type": "string", "description": "Site name or URL"}},
            "required": ["site"],
        },
    },
    {
        "name": "web_search",
        "description": "Search Google in the browser, or search YouTube if youtube=true.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "youtube": {"type": "boolean", "description": "Search YouTube instead"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_time",
        "description": "Get the current local date and time.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_note",
        "description": "Save a note or reminder text to the user's notes file.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "stop_assistant",
        "description": "Shut down Jarvis when the user says goodbye or asks to stop.",
        "input_schema": {"type": "object", "properties": {}},
    },
]

# ---------------------------------------------------------------- actions

SYSTEM = platform.system()  # "Windows", "Darwin" (macOS) or "Linux"

# friendly name -> (Windows, macOS, Linux)
APP_ALIASES = {
    "chrome": ("chrome", "Google Chrome", "google-chrome"),
    "firefox": ("firefox", "Firefox", "firefox"),
    "edge": ("msedge", "Microsoft Edge", "microsoft-edge"),
    "notepad": ("notepad", "TextEdit", "gedit"),
    "calculator": ("calc", "Calculator", "gnome-calculator"),
    "vs code": ("code", "Visual Studio Code", "code"),
    "vscode": ("code", "Visual Studio Code", "code"),
    "spotify": ("spotify", "Spotify", "spotify"),
    "whatsapp": ("whatsapp:", "WhatsApp", "whatsapp-for-linux"),
    "terminal": ("wt", "Terminal", "x-terminal-emulator"),
    "file manager": ("explorer", "Finder", "xdg-open"),
    "explorer": ("explorer", "Finder", "xdg-open"),
    "word": ("winword", "Microsoft Word", "libreoffice --writer"),
    "excel": ("excel", "Microsoft Excel", "libreoffice --calc"),
}

SITE_ALIASES = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "maps": "https://maps.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "github": "https://github.com",
    "drive": "https://drive.google.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "news": "https://news.google.com",
}


def open_app(name: str) -> str:
    key = name.strip().lower()
    target = name.strip()
    if key in APP_ALIASES:
        idx = {"Windows": 0, "Darwin": 1}.get(SYSTEM, 2)
        target = APP_ALIASES[key][idx]
    # Only allow plain app names - never paths or shell characters.
    if not re.fullmatch(r"[\w .+:-]+", target):
        return f"Refused: '{name}' is not a valid app name."
    try:
        if SYSTEM == "Windows":
            subprocess.Popen(["cmd", "/c", "start", "", target])
        elif SYSTEM == "Darwin":
            subprocess.Popen(["open", "-a", target])
        else:
            subprocess.Popen(target.split())
        return f"Opened {name}."
    except Exception as e:  # noqa: BLE001
        return f"Could not open {name}: {e}"


def open_website(site: str) -> str:
    s = site.strip()
    url = SITE_ALIASES.get(s.lower())
    if not url:
        if re.match(r"^https?://", s, re.I):
            url = s
        elif "." in s and " " not in s:
            url = "https://" + s
        else:
            url = "https://www.google.com/search?q=" + urllib.parse.quote(s)
    webbrowser.open(url)
    return f"Opened {url}."


def web_search(query: str, youtube: bool = False) -> str:
    q = urllib.parse.quote(query)
    base = "https://www.youtube.com/results?search_query=" if youtube else "https://www.google.com/search?q="
    webbrowser.open(base + q)
    return f"Searched {'YouTube' if youtube else 'Google'} for: {query}"


def get_time() -> str:
    return datetime.datetime.now().strftime("%A, %d %B %Y, %I:%M %p")


def save_note(text: str) -> str:
    with open(NOTES_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M}] {text}\n")
    return f"Saved note to {NOTES_FILE}."


should_exit = False


def stop_assistant() -> str:
    global should_exit
    should_exit = True
    return "Shutting down."


def run_tool(name: str, args: dict) -> str:
    try:
        if name == "open_app":
            return open_app(args["name"])
        if name == "open_website":
            return open_website(args["site"])
        if name == "web_search":
            return web_search(args["query"], args.get("youtube", False))
        if name == "get_time":
            return get_time()
        if name == "save_note":
            return save_note(args["text"])
        if name == "stop_assistant":
            return stop_assistant()
        return f"Unknown tool {name}"
    except Exception as e:  # noqa: BLE001
        return f"Tool error: {e}"


# ---------------------------------------------------------------- brain

history: list = []


def trim_history(max_len: int = 40) -> None:
    """Keep recent turns, cutting only at a plain user message so tool pairs stay intact."""
    while len(history) > max_len:
        history.pop(0)
        while history and not (history[0]["role"] == "user" and isinstance(history[0]["content"], str)):
            history.pop(0)


def think(user_text: str) -> str:
    history.append({"role": "user", "content": user_text})
    trim_history()
    while True:
        resp = claude.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=500,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=history,
        )
        history.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if b.type == "text").strip()
        results = []
        for block in resp.content:
            if block.type == "tool_use":
                out = run_tool(block.name, block.input)
                print(f"   [tool] {block.name}({block.input}) -> {out}")
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
        history.append({"role": "user", "content": results})


# ---------------------------------------------------------------- ears & voice


def listen() -> str:
    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.5)
        print("🎤 Listening... (speak now)")
        try:
            audio = recognizer.listen(source, timeout=8, phrase_time_limit=25)
        except sr.WaitTimeoutError:
            return ""
    result = eleven.speech_to_text.convert(
        file=io.BytesIO(audio.get_wav_data()),
        model_id="scribe_v1",  # auto-detects Hindi / Punjabi / English
        tag_audio_events=False,
    )
    return (result.text or "").strip()


def speak(text: str) -> None:
    if not text:
        return
    audio = eleven.text_to_speech.convert(
        voice_id=VOICE_ID,
        text=text,
        model_id=TTS_MODEL,
        output_format="mp3_44100_128",
    )
    data = b"".join(audio)
    pygame.mixer.music.load(io.BytesIO(data), "mp3")
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        pygame.time.wait(100)


# ---------------------------------------------------------------- wake word

GREETING = os.getenv("JARVIS_GREETING", "Haanji Robin")
_wake_model = None


def wait_for_wake_word() -> None:
    """Block until 'Hey Jarvis' is heard. Runs fully on your computer (no cloud, no cost)."""
    global _wake_model
    import numpy as np
    import pyaudio
    from openwakeword.model import Model

    if _wake_model is None:
        try:
            import openwakeword
            openwakeword.utils.download_models()  # one-time model download
        except Exception as e:  # noqa: BLE001
            print(f"(wake-word model download skipped: {e})")
        _wake_model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")

    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=16000,
                     input=True, frames_per_buffer=1280)
    try:
        print('👂 Say "Hey Jarvis"...')
        while True:
            frame = np.frombuffer(stream.read(1280, exception_on_overflow=False), dtype=np.int16)
            scores = _wake_model.predict(frame)
            if scores.get("hey_jarvis", 0) > 0.5:
                return
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()


# ---------------------------------------------------------------- main loop


def handle(text: str) -> None:
    print(f"You   : {text}")
    try:
        reply = think(text)
    except Exception as e:  # noqa: BLE001
        print(f"Brain error: {e}")
        return
    print(f"Jarvis: {reply}")
    try:
        speak(reply)
    except Exception as e:  # noqa: BLE001
        print(f"Voice error: {e}")


def run_wake_mode() -> None:
    print('Wake-word mode. Say "Hey Jarvis" then give your command. Ctrl+C to quit.\n')
    while not should_exit:
        wait_for_wake_word()
        speak(GREETING)
        try:
            text = listen()
        except Exception as e:  # noqa: BLE001
            print(f"Mic/STT error: {e}")
            continue
        if text:
            handle(text)
        else:
            print("(didn't catch anything)")
    print("Goodbye!")


def run_push_to_talk() -> None:
    print("Jarvis is ready. Press Enter to talk, or type a message. Type 'quit' to exit.\n")
    speak("Namaste! Main Jarvis hoon. Bataiye, main aapki kya madad karoon?")
    while not should_exit:
        typed = input("> ").strip()
        if typed.lower() in {"quit", "exit"}:
            break
        try:
            text = typed or listen()
        except Exception as e:  # noqa: BLE001
            print(f"Mic/STT error: {e}")
            continue
        if text:
            handle(text)
        else:
            print("(didn't catch anything)")
    print("Goodbye!")


def main() -> None:
    if "--wake" in sys.argv:
        run_wake_mode()
    else:
        run_push_to_talk()


if __name__ == "__main__":
    main()
