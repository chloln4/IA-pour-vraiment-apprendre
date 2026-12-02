"""Parcours complet de l'application avec un LLM simulé (aucun appel réseau)."""
import io

import chatbot

COURSE = (
    "La photosynthèse permet aux plantes de produire du glucose à partir de lumière.\n\n"
    "La chlorophylle est le pigment qui capte l'énergie lumineuse.\n\n"
    "La respiration cellulaire libère l'énergie stockée dans le glucose.\n\n"
    "Les mitochondries sont le siège de la respiration cellulaire."
)


def upload(client, content=COURSE, name="cours.txt"):
    data = {"file": (io.BytesIO(content.encode("utf-8")), name)}
    return client.post("/upload_course", data=data, content_type="multipart/form-data")


def test_accueil_sans_cours(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "insérer un cours" in resp.get_data(as_text=True)


def test_upload_refuse_format_non_supporte(client):
    resp = upload(client, name="cours.docx")
    assert resp.status_code == 400
    assert "PDF ou TXT" in resp.get_json()["error"]


def test_upload_refuse_fichier_vide(client):
    resp = upload(client, content="   ")
    assert resp.status_code == 400
    assert "Aucun texte" in resp.get_json()["error"]


def test_parcours_cours_entier(client):
    assert upload(client).status_code == 200
    assert "chat-window" in client.get("/").get_data(as_text=True)

    client.post("/api/init")
    intent = client.post("/api/detect_intent", json={"user_input": "tout le cours"}).get_json()
    assert intent["intent"] == "tout"

    # Toutes les questions du cours, puis « complete »
    questions = 0
    while True:
        data = client.get("/api/get_question").get_json()
        if data.get("status") == "complete":
            break
        assert data["question"]
        answer = client.post("/api/check_answer", json={"user_answer": "réponse"}).get_json()
        assert answer["mastery"] is True
        questions += 1
        assert questions < 50, "la boucle de questions ne se termine pas"
    assert questions >= 1

    # Exercice final : le cours chargé est bien utilisé et les questions découpées
    exo = client.post("/api/generate_exercise", json={}).get_json()
    assert exo["questions"] == ["Question A ?", "Question B ?"]

    correction = client.post(
        "/api/correct_exercise", json={"user_answer": "x", "question": "Question A ?"}
    )
    assert correction.status_code == 200
    assert correction.get_json()["correction"]


def test_mode_cible_ne_repete_pas_le_meme_passage(client):
    upload(client)
    client.post("/api/init")
    data = client.post("/api/detect_intent", json={"user_input": "la photosynthèse"}).get_json()
    assert data["intent"] == "particulier"
    assert "photosynthèse" in data["keywords"]

    passages = []
    while True:
        q = client.get("/api/get_question").get_json()
        if q.get("status") == "complete":
            break
        passages.append(q["passage"])
        assert len(passages) < 20
    assert len(passages) == len(set(passages)) >= 1


def test_mode_cible_sans_mot_cle_demande_precision(client):
    upload(client)
    client.post("/api/init")
    # Le LLM simulé répond « Aucun. » : la précision doit être redemandée
    clar = client.post("/api/clarify_keywords", json={"user_input": "euh"}).get_json()
    assert clar["step"] == "clarify_keywords"
    ok = client.post("/api/clarify_keywords", json={"user_input": "la photosynthèse"}).get_json()
    assert ok["status"] == "ok" and "photosynthèse" in ok["keywords"]


def test_reset_course(client):
    upload(client)
    assert client.post("/reset_course").get_json()["status"] == "ok"
    assert client.get("/api/get_question").status_code == 400


def test_parse_json_list_tolere_markdown():
    assert chatbot.parse_json_list('```json\n["a", "b"]\n```') == ["a", "b"]
    assert chatbot.parse_json_list("pas de liste") == []
    assert chatbot.parse_json_list("[cassé") == []


def test_init_sans_cle(monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    try:
        chatbot.init()
    except RuntimeError as e:
        assert "MISTRAL_API_KEY" in str(e)
    else:
        raise AssertionError("init() aurait dû échouer sans clé")


def test_demarrage_sans_documents_pedagogiques(monkeypatch, tmp_path):
    class FakeMistral:
        def __init__(self, **kwargs):
            pass

        def invoke(self, *args, **kwargs):
            return "ok"

    monkeypatch.setenv("MISTRAL_API_KEY", "cle-de-test")
    monkeypatch.setattr(chatbot, "ChatMistralAI", FakeMistral)
    monkeypatch.setattr(chatbot, "PEDAGOGICAL_DIR", str(tmp_path))
    chatbot.init()
    assert chatbot.pedagogical_vectorstore is None
    assert chatbot.get_pedagogical_context("pédagogie") == ""
