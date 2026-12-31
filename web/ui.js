const el = id => document.getElementById(id);
let catalog, revision = 0;
const reset = () => {
  revision++;
  el('copy').hidden = true;
  el('ask').disabled = !el('question').value.trim();
  el('status').textContent = 'Подсказка для продакта';
  el('result').textContent = 'Здесь появится результат поиска.';
  el('note').textContent = 'Решение о записи в таблицу принимаете вы.';
  document.querySelectorAll('.chosen').forEach(t => t.classList.remove('chosen'));
};
function example() {
  el('question').value = el('examples').value;
  reset();
}
function loadInterview() {
  const item = catalog.interviews[el('source').value];
  el('examples').replaceChildren(...Object.keys(item.questions).map(q => new Option(q, q)));
  el('count').textContent = 'Вымышленные данные · Реплик в интервью — ' + item.turns.length;
  el('turns').replaceChildren(...item.turns.map(t => {
    const row = document.createElement('div'), label = document.createElement('small');
    row.className = 'turn' + (t.role === 'Интервьюер' ? ' cue' : '');
    row.id = 'turn' + t.id;
    label.textContent = 'Р' + t.id + ' · ' + t.role;
    row.append(label, t.text);
    return row;
  }));
  el('turns').scrollTop = 0;
  example();
}
el('variant').onchange = reset;
el('source').onchange = loadInterview;
el('examples').onchange = example;
el('question').oninput = () => { el('examples').selectedIndex = -1; reset(); };
el('query').onsubmit = async event => {
  event.preventDefault();
  reset();
  const current = revision;
  el('ask').disabled = true;
  el('result').textContent = 'Проверяем реплики…';
  try {
    const response = await fetch('/api/ask', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({source: el('source').value, question: el('question').value,
        variant: el('variants').hidden ? undefined : el('variant').value})});
    const data = await response.json();
    if (revision !== current) return;
    if (!response.ok) throw Error();
    el('status').textContent = {quote:'Реплика респондента', missing:'Сверьте с исходником', review:'Нужна проверка'}[data.status];
    el('result').textContent = data.result;
    if (data.status === 'quote') {
      const row = el('turn' + data.evidence[0].id);
      for (const turn of data.evidence) el('turn' + turn.id).classList.add('chosen');
      const several = data.evidence.length > 1;
      if (several) el('status').textContent = 'Две реплики респондента';
      el('turns').scrollTop = row.offsetTop - el('turns').firstChild.offsetTop - 135;
      el('copy').hidden = false;
      el('copy').textContent = several ? 'Скопировать обе цитаты' : 'Скопировать с номером';
      el('note').textContent = several ? 'Проверьте обе реплики и условия, к которым они относятся.' : 'Сверьте смысл и полноту ответа. Если условий несколько, одной цитаты может быть мало.';
    } else {
      el('note').textContent = data.error ? 'Не удалось проверить ответ модели. Перечитайте диалог.' :
        'Поиск мог пропустить ответ. Проверьте весь диалог перед отметкой в таблице.';
    }
  } catch {
    if (revision === current) el('result').textContent = 'Проверить вручную. Не удалось получить результат.';
  } finally {
    if (revision === current) el('ask').disabled = false;
  }
};
el('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(el('result').textContent);
    el('copy').textContent = 'Скопировано';
  } catch { el('copy').textContent = 'Выделите строку и скопируйте вручную'; }
};
fetch('/api/catalog').then(r=>r.json()).then(data=>{
  catalog = data;
  el('variants').hidden = !data.multi || data.live;
  el('mode').textContent = (data.live ? 'ProxyAPI · ' : 'Повтор · ') + data.model;
  el('question').readOnly = !data.live;
  el('hint').textContent = data.live ? 'Можно изменить вопрос. Только вымышленные сведения. Вопрос и фрагменты уйдут в ProxyAPI.' :
    'Доступны вопросы из набора. Повтор использует сохранённый выбор модели без нового вызова.';
  for (const [id,item] of Object.entries(data.interviews)) el('source').add(new Option(item.name, id));
  const id = new URLSearchParams(location.search).get('case');
  for (const [key, item] of Object.entries(data.interviews)) {
    const found = Object.keys(item.questions).find(q => item.questions[q] === id);
    if (found) {
      el('source').value = key;
      loadInterview();
      el('examples').value = found;
      example();
      return;
    }
  }
  loadInterview();
}).catch(()=>{el('mode').textContent='Не удалось загрузить интервью. Обновите страницу.'});
