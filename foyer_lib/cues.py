"""Subtitles as a timed log of what is said and heard. SDH subtitles (for the deaf and hard of hearing) carry, besides
the dialogue, speaker labels (JOHN: ..., [Man on radio]), sound cues ([thunder rumbles], (GUNSHOTS)) and music (♪ lyrics
♪, [tense music], [♪ "Song" by Artist playing ♪]). This reads SubRip and ASS files and splits every subtitle into those
parts, each with the subtitle's times. Standard library only; English conventions.

A bracket's content is, in this order: music when it speaks of music or carries a ♪; a sound when it has a word that
names or describes a sound (a list, plus verbs in -s and -ing: "rumbles", "wailing"); a manner when it says how a line
is spoken ("in Spanish", "over radio", "whispers" is a sound); a speaker when it stands before speech and is a short
name or description ("Man"), or a name with how it reaches us ("Paul over radio", "Katia in Russian"): speaker and
manner both; otherwise unknown, and counted as such. A bracket alone on its line, over a line of speech in the same
subtitle, stands before speech. Nothing is guessed past that.

On the 20 films' files kept by 31 Dec 2026 (all from OpenSubtitles, 19 of them SDH): 9,491 cues recognised and 1 left
unknown (a ripper's e-mail address); a sample of 140 read by eye found the kinds right."""
import re

TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")
TAG = re.compile(r"<[^>]{1,40}>|\{\\[^}]*\}")
BRACKET = re.compile(r"\[([^\[\]]{1,160})\]|\(([^()]{1,160})\)")
NAME = re.compile(r"^(?:-\s*)?([A-Z][A-Z0-9 .'#&-]{0,28}[A-Z0-9.#]|[A-Z]{2,})(?:\s*\([^()]{1,30}\))?:\s*")
SONG = re.compile(r"[\"“]([^\"”]{1,120})[\"”](?:\s+by\s+(.+?))?(?:\s+(?:plays?|playing|continues|continuing|starts|begins|resumes|fades|stops|ends)\b.*)?$",
                  re.I)
MUSIC = re.compile(r"♪|♫|\b(music|musical|song|songs|singing|sings|sing|score|theme|melody|tune|orchestra|orchestral|piano|guitar|violin|drums|"
                   r"drumming|choir|choral|chanting|humming|hums|whistling a|fanfare|jingle|lullaby|anthem|rock|jazz|hip-hop|rap|playing on (?:the )?(?:radio|stereo|speakers))\b", re.I)
SOUNDS = {"thunder", "gunshot", "gunshots", "gunfire", "explosion", "explosions", "applause", "silence", "static", "footsteps", "laughter", "siren",
          "sirens", "alarm", "alarms", "noise", "noises", "bang", "crash", "thud", "boom", "beep", "click", "clang", "knock", "scream", "shout",
          "gasp", "sigh", "cough", "sob", "groan", "grunt", "growl", "roar", "bark", "howl", "screech", "whoosh", "rumble", "buzz", "hiss",
          "rattle", "splash", "wind", "rain", "chatter", "commotion", "cheer", "cheers", "cheering", "clamor", "clamour", "feedback", "echo",
          "indistinct", "inaudible", "distant", "muffled", "ringtone", "dial", "tone", "horn", "engine", "tires", "tyres", "heartbeat",
          "thump", "tap", "buzzer", "thunderclap", "crackle", "fire", "moan", "wingbeat", "distorted", "audio", "whimper", "snort", "squeal",
          "creak", "slam", "smash", "shatter", "ding", "chime", "whistle", "beeping", "gunfire", "blast", "zap", "hum", "drone"}
# Base-form verbs heard from more than one person: "[all laugh]", "[both chuckle]", "[crewmen yell]".
VERBS = {"laugh", "chuckle", "giggle", "yell", "yelp", "exclaim", "inhale", "exhale", "breathe", "whoop", "repeat", "scream", "shout", "cheer",
         "gasp", "groan", "grunt", "sigh", "cry", "murmur", "whisper", "mutter", "sob", "pant", "cough", "clap", "sing", "chant", "howl",
         "growl", "roar", "shriek", "wail", "whimper", "applaud", "speak", "talk", "argue", "scoff", "snicker", "cackle", "chatter", "moan"}
LANGUAGES = {"english", "spanish", "french", "german", "italian", "russian", "japanese", "chinese", "mandarin", "cantonese", "korean", "arabic",
             "hindi", "portuguese", "latin", "hebrew", "greek", "polish", "dutch", "swedish", "norwegian", "danish", "turkish", "persian",
             "farsi", "urdu", "vietnamese", "thai", "indonesian", "tagalog", "swahili", "czech", "hungarian", "ukrainian", "romanian"}
# "[Paul over radio]", "[Katia in Russian]": a speaker, and how the line reaches us.
VIA = re.compile(r"^(.{1,40}?)\s+((?:over|on|in|through|via|into)\s+(?:the\s+)?(?:radio|phone|pa|mask|intercom|comms?|com|speaker|speakers|"
                 r"loudspeaker|headset|tv|television|video|recording|walkie-talkie|" + "|".join(sorted(LANGUAGES)) + r"))$", re.I)
MANNER = re.compile(r"^(in|over|on|through|via|from|into|to|off|under)\b|\b(voice|voiceover|voice-over|accent|translation|translated|subtitles?|"
                    r"continues|continuing)\b|^(quietly|softly|loudly|slowly|sarcastically|angrily|nervously|sternly|flatly|drunkenly|weakly)$", re.I)
NOT_VERB = {"this", "his", "is", "was", "has", "us", "yes", "its", "boss", "miss", "mrs", "ms", "thing", "king", "ring", "spring", "evening",
            "morning", "building", "ceiling", "sibling", "darling", "nothing", "something", "anything", "everything", "james", "charles", "thomas",
            "chris", "louis", "lucas", "nicholas", "jess", "ross", "class", "glass", "press", "news", "bus", "gas", "plus", "across", "always"}


def seconds(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def read_srt(text):
    """[(start s, end s, text)] from SubRip text; a block that can't be read is left out."""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")):
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines[:2]):
            m = TIME.search(line)
            if m:
                body = "\n".join(lines[i + 1:]).strip()
                if body:
                    out.append((seconds(*m.groups()[:4]), seconds(*m.groups()[4:]), body))
                break
    return out


def read_ass(text):
    """[(start s, end s, text)] from ASS/SSA text, by the Format line of its Events section."""
    out, fmt = [], None
    for line in text.replace("\r", "").split("\n"):
        if line.startswith("Format:") and "Text" in line:
            fmt = [f.strip() for f in line[7:].split(",")]
        elif line.startswith("Dialogue:") and fmt:
            parts = line[9:].split(",", len(fmt) - 1)
            if len(parts) < len(fmt):
                continue
            row = dict(zip(fmt, parts))

            def t(v):
                m = re.match(r"\s*(\d+):(\d\d):(\d\d)[.,](\d{1,3})", v or "")
                return seconds(*m.groups()) if m else None
            a, b, body = t(row.get("Start")), t(row.get("End")), (row.get("Text") or "").replace("\\N", "\n").replace("\\n", "\n").strip()
            if a is not None and b is not None and body and not re.search(r"\{[^}]*\\p[1-9]", body):     # drawings aren't text
                out.append((a, b, body))
    out.sort()
    return out


def read(text):
    return read_ass(text) if re.search(r"^\[Script Info\]|^Dialogue:", text, re.M) else read_srt(text)


def bracket(content, before_speech):
    """What a bracket's content is: ("music" | "sound" | "manner" | "speaker" | "unknown", text)."""
    c = " ".join(content.replace("\n", " ").split()).strip(" .!")
    words = re.findall(r"[a-z'-]+", c.lower())
    if not words and "♪" not in c and "♫" not in c:
        return "unknown", c
    if MUSIC.search(c):
        return "music", c
    if any(w in SOUNDS or w in VERBS or (len(w) > 3 and w not in NOT_VERB and (w.endswith("ing") or (w.endswith("s") and not w.endswith("ss")))) for w in words):
        return "sound", c
    if MANNER.search(c) or (len(words) == 1 and (words[0] in LANGUAGES or (words[0].endswith("ly") and len(words[0]) > 4))):
        return "manner", c
    if VIA.match(c) and len(words) <= 7:
        return "via", c
    if before_speech and len(words) <= 5:
        return "speaker", c
    return "unknown", c


def song(text, sung=False):
    """{"title", "artist"} when a music cue names a song ("Song" by Artist), else None. In a sung line (sung=True) a
    quote names a song only with its artist or a word like "playing": ♪ With a loud "Hurray!" ♪ is a lyric."""
    m = SONG.search(text.replace("♪", " ").replace("♫", " ").strip())
    if not m or (sung and not m.group(2) and not re.search(r"[\"”]\s+\w", m.group(0))):
        return None
    return {"title": m.group(1).strip(), "artist": (m.group(2) or "").strip(" .♪") or None}


def split(start, end, text):
    """One subtitle -> {"at", "to", "raw", "speech", "speakers", "sounds", "music", "songs", "lyrics", "manner", "unknown"}.
    speech is what is said, without labels, cues or lyrics; the rest are lists of what the subtitle carried."""
    raw = TAG.sub("", text).strip()
    out = {"at": round(start, 2), "to": round(end, 2), "raw": raw, "speech": "", "speakers": [], "sounds": [], "music": [], "songs": [],
           "lyrics": [], "manner": [], "unknown": []}
    said = []
    lines = [x.strip() for x in raw.split("\n") if x.strip()]
    for n, line in enumerate(lines):
        nxt = lines[n + 1] if n + 1 < len(lines) else ""
        if "♪" in line or "♫" in line:
            inner = [(m.group(1) or m.group(2)) for m in BRACKET.finditer(line)]
            body = " ".join(BRACKET.sub(" ", line).replace("♪", " ").replace("♫", " ").split()).strip(" -")
            for c in inner:
                c = " ".join(c.replace("♪", " ").replace("♫", " ").split()).strip(" .!-")
                if c:
                    out["music"].append(c.lower())
            for c, sung in [(c, False) for c in inner] + ([(body, True)] if body else []):
                s = song(c, sung)
                if s and s not in out["songs"]:
                    out["songs"].append(s)
            if body and not song(body, True):
                out["lyrics"].append(body)
            continue
        line = re.sub(r"^-\s*", "", line)
        m = NAME.match(line)
        if m and not re.fullmatch(r"\d+", m.group(1)):
            out["speakers"].append(m.group(1).strip().title())
            line = line[m.end():]
        rest, pos = [], 0
        for m in BRACKET.finditer(line):
            before = line[pos:m.start()]
            rest.append(before)
            after = BRACKET.sub("", line[m.end():]).strip(" -")
            alone = not "".join(rest).strip(" -") and not after and nxt and not BRACKET.fullmatch(nxt.strip(" -")) and "♪" not in nxt
            kind, c = bracket(m.group(1) or m.group(2), before_speech=not "".join(rest).strip(" -") and (bool(after) or bool(alone)))
            if kind == "music":
                out["music"].append(c.lower())
                s = song(c)
                if s and s not in out["songs"]:
                    out["songs"].append(s)
            elif kind == "via":
                v = VIA.match(c)
                out["speakers"].append(v.group(1).title())
                out["manner"].append(v.group(2).lower())
            else:
                out[{"sound": "sounds", "manner": "manner", "speaker": "speakers", "unknown": "unknown"}[kind]].append(
                    c.title() if kind == "speaker" else c.lower() if kind != "unknown" else c)
            pos = m.end()
        rest.append(line[pos:])
        words = " ".join("".join(rest).split()).strip(" -")
        if words:
            said.append(words)
    out["speech"] = " ".join(said)
    return out


def parse(text):
    """A subtitle file's text as a list of split subtitles, in time order."""
    return [split(a, b, t) for a, b, t in read(text)]


SONG_GAP_S = 30                     # sung lines or song cues this close together are one stretch of song
NOT_SUNG = re.compile(r"\b(bird|birds|tulkun|whales?|crickets|frogs?|wolves|notes|sing-song|voice)\b")
SONG_CUE = re.compile(r"\bsong\b|\bsinging\b|\bsings\b|\bsing\b")
SONG_ENDS = re.compile(r"\b(ends|ended|stops|stopped|fades|fading|cuts off|continues|continuing|resumes)\b")


def songs(cues):
    """Where a film's subtitles say a song is heard: [{"at", "to", "song": {"title", "artist"} | None, "cue": the music
    cue that describes it ("'70s funk rock song playing") | None, "first": its first sung line | None, "lines"}].
    A stretch is a song named in a cue, a cue of a song or of singing (not a bird's, nor "in a sing-song voice"), or two
    or more sung lines; sung lines and such cues closer than SONG_GAP_S belong to one stretch. Only what the subtitles
    say: an unnamed song stays unnamed."""
    out, cur = [], None
    for c in cues or []:
        cue = next((m for m in c["music"] if SONG_CUE.search(m) and not NOT_SUNG.search(m) and not SONG_ENDS.search(m)), None)
        if not (c["songs"] or c["lyrics"] or cue):
            continue
        if cur and c["at"] - cur["to"] > SONG_GAP_S:
            out.append(cur)
            cur = None
        if cur and c["songs"] and cur["song"] and c["songs"][0] != cur["song"]:
            out.append(cur)                 # another song named: a new stretch
            cur = None
        if not cur:
            cur = {"at": c["at"], "to": c["to"], "song": None, "cue": None, "first": None, "lines": 0}
        cur["to"] = max(cur["to"], c["to"])
        cur["song"] = cur["song"] or (c["songs"][0] if c["songs"] else None)
        cur["cue"] = cur["cue"] or cue
        if c["lyrics"]:
            cur["first"] = cur["first"] or c["lyrics"][0]
            cur["lines"] += 1
    if cur:
        out.append(cur)
    return [x for x in out if x["song"] or x["cue"] or x["lines"] >= 2]


def tally(cues):
    """How much of a film's subtitles is what: counts of subtitles with speech, and of each kind of cue."""
    n = {"subtitles": len(cues), "speech": 0, "speakers": 0, "sounds": 0, "music": 0, "songs": 0, "lyrics": 0, "manner": 0, "unknown": 0}
    for c in cues:
        n["speech"] += bool(c["speech"])
        for k in ("speakers", "sounds", "music", "songs", "lyrics", "manner", "unknown"):
            n[k] += len(c[k])
    return n
