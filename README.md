---
title: Reachy Conteur
emoji: 📖
colorFrom: yellow
colorTo: blue
sdk: static
pinned: false
license: mit
short_description: Reachy Mini narrates your Bôken board game
tags:
 - reachy_mini
 - reachy_mini_python_app
---

# Reachy Conteur

Reachy Mini becomes the third player in your **Bôken** games: the narrator. Say where you arrive
("on arrive au lac Maho") and it reads the scene, plays each character with its own voice, and moves along with
the story.

Reachy speaks and understands **French**, the language of the adventure book.

**The book is not redistributed here.** When you ask for it, the app downloads it from the
[official Bôken website](https://boken-jrpg.com/guilde), where it is offered for free. Its text is extracted on your
machine and stays there. This is an unofficial fan project, not affiliated with the publisher.

## What Reachy understands

It reacts to what is happening in the game right now, with no wake word:

| Players say | Reachy |
|---|---|
| "On arrive au lac Maho" (we arrive at Lake Maho), "Lac Maho !" | plays the opening scene on the first visit, then says what can be read there |
| "On va à Babelico" (we go to Babelico) | asks which one: the tower or the dungeon? |
| "On parle aux habitants" (we talk to the villagers), "On lit la pancarte" (we read the sign) | plays that passage |
| "Oui", "Non" | takes it as the answer to the question it just asked |
| "Événement 3" | plays the event, if it is unlocked |
| "On révèle la carte rencontre 2" (we reveal encounter card 2), "On affronte Gonos" (we fight Gonos) | plays the scene before the fight |
| "On a vaincu Gonos" (we defeated Gonos) | plays the victory scene |
| "Annule" (undo) | goes back to before its last reaction |

It stays silent for plans, questions and negations, such as "On ira au lac plus tard" (we'll go to the lake later)
or "On va au lac ?" (shall we go to the lake?).

Everything else needs its name: "Reachy, répète" (repeat), "Reachy, lance deux dés" (roll two dice),
"Reachy, on est où ?" (where are we?), "Reachy, qu'est-ce qu'on peut faire ?" (what can we do?),
"Reachy, au revoir" (goodbye).

It follows the book's own rules: opening scenes are read only once, events must be unlocked by another passage, and
players confirm any reading conditions.

## How it works

```mermaid
flowchart LR
    PDF[Official PDF] -->|parse| JSON[(Structured book)]
    MIC[Microphone] --> STT[Whisper] --> INT{Meant for Reachy?}
    INT -->|no| QUIET[Silence]
    INT -->|yes| GAME[Book rules and game state]
    JSON --> GAME
    GAME --> TTS[Piper voices] --> ROBOT[Reachy Mini]
    GAME --> MOVE[Gaze and gestures] --> ROBOT
```

The text inside the PDF is out of order. `parser.py` restores the reading order and works out who is speaking from
the fonts, colors and positions. Information that the book only shows as pictures (fishing baits, casino payouts) is
described in `supplements.yaml`. Speech recognition and speech synthesis both run locally.

## Usage

### Which setup should I choose?

There are two ways to play. The story, the voices and the rules are the same; what changes is which computer does
the work.

| | App on Reachy | From a PC |
|---|---|---|
| **Runs on** | Reachy's own computer | Your PC, which controls Reachy over Wi-Fi |
| **Pros** | No PC needed during the game<br>Installs from the dashboard, no command line<br>Web page to follow the story, type a request or skip | Faster reactions<br>Recognizes invented names better (larger speech model)<br>Can be tried without a robot |
| **Cons** | Slower to understand what you say<br>Long pauses between sentences until the voices are prepared<br>Recognizes invented names less well | The PC must stay on, on the same network as Reachy<br>Requires Python and a few commands<br>No web page: you type and skip in the terminal |
| **Best for** | Playing without a computer at the table | The smoothest game, or trying the project out |

**Recommended:** if you have a PC, use it once to prepare the voices and send them to the app with `send-voices`.
You then play without the PC, and without the long pauses between sentences.

Use one setup at a time: stop the app on Reachy before playing from the PC.

### App on Reachy

Install it from the Reachy Mini dashboard and start it. Then open its settings page
(`http://reachy-mini.local:8042`) and click "Télécharger depuis le site de Bôken" to download the book. You can also
use this page to follow the text, type a request or skip a reading. Anyone on the same network can open it.

On first launch, the app downloads the voices and the speech recognition model (about 350 MB).

**Does Reachy hear you?** Its antennas rise when it hears a voice. The page shows whether it is listening, the last
sentence it heard, and whether it thought you were talking to each other. Start with "Reachy" to speak to it directly.

**Prepare the voices before you play.** The robot's computer is slow at creating speech, so it prepares every sentence
in advance while nobody is talking. That takes a long time; the page shows the progress. If you have a PC, it is much
faster to prepare them there and send them to Reachy, with the app running (see the PC installation below):

```bash
reachy-conteur parse
reachy-conteur send-voices
```

### From a PC

Stop the app on Reachy first if it is running. Requires Python 3.11 or later.

```bash
git clone https://github.com/JulienHeiduk/reachy-conteur.git
cd reachy-conteur
pip install -e ".[pc]"
reachy-conteur parse                  # once: downloads and prepares the book
reachy-conteur prerender              # optional: prepares all the voices in advance
reachy-conteur play --text --new      # try it with the keyboard, no sound or robot
reachy-conteur play --sim             # sound on the PC, no robot
reachy-conteur play --listen auto     # with Reachy, listening continuously
```

To use the robot's microphones instead of the PC's, set `audio.input: robot` in `config.yaml`.

Press Ctrl+C during a reading to skip it. Progress is saved; `--new` starts a new game.

## Settings

Copy `config.example.yaml` to `config.yaml` (PC) or `~/.reachy_conteur/config.yaml` (robot app).

- `rules.heroes: players`: Reachy lets each player read the lines of their own hero, Bast or Edel.
- `listen.react: wake_word`: Reachy only reacts when called by name.
- `table`: where Reachy looks for each player. Run `reachy-conteur moves` to see the gazes and gestures.
- `tts.backend`: `piper` (offline, the default) or `edge` (more natural voices, but the text is sent to Microsoft).
- `llm.enabled`: a local model (Ollama) answers questions, using only the passages already read.

## Limitations

- Reachy does not listen while it speaks. To interrupt it, use the web page or Ctrl+C.
- Invented names (Heurtebise, Gonos...) are sometimes misheard. The `small` Whisper model, used on a PC, recognizes
  them better than `base`, the robot app's default.
- It trusts the players about cards and quests.
- The parser is tuned to the layout of the Bôken adventure book.

## Development

```bash
pip install -e ".[dev]" && pytest        # uses an invented book, no real text
python scripts/check_listening.py        # listening test, on your own copy of the book
python scripts/build_space.py            # clean copy to publish, without the book
```

Always publish `dist/space`, never the working folder, which may contain the book.

The code is under the MIT license. `piper-tts`, which the app depends on, is under GPL-3.0.
