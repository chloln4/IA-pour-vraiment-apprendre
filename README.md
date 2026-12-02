# PRONTO 21 : IA pour vraiment apprendre

## Présentation du projet

L'objectif du projet est de permettre à un étudiant d'interagir avec un chatbot pour apprendre efficacement son cours. Le chatbot s'appuie sur le LLM de MistralAI pour générer des questions, corriger les réponses et proposer des exercices adaptés. Le projet met l'accent sur la compréhension réelle des notions, et non sur la simple restitution de connaissances.

## Structure du code

- **chatbot/** : dossier principal de l'application
  - **doc_rag/** : documents de méthodes pédagogiques utilisés pour le RAG (Retrieval Augmented Generation). Non fournis (droits d'auteur) : la liste et les liens sont dans `chatbot/doc_rag/README.md`
  - **static/** : fichiers CSS et JavaScript du site
  - **templates/** : pages HTML du site
  - **uploaded_courses/** : cours déposés via le site (créé au lancement, non versionné)
  - **app.py** : routes Flask du site (point d'entrée)
  - **chatbot.py** : fonctions d'interaction avec le LLM de Mistral et de recherche dans le cours
  - **requirements.txt** : bibliothèques Python nécessaires
  - **.env.example** : modèle du fichier `.env` contenant la clé API Mistral (le `.env` n'est jamais commité)
- **tests/** : tests automatiques (le LLM est simulé, aucune clé n'est nécessaire)

## Installation

Prérequis : **Python 3.12** et une clé API Mistral (à créer sur https://console.mistral.ai/api-keys).

1. Créez un environnement virtuel et installez les dépendances (PyTorch est inclus : prévoir quelques minutes et environ 1 Go) :
   ```
   python -m venv .venv
   .venv\Scripts\activate           # Windows
   source .venv/bin/activate         # macOS / Linux
   pip install -r chatbot/requirements.txt
   ```
2. Créez le fichier `chatbot/.env` à partir du modèle et renseignez-y votre clé :
   ```
   cp chatbot/.env.example chatbot/.env
   ```

3. (Facultatif) Téléchargez les documents pédagogiques listés dans `chatbot/doc_rag/README.md` et placez-les dans `chatbot/doc_rag/`. Sans eux, le chatbot fonctionne mais sans références de méthode pédagogique.

## Utilisation du site

1. Lancez l'application :
   ```
   python chatbot/app.py
   ```
   Au premier lancement, le modèle d'embeddings `all-MiniLM-L6-v2` (environ 90 Mo) est téléchargé. La clé Mistral est vérifiée au démarrage : si elle manque ou est refusée, l'application s'arrête avec un message explicite.
2. Quand « Application prête » s'affiche, ouvrez [http://127.0.0.1:5000](http://127.0.0.1:5000) dans votre navigateur.
3. Déposez un cours au format PDF ou TXT (un PDF scanné sans texte est refusé : il faut d'abord le passer à l'OCR).
4. Indiquez si vous voulez réviser tout le cours ou une partie précise, puis répondez aux questions.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest tests
```

### Fonctionnement du chatbot

Le chatbot propose deux modes de fonctionnement :
- **Mode ciblé** : L'utilisateur peut demander de réviser une partie précise du cours (ex : "Pose-moi une question sur la transformée de Fourier"). Le chatbot identifie la section correspondante et génère une question adaptée.
- **Mode non ciblé** : Le chatbot parcourt l'ensemble du cours, pose des questions sur chaque partie, puis propose une série d'exercices simples (questions ou QCM) pour vérifier la compréhension globale.

## Auteurs

- Aleian Nada
- Aubou Chrissy
- Fomba Kani
- Gingelwein Cyprien
- Le Niniven Chloé

## Encadrant du projet

- Gilliot Jean-Marie

## Licence

Ce projet est mis à disposition sous la licence Creative Commons BY-NC-SA 4.0

Vous êtes libre de partager et d’adapter le code, à condition de citer les auteurs, de ne pas en faire un usage commercial, et de le redistribuer sous la même licence.
