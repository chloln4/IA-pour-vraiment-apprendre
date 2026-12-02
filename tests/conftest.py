import os
import sys

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "chatbot"))

import chatbot  # noqa: E402


class FakeLLM:
    """Remplace Mistral : renvoie une réponse choisie selon le contenu du prompt."""

    def __init__(self):
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if "Réponds uniquement par \"tout\" ou \"particulier\"" in prompt:
            return "particulier" if "photosynthèse" in prompt else "Tout."
        if "Extrait de manière concise les mots-clés" in prompt:
            return "photosynthèse, chlorophylle" if "photosynthèse" in prompt else "Aucun."
        if "évaluer si cet extrait est pertinent" in prompt:
            return "oui"
        if "Évalue la compréhension" in prompt:
            return "oui"
        if "liste JSON" in prompt:
            return '```json\n["Question A ?", "Question B ?"]\n```'
        if "Créer un exercice" in prompt:
            return "### Exercice\n1. Question A ?\n2. Question B ?"
        if "Formule **une seule question" in prompt:
            return "Quel est le rôle de la chlorophylle ?"
        return "Réponse correcte."


@pytest.fixture
def fake_llm(monkeypatch):
    llm = FakeLLM()
    monkeypatch.setattr(chatbot, "ask_llm", llm)
    monkeypatch.setattr(chatbot, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    chatbot.reset_memory()
    return llm


@pytest.fixture
def client(fake_llm, tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.setitem(app_module.app.config, "UPLOAD_FOLDER", str(tmp_path))
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c
    app_module.current_course_text = None
    app_module.current_vectorstore = None
    app_module.current_chunks = None
