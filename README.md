---
title: Reachy Conteur
emoji: 📖
colorFrom: yellow
colorTo: blue
sdk: static
pinned: false
license: mit
short_description: Reachy Mini raconte votre livre d'aventure Bôken
tags:
 - reachy_mini
 - reachy_mini_python_app
---

# Reachy Conteur

Reachy Mini devient le troisième joueur de vos parties de **Bôken** : le conteur. Annoncez « on arrive au
lac Maho » et il lit la scène, joue les dialogues avec une voix par personnage et bouge avec l'histoire.

**Le livre n'est pas redistribué ici.** À votre demande, l'application le télécharge sur le
[site officiel de Bôken](https://boken-jrpg.com/guilde), où il est proposé gratuitement. Son texte est extrait sur
votre machine et n'en sort pas. Projet de fan, non officiel, sans lien avec l'éditeur.

> **In English:** a Reachy Mini app that turns the robot into the narrator of the Bôken board game. Say where you
> arrive ("on arrive au lac Maho") and it reads the scene, plays each character with its own voice and moves along.
> It speaks and understands French, runs offline after the first launch, and fetches the adventure book from the
> official Bôken website (the book is not included here).

## Ce que comprend Reachy

Sans mot d'éveil, il réagit à ce qui se passe maintenant dans la partie :

| Les joueurs disent | Reachy |
|---|---|
| « on arrive au lac Maho », « Lac Maho ! » | joue la cinématique (première visite) et annonce ce qu'on peut lire |
| « on va à Babelico » | demande : la tour ou le donjon ? |
| « on parle aux habitants », « on lit la pancarte » | joue ce paragraphe du lieu |
| « oui », « non » | répond à la question qu'il vient de poser |
| « événement 3 » | joue l'événement s'il est débloqué |
| « on révèle la carte rencontre 2 », « on affronte Gonos » | joue la scène d'avant-combat |
| « on a vaincu Gonos » | joue la scène de victoire |
| « annule » | revient à l'état d'avant sa dernière réaction |

Il se tait pour les projets, les questions et les négations : « on ira au lac plus tard », « on va au lac ? ».
Le reste demande son nom : « Reachy, répète », « Reachy, lance deux dés », « Reachy, on est où ? »,
« Reachy, qu'est-ce qu'on peut faire ? », « Reachy, au revoir ».

Il applique les règles du livre : cinématique lue une seule fois, événements accessibles sur invitation,
conditions de lecture confirmées par les joueurs.

## Comment ça marche

```mermaid
flowchart LR
    PDF[PDF officiel] -->|parse| JSON[(Livre structuré)]
    MIC[Micro] --> STT[Whisper] --> INT{Pour Reachy ?}
    INT -->|non| RIEN[Silence]
    INT -->|oui| GAME[Règles du livre et état de la partie]
    JSON --> GAME
    GAME --> TTS[Voix Piper] --> ROBOT[Reachy Mini]
    GAME --> MOVE[Regards et gestes] --> ROBOT
```

Le texte du PDF est désordonné : `parser.py` rétablit l'ordre de lecture et retrouve qui parle grâce aux
polices, aux couleurs et aux positions. Les informations données seulement en image (appâts de la pêche, gains du
casino) sont décrites dans `supplements.yaml`. La reconnaissance vocale et la synthèse tournent en local.

## Utilisation

### Comme application du robot

Installez-la depuis le tableau de bord de Reachy Mini, lancez-la, puis ouvrez la page de réglages
(`http://reachy-mini.local:8042`) et cliquez sur « Télécharger depuis le site de Bôken ». Cette page permet aussi de suivre le texte, de taper une
demande et de passer une lecture. Elle est accessible à toute personne connectée au même réseau.

Au premier lancement, les voix et le modèle de reconnaissance vocale sont téléchargés (environ 350 Mo).

### Depuis un PC

Python 3.11 ou plus récent.

```bash
git clone https://github.com/JulienHeiduk/reachy-conteur.git
cd reachy-conteur
pip install -e ".[pc]"
reachy-conteur parse                  # une seule fois : télécharge et prépare le livre
reachy-conteur prerender              # facultatif : prépare toutes les voix
reachy-conteur play --text --new      # essai au clavier, sans son ni robot
reachy-conteur play --sim             # son sur le PC, sans robot
reachy-conteur play --listen auto     # avec Reachy, en écoute continue
```

Pour utiliser le micro du robot plutôt que celui du PC, mettez `audio.input: robot` dans `config.yaml`.

Pendant une lecture, Ctrl+C passe au paragraphe suivant. La progression est sauvegardée ; `--new` recommence.

## Réglages

Copiez `config.example.yaml` en `config.yaml` (PC) ou `~/.reachy_conteur/config.yaml` (application).

- `rules.heroes: players` : Reachy laisse chaque joueur lire les répliques de Bast ou d'Edel.
- `listen.react: wake_word` : il ne réagit que si on l'appelle par son nom.
- `table` : où regarder pour chaque joueur. `reachy-conteur moves` montre les regards et les gestes.
- `tts.backend` : `piper` (hors ligne, par défaut) ou `edge` (voix plus naturelles, mais le texte lu est envoyé à Microsoft).
- `llm.enabled` : un modèle local (Ollama) répond aux questions, à partir des seuls passages déjà lus.

## Limites

- Reachy n'écoute pas pendant qu'il parle : pour l'interrompre, utilisez la page web ou Ctrl+C.
- Les noms inventés (Heurtebise, Gonos…) sont parfois mal entendus. Le modèle Whisper `small`, utilisé sur PC, les
  reconnaît mieux que `base`, utilisé par défaut dans l'application.
- Il fait confiance aux joueurs pour les cartes et les quêtes.
- Le parseur est réglé sur la mise en page du *Livre d'aventure* de Bôken.

## Développement

```bash
pip install -e ".[dev]" && pytest        # livre factice, aucun texte réel
python scripts/check_listening.py        # écoute, sur votre propre livre
python scripts/build_space.py            # copie propre à publier, sans le livre
```

Publiez toujours `dist/space`, jamais le dossier de travail, qui contient votre PDF.

Code sous licence MIT. `piper-tts`, dont l'application dépend, est sous GPL-3.0.
