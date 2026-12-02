# chatbot.py
import json
import os
import re

from dotenv import load_dotenv
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_mistralai.chat_models import ChatMistralAI
from pypdf import PdfReader

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))  # lit MISTRAL_API_KEY depuis chatbot/.env

MODEL = os.environ.get("MISTRAL_MODEL", "mistral-small-latest")
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
# Documents de méthodes pédagogiques (PDF ou TXT) utilisés pour guider les questions.
# Ils ne sont pas fournis avec le dépôt (droits d'auteur) : voir doc_rag/README.md.
PEDAGOGICAL_DIR = os.path.join(BASE_DIR, "doc_rag")
# Taille maximale du cours envoyée au LLM pour générer un exercice (en caractères)
MAX_COURSE_CHARS = 30_000

# --- Ressources initialisées par init() ---
client = None
pedagogical_vectorstore = None
_embeddings = None

# --- Variables globales pour la mémoire ---
conversation_summary = ""  # Résumé global de la conversation
raw_history = []           # Liste des 10 derniers messages bruts


def init():
    """Initialise le client Mistral et la base pédagogique. À appeler une fois au démarrage."""
    global client, pedagogical_vectorstore
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        raise RuntimeError(
            "MISTRAL_API_KEY manquante : copiez chatbot/.env.example en chatbot/.env et renseignez la clé."
        )
    client = ChatMistralAI(api_key=api_key, model=MODEL)
    try:
        # Petit appel de vérification : une clé invalide ferait échouer chaque réponse en silence
        client.invoke([{"role": "user", "content": "ok"}], max_tokens=1)
    except Exception as e:
        raise RuntimeError(f"La clé Mistral est refusée ou l'API est injoignable ({e}).") from e
    docs = list_pedagogical_docs()
    all_text = "\n".join(load_file_text(f) for f in docs)
    if all_text.strip():
        pedagogical_vectorstore, _ = create_vectorstore(all_text)
        print(f"Documents pédagogiques chargés : {len(docs)}")
    else:
        pedagogical_vectorstore = None
        print("Attention : aucun document pédagogique dans chatbot/doc_rag/ (voir doc_rag/README.md). "
              "Le chatbot fonctionne, mais sans conseils de méthode pédagogique.")


def list_pedagogical_docs():
    """PDF et TXT présents dans chatbot/doc_rag/."""
    if not os.path.isdir(PEDAGOGICAL_DIR):
        return []
    return sorted(
        os.path.join(PEDAGOGICAL_DIR, f) for f in os.listdir(PEDAGOGICAL_DIR)
        if f.lower().endswith((".pdf", ".txt"))
    )


def reset_memory():
    """Efface la mémoire de conversation (nouveau cours ou nouvelle conversation)."""
    global conversation_summary, raw_history
    conversation_summary = ""
    raw_history = []


# --- Fonctions de gestion de l'historique ---
def append_to_raw_history(role, content):
    """Ajoute un message à l'historique et conserve les 10 derniers éléments"""
    global raw_history
    raw_history.append(f"{role}: {content}")
    if len(raw_history) > 10:
        raw_history = raw_history[-10:]


def get_context():
    """Construit le contexte combinant résumé et historique"""
    return (
        f"Résumé de la conversation: {conversation_summary}\n"
        f"Derniers échanges:\n" + "\n".join(raw_history)
    )


def ask_llm(prompt):
    """Envoie un prompt au LLM et renvoie le texte de la réponse."""
    response = client.invoke([{"role": "user", "content": prompt}])
    return extract_response_content(response).strip()


def update_summary():
    """Met à jour le résumé conversationnel"""
    global conversation_summary, raw_history
    if len(raw_history) < 10:
        return

    prompt = f"""Synthétise cet échange pédagogique en un résumé concis:
    {conversation_summary}
    Nouveaux échanges:
    {chr(10).join(raw_history)}
    """
    try:
        conversation_summary = ask_llm(prompt)
        raw_history = []
    except Exception as e:
        print(f"Erreur mise à jour résumé: {e}")


# --- Fonctions principales ---
def generate_pedagogical_keywords():
    """Génère des mots-clés pédagogiques contextuels"""
    prompt = f"""Extraits des mots-clés pédagogiques pertinents de ce contexte:
{get_context()}
Réponds uniquement par des mots-clés séparés par des virgules."""
    try:
        return ask_llm(prompt)
    except Exception as e:
        print(f"Erreur génération mots-clés: {e}")
        return ""


def get_pedagogical_context(query, k=1):
    """Récupère le contexte pédagogique pertinent"""
    if not query or pedagogical_vectorstore is None:
        return ""
    try:
        results = pedagogical_vectorstore.similarity_search(query, k=k)
        return results[0].page_content if results else ""
    except Exception as e:
        print(f"Erreur recherche pédagogique: {e}")
        return ""


# --- Fonctions de génération de contenu ---
def generate_question(course_part):
    # Obtenir un extrait pédagogique pertinent pour enrichir le contexte.
    ped_context = get_pedagogical_context(generate_pedagogical_keywords(), k=1)
    prompt = f"""Tu es un assistant pédagogique expert qui aide un étudiant à mémoriser efficacement son cours. À partir de l'extrait suivant "{course_part}" :

Formule **une seule question claire, courte et ciblée**, qui pousse l'étudiant à réfléchir et à mieux retenir ce contenu.

Consignes :
-Ne pose **qu'une seule question**.
- Sois **direct** et **concis** (pas de contexte ou justification).
- Utilise le tutoiement et adresse-toi à l'étudiant de manière engageante.

Contexte de la conversation (résumé, derniers échanges, références pédagogiques) :
{get_context()}

Voici également un extrait d'un document expliquant des méthodes pédagogiques à appliquer :
{ped_context}
"""
    try:
        question = ask_llm(prompt)
        append_to_raw_history("Assistant", question)
        update_summary()
        return question
    except Exception as e:
        return f"Erreur lors de la génération de la question : {e}"


def correct_exercise(user_answer, question, course_text=""):
    prompt = f"""Tu es un assistant pédagogique. Voici les éléments à analyser :

- Question : "{question}"
- Réponse de l'étudiant : "{user_answer}"
- Extrait du cours à utiliser : "{course_text}"

Ta tâche :
- Dis si la réponse est correcte ou incorrecte.
- Donne une explication simple (1 ou 2 phrases) pour justifier cette évaluation.
- Si la réponse est partiellement correcte, précise ce qui manque.
- Donne un seul conseil utile et clair pour aider l’étudiant à mieux comprendre ce point du cours.
- Reste factuel, bienveillant, mais **ne félicite pas l'étudiant** s’il n’a pas encore bien répondu.

Contexte fourni (résumé global de la conversation et derniers échanges) :
{get_context()}
Réponds de manière concise et structurée.
"""
    try:
        correction = ask_llm(prompt)
        append_to_raw_history("Assistant", correction)
        update_summary()
        return correction
    except Exception as e:
        print(f"Erreur lors de la correction de l'exercice : {e}")
        return "Impossible de corriger la réponse."


def parse_json_list(text):
    """Extrait une liste JSON de chaînes d'une réponse du LLM (tolère les balises ```json)."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [str(item).strip() for item in items if str(item).strip()]


def split_questions(exercise_text):
    """Découpe l'exercice généré en liste d'énoncés de questions."""
    prompt = f"""Voici un exercice complet :{exercise_text}

Peux-tu extraire uniquement les énoncés des questions dans une **liste JSON**, sans les réponses, sans numérotation ni balises Markdown ?
Pour un QCM, garde les propositions de réponse dans l'énoncé.
Formate la sortie uniquement comme ceci :
[
  "Énoncé de la question 1",
  "Énoncé de la question 2",
  ...
]

"""
    try:
        return parse_json_list(ask_llm(prompt))
    except Exception as e:
        print(f"Erreur lors de l'extraction des questions : {e}")
        return []


def generate_exercise(course_text):
    ped_context = get_pedagogical_context(generate_pedagogical_keywords(), k=1)

    prompt = f"""Tu es un assistant pédagogique. Créer un exercice interactif et structuré en plusieurs parties
    pour evaluer la compréhension complète en rapport avec le cours suivant :
"{course_text[:MAX_COURSE_CHARS]}"

Consignes :

-Donne un titre général à l'exercice
- Créer une serie de 3 à 5 questions couvrant les differents aspects du cours. Ne donne pas de reponses.
- Utilise différents formats : QCM, vrai/faux, questions ouvertes, mini-cas pratiques.
- Les questions doivent être claires, simples, et adaptées à un étudiant.
- Commence par des questions faciles (mémorisation), puis plus complexes (compréhension, application).
- Ne donne **aucune réponse**, et **n'encourage pas l'étudiant**.

Contexte fourni (résumé global de la conversation, derniers échanges, et références pédagogiques) :
{get_context()}
Extrait pédagogique pertinent : {ped_context}
"""
    try:
        exercise = ask_llm(prompt)
        append_to_raw_history("Assistant", exercise)
        update_summary()
        return exercise
    except Exception as e:
        print(f"Erreur lors de la génération de l'exercice : {e}")
        return None


def check_answer(user_answer, course_part):
    ped_context = get_pedagogical_context(generate_pedagogical_keywords(), k=1)
    prompt = f"""Tu es un assistant pédagogique. Voici un extrait du cours :
"{course_part}"

L'étudiant a répondu : "{user_answer}"

Analyse la réponse de façon factuelle et concise.

Consignes :
- Ne pose pas de nouvelle question.
- Dis si la réponse est correcte ou incorrecte : une réponse peut être correcte sans être totalement parfaite. (Exemple : si l'étudiant répond P=mg sans préciser que m est la masse et g la gravité, la réponse peut être considéré comme correcte)
- Explique en **5 phrases maximum** pourquoi.
- Ne fais pas de digression, ne répète pas le cours.
- Adresse-toi directement à l'étudiant.
- Ne sois pas trop stricte
- Il faut que tu sois toujours dans une démarche encourageante


Contexte de la conversation (résumé, derniers échanges, et références pédagogiques) :
{get_context()}
Voici un extrait de méthode pédagogique pour guider ta formulation : {ped_context}
"""
    try:
        correction = ask_llm(prompt)
        append_to_raw_history("Assistant", correction)
        update_summary()
        return correction
    except Exception as e:
        print(f"Erreur lors de la correction : {e}")
        return "Impossible de corriger la réponse."


# --- Fonctions utilitaires ---
SUPPORTED_EXTENSIONS = (".pdf", ".txt")


def load_file_text(file_path):
    """Charge le texte d'un fichier PDF ou TXT"""
    lower = file_path.lower()
    if lower.endswith(".pdf"):
        with open(file_path, "rb") as f:
            # extract_text() renvoie None pour les pages sans texte (images)
            return "\n".join(page.extract_text() or "" for page in PdfReader(f).pages)
    if lower.endswith(".txt"):
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    raise ValueError("Format non supporté (PDF ou TXT uniquement)")


def get_embeddings():
    """Charge le modèle d'embeddings une seule fois (téléchargé au premier lancement)."""
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)
    return _embeddings


def create_vectorstore(text):
    """Crée un vectorstore FAISS"""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=300,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", "! ", "? "]
    )
    chunks = splitter.split_text(text)
    return FAISS.from_texts(chunks, get_embeddings()), chunks


def load_course(file_path):
    """Charge un cours utilisateur (PDF ou TXT)."""
    return load_file_text(file_path)


def evaluate_mastery(user_answer, course_part, feedback):
    prompt = f"""Tu es un assistant pédagogique. Évalue la compréhension de l'étudiant concernant l'extrait suivant du cours :
"{course_part}"
L'étudiant a répondu : "{user_answer}"
D'après ton analyse ("{feedback}"), indique simplement "oui" si l'étudiant a bien compris ou "non" s'il doit réviser ce passage.
Contexte fourni (résumé global de la conversation et derniers échanges) :
{get_context()}
"""
    try:
        return ask_llm(prompt).lower().startswith("oui")
    except Exception as e:
        print(f"Erreur lors de l'évaluation de la compréhension : {e}")
        return False


def pertinence(course_part):
    prompt = f"""Tu es un assistant pédagogique. Ton rôle est de mieux faire maîtriser son cours à un étudiant.
Voici un extrait du cours : "{course_part}"
Tu dois évaluer si cet extrait est pertinent pour l'étudiant.
Réponds par "oui" si l'extrait est pertinent pour l'étudiant, sinon réponds par "non".
Par exemple, si l'extrait présente un sommaire de la leçon, réponds par "non", car il n'apporte pas de valeur ajoutée.
De même si l'extrait parle des auteurs du cours, réponds par "non", car cela n'apporte pas de valeur ajoutée.
"""
    try:
        return ask_llm(prompt).lower().startswith("oui")
    except Exception as e:
        print(f"Erreur lors de l'évaluation de la pertinence : {e}")
        return False


def extract_revision_intent(student_input):
    prompt = f"""Tu es un assistant pédagogique. Analyse le message suivant et déduis l'intention de l'étudiant.
Message : "{student_input}"
Si l'étudiant souhaite réviser l'intégralité du cours, réponds par "tout". S'il souhaite se concentrer sur une partie spécifique, réponds par "particulier".
Réponds uniquement par "tout" ou "particulier".
Contexte fourni (résumé global de la conversation et derniers échanges) :
{get_context()}
"""
    try:
        intent = ask_llm(prompt).lower()
    except Exception as e:
        print(f"Erreur lors de l'extraction de l'intention : {e}")
        return "tout"  # Par défaut
    # Le LLM ajoute parfois de la ponctuation ou une phrase : on normalise
    return "particulier" if "particulier" in intent else "tout"


def extract_keywords(query):
    prompt = f"""Tu es un assistant pédagogique. Extrait de manière concise les mots-clés permettant d'identifier la section du cours à réviser à partir du message suivant : "{query}".
Réponds uniquement par les mots-clés, séparés par des virgules.
Si tu constates qu'il n'y a pas de mots-clés, réponds par "aucun".
Par exemple, si l'étudiant parle de simplement réviser une partie spécifique du cours sans spécifier laquelle, réponds par "aucun".
Voici le dernier message de l'étudiant : "{query}", base-toi essentiellement sur ce message pour extraire les mots-clés.
Contexte fourni (résumé global de la conversation et derniers échanges) :
{get_context()}
"""
    try:
        return ask_llm(prompt)
    except Exception as e:
        print(f"Erreur lors de l'extraction des mots-clés : {e}")
        return ""


def extract_response_content(response):
    """Extrait le contenu textuel d'une réponse"""
    return response.content if hasattr(response, "content") else str(response)
