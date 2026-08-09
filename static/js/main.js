/* Small accessibility and usability enhancements; all core actions work without JavaScript. */
document.addEventListener('DOMContentLoaded', () => {
  // Translate existing template text from the local dictionary without an external service.
  const translations = window.portalTranslations || {};
  const translateText = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const original = node.nodeValue;
      const trimmed = original.trim();
      if (translations[trimmed]) node.nodeValue = original.replace(trimmed, translations[trimmed]);
      return;
    }
    if (node.nodeType === Node.ELEMENT_NODE && !['SCRIPT', 'STYLE'].includes(node.tagName)) {
      node.childNodes.forEach(translateText);
    }
  };
  translateText(document.body);

  const navToggle = document.querySelector('[data-nav-toggle]');
  const nav = document.querySelector('[data-nav]');
  if (navToggle && nav) {
    navToggle.addEventListener('click', () => {
      const open = nav.classList.toggle('is-open');
      navToggle.setAttribute('aria-expanded', open);
      navToggle.innerHTML = `<i class="fa-solid ${open ? 'fa-xmark' : 'fa-bars'}"></i>`;
    });
  }

  document.querySelectorAll('[data-dismiss-flash]').forEach((button) => {
    button.addEventListener('click', () => button.parentElement.remove());
  });

  // Let success and error toasts clear themselves while keeping manual dismissal available.
  document.querySelectorAll('.flash').forEach((toast) => {
    window.setTimeout(() => toast.remove(), 5000);
  });

  document.querySelectorAll('.password-toggle').forEach((button) => {
    button.addEventListener('click', () => {
      const input = button.parentElement.querySelector('input');
      const visible = input.type === 'text';
      input.type = visible ? 'password' : 'text';
      button.setAttribute('aria-label', visible ? 'Show password' : 'Hide password');
      button.innerHTML = `<i class="fa-solid ${visible ? 'fa-eye' : 'fa-eye-slash'}"></i>`;
    });
  });

  const imageInput = document.querySelector('[data-image-input]');
  const imagePreview = document.querySelector('[data-image-preview]');
  if (imageInput && imagePreview) {
    imageInput.addEventListener('change', () => {
      const [file] = imageInput.files;
      if (!file) return;
      const acceptedTypes = ['image/jpeg', 'image/png', 'image/webp'];
      if (!acceptedTypes.includes(file.type) || file.size > 5 * 1024 * 1024) {
        imageInput.setCustomValidity('Please choose a JPG, JPEG, PNG, or WEBP image smaller than 5 MB.');
        imageInput.reportValidity();
        imagePreview.hidden = true;
        return;
      }
      imageInput.setCustomValidity('');
      imagePreview.src = URL.createObjectURL(file);
      imagePreview.hidden = false;
      imageInput.closest('.upload-box').querySelector('strong').textContent = file.name;
    });
  }

  document.querySelectorAll('[data-validate]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      const password = form.querySelector('input[name="password"]');
      const confirm = form.querySelector('input[name="confirm_password"]');
      if (password && confirm && password.value !== confirm.value) {
        event.preventDefault();
        confirm.setCustomValidity('The passwords do not match.');
        confirm.reportValidity();
      } else if (confirm) {
        confirm.setCustomValidity('');
      }
    });
  });

  // Give long-running saves visible feedback and block accidental duplicate clicks.
  document.querySelectorAll('[data-loading-form]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (event.defaultPrevented || !form.checkValidity()) return;
      const submitButton = form.querySelector('button[type="submit"]');
      if (!submitButton || submitButton.disabled) return;
      submitButton.disabled = true;
      submitButton.dataset.originalLabel = submitButton.innerHTML;
      submitButton.innerHTML = '<span class="button-spinner" aria-hidden="true"></span> Saving...';
      form.classList.add('is-submitting');
    });
  });

  document.querySelectorAll('[data-delete-form]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm('Delete this complaint permanently?')) event.preventDefault();
    });
  });

  const pledge = document.querySelector('[data-pledge]');
  if (pledge) {
    pledge.addEventListener('click', () => {
      pledge.innerHTML = '<i class="fa-solid fa-circle-check"></i> Promise Made!';
      pledge.classList.add('pledge-made');
      pledge.disabled = true;
    });
  }

  const voiceAssistant = document.querySelector('[data-voice-assistant]');
  if (voiceAssistant) {
    const voiceButton = voiceAssistant.querySelector('[data-voice-button]');
    const voicePanel = voiceAssistant.querySelector('[data-voice-panel]');
    const voiceClose = voiceAssistant.querySelector('[data-voice-close]');
    const transcript = voiceAssistant.querySelector('[data-voice-transcript]');
    const languageSelect = voiceAssistant.querySelector('[data-voice-language]');
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    let recognition;
    let awaitingComplaintConfirmation = false;

    const isTelugu = (text) => /[\u0c00-\u0c7f]/.test(text);
    const setTranscript = (text) => { transcript.textContent = text; };
    const speak = (text, telugu = false) => {
      if (!('speechSynthesis' in window)) return;
      window.speechSynthesis.cancel();
      const message = new SpeechSynthesisUtterance(text);
      message.lang = telugu ? 'te-IN' : 'en-IN';
      window.speechSynthesis.speak(message);
    };
    const respond = (english, telugu, useTelugu) => {
      const message = useTelugu ? telugu : english;
      setTranscript(message);
      speak(message, useTelugu);
    };
    const goTo = (url, english, telugu, useTelugu) => {
      respond(english, telugu, useTelugu);
      window.setTimeout(() => { window.location.href = url; }, 900);
    };
    const isReportPage = () => Boolean(document.querySelector('form.report-card'));
    const submitComplaint = (useTelugu) => {
      const form = document.querySelector('form.report-card');
      if (!form || !form.checkValidity()) {
        form?.reportValidity();
        respond('Please complete the required complaint details first.', 'దయచేసి ముందుగా అవసరమైన ఫిర్యాదు వివరాలను పూర్తి చేయండి.', useTelugu);
        return;
      }
      awaitingComplaintConfirmation = false;
      respond('Your complaint is being submitted.', 'మీ ఫిర్యాదు సమర్పించబడుతోంది.', useTelugu);
      form.requestSubmit();
    };
    const handleVoice = (rawText) => {
      const text = rawText.toLowerCase();
      const useTelugu = isTelugu(rawText) || languageSelect.value === 'te-IN';
      const yes = /\byes\b|\bconfirm\b|అవును|సరే/.test(text);
      const no = /\bno\b|\bcancel\b|కాదు|వద్దు/.test(text);
      if (awaitingComplaintConfirmation) {
        if (yes) submitComplaint(useTelugu);
        else if (no) {
          awaitingComplaintConfirmation = false;
          respond('Complaint submission cancelled.', 'ఫిర్యాదు సమర్పణ రద్దు చేయబడింది.', useTelugu);
        } else respond('Please say yes to submit or no to cancel.', 'సమర్పించడానికి అవును లేదా రద్దు చేయడానికి కాదు అని చెప్పండి.', useTelugu);
        return;
      }
      if (isReportPage() && (/\bsubmit\b/.test(text) || /సమర్ప/.test(text))) {
        awaitingComplaintConfirmation = true;
        respond('Would you like to submit this complaint? Please say yes or no.', 'మీరు ఈ ఫిర్యాదును సమర్పించాలనుకుంటున్నారా? దయచేసి అవును లేదా కాదు అని చెప్పండి.', useTelugu);
      } else if (/\bstatus\b|\bmy complaints\b|స్థితి/.test(text)) {
        goTo(voiceAssistant.dataset.statusUrl, 'Opening your complaint status.', 'మీ ఫిర్యాదు స్థితిని తెరుస్తున్నాను.', useTelugu);
      } else if (/\bweather\b|వాతావరణం/.test(text)) {
        goTo(voiceAssistant.dataset.weatherUrl, 'Opening the weather information.', 'వాతావరణ సమాచారాన్ని తెరుస్తున్నాను.', useTelugu);
      } else if (/\bprofile\b|ప్రొఫైల్/.test(text)) {
        goTo(voiceAssistant.dataset.profileUrl, 'Opening your profile.', 'మీ ప్రొఫైల్‌ను తెరుస్తున్నాను.', useTelugu);
      } else if (/\bawareness\b|అవగాహన/.test(text)) {
        goTo(voiceAssistant.dataset.awarenessUrl, 'Opening awareness resources.', 'అవగాహన వనరులను తెరుస్తున్నాను.', useTelugu);
      } else if (/\bemergency\b|అత్యవసర/.test(text)) {
        goTo(voiceAssistant.dataset.emergencyUrl, 'Opening emergency contacts.', 'అత్యవసర సంప్రదింపులను తెరుస్తున్నాను.', useTelugu);
      } else if (/\breport\b|\bcomplaint\b|\bissue\b|ఫిర్యాదు|సమస్య/.test(text)) {
        goTo(voiceAssistant.dataset.reportUrl, 'Opening the complaint form. Fill in the details, then say submit complaint.', 'ఫిర్యాదు ఫారమ్‌ను తెరుస్తున్నాను. వివరాలను పూర్తి చేసి, ఫిర్యాదు సమర్పించు అని చెప్పండి.', useTelugu);
      } else {
        respond('I can help with reporting a complaint, weather, complaint status, profile, awareness, or emergency contacts.', 'ఫిర్యాదు, వాతావరణం, ఫిర్యాదు స్థితి, ప్రొఫైల్, అవగాహన లేదా అత్యవసర సంప్రదింపులతో నేను సహాయం చేయగలను.', useTelugu);
      }
    };
    const stopListening = () => {
      voiceButton.classList.remove('is-listening');
      voiceButton.setAttribute('aria-label', 'Open voice assistant');
    };

    voiceButton.addEventListener('click', () => {
      const open = voicePanel.hidden;
      voicePanel.hidden = !open;
      voiceButton.setAttribute('aria-expanded', open);
      if (!open || !SpeechRecognition) {
        if (!SpeechRecognition) setTranscript('Voice input is not supported by this browser.');
        recognition?.stop();
        return;
      }
      recognition = new SpeechRecognition();
      recognition.lang = languageSelect.value;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      recognition.onstart = () => {
        voiceButton.classList.add('is-listening');
        voiceButton.setAttribute('aria-label', 'Stop listening');
        setTranscript('Listening...');
      };
      recognition.onresult = (event) => {
        const result = event.results[event.results.length - 1];
        const spokenText = result[0].transcript.trim();
        setTranscript(spokenText);
        if (result.isFinal) handleVoice(spokenText);
      };
      recognition.onerror = () => setTranscript('I could not hear that. Please try again.');
      recognition.onend = stopListening;
      recognition.start();
    });
    voiceClose.addEventListener('click', () => {
      recognition?.stop();
      voicePanel.hidden = true;
      voiceButton.setAttribute('aria-expanded', 'false');
    });
  }
});
