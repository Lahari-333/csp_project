document.addEventListener('DOMContentLoaded', () => {
  const modal = document.querySelector('[data-complaint-assistant]');
  if (!modal) return;
  const form = document.querySelector('form.report-card');
  const text = modal.querySelector('[data-assistant-text]');
  const language = modal.querySelector('[data-assistant-language]');
  const entry = modal.querySelector('[data-assistant-entry]');
  const recognized = modal.querySelector('[data-assistant-recognized]');
  const recognizedText = modal.querySelector('[data-assistant-recognized-text]');
  const summary = modal.querySelector('[data-assistant-summary]');
  const chat = modal.querySelector('[data-assistant-chat]');
  const mic = modal.querySelector('[data-assistant-mic]');
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let result;

  const addMessage = (message, user = false) => {
    const bubble = document.createElement('p');
    bubble.className = `assistant-bubble ${user ? 'assistant-bubble-user' : 'assistant-bubble-bot'}`;
    bubble.textContent = message;
    chat.append(bubble);
    chat.scrollTop = chat.scrollHeight;
  };
  const classify = (input) => {
    const value = input.toLowerCase();
    const rules = [
      ['Public Toilet', 'Dirty Public Toilet', 'Public Toilet Requires Cleaning', 'Public toilets need immediate cleaning and sanitation.', 'High', 'Sanitation Department', 92, /toilet|washroom|latrine|మరుగుదొడ్డి|టాయిలెట్/],
      ['Open Sewage', 'Open Drainage', 'Open Sewage Causing Health Risk', 'Open sewage is creating unhygienic conditions and requires urgent attention.', 'High', 'Drainage Department', 91, /sewage|sewer|open drain|కాలువ|మురుగు/],
      ['Drainage', 'Open Drainage', 'Drainage Blockage in Residential Area', 'The drainage is blocked and needs cleaning to prevent stagnant water and overflow.', 'High', 'Drainage Department', 89, /drain|drainage|blocked water|డ్రైనేజీ|కాలువ/],
      ['Water Leakage', 'Drinking Water Issue', 'Water Leakage Needs Repair', 'A water leakage has been reported and requires repair to prevent water waste and unsafe conditions.', 'Medium', 'Water Supply Department', 86, /leak|leakage|pipe|water tap|నీటి లీక్|పైపు/],
      ['Garbage Waste', 'Garbage Overflow', 'Garbage Accumulation in Residential Area', 'Large amounts of garbage have accumulated, causing foul smell and unhygienic conditions.', 'High', 'Sanitation Department', 94, /garbage|waste|trash|rubbish|చెత్త/],
      ['Dead Animals', 'Waste Dumping', 'Dead Animal Removal Required', 'A dead animal has been reported and needs safe removal and area sanitisation.', 'High', 'Sanitation Department', 90, /dead animal|carcass|dead dog|చనిపోయిన జంతువు|చనిపోయిన/],
      ['Mosquitoes', 'Water Stagnation', 'Mosquito Breeding Risk', 'Stagnant water is increasing mosquito breeding and should be cleared promptly.', 'High', 'Health and Sanitation Department', 87, /mosquito|mosquitoes|stagnant|దోమ|నిల్వ నీరు/],
      ['Street Light', 'Others', 'Street Light Not Working', 'A street light is not working and requires inspection and repair.', 'Medium', 'Electrical Department', 86, /street light|light not working|వీధి దీపం|స్ట్రీట్ లైట్/],
      ['Road Damage', 'Others', 'Road Damage Requires Repair', 'Road damage has been reported and requires inspection and repair for public safety.', 'Medium', 'Public Works Department', 85, /road|pothole|road damage|రోడ్డు|గుంత/]
    ];
    const match = rules.find((rule) => rule[7].test(value));
    if (!match) return { category: 'Other', formCategory: 'Others', title: 'Community Sanitation Issue', description: input, priority: 'Medium', department: 'Community Services Department', confidence: 45 };
    return { category: match[0], formCategory: match[1], title: match[2], description: match[3], priority: match[4], department: match[5], confidence: match[6] };
  };
  const showRecognized = () => {
    const value = text.value.trim();
    if (!value) { text.focus(); return; }
    recognizedText.textContent = value;
    addMessage(value, true);
    entry.hidden = true;
    recognized.hidden = false;
  };
  const showSummary = () => {
    result = classify(text.value.trim());
    recognized.hidden = true;
    addMessage('Analysing your complaint…');
    const typing = document.createElement('span');
    typing.className = 'assistant-typing';
    typing.textContent = '● ● ●';
    chat.append(typing);
    window.setTimeout(() => {
      typing.remove();
      modal.querySelector('[data-assistant-category]').textContent = result.category;
      modal.querySelector('[data-assistant-priority]').textContent = result.priority;
      modal.querySelector('[data-assistant-department]').textContent = result.department;
      modal.querySelector('[data-assistant-confidence]').textContent = `${result.confidence}%`;
      modal.querySelector('[data-assistant-title]').textContent = result.title;
      modal.querySelector('[data-assistant-description]').textContent = result.description;
      modal.querySelector('[data-assistant-warning]').hidden = result.confidence >= 60;
      summary.hidden = false;
    }, 650);
  };
  const reset = () => { entry.hidden = false; recognized.hidden = true; summary.hidden = true; };
  document.querySelector('[data-complaint-assistant-open]').addEventListener('click', () => { modal.hidden = false; text.focus(); });
  modal.querySelector('[data-assistant-close]').addEventListener('click', () => { modal.hidden = true; });
  modal.querySelector('[data-assistant-analyse]').addEventListener('click', showRecognized);
  modal.querySelector('[data-assistant-edit]').addEventListener('click', reset);
  modal.querySelector('[data-assistant-summary-edit]').addEventListener('click', reset);
  modal.querySelector('[data-assistant-cancel]').addEventListener('click', () => { modal.hidden = true; });
  modal.querySelector('[data-assistant-process]').addEventListener('click', showSummary);
  modal.querySelector('[data-assistant-submit]').addEventListener('click', () => {
    form.querySelector('[name="issue_type"]').value = result.formCategory;
    form.querySelector('[name="description"]').value = `${result.title}: ${result.description}`;
    if (!form.checkValidity()) { form.reportValidity(); addMessage('Please complete the required location field on the complaint form.'); return; }
    modal.hidden = true;
    form.requestSubmit();
  });
  const listen = () => {
    if (!Recognition) { addMessage('Voice input is not supported by this browser.'); return; }
    const recognition = new Recognition();
    recognition.lang = language.value;
    recognition.interimResults = true;
    recognition.onstart = () => { mic.classList.add('is-listening'); mic.innerHTML = '<i class="fa-solid fa-wave-square"></i> Listening'; };
    recognition.onresult = (event) => { text.value = event.results[event.results.length - 1][0].transcript; };
    recognition.onend = () => { mic.classList.remove('is-listening'); mic.innerHTML = '<i class="fa-solid fa-microphone"></i> Speak'; if (text.value.trim()) showRecognized(); };
    recognition.onerror = () => addMessage('I could not hear that. Please try again.');
    recognition.start();
  };
  mic.addEventListener('click', listen);
  modal.querySelector('[data-assistant-again]').addEventListener('click', () => { reset(); listen(); });
});
