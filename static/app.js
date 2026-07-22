const form = document.querySelector('#prompt-form');
const promptInput = document.querySelector('#movie-prompt');
const hero = document.querySelector('#hero');
const workspace = document.querySelector('#workspace');
const traceList = document.querySelector('#trace-list');
const constraintBox = document.querySelector('#constraint-box');
const clarification = document.querySelector('#clarification');
const recommendations = document.querySelector('#recommendations');
const loadingState = document.querySelector('#loading-state');
const submitButton = form.querySelector('button[type="submit"]');
const desiredCountInput = document.querySelector('#desired-count');
const contentTypeInput = document.querySelector('#content-type');
const strictSimilarityInput = document.querySelector('#strict-similarity');
const includeGenresInput = document.querySelector('#include-genres');
const excludeGenresInput = document.querySelector('#exclude-genres');
let activeMessage = '';

const example = 'Four of us need something clever for tonight in Sri Lanka. We liked Parasite and Knives Out. No horror, under 2 hours, and one person dislikes subtitles.';
const demos = {
  group: example,
  kdrama: "Suggest me K-dramas like Business Proposal and tell me where I can watch them in Sri Lanka.",
  scifi: 'I want a cerebral science fiction mystery like Arrival in Sri Lanka, under 100 minutes. Subtitles are fine.',
};

document.querySelector('#example-button').addEventListener('click', () => {
  promptInput.value = example;
  promptInput.focus();
});

document.querySelectorAll('[data-demo]').forEach(button => {
  button.addEventListener('click', () => {
    promptInput.value = demos[button.dataset.demo];
    form.requestSubmit();
  });
});

document.querySelector('#start-over').addEventListener('click', () => {
  workspace.classList.add('hidden');
  hero.classList.remove('hidden');
  promptInput.focus();
  window.scrollTo({ top: 0, behavior: 'smooth' });
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const message = promptInput.value.trim();
  if (!message) { promptInput.focus(); return; }
  activeMessage = message;
  await runAgent(buildPayload(message));
});

document.querySelectorAll('[data-subtitles]').forEach(button => {
  button.addEventListener('click', () => runAgent({
    message: activeMessage,
    subtitle_preference: button.dataset.subtitles,
  }));
});

async function runAgent(payload) {
  submitButton.disabled = true;
  hero.classList.add('hidden');
  workspace.classList.remove('hidden');
  clarification.classList.add('hidden');
  recommendations.classList.add('hidden');
  loadingState.innerHTML = '<div class="reel"><span></span><span></span><span></span><span></span></div><p>Researching current web sources…</p>';
  loadingState.classList.remove('hidden');
  traceList.innerHTML = '';
  constraintBox.innerHTML = '';
  document.querySelector('#result-heading').textContent = 'Finding the right path';
  workspace.scrollIntoView({ behavior: 'smooth', block: 'start' });

  try {
    const response = await fetch('/api/recommend', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const failure = await response.json().catch(() => ({}));
      throw new Error(failure.detail || 'The live agent could not complete this run.');
    }
    const data = await response.json();
    loadingState.classList.add('hidden');
    renderTrace(data.trace);
    renderConstraints(data.constraints);
    if (data.status === 'needs_clarification') renderClarification(data);
    else renderRecommendations(data);
  } catch (error) {
    loadingState.innerHTML = `<p>${escapeHtml(error.message)} Please try again.</p>`;
  } finally {
    submitButton.disabled = false;
  }
}

function renderTrace(trace) {
  traceList.innerHTML = trace.map((step, index) => `
    <div class="trace-item ${step.status}" style="animation-delay:${index * 70}ms">
      <span class="trace-icon">${step.status === 'attention' ? '!' : '✓'}</span>
      <div class="trace-copy"><strong>${escapeHtml(step.label)}</strong><p>${escapeHtml(step.detail)}</p></div>
    </div>`).join('');
}

function renderConstraints(c) {
  const chips = [c.viewer_count && `${c.viewer_count} viewers`, c.max_runtime && `< ${c.max_runtime} min`,
    c.strict_similarity && 'Strict similarity', c.requested_count && `${c.returned_count}/${c.requested_count} returned`,
    ...c.content_types.map(t => t), ...c.industries.map(i => i), ...c.included_genres.map(g => `Genre ${g}`),
    ...c.excluded_genres.map(g => `No ${g}`), ...c.reference_movies.map(m => `Liked ${m}`), c.country].filter(Boolean);
  constraintBox.innerHTML = chips.map(chip => `<span>${escapeHtml(String(chip))}</span>`).join('');
}

function renderClarification(data) {
  document.querySelector('#result-heading').textContent = 'A useful question, not a guess';
  document.querySelector('#clarification-question').textContent = data.clarification_question;
  document.querySelector('#clarification-reason').textContent = data.clarification_reason;
  clarification.classList.remove('hidden');
}

function renderRecommendations(data) {
  const returned = data.recommendations.length;
  document.querySelector('#result-heading').textContent = returned > 3 ? `${returned} paths worth taking` : 'Top paths worth taking';
  document.querySelector('#summary').textContent = data.summary;
  document.querySelector('#data-notice').textContent = data.data_notice;
  const sources = document.querySelector('#sources');
  sources.innerHTML = data.sources?.length
    ? `<span>Grounded sources</span>${data.sources.map(source => `<a href="${escapeHtml(source.url)}" target="_blank" rel="noreferrer" title="${escapeHtml(source.title)}">${escapeHtml(source.title)}</a>`).join('')}`
    : '<span>No source links returned</span>';
  const grid = document.querySelector('#movie-grid');
  grid.innerHTML = data.recommendations.map((rec, index) => movieCard(rec, index)).join('');
  const filterNotes = document.querySelector('#filter-notes');
  filterNotes.innerHTML = (data.filter_notes || []).map(note => `<li>${escapeHtml(note)}</li>`).join('');
  filterNotes.classList.toggle('hidden', !(data.filter_notes || []).length);
  grid.querySelectorAll('.save-button').forEach(button => button.addEventListener('click', saveMovie));
  recommendations.classList.remove('hidden');
}

function movieCard(rec, index) {
  const movie = rec.movie;
  const initials = movie.title.split(' ').filter(word => !['the', 'a'].includes(word.toLowerCase())).slice(0, 2).map(w => w[0]).join('');
  const year = movie.year || 'Year unverified';
  const format = movie.content_type === 'Series'
    ? `${movie.episode_count ? `${movie.episode_count} EP · ` : ''}${movie.runtime ? `${movie.runtime} MIN/EP` : 'RUNTIME UNVERIFIED'}`
    : (movie.runtime ? `${movie.runtime} MIN` : 'RUNTIME UNVERIFIED');
  return `<article class="movie-card">
    <div class="poster" style="--poster:linear-gradient(145deg, ${movie.color}, #171716)" data-initials="${initials}">
      <span class="rank">${index === 0 ? 'BEST MATCH' : `OPTION ${index + 1}`}</span>
    </div>
    <div class="card-body">
      <div class="movie-meta">${year} · ${format} · ${escapeHtml(movie.genres[0] || movie.content_type)}</div>
      <div class="movie-title-line"><span class="movie-title">${escapeHtml(movie.title)}</span><span class="score">${rec.score}/100</span></div>
      <div class="movie-meta">${rec.source_confidence != null ? `Source confidence ${rec.source_confidence}/100` : 'Source confidence unavailable'}</div>
      <ul class="reason-list">${rec.reasons.map(reason => `<li>${escapeHtml(reason)}</li>`).join('')}</ul>
      <div class="tradeoff">${rec.matched_filters?.length ? `Matched: ${escapeHtml(rec.matched_filters.join(', '))}` : '&nbsp;'}</div>
      <div class="tradeoff">${rec.tradeoff ? `Trade-off: ${escapeHtml(rec.tradeoff)}` : '&nbsp;'}</div>
      <div class="service-row"><span class="service">${rec.available_on.length ? `On ${escapeHtml(rec.available_on.join(', '))}` : 'Availability not requested or unverified'}</span><button class="save-button" data-id="${movie.id}" data-title="${escapeHtml(movie.title)}">＋ Save</button></div>
    </div>
  </article>`;
}

function buildPayload(message) {
  const desiredCount = Number(desiredCountInput.value);
  const contentType = contentTypeInput.value;
  const industries = Array.from(document.querySelectorAll('.advanced-filters fieldset input[type="checkbox"]:checked'))
    .map(input => input.value);
  const includeGenres = includeGenresInput.value.split(',').map(v => v.trim()).filter(Boolean);
  const excludeGenres = excludeGenresInput.value.split(',').map(v => v.trim()).filter(Boolean);
  return {
    message,
    desired_count: Number.isFinite(desiredCount) && desiredCount > 0 ? desiredCount : undefined,
    content_types: contentType ? [contentType] : [],
    industries,
    strict_similarity: strictSimilarityInput.checked,
    include_genres: includeGenres,
    exclude_genres: excludeGenres,
  };
}

async function saveMovie(event) {
  const button = event.currentTarget;
  button.disabled = true;
  const response = await fetch('/api/watchlist', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ movie_id: button.dataset.id, title: button.dataset.title }),
  });
  const data = await response.json();
  button.textContent = '✓ Saved';
  showToast(data.message);
}

function showToast(message) {
  const toast = document.querySelector('#toast');
  document.querySelector('#toast-message').textContent = message;
  toast.classList.remove('hidden');
  setTimeout(() => toast.classList.add('hidden'), 2800);
}

function escapeHtml(value) {
  const element = document.createElement('div');
  element.textContent = value;
  return element.innerHTML;
}
