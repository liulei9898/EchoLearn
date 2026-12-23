# EchoLearn

**Conversation vocale entièrement hors ligne : reconnaissance de la parole → LLM local → synthèse vocale. Ni cloud, ni clé API.**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [English](README.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · **Français** · [Deutsch](README.de.md)

![Client de bureau EchoLearn](docs/images/fr/client-light.png)

EchoLearn est un assistant vocal de bureau qui tient sur un seul PC Windows : **client PyQt5**, **interface serveur en tkinter** et **service HTTP FastAPI**, plus **TCP / UDP** pour des moteurs comme Unity. La reconnaissance, le dialogue et la synthèse s'exécutent en local : l'audio ne quitte jamais la machine.

---

## Points clés

- **Pipeline 100 % hors ligne** : faster-whisper (STT) → modèle GGUF via llama.cpp → synthèse zero-shot CosyVoice2, avec Piper en solution légère.
- **Trois protocoles, un seul moteur** : HTTP `8000`, TCP `8001`, UDP `8002`, même flux et mêmes trames.
- **Streaming phrase par phrase** : `transcript → reply → (sentence + audio)* → end`, sous-titres et audio en même temps.
- **Export TTS seul** : `POST /api/v1/tts?binary=1` renvoie un WAV sans passer par le LLM.
- **6 voix zero-shot** : ajoutez un extrait de 5 à 20 s dans `assets/voices/voices.yaml` pour créer une voix.
- **Thèmes clair / sombre** côté serveur et client, interface en **8 langues** (zh-CN, zh-TW, en, ja, ko, es, fr, de).
- **Gestionnaire de modèles** : catalogue GGUF recommandé, téléchargement avec reprise (miroir d'abord) et bascule en un clic.
- **Changement de modèles depuis le client** : choisissez le modèle de dialogue et le modèle vocal (CosyVoice2 / Piper) dans la barre du client pour comparer, sans toucher au serveur.
- **Côté serveur** : autotest texte/voix, journal en direct, réduction dans la zone de notification, démarrage automatique du service, mémorisation des réglages.
- **Prêt pour Unity** : clients C# de référence dans [`unity/`](unity).

## Fonctionnement

```mermaid
flowchart LR
    A["Micro / WAV<br/>16 kHz mono PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>reconnaissance"]
    C --> D["LLM GGUF<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["TTS CosyVoice2<br/>repli Piper"]
    E --> F["Lecture côté client<br/>24 kHz PCM16 / WAV"]
```

## Prérequis

| Élément | Recommandation |
|---|---|
| OS | Windows 10/11 (principal). Le serveur HTTP/TCP/UDP fonctionne aussi sous Linux/macOS |
| Python | 3.11 |
| GPU | NVIDIA, 8 Go de VRAM recommandés (4 Go avec un petit modèle ; CPU possible mais lent) |
| Disque | ~10 Go pour tous les modèles |
| Micro | Nécessaire pour le « maintenir pour parler » (facultatif) |

## Installation

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Environnement Python 3.11 (conda ou venv)
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) Dépendances de base
pip install -r requirements.txt

# 3) llama.cpp avec CUDA (wheel précompilé, bien plus rapide que la compilation)
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### Code et dépendances CosyVoice2 (voix naturelle)

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # récupère Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # torch CUDA + dépendances d'exécution
```

> Si vous vous contentez de la voix légère Piper, sautez cette étape et utilisez `config.8gb-lite.yaml`.

### Téléchargement des modèles

| Rôle | Modèle | HuggingFace | Taille |
|---|---|---|---|
| LLM (défaut) | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2,33 Go |
| LLM (minimal) | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0,37 Go |
| LLM | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0,92 Go |
| LLM | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1,80 Go |
| LLM | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4,36 Go |
| LLM | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8,37 Go |
| LLM | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2,23 Go |
| LLM | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1,88 Go |
| STT | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1,6 Go |
| TTS (naturel) | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 Go |
| TTS (léger) | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 Mo |

Deux méthodes :

```bash
# A) une seule commande (miroir hf-mirror d'abord, CosyVoice via ModelScope)
python scripts/download_models.py             # tout
python scripts/download_models.py --only llm  # LLM par défaut uniquement

# B) manuel, aux emplacements suivants
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx (+ .onnx.json)
```

Les modèles **ne sont pas** versionnés (voir `.gitignore`).

## Lancement

```bash
# serveur : HTTP + TCP + UDP (config par défaut : config.8gb.yaml)
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# sous Windows, run_server.bat / run_client.bat fonctionnent aussi
python client/client_qt.py
```

L'interface serveur démarre le service automatiquement (`EchoLearnServer.exe --no-autostart` pour désactiver). Le premier lancement charge les modèles en VRAM : 10 à 60 s.

| Configuration | STT | TTS | VRAM | Usage |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 Go+ | meilleure qualité |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 Go | défaut |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 Go | démarrage rapide, sans CosyVoice |

### Changer de modèle de dialogue

- **GUI** : fenêtre serveur → « Modèle » → « Gérer » → télécharger → « Utiliser ce modèle » → redémarrer le service.
- **CLI** : `--model qwen2.5-3b-instruct-q4km` (id de [`assets/models.yaml`](assets/models.yaml)) ou `--model-path D:/models/xxx.gguf`.
- Le choix est enregistré dans `settings.json` (`llm_model_id` / `llm_model_path`) et remplace `llm.model_path`.

## L'API en une minute

Référence complète (curl / Python / C# / JavaScript) : [`docs/API.md`](docs/API.md).

```bash
# état du service
curl http://127.0.0.1:8000/health

# dialogue texte (JSON + WAV en base64)
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"Bonjour, présente-toi","voice":"female_young"}'

# export TTS seul → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"Bonjour, comment allez-vous ?","voice":"male_calm"}' -o tts.wav

# dialogue vocal en trames streaming
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

Trame streaming (HTTP `?stream=1`, TCP et UDP) : `[longueur meta 4 octets BE][meta JSON UTF-8][payload]`.

## Captures d'écran

| Client · clair | Client · sombre |
|---|---|
| ![client light](docs/images/fr/client-light.png) | ![client dark](docs/images/fr/client-dark.png) |

| Serveur · clair | Serveur · sombre |
|---|---|
| ![server light](docs/images/fr/server-light.png) | ![server dark](docs/images/fr/server-dark.png) |

| Gestionnaire de modèles | Studio TTS |
|---|---|
| ![model manager](docs/images/fr/server-models.png) | ![tts](docs/images/fr/tts-light.png) |

## Générer des exécutables

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe (dossier)
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe (fichier unique)
```

Placez le dossier `models` à côté de `EchoLearnServer.exe` ; les `config*.yaml` et `assets/` sont copiés automatiquement.

## Arborescence

```
EchoLearn/
├─ server/            # pipeline (STT→LLM→TTS), HTTP/TCP/UDP, GUI tkinter, catalogue de modèles
├─ client/            # client PyQt5 + transports + fenêtre d'aide
├─ shared/            # i18n (8 langues), thèmes, réglages locaux
├─ assets/            # chaînes, voix de référence, catalogue, icônes
├─ docs/API.md        # référence HTTP / TCP / UDP avec exemples
├─ unity/             # clients C# de référence (HTTP / TCP)
├─ scripts/           # download_models.py, selftest.py, scripts PyInstaller
├─ config*.yaml       # presets serveur (qualité / 8 Go / léger)
└─ requirements.txt
```

## Crédits

- [Qwen3](https://huggingface.co/Qwen) et [Qwen2.5](https://huggingface.co/Qwen), versions GGUF par [unsloth](https://huggingface.co/unsloth) et [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) et [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) (FunAudioLLM), [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) et [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python), [PyQt5](https://pypi.org/project/PyQt5/), [sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## Licence

[MIT](LICENSE)