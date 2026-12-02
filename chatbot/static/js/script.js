let chatState = {
  step: 'start',
  intent: null,
  keywords: null,
  currentPassage: null,
  exercise: null,
  currentQuestionIndex: 0,
  questions: []
};

document.addEventListener("DOMContentLoaded", () => {
  const sendButton = document.getElementById("send-button");
  const userInput = document.getElementById("user-input");
  const chatWindow = document.getElementById("chat-window");
  const newConvBtn = document.getElementById("new-conversation-btn");
  let busy = false;

  function escapeHtml(text) {
    // Empêche le texte (de l'étudiant ou du LLM) d'être interprété comme du HTML
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function displayMessage(sender, message) {
    // Crée un élément de message et l'ajoute à la fenêtre de chat
    const div = document.createElement("div");
    div.className = "message";

    // Conversion basique du Markdown/LaTeX (après échappement du HTML)
    const formattedMessage = escapeHtml(message)
      .replace(/### (.*?)(\n|$)/g, '<h3>$1</h3>')
      .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>')
      .replace(/\\\\((.*?)\\\\)/g, '<span class="math">\\($1\\)</span>') // LaTeX inline
      .replace(/\\\\\[(.*?)\\\\]/g, '<div class="math">\\[$1\\]</div>'); // Équations en bloc

    div.innerHTML = `
      <div class="message-header">
        <strong>${escapeHtml(sender)} :</strong>
      </div>
      <div class="message-content">
        ${formattedMessage}
      </div>
    `;

    chatWindow.appendChild(div);

    // Re-process MathJax après l'insertion
    if (window.MathJax && window.MathJax.typesetPromise) {
      window.MathJax.typesetPromise([div]).catch((err) => console.log('MathJax error:', err));
    }

    chatWindow.scrollTop = chatWindow.scrollHeight;
    return div;
  }

  function setBusy(value) {
    // Bloque la saisie pendant que l'assistant réfléchit
    busy = value;
    sendButton.disabled = value;
    userInput.disabled = value;
    const typing = document.getElementById("typing-indicator");
    if (value && !typing) {
      const indicator = displayMessage("Assistant", "…");
      indicator.id = "typing-indicator";
    } else if (!value && typing) {
      typing.remove();
    }
    if (!value) userInput.focus();
  }

  async function handleApiCall(url, options, errorMsg) {
    const response = await fetch(url, { credentials: 'include', ...options });
    let data = {};
    try {
      data = await response.json();
    } catch (e) {
      // réponse non JSON (erreur serveur)
    }
    if (!response.ok) {
      throw new Error(data.error || errorMsg);
    }
    return data;
  }

  function postJson(url, body, errorMsg) {
    return handleApiCall(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }, errorMsg);
  }

  async function startConversation() {
    await postJson('/api/init', {}, "Erreur d'initialisation");
    displayMessage("Assistant", "Bonjour ! Prêt à réviser ?");
    displayMessage("Assistant", "Souhaites-tu réviser le cours en entier ou une partie spécifique ?");
    chatState.step = 'detect_intent';
  }

  async function processStep(userResponse = null) {
    // Gère les différentes étapes de la conversation et les appels API associés
    switch (chatState.step) {
      case 'start':
        await startConversation();
        break;

      case 'detect_intent': {
        const data = await postJson('/api/detect_intent', { user_input: userResponse },
          "Erreur de détection d'intention");
        if (data.step === 'clarify_keywords') {
          chatState.step = 'clarify_keywords';
          displayMessage("Assistant", data.message);
          return;
        }
        chatState.intent = data.intent;
        chatState.keywords = data.keywords;
        chatState.step = 'get_question';
        await processStep();
        break;
      }

      case 'clarify_keywords': {
        const data = await postJson('/api/clarify_keywords', { user_input: userResponse },
          "Erreur de clarification");
        if (data.step === 'clarify_keywords') {
          displayMessage("Assistant", data.message);
          return;
        }
        chatState.keywords = data.keywords;
        chatState.step = 'get_question';
        await processStep();
        break;
      }

      case 'get_question': {
        const data = await handleApiCall('/api/get_question', { method: 'GET' },
          "Erreur de génération de question");
        if (data.status === "complete") {
          displayMessage("Assistant", "Bravo ! Tu as terminé les questions de révision, passons à quelques exercices portant sur ton cours.");
          chatState.step = 'generate_exercise';
          await processStep();
          return;
        }
        chatState.currentPassage = data.passage;
        displayMessage("Assistant", data.question);
        chatState.step = 'check_answer';
        break;
      }

      case 'check_answer': {
        const data = await postJson('/api/check_answer', { user_answer: userResponse },
          "Erreur d'évaluation");
        displayMessage("Assistant", data.correction);
        if (data.mastery) {
          chatState.step = 'get_question';
          await processStep();
        } else {
          displayMessage("Assistant", "Essaie à nouveau !");
        }
        break;
      }

      case 'generate_exercise': {
        const data = await postJson('/api/generate_exercise', {},
          "Erreur de génération d'exercice");
        chatState.exercise = data.exercise;
        chatState.questions = data.questions;
        chatState.currentQuestionIndex = 0;

        displayMessage("Assistant", data.exercise);
        displayMessage("Assistant", "Commence par la première question :");
        displayMessage("Assistant", chatState.questions[0]);
        chatState.step = 'handle_exercise';
        break;
      }

      case 'handle_exercise': {
        const data = await postJson('/api/correct_exercise', {
          user_answer: userResponse,
          question: chatState.questions[chatState.currentQuestionIndex]
        }, "Erreur de correction");

        displayMessage("Assistant", data.correction);
        chatState.currentQuestionIndex++;

        if (chatState.currentQuestionIndex < chatState.questions.length) {
          displayMessage("Assistant", "Question suivante :");
          displayMessage("Assistant", chatState.questions[chatState.currentQuestionIndex]);
        } else {
          displayMessage("Assistant", "Exercice terminé ! Bien joué !");
          chatState.step = 'start';
          await processStep();
        }
        break;
      }
    }
  }

  async function run(userResponse = null) {
    if (busy) return;
    if (userResponse) displayMessage("Vous", userResponse);
    setBusy(true);
    try {
      if (userResponse) {
        await postJson('/api/append_history', { role: 'Étudiant', content: userResponse },
          "Erreur d'enregistrement");
      }
      await processStep(userResponse);
    } catch (error) {
      // On reste à la même étape : l'étudiant peut renvoyer son message
      console.error(error);
      displayMessage("Erreur", error.message + " — réessaie dans un instant.");
    } finally {
      setBusy(false);
    }
  }

  // Gestion du bouton "Nouvelle conversation" : retour à l'accueil pour charger un autre cours
  newConvBtn.addEventListener("click", async () => {
    try {
      await postJson('/reset_course', {}, 'Impossible de réinitialiser la conversation');
      window.location.href = '/';
    } catch (err) {
      console.error('[Client] Erreur reset_course:', err);
      alert(err.message || 'Erreur de connexion au serveur');
    }
  });

  function sendInput() {
    const text = userInput.value.trim();
    if (!text || busy) return;
    userInput.value = "";
    run(text);
  }

  sendButton.addEventListener("click", sendInput);
  userInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendInput();
  });

  // Initialisation
  run();
});
