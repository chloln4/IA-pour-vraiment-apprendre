import os

from cachelib.file import FileSystemCache
from flask import Flask, jsonify, render_template, request, session
from flask_session import Session
from werkzeug.utils import secure_filename

import chatbot
from chatbot import (
    BASE_DIR, SUPPORTED_EXTENSIONS,
    load_course, create_vectorstore,
    generate_question, check_answer, evaluate_mastery,
    append_to_raw_history,
    extract_revision_intent, extract_keywords, correct_exercise,
    split_questions, generate_exercise, pertinence,
)

app = Flask(__name__)
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploaded_courses")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 Mo

app.secret_key = os.urandom(24)
app.config["SESSION_TYPE"] = "cachelib"
app.config["SESSION_CACHELIB"] = FileSystemCache(os.path.join(BASE_DIR, ".flask_session"), threshold=500)
Session(app)

# Cours actuellement chargé (application locale, un seul utilisateur à la fois)
current_course_text = None
current_vectorstore = None
current_chunks = None


def normalize_keywords(keywords):
    """Renvoie "" si le LLM n'a pas trouvé de mots-clés ("aucun", "Aucun.", ...)."""
    cleaned = (keywords or "").strip().strip(".!\"'").strip()
    return "" if cleaned.lower() in ("", "aucun") else cleaned


def course_excerpt(query, k=2):
    """Passages du cours les plus proches de la requête (pour corriger un exercice)."""
    if current_vectorstore is None or not query:
        return ""
    return "\n".join(doc.page_content for doc in current_vectorstore.similarity_search(query, k=k))


@app.route("/")
def home():
    # Si un cours est chargé, on affiche le chat ; sinon la page d'accueil
    if session.get("course_loaded") and current_chunks:
        return render_template("index.html")
    return render_template("accueil.html")


@app.route("/api/init", methods=["POST"])
def init_conversation():
    """Réinitialise la conversation en gardant le cours chargé"""
    course_loaded = session.get("course_loaded", False)
    session.clear()
    session["course_loaded"] = course_loaded
    session["current_index"] = 0
    session["seen_passages"] = []
    chatbot.reset_memory()
    return jsonify({"status": "ok"})


@app.route("/upload_course", methods=["POST"])
def upload_course():
    global current_course_text, current_vectorstore, current_chunks
    if "file" not in request.files:
        return jsonify({"error": "Aucun fichier envoyé"}), 400

    file = request.files["file"]
    filename = secure_filename(file.filename or "")
    if not filename:
        return jsonify({"error": "Nom de fichier invalide"}), 400
    if not filename.lower().endswith(SUPPORTED_EXTENSIONS):
        return jsonify({"error": "Format non supporté : déposez un fichier PDF ou TXT."}), 400

    filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file.save(filepath)

    try:
        course_text = load_course(filepath)
    except Exception as e:
        return jsonify({"error": f"Impossible de lire le fichier : {e}"}), 400
    if not course_text.strip():
        return jsonify({
            "error": "Aucun texte trouvé dans ce fichier. S'il s'agit d'un PDF scanné, "
                     "il faut d'abord le convertir en texte (OCR)."
        }), 400

    current_course_text = course_text
    current_vectorstore, current_chunks = create_vectorstore(course_text)
    chatbot.reset_memory()

    session.clear()
    session["course_loaded"] = True
    return jsonify({"status": "ok"})


@app.route("/reset_course", methods=["POST"])
def reset_course():
    global current_course_text, current_vectorstore, current_chunks
    current_course_text = None
    current_vectorstore = None
    current_chunks = None
    chatbot.reset_memory()

    session.clear()
    session["course_loaded"] = False
    return jsonify({"status": "ok"})


@app.route("/api/detect_intent", methods=["POST"])
def detect_intent():
    data = request.get_json(silent=True) or {}
    user_input = data.get("user_input", "")

    intent = extract_revision_intent(user_input)
    session["intent"] = intent
    session["keywords"] = ""
    session["current_index"] = 0
    session["seen_passages"] = []

    if intent == "particulier":
        keywords = normalize_keywords(extract_keywords(user_input))
        if not keywords:
            session["step"] = "clarify_keywords"
            return jsonify({
                "step": "clarify_keywords",
                "message": "Quelle partie spécifique souhaitez-vous réviser ?",
            })
        session["keywords"] = keywords

    session["step"] = "generate_question"
    return jsonify({"intent": intent, "keywords": session["keywords"]})


@app.route("/api/clarify_keywords", methods=["POST"])
def clarify_keywords():
    data = request.get_json(silent=True) or {}
    user_input = data.get("user_input", "")

    keywords = normalize_keywords(extract_keywords(user_input))
    if not keywords:
        return jsonify({
            "step": "clarify_keywords",
            "message": "Je n'ai pas compris. Pouvez-vous reformuler ?",
        })

    session["keywords"] = keywords
    session["step"] = "generate_question"
    return jsonify({"status": "ok", "keywords": keywords})


def next_passage_all():
    """Mode « tout » : prochain passage pertinent du cours, dans l'ordre."""
    index = session.get("current_index", 0)
    while index < len(current_chunks):
        candidate = current_chunks[index]
        index += 1
        if pertinence(candidate):
            session["current_index"] = index
            return candidate
    session["current_index"] = index
    return None


def next_passage_targeted():
    """Mode « particulier » : passage proche des mots-clés, pas encore travaillé."""
    seen = session.get("seen_passages", [])
    for doc in current_vectorstore.similarity_search(session["keywords"], k=5):
        if doc.page_content not in seen:
            session["seen_passages"] = seen + [doc.page_content]
            return doc.page_content
    return None


@app.route("/api/get_question", methods=["GET"])
def get_question():
    try:
        if not current_chunks:
            return jsonify({"error": "Aucun cours chargé"}), 400
        if "intent" not in session:
            return jsonify({"error": "Intention non détectée"}), 400

        if session["intent"] == "tout":
            passage = next_passage_all()
        else:
            if not session.get("keywords"):
                return jsonify({"error": "Mots-clés manquants"}), 400
            passage = next_passage_targeted()

        if not passage:
            return jsonify({"status": "complete"})

        question = generate_question(passage)
        session["current_passage"] = passage
        return jsonify({"passage": passage, "question": question})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/check_answer", methods=["POST"])
def check_answer_route():
    try:
        data = request.get_json(silent=True) or {}
        user_answer = data.get("user_answer", "")
        passage = session.get("current_passage")
        if not passage:
            return jsonify({"error": "Aucun passage en cours"}), 400

        correction = check_answer(user_answer, passage)
        mastery = evaluate_mastery(user_answer, passage, correction)
        # Si la réponse n'est pas maîtrisée, l'interface redemande la même question
        return jsonify({"correction": correction, "mastery": mastery})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/append_history", methods=["POST"])
def append_history():
    data = request.get_json(silent=True) or {}
    if "role" not in data or "content" not in data:
        return jsonify({"error": "Champs role et content requis"}), 400
    append_to_raw_history(data["role"], data["content"])
    return jsonify({"status": "ok"})


@app.route("/chat")
def chat_page():
    if not session.get("course_loaded"):
        return "Veuillez d'abord charger un cours via la page d'accueil.", 400
    return render_template("index.html")


@app.route("/api/generate_exercise", methods=["POST"])
def generate_exercise_route():
    try:
        if not current_course_text:
            return jsonify({"error": "Aucun cours chargé"}), 400

        exercise = generate_exercise(current_course_text)
        if not exercise:
            return jsonify({"error": "Échec de génération de l'exercice"}), 500

        questions = split_questions(exercise)
        if not questions:
            return jsonify({"error": "Échec du découpage des questions"}), 500

        session["exercise_questions"] = questions
        return jsonify({"exercise": exercise, "questions": questions})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/split_questions", methods=["POST"])
def split_questions_route():
    try:
        data = request.get_json(silent=True) or {}
        exercise_text = data.get("exercise_text", "")
        if not exercise_text:
            return jsonify({"error": "Texte d'exercice manquant"}), 400
        return jsonify({"questions": split_questions(exercise_text)})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/correct_exercise", methods=["POST"])
def correct_exercise_route():
    try:
        data = request.get_json(silent=True) or {}
        user_answer = data.get("user_answer", "")
        question = data.get("question", "")
        if not user_answer or not question:
            return jsonify({"error": "Données manquantes"}), 400

        correction = correct_exercise(user_answer, question, course_excerpt(question))
        return jsonify({"correction": correction})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    print("Chargement du modèle d'embeddings et des documents pédagogiques…")
    try:
        chatbot.init()
    except RuntimeError as e:
        raise SystemExit(f"Erreur : {e}")
    debug = os.environ.get("FLASK_DEBUG") == "1"
    print("Application prête : http://127.0.0.1:5000")
    app.run(debug=debug, use_reloader=False, host="127.0.0.1", port=5000)
